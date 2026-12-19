import logging
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

import httpx
from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Request, Body
from pydantic import BaseModel
from typing import Optional, List
from sqlalchemy.orm import Session

from database import get_db
import models
import schemas
import auth
import config
from whatsapp_service import OPT_OUT_KEYWORDS

logger = logging.getLogger("settings_router")

router = APIRouter(tags=["Platform & Integration Settings"])


class WhatsAppBusinessProfileUpdate(BaseModel):
    about: Optional[str] = None
    address: Optional[str] = None
    description: Optional[str] = None
    email: Optional[str] = None
    websites: Optional[List[str]] = None
    vertical: Optional[str] = None


@router.get("/api/whatsapp/profile")
def get_whatsapp_business_profile(
    current_user: models.User = Depends(auth.get_current_user)
):
    """
    Fetches the live WhatsApp Business Profile from Meta Graph API.
    """
    token = config.WHATSAPP_API_TOKEN
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    if not token or not phone_id:
        raise HTTPException(status_code=400, detail="WhatsApp API credentials not configured.")

    try:
        # 1. Fetch profile fields
        profile_url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/whatsapp_business_profile?fields=about,address,description,email,profile_picture_url,websites,vertical"
        headers = {"Authorization": f"Bearer {token}"}
        resp = httpx.get(profile_url, headers=headers, timeout=config.HTTP_TIMEOUT_SECONDS)
        
        profile_data = {}
        if resp.status_code == 200:
            data = resp.json().get("data", [])
            if data:
                profile_data = data[0]
        else:
            logger.warning(f"Failed to fetch profile: {resp.text}")

        # 2. Fetch phone details (verified name, display number, quality rating)
        phone_url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}?fields=verified_name,code_verification_status,display_phone_number,quality_rating"
        phone_resp = httpx.get(phone_url, headers=headers, timeout=config.HTTP_TIMEOUT_SECONDS)
        phone_data = {}
        if phone_resp.status_code == 200:
            phone_data = phone_resp.json()

        return {
            "status": "success",
            "phone_id": phone_id,
            "verified_name": phone_data.get("verified_name") or config.BRAND_NAME,
            "display_phone_number": phone_data.get("display_phone_number", ""),
            "quality_rating": phone_data.get("quality_rating", "GREEN"),
            "code_verification_status": phone_data.get("code_verification_status", "VERIFIED"),
            "about": profile_data.get("about", ""),
            "address": profile_data.get("address", ""),
            "description": profile_data.get("description", ""),
            "email": profile_data.get("email", ""),
            "profile_picture_url": profile_data.get("profile_picture_url", ""),
            "websites": profile_data.get("websites", []),
            "vertical": profile_data.get("vertical", "RETAIL")
        }
    except Exception as e:
        logger.error(f"Error getting whatsapp business profile: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/whatsapp/profile")
def update_whatsapp_business_profile(
    payload: WhatsAppBusinessProfileUpdate,
    current_user: models.User = Depends(auth.require_roles("admin", "manager"))
):
    """
    Updates the WhatsApp Business Profile on Meta Graph API.
    """
    token = config.WHATSAPP_API_TOKEN
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    if not token or not phone_id:
        raise HTTPException(status_code=400, detail="WhatsApp API credentials not configured.")

    meta_payload = {"messaging_product": "whatsapp"}
    if payload.about is not None:
        meta_payload["about"] = payload.about.strip()
    if payload.address is not None:
        meta_payload["address"] = payload.address.strip()
    if payload.description is not None:
        meta_payload["description"] = payload.description.strip()
    if payload.email is not None:
        meta_payload["email"] = payload.email.strip()
    if payload.websites is not None:
        meta_payload["websites"] = [w.strip() for w in payload.websites if w.strip()]
    if payload.vertical is not None:
        meta_payload["vertical"] = payload.vertical.strip()

    try:
        url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/whatsapp_business_profile"
        headers = {"Authorization": f"Bearer {token}"}
        resp = httpx.post(url, headers=headers, json=meta_payload, timeout=config.HTTP_TIMEOUT_SECONDS)
        
        if resp.status_code in [200, 201]:
            return {"status": "success", "message": "WhatsApp Business Profile successfully updated on Meta."}
        else:
            err_json = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            err_msg = err_json.get("error", {}).get("message") or resp.text
            raise HTTPException(status_code=resp.status_code, detail=f"Meta API error: {err_msg}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating whatsapp business profile: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/whatsapp/profile/photo")
