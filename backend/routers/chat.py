import os
import uuid
import hashlib
from datetime import datetime, timedelta
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status, File, UploadFile, Form
from sqlalchemy.orm import Session
from sqlalchemy import func, desc

from database import get_db
import config
import models
import schemas
import auth
from whatsapp_service import (
    send_whatsapp_free_text,
    send_whatsapp_media,
    send_whatsapp_reaction,
    upload_media_to_meta,
    check_daily_limit,
    get_effective_daily_limit
)
from services.phone_service import normalize_phone, InvalidPhoneNumberError
from services import pii_service

logger = logging.getLogger("chat_router")

router = APIRouter(prefix="/api/chat", tags=["Two-Way Live Chat"])


@router.get("/conversations", response_model=List[schemas.ChatConversationSummary])
def list_conversations(
    limit: Optional[int] = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    search: Optional[str] = Query(None),
    unread_only: bool = Query(False),
    support_only: bool = Query(False),
    current_user: models.User = Depends(auth.require_roles("admin", "manager", "agent")),
    db: Session = Depends(get_db)
):
    """
    High-performance paginated conversation threads query.
    Extracts the latest message per customer thread, contact info, and unread counts
    using single-pass database execution and composite indexes.
    """
    from sqlalchemy import text

    # Base filtering for agents (assigned contacts only)
    where_clauses = []
    params = {"offset": offset}

    if current_user.role == "agent":
        where_clauses.append("c.assigned_user_id = :agent_id")
        params["agent_id"] = current_user.id

    if unread_only:
        where_clauses.append("COALESCE(u.unread_count, 0) > 0")

    support_phone_clean = normalize_phone(config.SUPPORT_WHATSAPP_PHONE) if config.SUPPORT_WHATSAPP_PHONE else ""

    inner_where = ""
    if support_only:
        # Filter inner messages so that customer thread returns their latest support message,
        # or threads that had interactions on the support channel
        if support_phone_clean:
            inner_where = "WHERE (channel = 'support' OR customer_phone = :support_phone)"
            where_clauses.append("(lm.channel = 'support' OR lm.customer_phone = :support_phone)")
            params["support_phone"] = support_phone_clean
        else:
            inner_where = "WHERE channel = 'support'"
            where_clauses.append("lm.channel = 'support'")
    else:
        # Regular marketing live chat inbox excludes customer support and social channels (fb, ig)
        inner_where = "WHERE (channel IS NULL OR channel != 'support')"
        where_clauses.append("(lm.channel IS NULL OR lm.channel != 'support')")
        where_clauses.append("lm.customer_phone NOT LIKE 'fb_%'")
        where_clauses.append("lm.customer_phone NOT LIKE 'ig_%'")
        if support_phone_clean:
            where_clauses.append("lm.customer_phone != :support_phone")
            params["support_phone"] = support_phone_clean

    if search and search.strip():
        where_clauses.append("(c.name ILIKE :search OR lm.customer_phone ILIKE :search OR lm.text ILIKE :search)")
        params["search"] = f"%{search.strip()}%"

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    limit_sql = "LIMIT :limit" if limit is not None else ""
    if limit is not None:
        params["limit"] = limit

    query_str = f"""
    SELECT 
        lm.customer_phone,
        COALESCE(c.name, 'Customer') as customer_name,
        c.city as customer_city,
        COALESCE(c.total_orders, 0) as total_orders,
        COALESCE(u.unread_count, 0) as unread_count,
        lm.text as last_message_text,
        lm.created_at as last_message_time,
        lm.sender_type as last_sender,
        c.custom_attributes->'last_order' as last_order,
        c.custom_attributes as custom_attributes
    FROM (
        SELECT DISTINCT ON (customer_phone) 
            customer_phone, text, sender_type, created_at, id, channel
        FROM chat_messages
        {inner_where}
        ORDER BY customer_phone, created_at DESC, id DESC
    ) lm
    LEFT JOIN contacts c ON c.phone = lm.customer_phone
    LEFT JOIN (
        SELECT customer_phone, COUNT(*) as unread_count 
        FROM chat_messages 
        WHERE sender_type = 'CUSTOMER' AND is_read = false 
        GROUP BY customer_phone
    ) u ON u.customer_phone = lm.customer_phone
    {where_sql}
    ORDER BY lm.created_at DESC
    {limit_sql} OFFSET :offset;
    """

    rows = db.execute(text(query_str), params).fetchall()

    import json
    from services.lead_intent_service import analyze_conversation_interest

    # Fetch messages for all retrieved phones in a single batch query for fast analysis
    customer_phones = [r[0] for r in rows if r[0]]
    phone_messages_map = {p: [] for p in customer_phones}
    if customer_phones:
        all_msgs = (
            db.query(models.ChatMessage.customer_phone, models.ChatMessage.sender_type, models.ChatMessage.text, models.ChatMessage.created_at)
            .filter(models.ChatMessage.customer_phone.in_(customer_phones))
            .order_by(models.ChatMessage.customer_phone, models.ChatMessage.created_at.asc())
            .all()
        )
        for msg in all_msgs:
            phone_messages_map[msg[0]].append({
                "sender_type": msg[1],
                "text": msg[2],
                "created_at": msg[3]
            })

    summaries = []
    for r in rows:
        phone = r[0]
        last_order = r[8]
        custom_attrs = r[9] or {}
        if isinstance(custom_attrs, str):
            try:
                custom_attrs = json.loads(custom_attrs)
            except Exception:
                custom_attrs = {}
        if isinstance(last_order, str):
            try:
                last_order = json.loads(last_order)
            except Exception:
                last_order = None

        thread_msgs = phone_messages_map.get(phone, [])
        analysis = analyze_conversation_interest(thread_msgs)

        summaries.append(schemas.ChatConversationSummary(
            customer_phone=r[0],
            customer_name=r[1],
            customer_city=r[2],
            total_orders=r[3],
            unread_count=r[4],
            last_message_text=r[5],
            last_message_time=r[6],
            last_sender=r[7],
            last_order=last_order,
            is_client_initiated=analysis["is_client_initiated"],
            interest_level=analysis["interest_level"],
            interest_score=analysis["interest_score"],
            detected_signals=analysis["detected_signals"],
            inbound_count=analysis["inbound_count"],
            ai_disabled=bool(custom_attrs.get("ai_disabled", False)) if isinstance(custom_attrs, dict) else False
        ))

    return summaries


