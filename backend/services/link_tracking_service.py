"""
Centralized Smart Link Tracking Service for JWL Billion.
Generates trackable redirect URLs for:
1. Live AI & Support Chat replies
2. Bulk Broadcast Campaigns
3. Shopify Abandoned Cart Recovery

Tracking URLs route through /r/{code} on the server, record the click in `link_clicks`,
and issue a 302 redirect with UTM attribution to the destination.
"""
import base64
import re
from typing import Optional
import config

TRACKING_BASE_URL = getattr(config, "TRACKING_BASE_URL", "").rstrip("/")


def build_tracked_url(
    target_url: str,
    recipient_phone: str,
    source: str = "ai_chat",
    campaign_id: Optional[int] = None
) -> str:
    """
    Builds a tamper-proof self-contained tracking URL.
    Encodes recipient phone and target URL so no database pre-insert is needed.
    Pattern:
      - /r/c{campaign_id}_{phone} (for campaigns)
      - /r/cart_{phone} (for cart recovery)
      - /r/u_{phone}_{b64_url} (for arbitrary product links in AI/live chat)
    """
    if not target_url:
        return f"{TRACKING_BASE_URL}/r/home"

    clean_p = recipient_phone.replace("+", "").replace(" ", "").replace("-", "") if recipient_phone else "guest"

    if campaign_id:
        return f"{TRACKING_BASE_URL}/r/c{campaign_id}_{clean_p}"

    if source == "cart_recovery":
        return f"{TRACKING_BASE_URL}/r/cart_{clean_p}"

    # Return clean, direct product/store URL with lightweight attribution parameter
    # No long base64 vercel strings that look like spam to customers!
    sep = '&' if '?' in target_url else '?'
    clean_target = target_url.rstrip('.,;:!?')
    return f"{clean_target}{sep}utm_source=wa"


def _decode_legacy_sslip_url(match) -> str:
    """Converts any legacy 130-210-23-25.sslip.io/r/u_... URL back to a direct store URL."""
    b64_part = match.group(1)
    try:
        padded = b64_part + "=" * (-len(b64_part) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8")
        if decoded.startswith("http"):
            sep = "&" if "?" in decoded else "?"
            return decoded if "utm_source=" in decoded else f"{decoded.rstrip('.,;:!?')}{sep}utm_source=wa"
    except Exception:
        pass
    public_domain = getattr(config, "SHOPIFY_PUBLIC_DOMAIN", "")
    return f"https://{public_domain}?utm_source=wa" if public_domain else ""


def rewrite_text_links(
    text: str,
    recipient_phone: str,
    source: str = "ai_chat",
    campaign_id: Optional[int] = None
) -> str:
    """
    Finds store URLs (jwlbillion.com) in outbound message text and replaces them
    with clean direct links (or frontend tracking links for campaigns), while
    scrubbing any legacy backend sslip.io URLs.
    """
    if not text:
        return text

    # Scrub any legacy backend redirect URLs (e.g. if echoed from older chat history)
    text = re.sub(
        r'https?://130-210-23-25\.sslip\.io/r/u_[A-Za-z0-9]+_([A-Za-z0-9_\-=]+)',
        _decode_legacy_sslip_url,
        text,
    )
    text = text.replace("https://130-210-23-25.sslip.io/r/", f"{TRACKING_BASE_URL}/r/")

    if not recipient_phone:
        return text

    def _replace_url(match):
        raw_url = match.group(0).rstrip(".,;:!?)")
        # Avoid double-rewriting if already a tracking redirect or already has utm_source
        if "/r/" in raw_url or "utm_source=" in raw_url:
            return raw_url
        return build_tracked_url(raw_url, recipient_phone, source=source, campaign_id=campaign_id)

    # Match http/https URLs containing jwlbillion.com (excluding trailing closing paren)
    pattern = r'https?://(?:www\.)?jwlbillion\.com/[a-zA-Z0-9_\-\./\?=%&]+'
    return re.sub(pattern, _replace_url, text)