async def update_whatsapp_profile_photo(
    file: UploadFile = File(...),
    current_user: models.User = Depends(auth.require_roles("admin", "manager"))
):
    """
    Updates the WhatsApp Business Profile Picture via Meta Resumable Upload session.
    """
    token = config.WHATSAPP_API_TOKEN
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    app_id = config.META_APP_ID
    if not token or not phone_id:
        raise HTTPException(status_code=400, detail="WhatsApp API credentials not configured.")

    try:
        mime_type = (file.content_type or "").split(";")[0].strip().lower()
        if mime_type not in ("image/jpeg", "image/png"):
            raise HTTPException(status_code=400, detail="Only JPEG and PNG profile photos are allowed.")
        max_photo_bytes = 5 * 1024 * 1024
        file_bytes = await file.read(max_photo_bytes + 1)
        if len(file_bytes) > max_photo_bytes:
            raise HTTPException(status_code=413, detail="Profile photo exceeds 5 MB limit.")
        file_length = len(file_bytes)

        # 1. Create upload session on App
        create_url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{app_id}/uploads"
        headers = {"Authorization": f"Bearer {token}"}
        params = {
            "file_length": file_length,
            "file_type": mime_type
        }
        create_resp = httpx.post(create_url, headers=headers, params=params, timeout=config.HTTP_TIMEOUT_SECONDS)
        if create_resp.status_code not in [200, 201]:
            logger.error(f"Meta upload session error: {create_resp.status_code} {create_resp.text}")
            raise HTTPException(status_code=400, detail="Failed to start upload session with Meta.")
        
        upload_id = create_resp.json().get("id")

        # 2. Upload file bytes to session
        bin_url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{upload_id}"
        bin_headers = {
            "Authorization": f"OAuth {token}",
            "file_offset": "0",
            "Content-Type": "application/octet-stream"
        }
        bin_resp = httpx.post(bin_url, headers=bin_headers, content=file_bytes, timeout=config.HTTP_TIMEOUT_SECONDS)
        if bin_resp.status_code not in [200, 201]:
            logger.error(f"Meta photo byte upload error: {bin_resp.status_code} {bin_resp.text}")
            raise HTTPException(status_code=400, detail="Failed to upload photo bytes to Meta.")

        photo_handle = bin_resp.json().get("h")
        if not photo_handle:
            raise HTTPException(status_code=400, detail="Meta did not return a valid photo handle.")

        # 3. Attach handle to WhatsApp Business Profile
        update_url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/whatsapp_business_profile"
        attach_resp = httpx.post(
            update_url,
            headers={"Authorization": f"Bearer {token}"},
            json={"messaging_product": "whatsapp", "profile_picture_handle": photo_handle},
            timeout=config.HTTP_TIMEOUT_SECONDS
        )
        if attach_resp.status_code in [200, 201]:
            return {"status": "success", "message": "Profile picture successfully updated on WhatsApp."}
        else:
            logger.error(f"Meta photo attach error: {attach_resp.status_code} {attach_resp.text}")
            raise HTTPException(status_code=attach_resp.status_code, detail="Failed to attach profile picture on Meta.")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error uploading profile photo: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to upload profile photo.")