@router.get("/analysis/{phone}")
def get_conversation_analysis(
    phone: str,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Detailed lead interest and conversation analysis for a specific chat thread.
    """
    if phone.startswith("fb_") or phone.startswith("ig_"):
        clean_phone = phone
    else:
        try:
            clean_phone = normalize_phone(phone)
        except InvalidPhoneNumberError as e:
            raise HTTPException(status_code=400, detail=str(e))

    pii_service.verify_conversation_access(db, current_user, clean_phone)
    from services.lead_intent_service import analyze_conversation_interest

    msgs = (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.customer_phone == clean_phone)
        .order_by(models.ChatMessage.created_at.asc())
        .all()
    )
    raw_msgs = [
        {"sender_type": m.sender_type, "text": m.text, "created_at": m.created_at}
        for m in msgs
    ]
    analysis = analyze_conversation_interest(raw_msgs)
    return {
        "customer_phone": clean_phone,
        **analysis
    }


@router.get("/lead-interest-report")
def get_lead_interest_report(
    interest: Optional[str] = Query(None, description="ALL, HIGHLY_INTERESTED, INTERESTED, CLIENT_LEADS"),
    called: Optional[str] = Query(None, description="ALL, YES, NO"),
    search: Optional[str] = Query(None),
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Dedicated reporting query for all chats analyzed for lead interest,
    initiation type, called status, and timestamps.
    """
    from sqlalchemy import text
    from services.lead_intent_service import analyze_conversation_interest

    # 1. Fetch only customer threads who replied/started conversations (inbound message exists since Nov 5, 2026)
    query_str = """
    SELECT 
        lm.customer_phone,
        COALESCE(c.name, 'Customer') as customer_name,
        c.city as customer_city,
        c.total_orders,
        c.custom_attributes,
        c.created_at as contact_created_at,
        c.id as contact_id,
        lm.text as last_message_text,
        lm.created_at as last_message_time,
        lm.sender_type as last_sender
    FROM (
        SELECT DISTINCT ON (customer_phone) 
            customer_phone, text, sender_type, created_at, id
        FROM chat_messages
        WHERE customer_phone IN (
            SELECT DISTINCT customer_phone 
            FROM chat_messages 
            WHERE sender_type = 'CUSTOMER' AND created_at >= '2026-11-05'
        )
        ORDER BY customer_phone, created_at DESC, id DESC
    ) lm
    LEFT JOIN contacts c ON c.phone = lm.customer_phone
    ORDER BY lm.created_at DESC;
    """
    rows = db.execute(text(query_str)).fetchall()
    customer_phones = [r[0] for r in rows if r[0]]

    # 2. Batch fetch messages for thread analysis
    phone_messages_map = {p: [] for p in customer_phones}
    if customer_phones:
        all_msgs = (
            db.query(models.ChatMessage.customer_phone, models.ChatMessage.sender_type, models.ChatMessage.text, models.ChatMessage.created_at)
            .filter(models.ChatMessage.customer_phone.in_(customer_phones))
            .order_by(models.ChatMessage.customer_phone, models.ChatMessage.created_at.asc())
            .all()
        )
        for msg in all_msgs:
            phone_messages_map[msg[0]].append({
                "sender_type": msg[1],
                "text": msg[2],
                "created_at": msg[3]
            })

    results = []
    total_highly_interested = 0
    total_interested = 0
    total_client_initiated = 0
    total_called = 0

    for r in rows:
        phone = r[0]
        name = r[1]
        city = r[2]
        total_orders = r[3] or 0
        custom_attrs = r[4] or {}
        contact_created_at = r[5]
        contact_id = r[6]
        last_msg_text = r[7]
        last_msg_time = r[8]
        last_sender = r[9]

        thread_msgs = phone_messages_map.get(phone, [])
        analysis = analyze_conversation_interest(thread_msgs)

        called_info = custom_attrs.get("called_status") if isinstance(custom_attrs, dict) else {}
        is_called = bool(called_info.get("called")) if isinstance(called_info, dict) else False
        called_by = called_info.get("called_by") if isinstance(called_info, dict) else None
        called_at = called_info.get("called_at") if isinstance(called_info, dict) else None

        if analysis["interest_level"] == "HIGHLY_INTERESTED":
            total_highly_interested += 1
        elif analysis["interest_level"] == "INTERESTED":
            total_interested += 1

        if analysis["is_client_initiated"]:
            total_client_initiated += 1

        if is_called:
            total_called += 1

        # Apply Filters
        if interest and interest != "ALL":
            if interest == "HIGHLY_INTERESTED" and analysis["interest_level"] != "HIGHLY_INTERESTED":
                continue
            if interest == "INTERESTED" and analysis["interest_level"] != "INTERESTED":
                continue
            if interest == "CLIENT_LEADS" and not analysis["is_client_initiated"]:
                continue

        if called and called != "ALL":
            if called == "YES" and not is_called:
                continue
            if called == "NO" and is_called:
                continue

        if search and search.strip():
            s = search.strip().lower()
            match_name = name and s in name.lower()
            match_phone = phone and s in phone.lower()
            match_city = city and s in city.lower()
            match_signals = any(s in str(sig).lower() for sig in analysis["detected_signals"])
            if not (match_name or match_phone or match_city or match_signals):
                continue

        results.append({
            "contact_id": contact_id,
            "phone": phone,
            "name": name,
            "city": city,
            "total_orders": total_orders,
            "contact_created_at": contact_created_at.isoformat() if contact_created_at else None,
            "last_message_text": last_msg_text,
            "last_message_time": last_msg_time.isoformat() if last_msg_time else None,
            "last_sender": last_sender,
            "is_client_initiated": analysis["is_client_initiated"],
            "interest_level": analysis["interest_level"],
            "interest_score": analysis["interest_score"],
            "detected_signals": analysis["detected_signals"],
            "inbound_count": analysis["inbound_count"],
            "summary": analysis.get("summary"),
            "analyzed_by": analysis.get("analyzed_by"),
            "is_called": is_called,
            "called_by": called_by,
            "called_at": called_at
        })

    # Sort results: strictly chronological by latest message received on top across all tabs
    results.sort(key=lambda x: (x["last_message_time"] or ""), reverse=True)

    return {
        "summary": {
            "total_leads": len(rows),
            "total_highly_interested": total_highly_interested,
            "total_interested": total_interested,
            "total_client_initiated": total_client_initiated,
            "total_called": total_called,
            "total_uncalled": max(0, len(rows) - total_called)
        },
        "records": results
    }


@router.get("/history/{phone}", response_model=List[schemas.ChatMessageResponse])
@router.get("/messages/{phone}", response_model=List[schemas.ChatMessageResponse])
def get_chat_history(
    phone: str,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Retrieves full chronological message history for a specific customer phone.
    Marks customer messages as read.
    Enforces record-level access check for agents.
    """
    if phone.startswith("fb_") or phone.startswith("ig_"):
        clean_phone = phone
    else:
        try:
            clean_phone = normalize_phone(phone)
        except InvalidPhoneNumberError as e:
            raise HTTPException(status_code=400, detail=str(e))

    # Enforce record scope
    pii_service.verify_conversation_access(db, current_user, clean_phone)

    # Ensure any past marketing template dispatches from MessageLog are present in ChatMessage (batch checked)
    historical_logs = (
        db.query(models.MessageLog)
        .filter(
            models.MessageLog.recipient_phone == clean_phone,
            models.MessageLog.status.in_(["SENT", "SENT_SIMULATED", "DELIVERED", "READ"])
        )
        .all()
    )
    ids_to_check = [h.meta_message_id for h in historical_logs if h.meta_message_id]
    existing_ids = set()
    if ids_to_check:
        existing_ids = set(
            row[0] for row in db.query(models.ChatMessage.meta_message_id)
            .filter(models.ChatMessage.meta_message_id.in_(ids_to_check)).all()
        )
    to_add = []
    needed_templates = {h.template_name for h in historical_logs if h.meta_message_id and h.meta_message_id not in existing_ids and h.template_name}
    template_map = {}
    carousel_map = {}
    if needed_templates:
        tmpls = db.query(models.Template).filter(models.Template.template_name.in_(needed_templates)).all()
        template_map = {t.template_name: t.body_text for t in tmpls}
        carousel_map = {t.template_name: t.carousel_cards for t in tmpls if t.carousel_cards}
    for h_log in historical_logs:
        if h_log.meta_message_id and h_log.meta_message_id not in existing_ids:
            body = template_map.get(h_log.template_name)
            content = body if body else f"WhatsApp Template: {h_log.template_name}"
            cards = carousel_map.get(h_log.template_name)
            to_add.append(models.ChatMessage(
                customer_phone=clean_phone,
                sender_type="AGENT",
                message_type="template",
                text=content,
                carousel_cards=cards,
                meta_message_id=h_log.meta_message_id,
                status=h_log.status,
                is_read=True,
                created_at=h_log.created_at
            ))
    if to_add:
        db.add_all(to_add)
        db.commit()

    # Mark as read only if there are actually unread customer messages
    updated_count = db.query(models.ChatMessage).filter(
        models.ChatMessage.customer_phone == clean_phone,
        models.ChatMessage.sender_type == "CUSTOMER",
        models.ChatMessage.is_read == False
    ).update({"is_read": True}, synchronize_session=False)
    if updated_count > 0:
        db.commit()

    messages = (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.customer_phone == clean_phone)
        .order_by(models.ChatMessage.created_at.asc())
        .limit(200)
        .all()
    )
    return messages


@router.post("/send", response_model=schemas.ChatMessageResponse)
def send_agent_reply(
    payload: schemas.ChatSendMessageRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Allows authorized support users to send an outbound text reply to a customer's WhatsApp or Facebook Messenger.
    Enforces DND/Opt-Out, Meta's 24-hour customer service window, support_send permission,
    and daily spending guardrails.
    """
    raw_phone = payload.customer_phone
    is_social = raw_phone.startswith("fb_") or raw_phone.startswith("ig_")

    if is_social:
        clean_phone = raw_phone
        recipient_id = raw_phone.replace("fb_", "").replace("ig_", "")
        from services.facebook_service import send_facebook_text_message
        res = send_facebook_text_message(recipient_id, payload.text)
        msg_id = res.get("message_id")
        status_str = "SENT" if res.get("status") == "success" else "FAILED"
    else:
        try:
            clean_phone = normalize_phone(raw_phone)
        except InvalidPhoneNumberError as e:
            raise HTTPException(status_code=400, detail=str(e))

        # 1. Verify support_send capability and record scope
        pii_service.verify_support_send_permission(db, current_user, clean_phone)

        # 2. Strict DND / Opt-Out Check
        is_opted_out = db.query(models.OptOut).filter(models.OptOut.phone == clean_phone).first()
        if is_opted_out:
            logger.warning(f"[Chat Blocked] Attempted outbound message to opted-out recipient {clean_phone} by '{current_user.username}'.")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Customer {clean_phone} has opted out of WhatsApp messages (DND list). Outbound messages are prohibited."
            )

        # 3. Meta 24-Hour Customer Service Window Check
        twenty_four_hours_ago = datetime.utcnow() - timedelta(hours=24)
        last_inbound_msg = (
            db.query(models.ChatMessage)
            .filter(
                models.ChatMessage.customer_phone == clean_phone,
                models.ChatMessage.sender_type == "CUSTOMER",
                models.ChatMessage.created_at >= twenty_four_hours_ago
            )
            .order_by(models.ChatMessage.created_at.desc())
            .first()
        )

        # Determine if this message is routed to/from the dedicated Support number
        support_phone_clean = normalize_phone(config.SUPPORT_WHATSAPP_PHONE) if config.SUPPORT_WHATSAPP_PHONE else ""
        
        # Route strictly by requested channel (default 'general' = JWL Billion, 'support' = Zoom Jewel)
        is_support_chat = (
            payload.channel == "support" or
            (bool(support_phone_clean) and clean_phone == support_phone_clean)
        )

        active_token = config.SUPPORT_WHATSAPP_API_TOKEN if (is_support_chat and config.SUPPORT_WHATSAPP_API_TOKEN) else config.WHATSAPP_API_TOKEN
        active_phone_id = config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID if (is_support_chat and config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID) else config.WHATSAPP_PHONE_NUMBER_ID

        # 3. Meta 24-Hour Customer Service Window / Direct Send Check
        send_category = None
        if active_token and active_phone_id and not last_inbound_msg:
            # Account is eligible for Direct Send utility messaging outside 24h window
            send_category = "utility"
            logger.info(f"[Direct Send] Customer {clean_phone} is outside 24h window; routing via Direct Send utility.")

        # 4. Daily Send Limit Guardrail
        under_limit, count_today = check_daily_limit(db)
        if not under_limit:
            effective_limit = get_effective_daily_limit(db)
            logger.error(f"[BUDGET GUARD] Daily send limit ({effective_limit}) reached! Chat blocked.")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Daily outbound message limit reached ({count_today}/{effective_limit}). Outbound message blocked."
            )

        # Check if replying to / tagging a specific message
        reply_to_meta_id = None
        quoted_payload = None
        if payload.reply_to_message_id:
            parent_msg = db.query(models.ChatMessage).filter(models.ChatMessage.id == payload.reply_to_message_id).first()
            if parent_msg:
                reply_to_meta_id = parent_msg.meta_message_id
                quoted_payload = {
                    "id": parent_msg.id,
                    "meta_message_id": parent_msg.meta_message_id,
                    "text": (parent_msg.text or "")[:200],
                    "media_url": parent_msg.media_url,
                    "sender_type": parent_msg.sender_type,
                    "message_type": parent_msg.message_type
                }

        # Dispatch via whatsapp_service using the dedicated credentials if support
        res = send_whatsapp_free_text(
            clean_phone,
            payload.text,
            sender_user=current_user.username,
            db=db,
            bypass_policy=bool(send_category),
            phone_number_id=active_phone_id,
            api_token=active_token,
            reply_to_meta_message_id=reply_to_meta_id,
            category=send_category
        )
        msg_id = res.get("message_id")
        status_str = "SENT" if res.get("status") in ["success", "success_simulated"] else "FAILED"

    chat_entry = models.ChatMessage(
        customer_phone=clean_phone,
        sender_type="AGENT",
        message_type="text",
        text=payload.text,
        meta_message_id=msg_id,
        channel="support" if is_support_chat else "general",
        status=status_str,
        is_read=True,
        assigned_user_id=current_user.id,
        quoted_message=quoted_payload
    )
    db.add(chat_entry)

    # Also log in general message_logs table
    send_error_detail = res.get("error") or res.get("message") if status_str == "FAILED" else None
    log_entry = models.MessageLog(
        recipient_phone=clean_phone,
        template_name="two_way_custom_chat",
        language="en",
        sender_user=current_user.username,
        status=status_str,
        meta_message_id=msg_id,
        error_message=str(send_error_detail)[:1000] if send_error_detail else None
    )
    db.add(log_entry)

    # Auto-Learning: Pair customer query with human agent reply for Qwen few-shot learning
    try:
        if last_inbound_msg and last_inbound_msg.text and len(last_inbound_msg.text.strip()) > 3:
            db.add(models.AILearnedInteraction(
                customer_query=last_inbound_msg.text.strip(),
                agent_reply=payload.text.strip(),
                category="general",
                is_approved=True
            ))
    except Exception as learn_err:
        logger.debug(f"[Auto-Learning] Interaction capture skipped: {learn_err}")

    db.commit()
    db.refresh(chat_entry)

    if status_str == "FAILED":
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"WhatsApp send failed: {send_error_detail or 'Unknown Meta API error'}"
        )

    return chat_entry


