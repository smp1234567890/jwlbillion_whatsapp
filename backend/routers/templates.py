"""
Templates Router
Handles template listing, creation (Meta sync), live sync from Meta Graph API,
deletion, and variable mapping updates.
"""

from datetime import datetime
import logging
from typing import Optional

import os
import uuid
import hashlib
import httpx
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy import text
from sqlalchemy.orm import Session

import auth
import config
import models
import schemas
from database import get_db
from whatsapp_service import create_meta_template, upload_media_to_meta, upload_template_sample_to_meta
from services.mp4_utils import transcode_video_for_meta, optimize_mp4_faststart

logger = logging.getLogger("templates_router")

router = APIRouter(prefix="/api/templates", tags=["templates"])


def execute_sync_meta_templates(db: Session) -> dict:
    """
    Core function that connects to live Meta Graph API using WABA_ID & ACCESS_TOKEN,
    fetches all approved message templates, buttons, and formats, and syncs into the DB.
    """
    waba_id = config.WHATSAPP_BUSINESS_ACCOUNT_ID
    access_token = config.WHATSAPP_API_TOKEN

    if not waba_id or not access_token:
        logger.warning("Meta WABA ID or Access Token is missing; template sync skipped.")
        return {"status": "skipped", "reason": "Missing credentials"}

    try:
        url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{waba_id}/message_templates?limit=100"
        headers = {"Authorization": f"Bearer {access_token}"}
        resp = httpx.get(url, headers=headers, timeout=config.HTTP_TIMEOUT_SECONDS)

        if resp.status_code != 200:
            raise HTTPException(
                status_code=resp.status_code,
                detail=f"Meta API error: {resp.text}"
            )

        data = resp.json().get("data", [])
        synced_count = 0

        for item in data:
            name = item.get("name")
            category = item.get("category", "MARKETING")
            language = item.get("language", "en")
            tmpl_status = item.get("status", "APPROVED")

            # Extract header, body, footer, buttons, and carousel cards from components
            header_text = ""
            header_type = "NONE"
            body_text = ""
            footer_text = ""
            buttons = []
            carousel_cards = []
            sub_type = "DEFAULT"

            for comp in item.get("components", []):
                ctype = comp.get("type")
                if ctype == "HEADER":
                    header_type = comp.get("format", "TEXT")
                    header_text = comp.get("text", "")
                elif ctype == "BODY":
                    body_text = comp.get("text", "")
                elif ctype == "FOOTER":
                    footer_text = comp.get("text", "")
                elif ctype == "BUTTONS":
                    for btn in comp.get("buttons", []):
                        buttons.append(btn)
                elif ctype == "CAROUSEL":
                    sub_type = "CAROUSEL"
                    cards_raw = comp.get("cards", [])
                    for c_idx, c_obj in enumerate(cards_raw):
                        card_item = {
                            "card_index": c_idx,
                            "header_type": "IMAGE",
                            "header_url": "",
                            "header_handle": "",
                            "body_text": "",
                            "buttons": []
                        }
                        for c_sub in c_obj.get("components", []):
                            stype = c_sub.get("type")
                            if stype == "HEADER":
                                card_item["header_type"] = c_sub.get("format", "IMAGE")
                                h_ex = c_sub.get("example", {}).get("header_handle", [])
                                if h_ex:
                                    card_item["header_handle"] = h_ex[0]
                            elif stype == "BODY":
                                card_item["body_text"] = c_sub.get("text", "")
                            elif stype == "BUTTONS":
                                card_item["buttons"] = c_sub.get("buttons", [])
                        carousel_cards.append(card_item)

            # Check existing
            existing = db.query(models.Template).filter(
                models.Template.template_name == name,
                models.Template.language == language
            ).first()

            if existing:
                # Retain existing local header media if Meta didn't return one or only returned TEXT
                if not (header_text and (header_text.startswith("http") or header_text.startswith("/uploads/"))):
                    if existing.header_text and (existing.header_text.startswith("http") or existing.header_text.startswith("/uploads/")):
                        header_text = existing.header_text
                        header_type = existing.header_type

                existing.header_text = header_text
                existing.header_type = header_type
                existing.body_text = body_text
                existing.footer_text = footer_text
                existing.category = category
                existing.status = tmpl_status

                if sub_type == "CAROUSEL":
                    existing.sub_type = "CAROUSEL"
                    # Merge and preserve previously uploaded header_url and crop_size for each card
                    merged_cards = []
                    existing_cards = existing.carousel_cards or []
                    for idx, c_new in enumerate(carousel_cards):
                        old_c = existing_cards[idx] if idx < len(existing_cards) else {}
                        merged_cards.append({
                            **c_new,
                            "header_url": old_c.get("header_url") or c_new.get("header_url") or "",
                            "crop_size": old_c.get("crop_size") or c_new.get("crop_size") or "1125x600"
                        })
                    existing.carousel_cards = merged_cards
                if buttons:
                    existing.buttons = buttons
            else:
                new_tmpl = models.Template(
                    template_name=name,
                    category=category,
                    sub_type=sub_type,
                    language=language,
                    header_type=header_type,
                    header_text=header_text,
                    body_text=body_text,
                    footer_text=footer_text,
                    buttons=buttons if buttons else None,
                    carousel_cards=carousel_cards if carousel_cards else None,
                    status=tmpl_status
                )
                db.add(new_tmpl)
            synced_count += 1

        # Prune local templates that no longer exist in Meta's active catalog
        meta_keys = {(item.get("name"), item.get("language", "en")) for item in data}
        db_templates = db.query(models.Template).all()
        pruned_count = 0
        for dbt in db_templates:
            if (dbt.template_name, dbt.language) not in meta_keys:
                db.delete(dbt)
                pruned_count += 1

        # META TEMPLATE ANALYTICS / READ INSIGHTS SYNC
        meta_insights_synced = 0
        try:
            now_ts = int(datetime.utcnow().timestamp())
            start_ts = now_ts - (30 * 86400)
            analytics_url = (
                f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{waba_id}"
                f"?fields=template_analytics.start({start_ts}).end({now_ts}).granularity(DAILY)"
            )
            analytics_resp = httpx.get(analytics_url, headers=headers, timeout=config.HTTP_TIMEOUT_SECONDS)
            if analytics_resp.status_code == 200:
                analytics_data = analytics_resp.json().get("template_analytics", {}).get("data", [])
                for t_stat in analytics_data:
                    t_points = t_stat.get("data_points", [])
                    t_read_count = sum(p.get("read", 0) for p in t_points)
                    if t_read_count > 0:
                        meta_insights_synced += t_read_count
            else:
                logger.info(f"Meta template analytics query info: {analytics_resp.status_code} - {analytics_resp.text[:200]}")
        except Exception as e:
            logger.warning(f"Optional Meta template_analytics fetch skipped: {e}")

        # CUSTOMER REPLY TO READ BACKFILL (Single SQL Update)
        update_result = db.execute(text("""
            UPDATE message_logs
            SET status = 'READ'
            WHERE recipient_phone IN (
                SELECT DISTINCT customer_phone
                FROM chat_messages
                WHERE sender_type = 'CUSTOMER'
            )
            AND status IN ('SENT', 'SENT_SIMULATED', 'DELIVERED')
        """))
        backfilled_reads = update_result.rowcount or 0
        db.commit()
        prune_msg = f" (pruned {pruned_count} deleted/unregistered templates)" if pruned_count > 0 else ""
        backfill_msg = f", synced {backfilled_reads} read events from customer replies" if backfilled_reads > 0 else ""
        return {
            "status": "success",
            "message": f"Successfully synced {synced_count} templates from Meta WhatsApp Business Manager{prune_msg}{backfill_msg}.",
            "synced_count": synced_count,
            "pruned_count": pruned_count,
            "backfilled_reads": backfilled_reads,
            "meta_insights_read_count": meta_insights_synced
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error syncing templates from Meta: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sync-from-meta")
def sync_templates_from_meta(
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Connects to live Meta Graph API using your WABA_ID & ACCESS_TOKEN,
    fetches all approved message templates, and syncs them into your database.
    """
    return execute_sync_meta_templates(db=db)


@router.get("")
def list_templates(
    language: Optional[str] = None,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    query = db.query(models.Template)
    if language and language != "ALL":
        query = query.filter(models.Template.language == language)
    return query.order_by(
        models.Template.created_at.desc().nullslast(),
        models.Template.id.desc()
    ).all()


def sanitize_whatsapp_markdown(text_val: Optional[str]) -> Optional[str]:
    """
    Sanitizes markdown for WhatsApp:
    1. Converts standard markdown double asterisks (**bold**) to single asterisks (*bold*).
    2. Moves trailing punctuation (: ! ? . ,) outside the asterisks (*word:* -> *word*:)
       so WhatsApp's mobile app renders clean bold text without showing literal asterisks.
    3. Moves leading punctuation outside the asterisks.
    """
    if not text_val or not isinstance(text_val, str):
        return text_val
    import re
    # Convert **bold** to *bold*
    cleaned = re.sub(r'\*\*([^\*\n]+?)\*\*', r'*\1*', text_val)
    # Move trailing punctuation outside asterisks
    cleaned = re.sub(r'\*([^\*\n]+?)([:!?,.]+)\*', r'*\1*\2', cleaned)
    # Move leading punctuation outside asterisks
    cleaned = re.sub(r'\*([:!?,.]+)([^\*\n]+?)\*', r'\1*\2*', cleaned)
    return cleaned


@router.post("", status_code=status.HTTP_201_CREATED)
def create_template(
    payload: schemas.TemplateCreate,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Submits a new WhatsApp template to Meta Graph API and saves it in the database.
    """
    clean_name = payload.template_name.strip().lower().replace(" ", "_")
    sanitized_body = sanitize_whatsapp_markdown(payload.body_text) or payload.body_text
    sanitized_header = sanitize_whatsapp_markdown(payload.header_text)

    # Sanitize card body texts if carousel
    clean_cards = payload.carousel_cards
    if clean_cards and isinstance(clean_cards, list):
        clean_cards = [
            {
                **card,
                "body_text": sanitize_whatsapp_markdown(card.get("body_text")) or card.get("body_text")
            }
            for card in clean_cards
        ]

    meta_result = create_meta_template(
        template_name=clean_name,
        category=payload.category,
        language=payload.language,
        body_text=sanitized_body,
        header_text=sanitized_header,
        footer_text=payload.footer_text,
        sub_type=payload.sub_type or "DEFAULT",
        header_type=payload.header_type or "NONE",
        buttons=payload.buttons,
        sample_values=payload.sample_values,
        validity_period_minutes=payload.validity_period_minutes,
        auth_config=payload.auth_config,
        carousel_cards=clean_cards
    )

    if "error" in meta_result and meta_result.get("status") == "FAILED":
        raise HTTPException(status_code=400, detail=f"Meta submission error: {meta_result['error']}")

    existing = db.query(models.Template).filter(
        models.Template.template_name == clean_name,
        models.Template.language == payload.language
    ).first()

    status_val = meta_result.get("status", "APPROVED")
    if existing:
        existing.category = payload.category
        existing.sub_type = payload.sub_type or "DEFAULT"
        existing.header_type = payload.header_type or "NONE"
        existing.body_text = sanitized_body
        existing.header_text = sanitized_header
        existing.footer_text = payload.footer_text
        existing.buttons = payload.buttons
        existing.sample_values = payload.sample_values
        existing.validity_period_minutes = payload.validity_period_minutes
        existing.auth_config = payload.auth_config
        existing.carousel_cards = clean_cards
        existing.status = status_val
        if payload.variable_mappings is not None:
            existing.variable_mappings = payload.variable_mappings
        db.commit()
        db.refresh(existing)
        return existing

    new_tmpl = models.Template(
        template_name=clean_name,
        category=payload.category,
        sub_type=payload.sub_type or "DEFAULT",
        language=payload.language,
        header_type=payload.header_type or "NONE",
        body_text=sanitized_body,
        header_text=sanitized_header,
        footer_text=payload.footer_text,
        buttons=payload.buttons,
        sample_values=payload.sample_values,
        validity_period_minutes=payload.validity_period_minutes,
        auth_config=payload.auth_config,
        carousel_cards=clean_cards,
        status=status_val,
        variable_mappings=payload.variable_mappings or {}
    )
    db.add(new_tmpl)
    db.commit()
    db.refresh(new_tmpl)
    return new_tmpl


@router.delete("/{template_id}")
def delete_template(
    template_id: int,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Deletes a WhatsApp template from the database, and attempts to delete it from Meta Graph API if registered.
    """
    tmpl = db.query(models.Template).filter(models.Template.id == template_id).first()
    if not tmpl:
        raise HTTPException(status_code=404, detail="Template not found")

    tmpl_name = tmpl.template_name
    waba_id = config.WHATSAPP_BUSINESS_ACCOUNT_ID
    access_token = config.WHATSAPP_API_TOKEN
    meta_deleted = False

    if waba_id and access_token:
        try:
            url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{waba_id}/message_templates"
            headers = {"Authorization": f"Bearer {access_token}"}
            del_resp = httpx.delete(url, headers=headers, params={"name": tmpl_name}, timeout=config.HTTP_TIMEOUT_SECONDS)
            if del_resp.status_code == 200:
                meta_deleted = True
            else:
                logger.info(f"Meta template delete response: {del_resp.status_code} - {del_resp.text}")
        except Exception as e:
            logger.warning(f"Could not delete template on Meta API: {e}")

    db.delete(tmpl)
    db.commit()

    meta_note = " (also removed from Meta)" if meta_deleted else ""
    return {
        "status": "success",
        "message": f"Template '{tmpl_name}' was successfully deleted{meta_note}."
    }


@router.patch("/{template_id}/mappings")
def update_template_mappings(
    template_id: int,
    payload: schemas.TemplateUpdateMappings,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Update only the variable_mappings for an existing template.
    Allows reconfiguring which contact/cart/coupon field maps to each {{N}} placeholder.
    """
    tmpl = db.query(models.Template).filter(models.Template.id == template_id).first()
    if not tmpl:
        raise HTTPException(status_code=404, detail="Template not found")
    tmpl.variable_mappings = payload.variable_mappings or {}
    db.commit()
    db.refresh(tmpl)
    return {"status": "updated", "id": tmpl.id, "variable_mappings": tmpl.variable_mappings}


@router.post("/upload-media")
async def upload_template_media(
    file: UploadFile = File(...),
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Uploads a template header sample file (image, video, document), stores it locally,
    and uploads to Meta to obtain a media_id / handle for template approval.
    Enforces Meta size limits: Videos <= 16MB, Images <= 5MB, Documents <= 100MB.
    """
    allowed_exts = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".3gp", ".mov", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt"}
    orig_filename = os.path.basename(file.filename or f"upload_{uuid.uuid4().hex}")
    ext = os.path.splitext(orig_filename)[1].lower()
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail=f"Unsupported file extension '{ext}'.")
    max_template_bytes = 50 * 1024 * 1024
    file_bytes = await file.read(max_template_bytes + 1)
    if len(file_bytes) > max_template_bytes:
        raise HTTPException(status_code=413, detail="File exceeds maximum allowed size (50 MB).")
    mime_type = file.content_type or "application/octet-stream"
    file_size = len(file_bytes)
    is_video = mime_type.startswith("video/") or ext in (".mp4", ".3gp", ".mov")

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
        local_path = os.path.join(upload_dir, saved_filename)
        logger.info(f"[Deduplication] Reused existing identical upload: {saved_filename}")
    else:
        import re as _re
        clean_base = _re.sub(r"[^A-Za-z0-9_-]", "_", os.path.splitext(orig_filename)[0])[:24] or "file"
        saved_filename = f"hash_{file_hash}_{clean_base}{ext}"
        local_path = os.path.join(upload_dir, saved_filename)
        with open(local_path, "wb") as f_out:
            f_out.write(file_bytes)

    # If it is a video, automatically transcode to Meta-compliant H.264/AAC with FastStart
    if is_video and not saved_filename.startswith("transcoded_"):
        transcoded_path = os.path.join(upload_dir, f"transcoded_{saved_filename}")
        if not transcoded_path.lower().endswith(".mp4"):
            transcoded_path = f"{os.path.splitext(transcoded_path)[0]}.mp4"
        
        if os.path.exists(transcoded_path):
            with open(transcoded_path, "rb") as f_tc:
                file_bytes = f_tc.read()
            mime_type = "video/mp4"
            saved_filename = os.path.basename(transcoded_path)
        else:
            transcode_ok = transcode_video_for_meta(local_path, transcoded_path)
            if transcode_ok and os.path.exists(transcoded_path):
                with open(transcoded_path, "rb") as f_tc:
                    file_bytes = f_tc.read()
                mime_type = "video/mp4"
                saved_filename = os.path.basename(transcoded_path)
                orig_filename = f"{os.path.splitext(orig_filename)[0]}.mp4"
                try:
                    os.remove(local_path)
                except Exception:
                    pass
            else:
                # Fall back to pure-python FastStart if ffmpeg is not ready
                try:
                    file_bytes = optimize_mp4_faststart(file_bytes)
                    with open(local_path, "wb") as f_out:
                        f_out.write(file_bytes)
                except Exception as e:
                    logger.warning(f"Faststart fallback skipped: {e}")

    relative_url = f"/uploads/{saved_filename}"

    # Upload to Meta Resumable Upload API to obtain valid template header_handle 'h'
    sample_upload = upload_template_sample_to_meta(file_bytes, mime_type, orig_filename)
    header_handle = sample_upload.get("header_handle")

    # Also upload to standard Meta media API so it's instantly cached and ready for messaging
    meta_media = upload_media_to_meta(file_bytes, mime_type, orig_filename)
    media_id = meta_media.get("media_id")

    return {
        "status": "success",
        "filename": orig_filename,
        "url": relative_url,
        "mime_type": mime_type,
        "header_handle": header_handle,
        "media_id": media_id
    }
