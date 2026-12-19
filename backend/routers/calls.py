import os
import time
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
import httpx
from sqlalchemy.orm import Session

from database import get_db
import auth
import models
import config
from services import pii_service
from services.phone_service import normalize_phone, InvalidPhoneNumberError

logger = logging.getLogger("calls_router")

# Global in-memory cache for pending call WebRTC events (bounded TTL + ownership)
PENDING_CALL_EVENTS = {}
_CALL_OWNERS = {}
_CALL_EVENT_TTL_SECONDS = 300


def _prune_call_events():
    cutoff = time.time() - _CALL_EVENT_TTL_SECONDS
    expired = [cid for cid, meta in list(_CALL_OWNERS.items()) if meta.get("ts", 0) < cutoff]
    for cid in expired:
        _CALL_OWNERS.pop(cid, None)
        PENDING_CALL_EVENTS.pop(cid, None)


router = APIRouter(prefix="/api/calls", tags=["calls"])

class SendCallPermissionRequest(BaseModel):
    customer_phone: str
    custom_message: Optional[str] = "We would like to call you via WhatsApp to help answer your questions directly."

class InitiateCallRequest(BaseModel):
    customer_phone: str
    sdp_offer: str

@router.get("/permission")
async def check_call_permission(
    phone: str = Query(..., description="Customer phone number with country code"),
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Checks Meta Cloud API to verify if the business has permission to call this customer via WhatsApp.
    """
    try:
        normalized = normalize_phone(phone)
    except InvalidPhoneNumberError as e:
        raise HTTPException(status_code=400, detail=str(e))
    pii_service.verify_support_send_permission(db, current_user, normalized)
    clean_phone = normalized.lstrip("+")
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    token = config.WHATSAPP_API_TOKEN

    if not phone_id or not token:
        raise HTTPException(status_code=500, detail="WhatsApp Cloud API credentials not configured")

    url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/call_permissions"
    params = {"user_wa_id": clean_phone}
    headers = {"Authorization": f"Bearer {token}"}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params=params, headers=headers)
            data = resp.json()

            if resp.status_code != 200:
                logger.error(f"Error checking call permission for {clean_phone}: {data}")
                return {
                    "status": "error",
                    "permission_status": "unknown",
                    "can_request_permission": False,
                    "error": data.get("error", {}).get("message", "Failed to query Meta")
                }

            permission_info = data.get("permission", {})
            status_val = permission_info.get("status", "no_permission")
            # Meta returns 'temporary' (7-day permission) or 'permanent' when user tapped Allow
            if status_val in ["temporary", "permanent", "granted"]:
                status_val = "granted"
            actions = data.get("actions", [])
            can_request = any(a.get("action_name") == "send_call_permission_request" and a.get("can_perform_action") for a in actions)
            can_call = any(a.get("action_name") == "start_call" and a.get("can_perform_action") for a in actions)

            return {
                "status": "success",
                "phone": clean_phone,
                "permission_status": status_val, # "granted", "no_permission", "pending", "expired"
                "can_start_call": can_call or (status_val == "granted"),
                "can_request_permission": can_request,
                "raw": data
            }
    except Exception as e:
        logger.error(f"Exception checking call permissions: {e}")
        raise HTTPException(status_code=500, detail="Failed to check call permissions.")

@router.post("/request-permission")
async def send_call_permission_request(
    req: SendCallPermissionRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Sends an interactive call_permission_request message to the customer's WhatsApp chat.
    When the customer taps 'Allow', Meta grants calling permission for 7 days or permanent.
    """
    try:
        normalized = normalize_phone(req.customer_phone)
    except InvalidPhoneNumberError as e:
        raise HTTPException(status_code=400, detail=str(e))
    pii_service.verify_support_send_permission(db, current_user, normalized)
    clean_phone = normalized.lstrip("+")
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    token = config.WHATSAPP_API_TOKEN

    if not phone_id or not token:
        raise HTTPException(status_code=500, detail="WhatsApp Cloud API credentials not configured")

    url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "interactive",
        "interactive": {
            "type": "call_permission_request",
            "action": {
                "name": "call_permission_request"
            },
            "body": {
                "text": req.custom_message
            }
        }
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            data = resp.json()

            if resp.status_code != 200:
                logger.error(f"Failed to send call permission request to {clean_phone}: {data}")
                error_msg = data.get("error", {}).get("message", "Meta API Error")
                raise HTTPException(status_code=resp.status_code, detail=error_msg)

            return {
                "status": "success",
                "message": "Call permission request sent to customer's WhatsApp",
                "meta_response": data
            }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Exception sending call permission request: {e}")
        raise HTTPException(status_code=500, detail="Failed to send call permission request.")

@router.post("/initiate")
async def initiate_whatsapp_call(
    req: InitiateCallRequest,
    current_user: models.User = Depends(auth.get_current_user),
    db: Session = Depends(get_db)
):
    """
    Initiates an outbound WhatsApp voice call using WebRTC SDP offer.
    """
    try:
        normalized = normalize_phone(req.customer_phone)
    except InvalidPhoneNumberError as e:
        raise HTTPException(status_code=400, detail=str(e))
    pii_service.verify_support_send_permission(db, current_user, normalized)
    clean_phone = normalized.lstrip("+")
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    token = config.WHATSAPP_API_TOKEN

    url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/calls"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    payload = {
        "messaging_product": "whatsapp",
        "to": clean_phone,
        "action": "connect",
        "session": {
            "sdp_type": "offer",
            "sdp": req.sdp_offer
        }
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            data = resp.json()

            if resp.status_code != 200:
                logger.error(f"Error initiating call: {data}")
                error_msg = data.get("error", {}).get("message", "Failed to initiate call")
                raise HTTPException(status_code=resp.status_code, detail=error_msg)

            calls_list = data.get("calls", [])
            extracted_cid = calls_list[0].get("id") if (calls_list and isinstance(calls_list, list)) else data.get("call_id")
            if extracted_cid:
                _prune_call_events()
                _CALL_OWNERS[extracted_cid] = {"user_id": current_user.id, "ts": time.time()}

            return {
                "status": "success",
                "call_id": extracted_cid,
                "meta_response": data
            }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Exception initiating call: {e}")
        raise HTTPException(status_code=500, detail="Failed to initiate call.")

class TerminateCallRequest(BaseModel):
    call_id: str

@router.get("/status")
async def get_call_status(
    call_id: str = Query(..., description="WhatsApp Call ID"),
    current_user: models.User = Depends(auth.get_current_user)
):
    """
    Polls real-time WebRTC SDP answer and event updates for an active call.
    """
    _prune_call_events()
    owner = _CALL_OWNERS.get(call_id)
    if current_user.role not in ("admin", "manager"):
        if not owner or owner.get("user_id") != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied for this call.")
    event_data = PENDING_CALL_EVENTS.get(call_id)
    if event_data:
        return {"status": "success", "event": event_data}
    return {"status": "pending", "event": None}

@router.post("/terminate")
async def terminate_whatsapp_call(
    req: TerminateCallRequest,
    current_user: models.User = Depends(auth.get_current_user)
):
    """
    Terminates an active WhatsApp voice call.
    """
    _prune_call_events()
    owner = _CALL_OWNERS.get(req.call_id)
    if current_user.role not in ("admin", "manager"):
        if not owner or owner.get("user_id") != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied for this call.")
    phone_id = config.WHATSAPP_PHONE_NUMBER_ID
    token = config.WHATSAPP_API_TOKEN

    url = f"{config.META_GRAPH_BASE_URL}/{config.META_GRAPH_VERSION}/{phone_id}/calls"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    payload = {
        "messaging_product": "whatsapp",
        "call_id": req.call_id,
        "action": "terminate"
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            data = resp.json()
            _CALL_OWNERS.pop(req.call_id, None)
            PENDING_CALL_EVENTS.pop(req.call_id, None)
            return {"status": "success", "data": data}
    except Exception as e:
        logger.error(f"Error terminating call: {e}")
        raise HTTPException(status_code=500, detail="Failed to terminate call.")