@router.post("/send-media", response_model=schemas.ChatMessageResponse)
async def send_chat_media_message(
    customer_phone: str = Form(...),
    media_type: str = Form(...),  # "image", "document", "video", "audio"
    caption: Optional[str] = Form(None),
    channel: Optional[str] = Form("general"),
    file: UploadFile = File(...),
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Uploads and sends media (document, image, video, audio) to a customer's WhatsApp.
    Enforces DND/Opt-Out, Meta's 24-hour customer service window, support_send permission,
    and daily spending guardrails.
    """
    try:
        clean_phone = normalize_phone(customer_phone)
    except InvalidPhoneNumberError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 1. Verify support_send capability and record scope
    pii_service.verify_support_send_permission(db, current_user, clean_phone)

    # 2. Strict DND / Opt-Out Check
    is_opted_out = db.query(models.OptOut).filter(models.OptOut.phone == clean_phone).first()
    if is_opted_out:
        logger.warning(f"[Chat Media Blocked] Attempted outbound media to opted-out recipient {clean_phone} by '{current_user.username}'.")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Customer {clean_phone} has opted out of WhatsApp messages (DND list). Outbound media is prohibited."
        )

    # 3. Meta 24-Hour Customer Service Window Check
    twenty_four_hours_ago = datetime.utcnow() - timedelta(hours=24)
    last_inbound_msg = (
        db.query(models.ChatMessage)
        .filter(
            models.ChatMessage.customer_phone == clean_phone,
            models.ChatMessage.sender_type == "CUSTOMER",
            models.ChatMessage.created_at >= twenty_four_hours_ago
        )
        .order_by(models.ChatMessage.created_at.desc())
        .first()
    )

    # Determine if this message is routed to/from the dedicated Support number
    support_phone_clean = normalize_phone(config.SUPPORT_WHATSAPP_PHONE) if config.SUPPORT_WHATSAPP_PHONE else ""
    # Route strictly by requested channel (default 'general' = JWL Billion, 'support' = Zoom Jewel)
    is_support_chat = (
        channel == "support" or
        (bool(support_phone_clean) and clean_phone == support_phone_clean)
    )

    active_token = config.SUPPORT_WHATSAPP_API_TOKEN if (is_support_chat and config.SUPPORT_WHATSAPP_API_TOKEN) else config.WHATSAPP_API_TOKEN
    active_phone_id = config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID if (is_support_chat and config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID) else config.WHATSAPP_PHONE_NUMBER_ID

    # 3. Meta 24-Hour Customer Service Window / Direct Send Check
    send_category = None
    if active_token and active_phone_id and not last_inbound_msg:
        # Account is eligible for Direct Send utility messaging outside 24h window
        send_category = "utility"
        logger.info(f"[Direct Send Media] Customer {clean_phone} is outside 24h window; routing via Direct Send utility.")

    # 4. Daily Send Limit Guardrail
    under_limit, count_today = check_daily_limit(db)
    if not under_limit:
        effective_limit = get_effective_daily_limit(db)
        logger.error(f"[BUDGET GUARD] Daily send limit ({effective_limit}) reached! Chat media blocked.")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Daily outbound message limit reached ({count_today}/{effective_limit}). Outbound media blocked."
        )

    # Normalize media type
    media_type_clean = media_type.lower().strip()
    if media_type_clean not in ["image", "document", "video", "audio"]:
        raise HTTPException(status_code=400, detail="Invalid media_type. Must be image, document, video, or audio.")

    # Read file contents with size limit and extension allowlist to prevent DoS / stored XSS
    allowed_exts = {
        "image": {".jpg", ".jpeg", ".png", ".webp"},
        "video": {".mp4", ".3gp", ".mov"},
        "audio": {".ogg", ".opus", ".mp3", ".m4a", ".wav", ".aac", ".amr"},
        "document": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt", ".ppt", ".pptx"},
    }
    max_bytes = {"image": 5 * 1024 * 1024, "video": 16 * 1024 * 1024, "audio": 16 * 1024 * 1024, "document": 25 * 1024 * 1024}[media_type_clean]
    orig_filename = os.path.basename(file.filename or f"upload_{uuid.uuid4().hex}")
    ext = os.path.splitext(orig_filename)[1].lower()
    if ext not in allowed_exts[media_type_clean]:
        raise HTTPException(status_code=400, detail=f"Unsupported file extension '{ext}' for {media_type_clean}.")
    file_bytes = await file.read(max_bytes + 1)
    if len(file_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB).")
    mime_type = file.content_type or "application/octet-stream"

    upload_dir = "uploads"
    os.makedirs(upload_dir, exist_ok=True)

    # Content-hash deduplication: check if identical file was already uploaded
    file_hash = hashlib.sha256(file_bytes).hexdigest()[:16]
    existing_match = None
    try:
        for fname in os.listdir(upload_dir):
            if f"_{file_hash}" in fname or fname.startswith(f"hash_{file_hash}"):
                existing_match = fname
                break
    except Exception:
        pass

    if existing_match:
        saved_filename = existing_match
        logger.info(f"[Chat Media Deduplication] Reused existing upload: {saved_filename}")
    else:
        import re as _re
        clean_base = _re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(orig_filename)[0])[:24] or "file"
        saved_filename = f"hash_{file_hash}_{clean_base}{ext}"
        local_path = os.path.join(upload_dir, saved_filename)
        with open(local_path, "wb") as f_out:
            f_out.write(file_bytes)

    relative_media_url = f"/uploads/{saved_filename}"

    # Upload to Meta Cloud API to obtain media_id
    upload_res = upload_media_to_meta(
        file_bytes,
        mime_type,
        orig_filename,
        phone_number_id=active_phone_id,
        api_token=active_token
    )
    meta_media_id = upload_res.get("media_id")

    # Dispatch to customer via WhatsApp
    res = send_whatsapp_media(
        recipient_phone=clean_phone,
        media_type=media_type_clean,
        media_id=meta_media_id,
        caption=caption,
        filename=orig_filename,
        sender_user=current_user.username,
        db=db,
        bypass_policy=bool(send_category),
        phone_number_id=active_phone_id,
        api_token=active_token,
        category=send_category
    )

    msg_id = res.get("message_id")
    status_str = "SENT" if res.get("status") in ["success", "success_simulated"] else "FAILED"

    chat_entry = models.ChatMessage(
        customer_phone=clean_phone,
        sender_type="AGENT",
        message_type=media_type_clean,
        text=caption or f"[{media_type_clean.upper()}] {orig_filename}",
        media_url=relative_media_url,
        filename=orig_filename,
        meta_message_id=msg_id,
        channel="support" if is_support_chat else "general",
        status=status_str,
        is_read=True,
        assigned_user_id=current_user.id
    )
    db.add(chat_entry)

    log_entry = models.MessageLog(
        recipient_phone=clean_phone,
        template_name=f"media_{media_type_clean}",
        language="en",
        sender_user=current_user.username,
        status=status_str,
        meta_message_id=msg_id
    )
    db.add(log_entry)

    # Auto-Learning: Pair customer query with human agent reply for Qwen few-shot learning
    try:
        if last_inbound_msg and last_inbound_msg.text and len(last_inbound_msg.text.strip()) > 3:
            db.add(models.AILearnedInteraction(
                customer_query=last_inbound_msg.text.strip(),
                agent_reply=payload.text.strip(),
                category="general",
                is_approved=True
            ))
    except Exception as learn_err:
        logger.debug(f"[Auto-Learning] Interaction capture skipped: {learn_err}")

    db.commit()
    db.refresh(chat_entry)

    return chat_entry


@router.post("/reaction")
def react_to_chat_message(
    payload: schemas.ChatReactionRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Applies or removes a reaction (thumbs up 👍 / thumbs down 👎) on a message in the chat.
    If the message has a Meta message ID, sends the reaction to WhatsApp via Meta Cloud API.
    """
    msg = db.query(models.ChatMessage).filter(models.ChatMessage.id == payload.message_id).first()
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    pii_service.verify_support_send_permission(db, current_user, msg.customer_phone)

    target_emoji = (payload.emoji or "").strip()
    # Toggle off if same emoji was already clicked
    if msg.reaction == target_emoji:
        target_emoji = ""

    msg.reaction = target_emoji or None
    db.commit()
    db.refresh(msg)

    # Capture thumbs-down feedback on AI/Agent messages into self-learning table
    if target_emoji == "👎" and msg.sender_type != "CUSTOMER" and msg.text:
        try:
            prev_cust = (
                db.query(models.ChatMessage)
                .filter(
                    models.ChatMessage.customer_phone == msg.customer_phone,
                    models.ChatMessage.sender_type == "CUSTOMER",
                    models.ChatMessage.id < msg.id,
                )
                .order_by(models.ChatMessage.id.desc())
                .first()
            )
            cust_q = (prev_cust.text or "[Image]")[:150] if prev_cust else "[Unknown]"
            db.add(models.AILearnedInteraction(
                customer_query=f"[ThumbsDown] Customer said: {cust_q}",
                agent_reply=f"[Rule] Avoid repeating this bad reply: {(msg.text or '')[:280]}",
                category="thumbs_down",
                is_approved=True,
            ))
            db.commit()
        except Exception as learn_err:
            logger.debug(f"Could not log thumbs-down learning entry: {learn_err}")
            db.rollback()

    # If the message has an active WhatsApp wamid, send reaction to Meta API
    meta_result = None
    if msg.meta_message_id:
        support_phone_clean = normalize_phone(config.SUPPORT_WHATSAPP_PHONE) if config.SUPPORT_WHATSAPP_PHONE else ""
        is_support_chat = bool(support_phone_clean) and (msg.customer_phone == support_phone_clean)
        active_token = config.SUPPORT_WHATSAPP_API_TOKEN if (is_support_chat and config.SUPPORT_WHATSAPP_API_TOKEN) else config.WHATSAPP_API_TOKEN
        active_phone_id = config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID if (is_support_chat and config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID) else config.WHATSAPP_PHONE_NUMBER_ID
        try:
            meta_result = send_whatsapp_reaction(
                recipient_phone=msg.customer_phone,
                target_meta_message_id=msg.meta_message_id,
                emoji=target_emoji,
                phone_number_id=active_phone_id,
                api_token=active_token
            )
        except Exception as e:
            logger.warning(f"Failed to sync reaction to Meta for message {msg.id}: {e}")

    return {
        "status": "success",
        "message_id": msg.id,
        "reaction": msg.reaction,
        "meta_result": meta_result
    }


@router.delete("/conversations/{phone}")
def delete_conversation(
    phone: str,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Deletes all chat messages and historical logs for the given customer phone number.
    Only accessible by authorized users.
    """
    if phone.startswith("fb_") or phone.startswith("ig_"):
        clean_phone = phone
    else:
        try:
            clean_phone = normalize_phone(phone)
        except InvalidPhoneNumberError as e:
            raise HTTPException(status_code=400, detail=str(e))

    pii_service.verify_conversation_access(db, current_user, clean_phone)

    deleted_chat_count = db.query(models.ChatMessage).filter(
        models.ChatMessage.customer_phone == clean_phone
    ).delete(synchronize_session=False)

    deleted_log_count = db.query(models.MessageLog).filter(
        models.MessageLog.recipient_phone == clean_phone
    ).delete(synchronize_session=False)

    db.commit()
    return {
        "status": "success",
        "deleted_messages": deleted_chat_count,
        "deleted_logs": deleted_log_count,
        "phone": clean_phone
    }


@router.get("/stream")
async def chat_events_stream(
    request: Request,
    token: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """
    Server-Sent Events (SSE) endpoint for live two-way chat.
    Pushes instant incoming messages, status updates, and reactions directly to the browser
    eliminating the need for high-frequency polling.
    """
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing authentication token")
    try:
        user = auth.get_current_user(token=token, db=db)
        if not user or user.role not in ("admin", "manager", "agent"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication failed")

    # Precompute allowed phones for agent users so SSE never leaks unassigned customer messages
    allowed_agent_phones = None
    if user.role == "agent":
        allowed_agent_phones = {
            r[0] for r in db.query(models.Contact.phone).filter(models.Contact.assigned_user_id == user.id).all() if r[0]
        }

    from services.chat_broadcaster import chat_broadcaster
    import json

    async def event_generator():
        q = chat_broadcaster.subscribe()
        try:
            # Send initial connected ping
            yield "event: connected\ndata: {\"status\": \"connected\"}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=15.0)
                    evt_name = payload.get("event", "message")
                    evt_obj = payload.get("data", {})
                    if allowed_agent_phones is not None:
                        evt_phone = evt_obj.get("customer_phone") or evt_obj.get("phone") if isinstance(evt_obj, dict) else None
                        if evt_phone and evt_phone not in allowed_agent_phones:
                            continue
                    evt_data = json.dumps(evt_obj)
                    yield f"event: {evt_name}\ndata: {evt_data}\n\n"
                except asyncio.TimeoutError:
                    # Keep-alive heartbeat comment to prevent proxy timeout
                    yield ": ping\n\n"
        finally:
            chat_broadcaster.unsubscribe(q)

    from starlette.responses import StreamingResponse
    import asyncio
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@router.post("/register-device-token")
def register_device_token_endpoint(
    req: schemas.DeviceTokenRegisterRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Registers or updates an FCM device token for push notifications.
    Associates the token with the authenticated agent/admin user.
    """
    from services.fcm_service import register_device_token
    registered = register_device_token(
        db=db,
        token=req.token,
        user_id=current_user.id,
        platform=req.platform or "android"
    )
    if not registered:
        raise HTTPException(status_code=500, detail="Failed to register device token.")
    return {"status": "ok", "message": "Device token registered successfully"}


@router.get("/analytics")
def get_chat_inbox_analytics(
    start_date: Optional[str] = Query(None, description="ISO timestamp or YYYY-MM-DD or YYYY-MM-DDTHH:MM"),
    end_date: Optional[str] = Query(None, description="ISO timestamp or YYYY-MM-DD or YYYY-MM-DDTHH:MM"),
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Live Chat / Inbox Analytics based on date and time range:
    - How many people sent us a message (unique inbound customers).
    - How many received an interactive template/menu.
    - How many received our reply (manual agent reply or quick reply).
    - Response rate, unreplied count, and detailed activity log.
    """
    from sqlalchemy import text

    now = datetime.utcnow()
    # Default: today 00:00:00 UTC to now if not provided
    def parse_datetime_safe(val, default_val):
        if not val:
            return default_val
        try:
            # ISO format: 2026-11-15T00:00:00.000Z or 2026-11-15T00:00 or 2026-11-15
            clean_val = val.replace("Z", "+00:00")
            dt = datetime.fromisoformat(clean_val)
            # convert to naive UTC if offset-aware
            if dt.tzinfo is not None:
                dt = dt.astimezone().replace(tzinfo=None)
            return dt
        except Exception:
            return default_val

    start_dt = parse_datetime_safe(start_date, now.replace(hour=0, minute=0, second=0, microsecond=0))
    end_dt = parse_datetime_safe(end_date, now)

    params = {
        "start_dt": start_dt,
        "end_dt": end_dt
    }

    # Query 1: Find all unique inbound customer conversations within [start_dt, end_dt]
    # and accurately compute automated response time, manual response time, and customer turnaround time
    query_str = """
    WITH inbound_inquiries AS (
        SELECT 
            m.customer_phone,
            MIN(m.created_at) as first_inbound_time,
            MAX(m.created_at) as last_inbound_time,
            COUNT(*) as inbound_messages_count,
            (ARRAY_AGG(m.text ORDER BY m.created_at ASC))[1] as first_message_preview
        FROM chat_messages m
        WHERE m.sender_type = 'CUSTOMER'
          AND m.created_at >= :start_dt
          AND m.created_at <= :end_dt
        GROUP BY m.customer_phone
    ),
    outbound_after AS (
        SELECT 
            ii.customer_phone,
            -- First interactive message sent after or near the customer inquiry
            MIN(CASE 
                WHEN m.sender_type = 'AGENT' 
                 AND (m.text ILIKE '%Sent interactive%' OR m.message_type = 'interactive' OR m.text ILIKE '%interactive%')
                 AND m.created_at >= ii.first_inbound_time - INTERVAL '2 minutes'
                THEN m.created_at 
                ELSE NULL 
            END) as first_interactive_time,
            -- First reply sent by our team/bot (text, image, quick reply)
            MIN(CASE 
                WHEN m.sender_type = 'AGENT' 
                 AND (m.text NOT ILIKE '%Sent interactive%' AND m.message_type != 'interactive')
                 AND m.created_at >= ii.first_inbound_time
                THEN m.created_at 
                ELSE NULL 
            END) as first_reply_time,
            -- Any reply sent by our team/bot
            COUNT(CASE 
                WHEN m.sender_type = 'AGENT' 
                 AND (m.text NOT ILIKE '%Sent interactive%' AND m.message_type != 'interactive')
                 AND m.created_at >= ii.first_inbound_time
                THEN 1 
                ELSE NULL 
            END) as reply_count,
            -- Latest reply preview
            (ARRAY_AGG(m.text ORDER BY m.created_at DESC) FILTER (
                WHERE m.sender_type = 'AGENT' AND m.created_at >= ii.first_inbound_time
            ))[1] as last_reply_preview
        FROM inbound_inquiries ii
        JOIN chat_messages m ON m.customer_phone = ii.customer_phone
        GROUP BY ii.customer_phone
    ),
    turnaround_calc AS (
        -- Automated response time: bot menu or bot reply without assigned_user_id
        SELECT 
            cm.customer_phone,
            MIN(am.created_at - cm.created_at) as min_latency,
            MIN(CASE 
                WHEN am.assigned_user_id IS NULL OR am.text ILIKE '%Sent interactive%' OR am.message_type = 'interactive'
                THEN am.created_at - cm.created_at 
                ELSE NULL 
            END) as auto_latency,
            MIN(CASE 
                WHEN am.assigned_user_id IS NOT NULL AND am.text NOT ILIKE '%Sent interactive%' AND am.message_type != 'interactive'
                THEN am.created_at - cm.created_at 
                ELSE NULL 
            END) as manual_latency
        FROM chat_messages cm
        JOIN chat_messages am 
          ON am.customer_phone = cm.customer_phone 
         AND am.sender_type = 'AGENT' 
         AND am.created_at >= cm.created_at
        WHERE cm.sender_type = 'CUSTOMER'
          AND cm.created_at >= :start_dt
          AND cm.created_at <= :end_dt
        GROUP BY cm.customer_phone
    ),
    cust_wait_calc AS (
        -- Customer response time: how long customer took to respond after an agent/bot message
        SELECT 
            am.customer_phone,
            MIN(cm.created_at - am.created_at) as customer_reply_latency
        FROM chat_messages am
        JOIN chat_messages cm 
          ON cm.customer_phone = am.customer_phone 
         AND cm.sender_type = 'CUSTOMER' 
         AND cm.created_at >= am.created_at
        WHERE am.sender_type = 'AGENT'
          AND am.created_at >= (:start_dt - INTERVAL '24 hours')
          AND cm.created_at >= :start_dt
          AND cm.created_at <= :end_dt
        GROUP BY am.customer_phone
    )
    SELECT 
        ii.customer_phone,
        COALESCE(c.name, 'Customer') as customer_name,
        c.city as customer_city,
        ii.first_inbound_time,
        ii.last_inbound_time,
        ii.inbound_messages_count,
        ii.first_message_preview,
        oa.first_interactive_time,
        oa.first_reply_time,
        COALESCE(oa.reply_count, 0) as reply_count,
        oa.last_reply_preview,
        ROUND(EXTRACT(EPOCH FROM tc.min_latency) / 60.0, 1) as accurate_turnaround_mins,
        ROUND(EXTRACT(EPOCH FROM tc.auto_latency) / 60.0, 2) as auto_response_mins,
        ROUND(EXTRACT(EPOCH FROM tc.manual_latency) / 60.0, 1) as manual_response_mins,
        ROUND(EXTRACT(EPOCH FROM cwc.customer_reply_latency) / 60.0, 1) as customer_response_mins
    FROM inbound_inquiries ii
    LEFT JOIN contacts c ON c.phone = ii.customer_phone
    LEFT JOIN outbound_after oa ON oa.customer_phone = ii.customer_phone
    LEFT JOIN turnaround_calc tc ON tc.customer_phone = ii.customer_phone
    LEFT JOIN cust_wait_calc cwc ON cwc.customer_phone = ii.customer_phone
    ORDER BY ii.last_inbound_time DESC;
    """

    rows = db.execute(text(query_str), params).fetchall()

    total_inbound_people = len(rows)
    interactive_count = 0
    replied_count = 0
    total_response_time_seconds = 0
    measured_replies = 0

    items = []
    for r in rows:
        got_interactive = bool(r.first_interactive_time)
        got_reply = bool(r.first_reply_time or r.reply_count > 0)

        if got_interactive:
            interactive_count += 1
        if got_reply:
            replied_count += 1

        response_time_minutes = None
        if r.accurate_turnaround_mins is not None:
            response_time_minutes = float(r.accurate_turnaround_mins)
            total_response_time_seconds += (response_time_minutes * 60.0)
            measured_replies += 1
        elif r.first_reply_time and r.first_inbound_time:
            diff_secs = (r.first_reply_time - r.first_inbound_time).total_seconds()
            if diff_secs >= 0:
                response_time_minutes = round(diff_secs / 60.0, 1)
                total_response_time_seconds += diff_secs
                measured_replies += 1

        items.append({
            "customer_phone": r.customer_phone,
            "customer_name": r.customer_name,
            "customer_city": r.customer_city,
            "first_inbound_time": r.first_inbound_time.isoformat() if r.first_inbound_time else None,
            "last_inbound_time": r.last_inbound_time.isoformat() if r.last_inbound_time else None,
            "inbound_messages_count": r.inbound_messages_count,
            "first_message_preview": r.first_message_preview,
            "got_interactive": got_interactive,
            "interactive_time": r.first_interactive_time.isoformat() if r.first_interactive_time else None,
            "got_reply": got_reply,
            "reply_time": r.first_reply_time.isoformat() if r.first_reply_time else None,
            "reply_count": r.reply_count,
            "response_time_minutes": response_time_minutes,
            "auto_response_time_minutes": float(r.auto_response_mins) if r.auto_response_mins is not None else None,
            "manual_response_time_minutes": float(r.manual_response_mins) if r.manual_response_mins is not None else None,
            "customer_response_time_minutes": float(r.customer_response_mins) if r.customer_response_mins is not None else None,
            "last_reply_preview": r.last_reply_preview
        })

    unreplied_count = total_inbound_people - replied_count
    response_rate = round((replied_count / total_inbound_people * 100), 1) if total_inbound_people > 0 else 0.0
    interactive_rate = round((interactive_count / total_inbound_people * 100), 1) if total_inbound_people > 0 else 0.0
    avg_response_time_minutes = round((total_response_time_seconds / measured_replies / 60.0), 1) if measured_replies > 0 else 0.0

    # Calculate Chat Link Clicks within [start_dt, end_dt]
    chat_clicks_q = db.query(models.LinkClick).filter(
        models.LinkClick.source == "chat",
        models.LinkClick.clicked_at >= start_dt,
        models.LinkClick.clicked_at <= end_dt
    )
    chat_clicks_records = chat_clicks_q.all()
    chat_total_clicks = len(chat_clicks_records)
    chat_unique_clickers = len(set(c.recipient_phone for c in chat_clicks_records if c.recipient_phone))

    # Map click counts and latest clicked target per normalized customer phone
    clicks_by_phone = {}
    for clk in chat_clicks_records:
        if clk.recipient_phone:
            clean_p = clk.recipient_phone.replace("+", "").strip()
            if clean_p not in clicks_by_phone:
                clicks_by_phone[clean_p] = {"count": 0, "last_url": clk.target_url, "last_clicked": clk.clicked_at.isoformat()}
            clicks_by_phone[clean_p]["count"] += 1

    # Attach clicked status to customer items
    for item in items:
        p = (item.get("customer_phone") or "").replace("+", "").strip()
        clk_info = clicks_by_phone.get(p) or {"count": 0, "last_url": None, "last_clicked": None}
        item["link_clicks_count"] = clk_info["count"]
        item["last_clicked_url"] = clk_info["last_url"]
        item["last_clicked_time"] = clk_info["last_clicked"]

    return {
        "time_range": {
            "start": start_dt.isoformat(),
            "end": end_dt.isoformat()
        },
        "summary": {
            "total_inbound_people": total_inbound_people,
            "interactive_count": interactive_count,
            "interactive_rate": interactive_rate,
            "replied_count": replied_count,
            "unreplied_count": unreplied_count,
            "response_rate": response_rate,
            "avg_response_time_minutes": avg_response_time_minutes,
            "chat_total_clicks": chat_total_clicks,
            "chat_unique_clickers": chat_unique_clickers
        },
        "contacts": items
    }


@router.post("/toggle-ai")
def toggle_customer_ai(
    payload: dict,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Enables or disables automated AI replies for an individual customer phone number.
    """
    phone = (payload.get("phone") or "").strip()
    if not phone:
        raise HTTPException(status_code=400, detail="Customer phone is required")

    clean_p = phone.replace("+", "").strip()
    contact = db.query(models.Contact).filter(
        models.Contact.phone.in_([phone, clean_p, f"+{clean_p}"])
    ).first()
    if contact:
        pii_service.verify_contact_access(current_user, contact)
    elif current_user.role not in ("admin", "manager"):
        raise HTTPException(status_code=403, detail="Insufficient permissions.")

    if not contact:
        contact = models.Contact(
            phone=phone,
            name="Customer",
            custom_attributes={}
        )
        db.add(contact)
        db.flush()

    attrs = dict(contact.custom_attributes or {})
    current_disabled = bool(attrs.get("ai_disabled", False))
    # If caller specifies desired state explicitly, use it, else toggle
    new_disabled = payload.get("ai_disabled") if "ai_disabled" in payload else not current_disabled

    attrs["ai_disabled"] = bool(new_disabled)
    contact.custom_attributes = attrs
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(contact, "custom_attributes")
    db.commit()
    db.refresh(contact)

    return {
        "status": "success",
        "phone": phone,
        "ai_disabled": attrs["ai_disabled"]
    }


@router.get("/product-analysis")
def get_product_analysis(
    days: int = 30,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    """
    Aggregates unique customer product/category demand (broken down by Women's / Men's / Unspecified)
    and surfaces uncarried/missing product requests including customer-shared images.
    """
    from datetime import datetime, timedelta
    import re
    from services.hinglish_dictionary import detect_categories

    cutoff = datetime.utcnow() - timedelta(days=max(1, min(days, 90)))
    msgs = (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.created_at >= cutoff)
        .order_by(models.ChatMessage.created_at.asc())
        .all()
    )

    # Group messages by customer_phone
    by_phone = {}
    for m in msgs:
        by_phone.setdefault(m.customer_phone, []).append(m)

    # Fetch contact names
    phones = list(by_phone.keys())
    contacts_map = {}
    if phones:
        for c in db.query(models.Contact).filter(models.Contact.phone.in_(phones)).all():
            contacts_map[c.phone] = c.name

    categories_list = ["necklace", "earring", "mangalsutra", "ring", "chain", "bracelet", "bangle", "anklet", "set"]
    demand = {cat: {"category": cat.title(), "women": set(), "men": set(), "unspecified": set()} for cat in categories_list}
    missing_requests = []

    for phone, p_msgs in by_phone.items():
        cust_texts = " ".join((m.text or "") for m in p_msgs if m.sender_type == "CUSTOMER").lower()
        # Determine gender for this customer
        is_women = bool(re.search(r"\b(?:women|womens|ladies|ledis|girls?|female|wife|sister|mangalsutra|jhumka|payal|chudi|kangan)\b", cust_texts))
        is_men = bool(re.search(r"\b(?:men|mens|gents|boys?|husband|bhai|kada)\b", cust_texts))
        gender_key = "women" if (is_women and not is_men) else ("men" if (is_men and not is_women) else "unspecified")

        cats = set(detect_categories(cust_texts))
        for c in cats:
            if c in demand:
                demand[c][gender_key].add(phone)

        # Check for customer-shared images or uncarried item replies
        cust_images = [m for m in p_msgs if m.sender_type == "CUSTOMER" and m.media_url]
        agent_unavailable = any(
            m.sender_type == "AGENT" and any(k in (m.text or "").lower() for k in ["available nahi", "uplabdh nahi", "do not carry", "currently do not have"])
            for m in p_msgs
        )
        if cust_images or agent_unavailable:
            latest_img = cust_images[-1].media_url if cust_images else None
            last_cust_msg = next((m.text for m in reversed(p_msgs) if m.sender_type == "CUSTOMER" and m.text and m.text != "[IMAGE]"), "")
            missing_requests.append({
                "phone": phone,
                "name": contacts_map.get(phone) or "Customer",
                "categories": sorted(list(cats)) if cats else ["unspecified"],
                "gender": gender_key,
                "image_url": latest_img,
                "query": last_cust_msg[:180],
                "unavailable_flagged": agent_unavailable,
                "last_at": p_msgs[-1].created_at.isoformat() if p_msgs[-1].created_at else None
            })

    category_summary = []
    for cat in categories_list:
        w = len(demand[cat]["women"])
        m = len(demand[cat]["men"])
        u = len(demand[cat]["unspecified"])
        total = len(demand[cat]["women"] | demand[cat]["men"] | demand[cat]["unspecified"])
        category_summary.append({
            "category": demand[cat]["category"],
            "women_count": w,
            "men_count": m,
            "unspecified_count": u,
            "unique_customers": total
        })
    category_summary.sort(key=lambda x: x["unique_customers"], reverse=True)

    return {
        "status": "success",
        "days": days,
        "category_summary": category_summary,
        "missing_and_image_requests": sorted(missing_requests, key=lambda x: x["last_at"] or "", reverse=True)[:50]
    }


@router.get("/waiting-for")
def get_customers_waiting_for(
    days: int = 60,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.require_roles("admin", "manager"))
):
    """
    Lists all customers waiting for an out-of-stock/restock item:
    combines Contact.custom_attributes['waiting_for'] with a scan of recent restock conversations.
    """
    from datetime import datetime, timedelta
    import re
    from services.shopify_service import fetch_shopify_products

    try:
        prods = fetch_shopify_products(limit=250).get("products", [])
    except Exception:
        prods = []
    prod_titles = [p.get("title") for p in prods if p.get("title")]

    def _match_product_title(text: str) -> str:
        t_low = (text or "").lower()
        for title in sorted(prod_titles, key=len, reverse=True):
            if title.lower() in t_low:
                return title
        return ""

    results = []
    seen = set()  # (phone, item_lower)
    resolved_by_phone = {}

    contacts = db.query(models.Contact).all()
    contacts_map = {c.phone: c for c in contacts}
    for c in contacts:
        attrs = c.custom_attributes if isinstance(c.custom_attributes, dict) else {}
        resolved_set = {str(x).strip().lower() for x in (attrs.get("waiting_for_resolved") or [])}
        resolved_by_phone[c.phone] = resolved_set
        for entry in (attrs.get("waiting_for") or []):
            if not isinstance(entry, dict):
                continue
            item_name = (entry.get("item") or "").strip()
            if not item_name or item_name.lower() in resolved_set:
                continue
            key = (c.phone, item_name.lower())
            if key in seen:
                continue
            seen.add(key)
            results.append({
                "phone": c.phone,
                "name": c.name or "Customer",
                "item": item_name,
                "requested_at": entry.get("requested_at"),
                "source": "saved"
            })

    # Scan recent chat messages for restock/out-of-stock requests not yet in saved list
    cutoff = datetime.utcnow() - timedelta(days=max(1, min(days, 180)))
    msgs = (
        db.query(models.ChatMessage)
        .filter(models.ChatMessage.created_at >= cutoff)
        .order_by(models.ChatMessage.created_at.asc())
        .all()
    )
    by_phone = {}
    for m in msgs:
        by_phone.setdefault(m.customer_phone, []).append(m)

    oos_pattern = re.compile(
        r"\b(?:out\s*of\s*stock|restock(?:ed)?|stocked\s*again|when\s+will\s+it\s+be\s+stocked|kab\s+aayega|stock\s+mein\s+kab)\b",
        re.I
    )

    for phone, p_msgs in by_phone.items():
        cust_oos_msgs = [m for m in p_msgs if m.sender_type == "CUSTOMER" and oos_pattern.search(m.text or "")]
        if not cust_oos_msgs:
            continue
        cust_convo_text = " ".join((m.text or "") for m in p_msgs if m.sender_type == "CUSTOMER")
        matched_item = _match_product_title(cust_convo_text)
        if not matched_item:
            convo_text = " ".join((m.text or "") for m in p_msgs[-10:])
            matched_item = _match_product_title(convo_text)
        if not matched_item:
            # Fallback to the customer's message mentioning out of stock
            matched_item = (cust_oos_msgs[-1].text or "").strip()[:100]
        resolved_set = resolved_by_phone.get(phone, set())
        if matched_item.lower() in resolved_set:
            continue
        key = (phone, matched_item.lower())
        if key in seen:
            continue
        seen.add(key)
        c_row = contacts_map.get(phone)
        results.append({
            "phone": phone,
            "name": (c_row.name if c_row else None) or "Customer",
            "item": matched_item,
            "requested_at": cust_oos_msgs[-1].created_at.isoformat() if cust_oos_msgs[-1].created_at else None,
            "source": "chat_scan"
        })

    results.sort(key=lambda x: x.get("requested_at") or "", reverse=True)
    return {"status": "success", "items": results}


@router.post("/waiting-for/resolve")
def resolve_customer_waiting_for(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user)
):
    """Marks a customer's waiting-for-restock item as notified/resolved."""
    from sqlalchemy.orm.attributes import flag_modified

    phone = (payload.get("phone") or "").strip()
    item = (payload.get("item") or "").strip()
    if not phone or not item:
        raise HTTPException(status_code=400, detail="phone and item are required")

    contact = db.query(models.Contact).filter(models.Contact.phone == phone).first()
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    pii_service.verify_contact_access(current_user, contact)

    attrs = dict(contact.custom_attributes or {}) if isinstance(contact.custom_attributes, dict) else {}
    waiting_list = [e for e in (attrs.get("waiting_for") or []) if isinstance(e, dict) and (e.get("item") or "").strip().lower() != item.lower()]
    resolved_list = list(attrs.get("waiting_for_resolved") or [])
    if item.lower() not in [str(x).strip().lower() for x in resolved_list]:
        resolved_list.append(item.lower())
    attrs["waiting_for"] = waiting_list
    attrs["waiting_for_resolved"] = resolved_list[-50:]
    contact.custom_attributes = attrs
    flag_modified(contact, "custom_attributes")
    db.commit()
    return {"status": "success"}