@router.get("/api/settings")
def get_system_settings(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    setting = db.query(models.SystemSetting).filter(models.SystemSetting.key == "quiet_hours_enabled").first()
    quiet_hours_val = False
    if setting is not None:
        quiet_hours_val = str(setting.value).strip().lower() in ["true", "1", "yes", "on"]

    ai_setting = db.query(models.SystemSetting).filter(models.SystemSetting.key == "ai_autoreply_enabled").first()
    ai_autoreply_val = True
    if ai_setting is not None:
        ai_autoreply_val = str(ai_setting.value).strip().lower() in ["true", "1", "yes", "on"]
    else:
        from services.bot_service import ENABLE_BOT_AUTOREPLY
        ai_autoreply_val = ENABLE_BOT_AUTOREPLY

    return {
        "daily_limit": 2000,
        "cart_delay_minutes": 0,
        "active_phone_id": config.WHATSAPP_PHONE_NUMBER_ID or "Not Configured (Simulation Mode)",
        "webhook_endpoint": config.WHATSAPP_WEBHOOK_URL or "/api/webhooks/whatsapp",
        "dnd_keywords": list(OPT_OUT_KEYWORDS),
        "quiet_hours_enabled": quiet_hours_val,
        "ai_autoreply_enabled": ai_autoreply_val
    }


@router.put("/api/settings/ai-autoreply")
def update_ai_autoreply_setting(
    payload: dict,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    enabled = bool(payload.get("enabled", True))
    setting = db.query(models.SystemSetting).filter(models.SystemSetting.key == "ai_autoreply_enabled").first()
    if not setting:
        setting = models.SystemSetting(key="ai_autoreply_enabled", value=str(enabled).lower())
        db.add(setting)
    else:
        setting.value = str(enabled).lower()
        setting.updated_at = datetime.utcnow()
    db.commit()

    logger.info(f"User {current_user.username} toggled ai_autoreply_enabled to {enabled}")
    return {"status": "success", "ai_autoreply_enabled": enabled}


@router.put("/api/settings/quiet-hours")
def update_quiet_hours_setting(
    payload: dict,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    enabled = bool(payload.get("enabled", False))
    setting = db.query(models.SystemSetting).filter(models.SystemSetting.key == "quiet_hours_enabled").first()
    if not setting:
        setting = models.SystemSetting(key="quiet_hours_enabled", value=str(enabled).lower())
        db.add(setting)
    else:
        setting.value = str(enabled).lower()
        setting.updated_at = datetime.utcnow()
    db.commit()

    logger.info(f"User {current_user.username} toggled quiet_hours_enabled to {enabled}")
    return {"status": "success", "quiet_hours_enabled": enabled}


@router.put("/api/settings/daily-limit")
def update_daily_limit_setting(
    payload: schemas.DailyLimitUpdateRequest,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Daily outbound message limit is fixed to 2000 messages per day and cannot be edited."
    )


DEFAULT_QUICK_REPLIES = [
    {"id": 1, "title": "Welcome & Website", "message": "Hello! Welcome to JWL Billion. How can we assist you today?\nVisit our website: https://jwlbillion.com/"},
    {"id": 2, "title": "Order Processing", "message": "Your order has been confirmed and is being processed for dispatch."},

    {"id": 4, "title": "Welcome Discount", "message": "Here is your special discount code: WELCOME (7% OFF)"},
    {"id": 5, "title": "Order ID Inquiry", "message": "Could you please share your Order ID so we can check the status?"}
]

@router.get("/api/quick-replies")
def get_quick_replies(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    setting = db.query(models.SystemSetting).filter(models.SystemSetting.key == "quick_replies_json").first()
    if setting and setting.value:
        try:
            import json
            return json.loads(setting.value)
        except Exception:
            pass
    return DEFAULT_QUICK_REPLIES

@router.put("/api/quick-replies")
async def save_quick_replies(
    request: Request,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    import json
    try:
        body = await request.json()
    except Exception:
        body = []
    
    # Accept either direct list or dict with 'payload' / 'quick_replies'
    if isinstance(body, dict):
        payload = body.get("payload") or body.get("quick_replies") or []
    elif isinstance(body, list):
        payload = body
    else:
        payload = []

    if not isinstance(payload, list) or len(payload) > 50:
        raise HTTPException(status_code=400, detail="Quick replies must be a list of at most 50 entries.")
    data_str = json.dumps(payload)
    if len(data_str.encode("utf-8")) > 50 * 1024:
        raise HTTPException(status_code=413, detail="Quick replies payload exceeds 50 KB limit.")
    setting = db.query(models.SystemSetting).filter(models.SystemSetting.key == "quick_replies_json").first()
    if not setting:
        setting = models.SystemSetting(key="quick_replies_json", value=data_str)
        db.add(setting)
    else:
        setting.value = data_str
        setting.updated_at = datetime.utcnow()
    db.commit()
    return {"status": "success", "quick_replies": payload}


class EmbeddedSignupPayload(BaseModel):
    code: Optional[str] = None
    waba_id: Optional[str] = None
    phone_number_id: Optional[str] = None


def _get_setting_value(db: Session, key: str, default: str = "") -> str:
    row = db.query(models.SystemSetting).filter(models.SystemSetting.key == key).first()
    return row.value if row and row.value is not None else default


def _upsert_setting_value(db: Session, key: str, value: str) -> None:
    row = db.query(models.SystemSetting).filter(models.SystemSetting.key == key).first()
    if not row:
        db.add(models.SystemSetting(key=key, value=value))
    else:
        row.value = value
        row.updated_at = datetime.utcnow()


@router.get("/api/settings/whatsapp/coexistence")
def get_whatsapp_coexistence_status(
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """Return Meta Embedded Signup & Coexistence configuration and connection state."""
    waba_id = _get_setting_value(db, "coexistence_waba_id")
    phone_number_id = _get_setting_value(db, "coexistence_phone_number_id")
    display_phone = _get_setting_value(db, "coexistence_display_phone")
    connected_at = _get_setting_value(db, "coexistence_connected_at")
    subscribed = _get_setting_value(db, "coexistence_subscribed", "false").lower() == "true"

    return {
        "meta_app_id": config.META_APP_ID,
        "config_id": config.META_EMBEDDED_SIGNUP_CONFIG_ID,
        "graph_version": config.META_GRAPH_VERSION,
        "connected": bool(waba_id or phone_number_id or connected_at),
        "waba_id": waba_id or None,
        "phone_number_id": phone_number_id or None,
        "display_phone_number": display_phone or None,
        "subscribed": subscribed,
        "connected_at": connected_at or None,
        "support_phone": config.SUPPORT_WHATSAPP_PHONE,
        "support_phone_number_id": config.SUPPORT_WHATSAPP_PHONE_NUMBER_ID,
        "support_waba_id": config.SUPPORT_WHATSAPP_BUSINESS_ACCOUNT_ID,
    }


@router.post("/api/settings/whatsapp/embedded-signup")
def complete_whatsapp_embedded_signup(
    payload: EmbeddedSignupPayload,
    current_user: models.User = Depends(auth.require_roles("admin", "manager")),
    db: Session = Depends(get_db)
):
    """
    Completes Meta Embedded Signup (Coexistence):
    1. Exchanges OAuth code for an access token and stores it encrypted.
    2. Subscribes the app to the onboarded WABA for webhook delivery.
    3. Persists non-secret WABA / Phone Number metadata in SystemSetting.
    """
    if not payload.code and not payload.waba_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either authorization code or waba_id is required."
        )

    access_token = None
    base_url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}"

    if payload.code:
        if not config.META_APP_ID or not config.META_APP_SECRET:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="META_APP_ID and META_APP_SECRET must be configured on the server."
            )
        token_resp = httpx.get(
            f"{base_url}/oauth/access_token",
            params={
                "client_id": config.META_APP_ID,
                "client_secret": config.META_APP_SECRET,
                "code": payload.code,
            },
            timeout=15.0,
        )
        if token_resp.status_code != 200:
            logger.error(f"[Embedded Signup] Token exchange failed: {token_resp.status_code}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Meta token exchange failed."
            )
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Meta did not return an access_token."
            )
        from services.secret_store import store_secret
        store_secret(db, "meta_coexistence_access_token", access_token, purpose="meta_coexistence")

    effective_token = access_token or config.SUPPORT_WHATSAPP_API_TOKEN or config.WHATSAPP_API_TOKEN
    resolved_waba_id = payload.waba_id
    resolved_phone_id = payload.phone_number_id
    subscribed = False
    display_phone = ""

    # Fallback: if WA_EMBEDDED_SIGNUP postMessage didn't supply waba_id, inspect token granular_scopes
    if not resolved_waba_id and access_token and config.META_APP_ID and config.META_APP_SECRET:
        try:
            dbg_resp = httpx.get(
                f"{base_url}/debug_token",
                params={
                    "input_token": access_token,
                    "access_token": f"{config.META_APP_ID}|{config.META_APP_SECRET}",
                },
                timeout=10.0,
            )
            if dbg_resp.status_code == 200:
                scopes = dbg_resp.json().get("data", {}).get("granular_scopes", [])
                for sc in scopes:
                    if sc.get("scope") in ("whatsapp_business_management", "whatsapp_business_messaging"):
                        t_ids = sc.get("target_ids") or []
                        if t_ids:
                            resolved_waba_id = str(t_ids[0])
                            break
        except Exception as dbg_err:
            logger.warning(f"[Embedded Signup] debug_token lookup failed: {dbg_err}")

    if resolved_waba_id and effective_token:
        sub_resp = httpx.post(
            f"{base_url}/{resolved_waba_id}/subscribed_apps",
            headers={"Authorization": f"Bearer {effective_token}"},
            timeout=15.0,
        )
        if sub_resp.status_code == 200 and sub_resp.json().get("success"):
            subscribed = True
        else:
            logger.warning(f"[Embedded Signup] subscribed_apps returned {sub_resp.status_code}: {sub_resp.text}")

        if not resolved_phone_id:
            try:
                nums_resp = httpx.get(
                    f"{base_url}/{resolved_waba_id}/phone_numbers",
                    params={"fields": "id,display_phone_number,verified_name"},
                    headers={"Authorization": f"Bearer {effective_token}"},
                    timeout=10.0,
                )
                if nums_resp.status_code == 200:
                    nums = nums_resp.json().get("data", [])
                    if nums:
                        resolved_phone_id = str(nums[0].get("id") or "")
                        display_phone = nums[0].get("display_phone_number", "")
            except Exception as nums_err:
                logger.warning(f"[Embedded Signup] WABA phone_numbers lookup failed: {nums_err}")

    if resolved_phone_id and effective_token and not display_phone:
        try:
            phone_resp = httpx.get(
                f"{base_url}/{resolved_phone_id}",
                params={"fields": "display_phone_number,verified_name"},
                headers={"Authorization": f"Bearer {effective_token}"},
                timeout=10.0,
            )
            if phone_resp.status_code == 200:
                display_phone = phone_resp.json().get("display_phone_number", "")
        except Exception as phone_err:
            logger.warning(f"[Embedded Signup] Phone lookup failed: {phone_err}")

    if resolved_waba_id:
        _upsert_setting_value(db, "coexistence_waba_id", resolved_waba_id)
    if resolved_phone_id:
        _upsert_setting_value(db, "coexistence_phone_number_id", resolved_phone_id)
    if display_phone:
        _upsert_setting_value(db, "coexistence_display_phone", display_phone)
    _upsert_setting_value(db, "coexistence_subscribed", "true" if subscribed else "false")
    _upsert_setting_value(db, "coexistence_connected_at", datetime.utcnow().isoformat())
    db.commit()

    return {
        "status": "connected",
        "waba_id": resolved_waba_id,
        "phone_number_id": resolved_phone_id,
        "display_phone_number": display_phone or None,
        "subscribed": subscribed,
    }



