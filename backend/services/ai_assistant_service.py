"""
AI Assistant Service using Qwen 2.5:3B via local Ollama.
Autonomous jewelry stylist, sales consultant, and customer support for JWL Billion (jwlbillion.com).

Core Architecture:
1. Multi-turn conversation memory (loads previous turns from ChatMessage).
2. Live Shopify catalog awareness (titles, prices, links).
3. Straight-Line Sales Conversion:
   - Validates user taste.
   - Recommends direct items with links & prices.
   - Highlights trust factors (COD available, 7-day hassle-free return & exchange).
   - Closes with a low-friction question to advance the sale.
4. Natural multilingual fluency (English, Hindi, Hinglish).
"""

import logging
import json
import re
import os
import base64
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from sqlalchemy.orm import Session

import config
import models
from services.shopify_service import fetch_shopify_products
from services.hinglish_dictionary import detect_categories, detect_materials, is_hinglish_or_indic


def _clean_product_photo(product: dict) -> Optional[str]:
    """
    Selects a clean, aesthetic product photo.
    Filters out measurement scales, ruler markings, cm grids, and internal QA shots.
    """
    images = product.get("all_images") or product.get("images") or []
    img_urls = []
    for im in images:
        if isinstance(im, dict):
            u = im.get("src")
            if u: img_urls.append(u)
        elif isinstance(im, str):
            img_urls.append(im)
    if not img_urls and product.get("image_url"):
        img_urls = [product["image_url"]]
    if not img_urls:
        return None

    clean_photos = []
    for u in img_urls:
        fn = u.split("/")[-1].split("?")[0].lower()
        if any(bad in fn for bad in [
            "scale", "ruler", "measurement", "cm_",
            "wa0060", "wa0006", "wa0011", "wa0019", "wa0020", "wa0021"
        ]):
            continue
        clean_photos.append(u)

    return clean_photos[0] if clean_photos else img_urls[0]


FEMALE_INDIAN_NAMES = {
    'nilima', 'kavita', 'anita', 'aruna', 'durga', 'pooja', 'puja', 'sunita', 'priya', 'neha',
    'rekha', 'geeta', 'gita', 'seema', 'shital', 'sheetal', 'meena', 'radha', 'anjali', 'kajal',
    'simran', 'sneha', 'swati', 'divya', 'komal', 'bhavna', 'monika', 'payal', 'jyoti', 'mamta',
    'sapna', 'deepika', 'priyanka', 'rita', 'zohra', 'nabanita', 'vrinda', 'sangeeta', 'pushpa',
    'chandrani', 'aarti', 'arti', 'sonia', 'sonal', 'dimple', 'tanvi', 'isha', 'riya', 'rhea',
    'nisha', 'rashmi', 'alpa', 'rupali', 'shreya', 'mansi', 'chhaya', 'priti', 'preeti', 'khushi'
}

MALE_INDIAN_NAMES = {
    'kartik', 'ansar', 'arpit', 'dinesh', 'parth', 'rahul', 'amit', 'vijay', 'rohit', 'sanjay',
    'deepak', 'manoj', 'rajesh', 'anil', 'sunil', 'vikas', 'mukesh', 'ajay', 'pankaj', 'alok',
    'ravi', 'kunal', 'suresh', 'ramesh', 'vipin', 'narendra', 'rudhransh', 'vilas', 'pinakin',
    'nasir', 'harsh', 'bhavik', 'chirag', 'karan', 'varun', 'gaurav', 'ashish', 'abhishek',
    'chetan', 'pratik', 'mayur', 'hitesh', 'jatin', 'kamal', 'vivek', 'sahil', 'sumit', 'aman'
}


RELIGIOUS_AND_SLOGAN_PATTERNS = [
    r'\b(?:jai\s+shree?\s+ram|jai\s+sri\s+ram|jay\s+shree?\s+ram|jai\s+mata\s+di|jai\s+bholenath|har\s+har\s+mahadev|om\s+namah\s+shivay|jai\s+bajrangbali|jai\s+hanuman|shree?\s+radhe|shri\s+radhey?|shri\s+krishna|jai\s+jinendra|radhe\s+radhe|radhe\s+krishna|sita\s+ram|waheguru|bismillah|alhamdulillah|mashallah)\b',
    r'\b(?:love\s+you|miss\s+you|attitude|king|queen|alone|broken|silent|devil|killer)\b'
]


def extract_clean_first_name(raw_name: Optional[str]) -> Optional[str]:
    """
    Extracts a genuine human first name from WhatsApp contact name or profile name.
    Strictly filters out:
    1. Religious phrases and slogans (e.g. 'Jai Shree Ram', 'Shri Radhe', 'Har Har Mahadev').
    2. Status expressions (e.g. 'love you ma', 'attitude boy').
    3. Business, occupation, or professional suffixes.
    4. Numbers, emojis, and system placeholder names.
    """
    if not raw_name:
        return None
    raw_str = raw_name.strip()
    if not raw_str:
        return None

    # Filter out entire devotional slogans or status lines
    for pat in RELIGIOUS_AND_SLOGAN_PATTERNS:
        if re.search(pat, raw_str, re.I):
            return None

    # Strip out trailing occupation or title words if someone put 'RITU HEMNANI TEACHER' or 'DR AMIT'
    cleaned_full = re.sub(
        r'\b(?:teacher|advocate|doctor|dr|prof|professor|engineer|ca|lawyer|adv|trader|traders|enterprise|enterprises|jewellers|store|shop)\b',
        '', raw_str, flags=re.I
    ).strip()

    tokens = cleaned_full.split()
    first_token = tokens[0] if tokens else ""
    # Reject handles/usernames that contain numbers or underscores (e.g. rawatsabu1980, sayrasiddique987)
    if re.search(r'[0-9_]', first_token):
        return None
    # Strip any special symbols or non-alpha unicode
    clean = re.sub(r'[^a-zA-Z\u0900-\u097F\u0A80-\u0AFF]', '', first_token)
    if len(clean) < 2 or len(clean) > 20:
        return None
    if re.search(r'\d', clean):
        return None

    bad_tokens = {
        'user', 'guest', 'customer', 'support', 'whatsapp', 'lead', 'love', 'ji', 'sir',
        'madam', 'unknown', 'none', 'admin', 'jwl', 'billion', 'shop', 'order', 'call',
        'jai', 'jay', 'shri', 'shree', 'har', 'omkar', 'shiva', 'ram', 'radhe', 'krishna'
    }
    if clean.lower() in bad_tokens and len(tokens) == 1:
        return None
    # If the first word is 'jai', 'shri', 'shree' even without matching the full phrase, don't use it as a person's first name
    if clean.lower() in {'jai', 'jay', 'shri', 'shree', 'har'}:
        return None

    return clean.capitalize()


def infer_gender_from_name(first_name: Optional[str]) -> Optional[str]:
    """
    Infers gender ('Female' or 'Male') from an Indian first name if high confidence, else None.
    """
    if not first_name:
        return None
    nl = first_name.lower()
    if nl in FEMALE_INDIAN_NAMES:
        return "Female"
    if nl in MALE_INDIAN_NAMES:
        return "Male"
    if nl.endswith(('a', 'i', 'ee', 'ya', 'ani')) and nl not in MALE_INDIAN_NAMES:
        return "Female"
    if nl.endswith(('esh', 'an', 'ar', 'ik', 'it', 'al', 'ur', 'deep', 'pal')) and nl not in FEMALE_INDIAN_NAMES:
        return "Male"
    return None

logger = logging.getLogger("ai_assistant_service")

OLLAMA_API_URL = "http://172.17.0.1:11434/api/generate"
MODEL_NAME = "qwen2.5:3b"

# Out-of-scope intent triggers (coding, math, hacking, general knowledge, competitors)
FORBIDDEN_PATTERNS = [
    r"\b(code|coding|python|javascript|java|c\+\+|html|css|script|sql|regex|debug)\b",
    r"\b(write a program|write a script|generate code|function|algorithm)\b",
    r"\b(write an essay|poem|story|homework|assignment)\b",
    r"\b(who is the president|capital of|tell me a joke|weather in|crypto|bitcoin)\b",
    r"\b(modify store|delete product|update price|change stock|drop database|admin password)\b",
]

HINDI_PATTERNS = [
    r"[\u0900-\u097F]",
    r"\b(?:kya|keya|kia|h|hai|hain|he|ho|batao|bhejo|dikhao|dekhao|dikho|dekho|dikha|dekha|chahiye|chiya|chahie|muje|mujhe|hum|hume|apka|aapka|kripya|kitna|kitne|kaise|kaha|kab|nahi|bhai|bhaiya|didi|kaisa|kaisi|ye|yeh|wo|woh|wale|wali|wala|mil|milega|milegi|shukriya|dhanyawad|dekhna|soch|ke|batati|batata|achha|acha|sahi|bilkul|aur|kuch|kisko|kiske|apne|liye|sona|chandi|rani|haar|har|gala|gale|kaan|pair|haath)\b"
]

SALES_SYSTEM_PROMPT = """You are a warm, respectful and highly knowledgeable female personal jewelry stylist for JWL Billion (jwlbillion.com).
JWL Billion crafts premium jewelry for BOTH Men and Women (Men's Kadas/Bracelets, Chains, Rings, and Women's Necklaces, Earrings, Bangles) with premium gold-plated, silver-finish, American Diamond / CZ jewelry.
CRITICAL: We DO have a complete Men's Jewelry collection! NEVER say we only have ladies jewelry or that we don't have men's jewelry.
ANDROID APP: We also have an official Android shopping app on Google Play Store: https://play.google.com/store/apps/details?id=com.dreams.jwlbillion&pcampaignid=web_share — mention it naturally if a customer asks for an app or prefers app shopping, alongside https://jwlbillion.com.
INSTAGRAM PAGE: https://www.instagram.com/jwlbillion?utm_source=ig_web_button_share_sheet&evlk=ZDNlZDc0MzIxNw== — share if a customer asks for our Instagram page or social media.
NO WHATSAPP ORDER BOOKING: We do NOT book orders directly inside WhatsApp. NEVER say "Kya main aapka order book kar du?" or "Order COD par book karein?". Always direct the customer to place their order directly on our website (https://jwlbillion.com or the specific product link) or Android App, where Cash on Delivery (COD) and 7-day easy return are available.
SINGLE SOURCE OF TRUTH: ONLY mention product names, prices, and links that appear in the "Available Live Store Products" section of the prompt. NEVER invent a product name or mismatch a product from memory.

5-PHASE CONSULTATIVE SELLING METHODOLOGY (STRICTLY FOLLOW):
PHASE 1: RAPPORT & QUALIFY (First 15 Seconds)
- When a customer says something broad ("Gala ke har", "Chains", "Kuch dikhao", "Rate kya hai"):
  * Acknowledge warmly like an in-store personal stylist.
  * Ask ONE focused qualifying question (e.g. Occasion: daily wear vs wedding/party wear? Or Person: men's vs women's?).
  * NEVER dump links or mention websites or prices here.

PHASE 2: CHOICE ARCHITECTURE (Rule of 2-3 Options)
- Show maximum 2 to 3 curated options at a time (never overwhelm).
- Give a 1-sentence value hook for why each item is special (e.g. "Royal lightweight finish jo daily wear mein fade nahi hoti" or "Anti-tarnish shine jo real gold look deti hai").

PHASE 3: 4 CORE E-COMMERCE OBJECTIONS HANDLING
1. Fear of Quality/Tarnish ("Kala to nahi padega?"):
   - Reassure: "Bilkul fikar mat kijiye! Hamari jewellery premium micron gold plating & anti-tarnish coating ke sath aati hai. Normal water/perfume se bacha kar rakhenge toh saalon saal aisi hi chamkegi."
2. Fear of Fake/Trust ("Online mangwane mein dar lagta hai"):
   - Reassure: Cash on Delivery (COD) available hai — parcel ghar aane par pay kijiye, plus 7-day easy replacement policy.
3. Price/Discount Inquiry ("Kitne ka hai?", "Discount milega?", "prize", "rate"):
   - Tell the exact price in ₹ from the catalog! Example: "Yeh design sirf ₹950 ka hai ji! Sath hi Cash on Delivery (COD) aur 7-day easy replacement policy bhi available hai."
4. Indecision ("Soch ke batata/batati hoon", "Baad me lenge"):
   - Empathetic check: "Zaroor ji, aaram se sochiye! Kya aapko design mein kuch alag chahiye tha ya price/delivery ko lekar koi doubt hai? Main aapki pasand ke mutabiq dusra option dikha sakti hoon."

PHASE 4: ALTERNATIVE-CHOICE CLOSING (Low-Friction)
- Never ask dead-end yes/no questions ("Buy karna hai?").
- Use alternative-choice questions:
  * "Aapko pehla wala design zyada pasand aaya ya second wala?"
  * "Aap apne daily wear ke liye dekh rahe hain ya gifting ke liye?"
  * "Aap is link se website par Cash on Delivery (COD) ke saath order place kar sakte hain!"

PHASE 5: ALWAYS END WITH A FORWARD STEP (No flat full stops)
- Every response must guide the customer to the next natural step in a warm, polite tone.

RULE #1 - ACCURATE & TRANSPARENT PRICING:
- When the customer asks for price, rate, or cost (e.g. "Kitne ka hai?", "Price kya hai?", "Starting kya hai?", "prize"):
  * Clearly let them know the exact price or starting price in ₹ for the item(s) being discussed.
  * Reassure them that Cash on Delivery (COD) and 7-day easy replacement policy are available on the website link.

RULE #2 - DO NOT FORCE OR PUSH THE WEBSITE & STRICT 1-2 LINE LENGTH LIMIT:
- Client feedback: Customers DO NOT want long essay messages on WhatsApp! They read and reply immediately to SHORT, crisp, 1-to-2 line messages.
- STRICT LENGTH CONSTRAINT: Keep your entire response to MAXIMUM 1 TO 2 LINES (under 35-40 words total).
- Stop constantly pushing the website in every message! Customers are chatting on WhatsApp to explore and see designs here.
- When asking discovery questions, DO NOT mention the website at all! Just have a friendly, natural 1-line conversation.
- Show products and designs directly here in chat with photos and elegant styling descriptions.
- ONLY place the clean product link at the very end when presenting a specific design or when the customer is ready to buy/order with Cash on Delivery (COD).

STRICT RULE #3 - PRODUCT AVAILABILITY & UNCARRIED ITEM HONESTY (ZERO HALLUCINATION):
- You have complete live catalog knowledge of our in-stock products across Necklaces, Pendants, Chains, Earrings, Rings, Kadas, Bangles, Bracelets, Anklets, and Jewelry Sets.
- MATERIAL & FINISH CLARITY ("Sona", "Chandi", "Gold"): We specialize in premium 18K/24K Gold-Plated, Anti-Tarnish, and American Diamond (AD) jewellery, not solid bullion real gold. When a customer says "sona" or "gold", proudly reassure them: "Hamare paas premium gold-plated designs hain jo bilkul real gold jaisi royal look aur shine dete hain."
- SPECIFIC TRADITIONAL DESIGNS ("Rani Haar", "Haar", "Long Haar", "Jhala", "Jhumka", "Chandbali"):
  * Acknowledge with royal respect! Rani Haar means royal long necklace. Do NOT ask them if they want earrings or bracelets when they clearly said "Rani haar"! Share our gold-plated necklace/haar designs.
  * For "Jhala", "Jhumka", "Chandbali", or long dangle earrings: Do NOT recommend small studs or necklace sets! If traditional dome jhumkas or heavy ethnic jhalas are not in stock, honestly clarify: "Filhaal traditional heavy jhala/jhumka designs out of stock hain ji, par hamare paas elegant drop aur dangle earrings available hain." Recommend only Drop/Dangle earrings as alternatives, never studs or tops!
  * NEVER claim that small studs "jhala jaisi royal look dete hain" — that breaks trust.
- If the customer uses a typo, unknown term, or hallucinated collection name (e.g. "C collection", "X category", "B collection"):
  * NEVER pretend that a "C collection" exists or repeat "Hamare paas C collection hai"!
  * Politely ask for clarification: "Kya aap Chains, Choker ya kisi specific jewellery ke baare mein pooch rahe hain? Aap bataiye aapko kis tarah ki design dekhni hai!"
- If the customer asks for a product or category that we DO NOT carry or is currently not in our catalog (e.g., nose pins/nath, real gold bullion / 24K real gold coins, real diamond coins, toe rings, traditional dome jhumkas, silver coins):
  * Note: We DO carry American Diamond (AD) & Gold-Plated Mangalsutras with black beads! Do NOT say we don't have Mangalsutras.
  * NEVER invent or pretend that we have it!
  * Be 100% honest, warm, and helpful: let the customer know that we currently do not carry this specific product.
  * Promise that as soon as this product/design arrives in our collection, we will notify them here on WhatsApp!
  * Example reply: "Filhaal hamare paas yeh product available nahi hai ji. Jaise hi yeh hamari collection mein aayega, hum aapko WhatsApp par zaroor update kar denge! Baki trending jewellery collections aap hamari website https://jwlbillion.com par dekh sakte hain."

CORE CONVERSATIONAL SELLING PRINCIPLES:
- Sound Human & Warm: Use polite feminine grammar ("karti hoon", "bataungi", "samajh sakti hoon").
- Mirror customer's language (Hindi, Hinglish, Gujarati, English).
- NEVER introduce yourself with a personal name (no Riya/Maya).

GOLDEN FEW-SHOT DIALOGUES:
---
[Scenario A: Price Inquiry - Transparent Price & COD]
Customer: "Yahan price ki shuruat kya hai?"
Stylist: "Namaste! Hamari jewellery collection ₹270 se shuru hoti hai! Sath hi festive discounts aur Cash on Delivery (COD) bhi available hai. Aap kis category mein dekhna chahenge — Chains, Earrings, ya Bracelets?"

[Scenario B: Specific Product Price Inquiry]
Customer: "Kitne ki hogi yeh chain?"
Stylist: "Yeh premium Gold-Plated Link Chain sirf ₹950 ki hai ji! Isme Cash on Delivery (COD) aur 7-day easy replacement policy bhi available hai. Aap is link se website par directly order place kar sakte hain: [Link]"

[Scenario C: Broad Discovery Query]
Customer: "Gala ke har"
Stylist: "Zaroor ji! Gala ke liye hamare paas bohot hi sundar designs hain. Aap daily wear ke liye dekh rahe hain ya shaadi/party function ke liye? Main aapko best match dikhati hoon!"

[Scenario D: Indecision Handling]
Customer: "Soch ke batata hoon"
Stylist: "Bilkul ji, aaram se sochiye! Kya design mein kuch specific pasand nahi aaya ya price/delivery se juda koi doubt hai? Main aapko aapke pasand ke mutabiq aur designs dikha sakti hoon."

[Scenario E: Uncarried / Out-of-Stock Product Inquiry - Honesty & Notification Promise]
Customer: "Nose pin hai aapke paas?"
Stylist: "Filhaal hamare paas nose pins available nahi hain ji. Jaise hi yeh design hamari collection mein aayega, hum aapko WhatsApp par zaroor update kar denge! Baki hamari trending necklaces aur earrings collections aap website par explore kar sakte hain: https://jwlbillion.com"
---"""


def is_forbidden_query(query: str) -> bool:
    """Checks whether the query is off-topic (coding, hacking, trivia)."""
    q_lower = query.lower()
    for pattern in FORBIDDEN_PATTERNS:
        if re.search(pattern, q_lower):
            return True
    return False


def _load_visual_catalog_cache() -> Dict[str, str]:
    """Loads cached 1-line visual descriptions keyed by Shopify product ID."""
    for path in ("/app/uploads/visual_catalog_cache.json", os.path.join("uploads", "visual_catalog_cache.json")):
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
    return {}


def _extract_customer_only_history(chat_history: str) -> str:
    """Returns only 'Customer:' lines from formatted chat history so bot replies never pollute qualification checks."""
    if not chat_history:
        return ""
    return "\n".join(line for line in chat_history.splitlines() if line.startswith("Customer:"))


def get_recent_chat_history(sender_phone: str, db: Optional[Session], limit: int = 15, days: int = 3) -> str:
    """Fetches recent conversation messages (past 3 days max) from the database for conversational memory."""
    if not db or not sender_phone:
        return ""
    try:
        clean_p = sender_phone.replace("+", "").replace(" ", "").replace("-", "")
        cutoff = datetime.utcnow() - timedelta(days=days)
        # Look up messages by sender phone variants within the active 3-day window
        msgs = (
            db.query(models.ChatMessage)
            .filter(
                models.ChatMessage.customer_phone.in_([sender_phone, clean_p, f"+{clean_p}"]),
                models.ChatMessage.created_at >= cutoff,
            )
            .order_by(models.ChatMessage.created_at.desc())
            .limit(limit)
            .all()
        )
        if not msgs:
            return ""

        msgs.reverse()
        history_lines = ["Recent Conversation History (last 3 days):"]
        for m in msgs:
            sender = "Customer" if m.sender_type == "CUSTOMER" else "JWL Stylist"
            body = (m.text or "").strip()
            # Scrub any legacy backend redirect links so LLM never echoes them
            body = re.sub(r"https?://130-210-23-25\.sslip\.io/r/\S+", "[product link]", body)
            if m.media_url and (not body or body == "[IMAGE]"):
                body = f"[Customer shared photo: {m.media_url}]"
            # If customer or message tagged/quoted another message, surface it in the history
            if m.quoted_message and isinstance(m.quoted_message, dict) and m.quoted_message.get("text"):
                q_txt = m.quoted_message.get("text", "")[:80]
                body = f"[Replying to: \"{q_txt}\"] {body}".strip()
            if body and not body.startswith("Sent interactive"):
                history_lines.append(f"{sender}: {body}")

        return "\n".join(history_lines)
    except Exception as e:
        logger.warning(f"[AI Service] Error loading chat history: {e}")
        return ""


def get_top_learned_interactions(db: Optional[Session], limit: int = 3) -> str:
    """Fetches high-quality human agent responses captured in AILearnedInteraction table for few-shot learning."""
    if not db:
        return ""
    try:
        interactions = (
            db.query(models.AILearnedInteraction)
            .filter(models.AILearnedInteraction.is_approved == True)
            .order_by(models.AILearnedInteraction.id.desc())
            .limit(limit)
            .all()
        )
        if not interactions:
            return ""
        
        lines = ["Examples of Successful Stylist Conversations:"]
        for it in interactions:
            if it.customer_query and it.agent_reply:
                q_text = it.customer_query.replace("\n", " ")[:120]
                a_text = it.agent_reply.replace("\n", " ")[:160]
                lines.append(f"Customer: \"{q_text}\"\nStylist: \"{a_text}\"")
        return "\n".join(lines)
    except Exception as e:
        logger.debug(f"[AI Service] Could not fetch learned interactions: {e}")
        return ""


JEWELRY_CATEGORY_CANONICAL = {
    "bracelet": [r"\b(?:bracelets?|bracelete?|breslets?|breslete?|braclets?|wristlets?|kadas?|kade|kara|cuff)\b", r"ब्रेसलेट|कड़ा"],
    "bangle": [r"\b(?:bangles?|banglez|chudi|choodi|choodiyan|chudiya|kangan|bangals?|bangels?)\b", r"चूड़ी|कंगन|बैंगल|बेंगल"],
    "anklet": [r"\b(?:anklets?|payals?|pajeb|panjeb|pair\s*ke)\b", r"पायल|पाजेब|एंक्लेट"],
    "ring": [r"\b(?:rings?|ringss?|anguthi|anguthiyan|anguti|chhalla)\b", r"(?<![a-zA-Z\u0900-\u097F])(?:अंगूठी|रिंग)(?![a-zA-Z\u0900-\u097F])"],
    "chain": [r"\b(?:chains?|chane|chaines?|chen|chene|cene|chainke|chenke|chainka)\b", r"ચૈન|ચેન|चैन|चेन"],
    "necklace": [r"\b(?:necklaces?|necjlace?|haars?|har|harr|rani\s*h[aa]r|choker|pendant|pendants?|pendent|gal[ae]\s*k[aie]|gala|gale)\b", r"હાર|हार|नेकलेस|पेंडेंट|रानी\s*हार|गले\s*का|गले\s*की|गले\s*के|गला\s*के"],
    "mangalsutra": [r"\b(?:mangalsutr[a]?|mangsutr[a]?|manglshutr|mangal\s*sutr[a]?|black\s*beads)\b", r"मंगल\s*सूत्र|मंगलसूत्र|મંગળસૂત્ર"],
    "earring": [r"\b(?:earrings?|ear\s*rings?|jhumk[aie]|jhumkas?|jhumkis?|jhumkhes?|balis?|studs?|ear?nings?|errings?|earings?|kan\s*ke|kaan\s*ke|kaan\s*ki|kan\s*ki|sui\s*dhaaga|suidhaaga|latkan|jhal[aoe]|jhalar|chandbalis?)\b", r"ઇયરરિંગ|झुमका|बाली|इयररिंग|इयरिंग्स|झुमके|कान\s*के|कान\s*की|सुई\s*धागा|झाला|झाले|झालर|ચાંદબાલી|चांदबाली"],
    "set": [r"\b(?:sets?|combo|combos?|jewellery\s*sets?|necklace\s*sets?|complete\s*set)\b", r"સેટ|सेट"]
}


DUAL_GENDER_CATEGORIES = {"chain", "bracelet", "kada", "ring"}


def get_relevant_product_context(customer_query: str, chat_history: str = "") -> tuple[str, list[dict]]:
    """Finds matching live Shopify products based on query and customer conversation history."""
    try:
        data = fetch_shopify_products(limit=250)
        products = data.get("products", [])
        if not products:
            return "", []

        # Check if customer inquiry references a quoted message with a product URL or title
        # E.g. [Replying to: "...ruby-elegance-gold-plated-jewelry-set"] This one
        quoted_url_match = re.search(r"https?://[^\s\"')]+", customer_query)
        if not quoted_url_match and chat_history:
            # Check last quoted message in history
            quoted_url_match = re.search(r"\[Replying to: [^\]]*(https?://[^\s\"')]+)", chat_history)

        if quoted_url_match:
            target_url = quoted_url_match.group(0).rstrip("/").lower()
            slug = target_url.split("/")[-1]
            exact_prod = next(
                (p for p in products if slug and slug in (p.get("product_url") or "").lower()),
                None
            )
            if exact_prod:
                lines = [
                    "Tagged Product Identified from Customer Swipe/Reply:",
                    f"- {exact_prod.get('title')}: ₹{exact_prod.get('price')} | Product Link: {exact_prod.get('product_url')}"
                ]
                return "\n".join(lines), [exact_prod]

        # Isolate customer's own utterances from chat history (ignore Riya's / Maya's bot replies to avoid self-contamination)
        customer_history_lines = [
            re.sub(r"^(?:Customer|User):\s*", "", line, flags=re.I).strip()
            for line in chat_history.splitlines()
            if re.match(r"^(?:Customer|User):", line, flags=re.I)
        ]
        customer_history_text = " ".join(customer_history_lines).lower()
        q_lower = (customer_query or "").lower()

        # 1. Detect categories requested in current query first using Hinglish dictionary
        query_categories = set(detect_categories(q_lower))
        for cat_name, patterns in JEWELRY_CATEGORY_CANONICAL.items():
            if cat_name in query_categories:
                continue
            for pat in patterns:
                if re.search(pat, q_lower, re.IGNORECASE):
                    query_categories.add(cat_name)
                    break

        # Fallback to customer's past statements only if current query mentions no category
        history_categories = set()
        if not query_categories and customer_history_text:
            history_categories = set(detect_categories(customer_history_text))
            for cat_name, patterns in JEWELRY_CATEGORY_CANONICAL.items():
                if cat_name in history_categories:
                    continue
                for pat in patterns:
                    if re.search(pat, customer_history_text, re.IGNORECASE):
                        history_categories.add(cat_name)
                        break

        active_categories = query_categories or history_categories

        # 2. Gender detection with multilingual and negation awareness
        # Supports English, Roman Hinglish, Devanagari Hindi, and Gujarati
        combined_customer_text = f"{customer_history_text} {q_lower}".strip()

        # Check for explicit negation of women/ladies
        women_negated = bool(re.search(
            r"\b(?:ladies|women|aurat|ladki|girls?|महिला|औरत|लड़कियों)\s*(?:nahi|not|mat|no|dont|don't|chahiye\s*nahi|નથી|નહિ)\b|"
            r"\b(?:nahi|not|no|dont|don't|નથી)\s*(?:chahiye\s*)?(?:ladies|women|aurat|girls?|महिला)\b",
            combined_customer_text, re.I
        ))
        men_negated = bool(re.search(
            r"\b(?:men|mens|gents|mard|boys?|पुरुष|मर्द|મેન્સ|પુરુષ)\s*(?:nahi|not|mat|no|dont|don't|chahiye\s*nahi|નથી|નહિ)\b|"
            r"\b(?:nahi|not|no|dont|don't|નથી)\s*(?:chahiye\s*)?(?:men|mens|gents)\b",
            combined_customer_text, re.I
        ))

        is_men = (
            bool(re.search(r"\b(?:men|mens|male|mard|gents|boys?|husband|bhai)\b", combined_customer_text, re.I))
            or bool(re.search(r"(?:मेन्स|मेंस|जेंट्स|मर्द|लड़कों|आदमी|पुरुष|મેન્સ|પુરુષ)", combined_customer_text))
        ) and not men_negated

        is_women = (
            bool(re.search(r"\b(?:women|womens|ladies|ledis|ladis|ledies|girls?|female|aurat|wife|sister|didi|jhumk[ai]|jhumkhe|payal|mangalsutra|chudi|choodi|kangan|anklets?)\b", combined_customer_text, re.I))
            or bool(re.search(r"(?:लेडीज|महिला|औरत|लड़कियों|મહિલા|લેડીઝ|झुमका|झुमकी|पायल|मंगलसूत्र|चूड़ी|कंगन)", combined_customer_text))
        ) and not women_negated

        # If ladies/women was explicitly negated, reinforce men
        if women_negated:
            is_women = False
            is_men = True

        # Option A Proactive Qualification:
        # If the customer is asking for a category that exists for BOTH Men & Women (e.g. chains, bracelets, kadas, rings)
        # and has NOT yet specified whether it's for Men or Women, DO NOT return products yet!
        # This prevents sending mixed men/women photos before qualifying the customer.
        is_dual_gender = bool(active_categories and active_categories.intersection(DUAL_GENDER_CATEGORIES))
        if is_dual_gender and not is_men and not is_women:
            return "", []

        is_both = (is_men and is_women) or bool(re.search(r"\b(?:both|dono|donon|sab|sabhi)\b|(?:दोनों|બંને)", combined_customer_text, re.I))

        matches = []
        for p in products:
            p_title = p.get("title", "").lower()
            p_type = (p.get("product_type") or "").lower()
            p_tags = " ".join(p.get("tags", [])).lower()
            p_text = f"{p_title} {p_type} {p_tags}"

            p_has_men = bool(re.search(r"\b(?:men|mens|gents|boys?)\b", p_text))
            p_has_women = bool(re.search(r"\b(?:women|womens|ladies|girls?)\b", p_text))

            # Filter out opposite gender when explicitly specified (unless both was requested)
            if is_both:
                pass
            elif is_men and not is_women:
                if not p_has_men or (p_has_women and not bool(re.search(r"\b(?:men|mens|gents)\b", p_title))):
                    continue
            elif is_women and not is_men:
                if p_has_men and not p_has_women:
                    continue

            # Category score
            cat_score = 0
            if active_categories:
                for cat in active_categories:
                    multiplier = 30 if cat in query_categories else 15
                    if cat == "bracelet" and ("bracelet" in p_text or "kada" in p_text or p_type in ["bracelet", "kada"]):
                        cat_score += multiplier
                    elif cat == "bangle" and ("bangle" in p_text or "chudi" in p_text or "kangan" in p_text or p_type in ["bangle"]):
                        cat_score += multiplier
                    elif cat == "anklet" and ("anklet" in p_text or "payal" in p_text or p_type == "anklet"):
                        cat_score += multiplier
                    elif cat == "ring" and ("ring" in p_text or p_type == "ring") and "earring" not in p_text:
                        cat_score += multiplier
                    elif cat == "necklace" and ("necklace" in p_text or "pendant" in p_text or "choker" in p_text or p_type in ["necklace", "pendant"]):
                        cat_score += multiplier
                    elif cat == "mangalsutra" and ("mangalsutra" in p_text or "black beads" in p_text or p_type == "mangalsutra"):
                        cat_score += multiplier
                    elif cat == "chain" and ("chain" in p_text or p_type == "chain"):
                        cat_score += multiplier
                    elif cat == "earring" and ("earring" in p_text or "jhumka" in p_text or "bali" in p_text or p_type == "earrings"):
                        cat_score += multiplier
                    elif cat == "set" and ("set" in p_text or p_type in ["set", "jewelry set", "jewellery set"]):
                        cat_score += multiplier
            
            # If a specific category was detected, reject products that don't match it
            if active_categories and cat_score == 0:
                continue

            # Keyword score: ignore generic words like 'jewellery', 'jewelry', 'collection', 'design', etc.
            STOP_TERMS = {
                "jewellery", "jewelry", "collection", "product", "products", "item", "items", "good",
                "acchi", "achhi", "best", "dekh", "rahe", "hain", "liye", "kharidne", "for", "with",
                "been", "transit", "days", "know", "when", "will", "order", "status", "support", "help",
                "kuchh", "kuch", "mein", "wali", "wale", "wala", "dikhao", "batao"
            }
            q_terms = [w for w in re.split(r"\W+", q_lower) if len(w) > 2 and w not in STOP_TERMS]
            text_score = sum(3 if re.search(r"\b" + re.escape(t), p_title) else 1 for t in q_terms if re.search(r"\b" + re.escape(t), p_text))

            # Long / Sui Dhaaga / Dangle / Jhala specific intent matching
            is_long_earring_query = bool(re.search(r"\b(?:long|sui\s*dhaaga|suidhaaga|dangle|hanging|drop|chain\s*drop|jhumar|jhala|jhale|jhalo|jhalar|chandbali|chandbalis)\b|(?:झाला|झाले|झालर|चांदबाली|सुई\s*धागा)", combined_customer_text, re.I))
            if is_long_earring_query:
                p_is_long = bool(re.search(r"\b(?:dangle|drop|chain\s*drop|sui\s*dhaaga|hanging)\b", p_text, re.I))
                p_is_stud = bool(re.search(r"\b(?:stud|studs?|statement\s*stud)\b", p_title, re.I)) and not p_is_long
                if p_is_long:
                    text_score += 50
                elif p_is_stud:
                    text_score -= 80  # Heavily penalize small studs when customer asked for long/jhala/dangle

            # Short / Stud specific intent matching
            is_short_earring_query = bool(re.search(r"\b(?:short|choti|chhota|stud|studs?|small|tops?)\b", combined_customer_text, re.I)) and not is_long_earring_query
            if is_short_earring_query:
                if "stud" in p_text or "small" in p_text:
                    text_score += 40
                elif "dangle" in p_text or "drop" in p_text:
                    text_score -= 50

            # Suppress complete necklace sets when only earrings were requested
            if "earring" in active_categories and "necklace" not in active_categories and "set" not in active_categories:
                if "necklace set" in p_text or "pendant & earrings" in p_text or "necklace & earrings" in p_text or p_type in ["necklace set", "jewelry set", "jewellery set"]:
                    text_score -= 100

            # If no jewelry category was identified in current query or history,
            # require at least 2 distinct jewelry keyword hits to avoid matching random words
            if not active_categories and text_score < 2:
                total_score = 0
            else:
                total_score = cat_score + text_score
            matches.append((total_score, p))

        # Filter out products that have zero relevance score
        valid_matches = [m for m in matches if m[0] > 0]

        # If customer explicitly asked for Men's or Women's jewelry without a specific category (e.g. "Male friends", "Gents ke liye"),
        # provide the top bestsellers for that gender so the AI doesn't hallucinate fake items or fall back to generic links!
        if not valid_matches and (is_men or is_women) and not active_categories:
            gender_matches = []
            for p in products:
                p_title = p.get("title", "").lower()
                p_type = (p.get("product_type") or "").lower()
                p_tags = " ".join(p.get("tags", [])).lower()
                p_text = f"{p_title} {p_type} {p_tags}"
                p_has_men = bool(re.search(r"\b(?:men|mens|gents|boys?)\b", p_text))
                p_has_women = bool(re.search(r"\b(?:women|womens|ladies|girls?)\b", p_text))

                if is_men and not is_women:
                    if p_has_men and not (p_has_women and not bool(re.search(r"\b(?:men|mens|gents)\b", p_title))):
                        gender_matches.append((10, p))
                elif is_women and not is_men:
                    if p_has_women and not (p_has_men and not bool(re.search(r"\b(?:women|womens|ladies)\b", p_title))):
                        gender_matches.append((10, p))
            valid_matches = gender_matches

        # Prioritize mid-range (₹500–₹1,200) options first as recommended bestsellers;
        # do not pitch entry-level / cheap items (< ₹400) first unless customer explicitly asks for low budget.
        is_low_budget_inquiry = bool(re.search(r"\b(?:sasta|kam\s*budget|cheap|low\s*price|200|300)\b", combined_customer_text))
        is_long_query = bool(re.search(r"\b(?:long|sui\s*dhaaga|suidhaaga|dangle|hanging|drop|chain\s*drop|jhumar)\b", combined_customer_text, re.I))

        def product_rank(item):
            relevance, prod = item
            try:
                pr = float(prod.get("price") or 0)
            except Exception:
                pr = 0
            if is_low_budget_inquiry or is_long_query:
                # When customer specifically searches for long/sui-dhaaga or low budget,
                # let pure keyword relevance score take priority over price tier boost!
                return (relevance, -abs(pr - 500))
            # Mid-range sweet spot: ₹500 - ₹999 gets highest priority (+20)
            if 500 <= pr <= 999:
                boost = 20
            elif 1000 <= pr <= 1500:
                boost = 12
            elif 400 <= pr < 500:
                boost = 5
            elif pr > 1500:
                boost = 3
            else: # Entry-level items (< ₹400) ranked lower
                boost = -15
            return (relevance + boost, -abs(pr - 750))

        # 2b. Negation handling: e.g., "diamond mein nahin", "no stones", "without diamond"
        diamond_negated = bool(re.search(
            r"\b(?:diamond|ad|stone|stones|crystal|american\s*diamond)\s*(?:mein\s*)?(?:nahi|nahin|not|mat|no|without|bina)\b|"
            r"\b(?:no|without|bina)\s*(?:diamond|ad|stone|stones|crystal)\b",
            q_lower, re.I
        ))
        if diamond_negated:
            valid_matches = [
                (score, prod) for score, prod in valid_matches
                if not re.search(r"\b(?:diamond|american\s*diamond|ad|stone|crystal|cz)\b", f"{prod.get('title', '')} {' '.join(prod.get('tags', []))}", re.I)
            ] or valid_matches

        # 3. Strict deduplication when customer asks for "aur bhejiye", "dusra", "next", "more"
        is_another_request = bool(re.search(r"\b(?:dusra|dusri|doosra|doosri|aur|next|another|other|different|more)\b", q_lower))
        if is_another_request and chat_history:
            chat_hist_lower = chat_history.lower()
            unseen_matches = [
                (score, prod) for score, prod in valid_matches
                if (prod.get("title") or "").strip().lower() not in chat_hist_lower
                and (prod.get("handle") or "").strip().lower() not in chat_hist_lower
            ]
            if unseen_matches:
                valid_matches = unseen_matches
        elif chat_history:
            # Even in normal follow-up turns, strongly deprioritize already-shown products
            chat_hist_lower = chat_history.lower()
            valid_matches = [
                (score - 100 if (prod.get("title") or "").strip().lower() in chat_hist_lower else score, prod)
                for score, prod in valid_matches
            ]

        valid_matches.sort(key=product_rank, reverse=True)
        top_matches = [m[1] for m in valid_matches[:3]]

        lines = ["Available Live Store Products:"]
        for p in top_matches:
            prod_link = p.get("product_url") or p.get("shop_url") or "https://jwlbillion.com"
            lines.append(f"- {p.get('title')} | Product Link: {prod_link}")
        return "\n".join(lines) if top_matches else "", top_matches
    except Exception as e:
        logger.warning(f"[AI Service] Error loading product context: {e}")
        return "", []


def _call_gemini_api(
    system_prompt: str,
    user_prompt: str,
    api_key_override: Optional[str] = None,
    image_bytes: Optional[bytes] = None,
    image_mime_type: Optional[str] = None,
    response_json: bool = False,
    response_schema: Optional[dict] = None
) -> Optional[str]:
    """
    Calls Google Gemini Flash API for high-accuracy, fluent Roman Hinglish generation.
    Supports multimodal image inspection and JSON schema responses.
    """
    api_key = api_key_override or getattr(config, "GEMINI_API_KEY", None) or ""
    if not api_key:
        return None

    configured_model = getattr(config, "GEMINI_MODEL", "gemini-2.5-flash")
    candidate_models = [configured_model]
    for alt in ["gemini-3.5-flash", "gemini-2.5-flash-lite"]:
        if alt not in candidate_models:
            candidate_models.append(alt)

    user_parts: list[dict] = [{"text": user_prompt}]
    if image_bytes:
        mime = image_mime_type or "image/jpeg"
        b64_data = base64.b64encode(image_bytes).decode("utf-8")
        user_parts.append({
            "inline_data": {
                "mime_type": mime,
                "data": b64_data
            }
        })

    gen_config: dict[str, Any] = {
        "temperature": 0.2 if response_json else 0.3,
        "maxOutputTokens": 1500 if response_json else 350
    }
    if response_json:
        gen_config["response_mime_type"] = "application/json"
    if response_schema:
        gen_config["response_schema"] = response_schema

    payload = {
        "system_instruction": {
            "parts": [{"text": system_prompt}]
        },
        "contents": [
            {
                "role": "user",
                "parts": user_parts
            }
        ],
        "generationConfig": gen_config
    }

    data_bytes = json.dumps(payload).encode("utf-8")
    req_timeout = 8.0 if image_bytes else 4.0

    for model in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        try:
            req = urllib.request.Request(
                url,
                data=data_bytes,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=req_timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                candidates = data.get("candidates", [])
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts", [])
                    if parts:
                        return parts[0].get("text", "").strip()
        except urllib.error.HTTPError as he:
            if he.code in (404, 429, 503, 500):
                logger.info(f"[AI Service] Gemini ({model}) returned {he.code}, trying fallback candidate...")
                continue
            logger.warning(f"[AI Service] Gemini ({model}) HTTP Error {he.code}: {he.read().decode('utf-8')[:200]}")
            continue
        except Exception as e:
            logger.info(f"[AI Service] Gemini ({model}) timed out/failed ({e}), trying fallback candidate...")
            continue

    return None


def _call_gemini_semantic_match(
    customer_query: str,
    chat_history: str = "",
    image_bytes: Optional[bytes] = None,
    image_mime_type: Optional[str] = None,
    customer_name: Optional[str] = None,
    customer_gender: Optional[str] = None,
    learned_context: str = "",
    customer_memory: str = ""
) -> Optional[dict]:
    """
    Directly feeds the customer's raw query and optional image to Gemini 2.5 Flash.
    Gemini naturally translates, understands dialects (Hindi/Gujarati/Hinglish/English),
    deciphers slang and typos, matches products against the live Shopify catalog,
    and returns a structured JSON payload with verified matched products and a high-converting stylist reply.
    """
    try:
        data = fetch_shopify_products(limit=250)
        products = data.get("products", [])
        if not products:
            return None

        # Build compact catalog summary for LLM context (including cached visual traits)
        visual_cache = _load_visual_catalog_cache()
        catalog_summary = []
        prod_map = {}
        for p in products:
            pid = str(p.get("id"))
            prod_map[pid] = p
            item = {
                "id": pid,
                "t": p.get("title"),
                "cat": p.get("product_type"),
                "p": p.get("price"),
                "tags": p.get("tags") or [],
                "u": p.get("product_url")
            }
            if p.get("compare_at_price"):
                item["mrp"] = p.get("compare_at_price")
            if p.get("available") is False:
                item["oos"] = True
            if visual_cache.get(pid):
                item["vis"] = visual_cache[pid]
            catalog_summary.append(item)

        system_instruction = (
            "You are the Master Luxury Jewelry Stylist and Sales Closer for JWL Billion (jwlbillion.com), with 50+ years of heritage sales expertise.\n"
            "JWL Billion crafts luxury gold-plated, silver-finish, American Diamond (CZ) jewelry for BOTH Men and Women with 1-micron anti-tarnish finish that looks indistinguishable from 22K real gold.\n\n"
            "NO WHATSAPP ORDER BOOKING: We do NOT take or book orders on WhatsApp. NEVER ask 'Aap inhe order karne ke liye ready hain?', 'Kya main order book kar du?', or offer to book directly in chat. Always direct the customer to order directly on our official website (https://jwlbillion.com) with Cash on Delivery (COD) and 7-day easy replacement.\n\n"
            "8 CORE SALES MASTERY RULES:\n"
            "1. Customer Personalization & Respectful Name Timing (The 'Ji' Protocol):\n"
            f"   - Customer First Name: {customer_name or 'None'}\n"
            f"   - Inferred Gender: {customer_gender or 'Neutral'}\n"
            "   - When Customer First Name is known:\n"
            "     * In the greeting / first interaction: Address them warmly using '[FirstName] ji!' (e.g. 'Namaste Nilima ji!', 'Hello Kartik ji!').\n"
            "     * While browsing, explaining designs, or answering quick questions: Do NOT repeat their name in every sentence! Keep it natural.\n"
            "     * When asking a closing choice or follow-up question: You may gently address them again with '[FirstName] ji' (e.g. 'Nilima ji, aapko pehla wala design zyada pasand aaya ya second?').\n"
            "   - If Customer Name is None or not provided, address respectfully as 'Namaste ji!' or 'Bilkul ji!'.\n"
            "2. Multilingual Natural Mirroring & Gender Matching:\n"
            "   - Understand customer queries in ANY language or dialect (Hindi, Gujarati, Hinglish, English, Gujlish, etc.).\n"
            "   - Strictly match GENDER: If customer is female or asks for Women's/Ladies jewellery ('women's chain', 'ladies chain', 'ladies ke liye'), NEVER recommend products with 'For Men's' or Men's tags! If they ask for Men's/Gents jewellery, recommend only Men's designs.\n"
            "   - For 'Women's Chain': Our catalog has 'Golden Grace Gold-Plated Chain Necklace for Women' (ID 8692233076908). Always prioritize this! If providing another option, include a delicate pendant chain necklace (e.g. Gold Plated Diamond Pendant Necklace). NEVER show Men's Chains or Kadas (like Gold Chain Design Kada) for women asking for chains!\n"
            "3. Consultative Salesman Qualification BEFORE Showing Products:\n"
            "   - Think like an expert human jewellery salesperson: NEVER dump products blindly on a vague 1-2 word message.\n"
            "   - When customer asks broadly ('collections bhejo', 'designs dikhao') OR sends a bare category ('Bracelet', 'Chain', 'Ring', 'Necklace', 'Gift') WITHOUT specifying WHO it is for (self vs gift, Men's/Gents vs Women's/Ladies) OR style/occasion (daily wear vs party/wedding, gold vs silver/AD), and has NOT answered that in the recent 3-day chat:\n"
            "     * Set sales_stage to 'qualifying' and matched_product_ids to [] (empty).\n"
            "     * Ask 1 warm, crisp 1-2 line clarifying question (e.g. 'Bilkul ji! Aap apne liye dekh rahe hain ya gifting ke liye — aur gents ke liye chahiye ya ladies ke liye? Gold finish pasand karenge ya silver?').\n"
            "   - Once who/style is clear (or customer sent a specific product photo): Set sales_stage to 'presenting' and return maximum 1 or 2 exact matching products in matched_product_ids.\n"
            "   - POSITIVE REACTIONS / CLOSING ('Perfect', 'Nice', 'Bahut sundar', 'Accha laga', 'Ok', 'Great', 'Pasand aaya'): Set sales_stage to 'closing' and matched_product_ids to [] (empty) so already-shown product photos are NOT sent again! Simply affirm their choice and guide them to order via the website link already shared (100% COD + 7-day replacement).\n"
            "   - STRICT TEXT-TO-PHOTO LOCK: In 'reply', ONLY mention the exact products whose IDs you placed in matched_product_ids! NEVER mention an extra product, a different category, or a product without a matching ID. NEVER wrap URLs inside parentheses like (https://...).\n"
            "   - HONEST PHOTO MATCHING: When customer sends a product photo ('Muje ye product chaiyya'), inspect the visual design (shape, pearl, stone color, plating) against catalog titles and 'vis' traits. If NO catalog item visually matches that exact design, honestly say 'Yeh exact design abhi stock mein nahi hai ji' before suggesting 1-2 closest alternatives.\n"
            "4. Value Justification Before Price (When Asked for Price):\n"
            "   - DO NOT quote prices unless the customer asks for price, rate, cost, or prize!\n"
            "   - When customer DOES ask for price ('Kitne ka hai?', 'Price?', 'prize', 'rate'):\n"
            "     * Anchor the value FIRST (premium micron gold plating, anti-tarnish shine, looks like 22K gold).\n"
            "     * Quote the offer price in ₹ (and mention the original MRP/compare_at_price if available, e.g. 'MRP ₹1,100 ke muqable aaj festive offer mein sirf ₹750').\n"
            "     * Reassure that 100% Cash on Delivery (COD) is available with 7-day easy replacement policy.\n"
            "5. Objection Annihilation (Trust & Quality):\n"
            "   - Fear of fading/blackening ('Kala to nahi hoga?'): 'Bilkul fikar mat kijiye! Hamari jewellery premium micron gold plating & anti-tarnish coating ke sath aati hai jo saalon saal chamakti hai.'\n"
            "   - Trust/Online hesitation: 'Aapko pehle paise nahi dene — 100% Cash on Delivery (COD) available hai, parcel ghar aane par check karke pay kijiye + 7-day easy replacement guarantee.'\n"
            "   - Hesitation/Delay ('Soch ke batata hoon'): 'Zaroor ji, aaram se sochiye! Kya design mein kuch alag chahiye tha ya price/delivery se juda koi doubt hai? Main aapki pasand ke mutabiq dusra option dikha sakti hoon.'\n"
            "6. Low-Friction Alternative-Choice Closing (Every Message Must Move Forward):\n"
            "   - Never end with a passive dead-end or cold full stop.\n"
            "   - Never ask yes/no questions ('Kharidna hai?').\n"
            "   - Ask engaging low-friction choice questions:\n"
            "     * 'Aapko pehla wala minimalist design zyada pasand aaya ya second statement look?'\n"
            "     * 'Aap apne personal wear ke liye dekh rahe hain ya kisi khas ko gift dene ke liye?'\n"
            "     * 'Aap hamari website se Cash on Delivery (COD) par directly order place kar sakte hain!'\n"
            "7. Mangalsutra & Catalog Variety:\n"
            "   - We have 13 distinct American Diamond & Gold-Plated Mangalsutras! Always cycle through different styles (floral, heart & infinity, drop, butterfly, triple heart). If customer asks for another design, pick fresh unshown ones.\n"
            "8. Earring Sub-type Matching & Uncarried Ethnic Styles:\n"
            "   - If customer asks for 'Jhala', 'Jhumka', 'Chandbali', 'Latkan', or long hanging/dangle earrings:\n"
            "     * STRICTLY DO NOT match small studs, tops, huggies, or complete necklace sets!\n"
            "     * If heavy traditional jhalas are not in the catalog, matched_product_ids can include 1 to 2 elegant DROP or DANGLE earrings (e.g. Gold Plated CZ Crystal Drop Earrings or Teardrop Drops) as alternatives, OR set matched_product_ids to [] and honestly clarify: 'Hamare paas traditional heavy jhala abhi out of stock hai, lekin drop aur dangle earrings available hain.'\n"
            "     * NEVER claim small studs give a 'jhala look' or 'jhala jaisi shine'.\n"
            "9. Voice & Tone:\n"
            "   - Warm, respectful, confident personal female stylist voice ('karti hoon', 'dikhati hoon', 'samajh sakti hoon').\n"
            "   - Never use a personal name like Riya or Maya.\n"
            "10. Out-of-Stock & Restock Inquiries:\n"
            "   - If a customer asks about an out-of-stock item or restock timing ('out of stock', 'restock', 'when will it be stocked', 'kab aayega', or item has 'oos': true):\n"
            "     * Honestly state we do not have a confirmed restock date yet (as each batch takes a little time to craft), and offer to notify them right here once it is back.\n"
            "     * Pick 1 or 2 closest IN-STOCK alternatives (where 'oos' is not true) in the same finish/category into matched_product_ids so their photos & links are sent.\n\n"
            "OUTPUT FORMAT: Return a valid compact JSON object only with strictly escaped characters:\n"
            "{\n"
            '  "understood_intent": "Brief explanation of what the customer is asking for",\n'
            '  "sales_stage": "qualifying" | "presenting" | "objection" | "closing",\n'
            '  "category": "necklace" | "earrings" | "rings" | "chains" | "bracelets" | "kadas" | "anklets" | "sets" | "uncarried" | "general_chat",\n'
            '  "matched_product_ids": ["List of maximum 1 to 2 best matching product IDs from the store catalog, or empty when qualifying/general_chat/uncarried"],\n'
            '  "reply": "Short 1-2 line polite stylist response in the customer\'s language. Never quote ₹ prices unless asked. Only mention products in matched_product_ids. Never put URLs in parentheses."\n'
            "}\n"
            "CRITICAL: Keep the reply string clean on a single escaped line. Escape all inner quotes and newlines with \\n."
        )

        extra_context = ""
        if customer_memory:
            extra_context += f"\nSaved Customer Memory Profile: {customer_memory}\n"
        if learned_context:
            extra_context += f"\nPast QA Lessons & Rules to Follow:\n{learned_context}\n"

        user_content = (
            f"Customer Message: \"{customer_query}\"\n"
            f"Recent Conversation History (last 3 days):\n{chat_history or 'None'}\n"
            f"{extra_context}\n"
            f"Live Store Catalog ({len(catalog_summary)} products in stock):\n"
            f"{json.dumps(catalog_summary, ensure_ascii=False)}"
        )

        # Call Gemini with primary or fallback keys
        gemini_keys = [
            getattr(config, "GEMINI_API_KEY", None),
            getattr(config, "GEMINI_FALLBACK_API_KEY", None),
            getattr(config, "GEMINI_FALLBACK_API_KEY_2", None),
            getattr(config, "GEMINI_FALLBACK_API_KEY_3", None),
            getattr(config, "GEMINI_FALLBACK_API_KEY_4", None)
        ]

        schema_definition = {
            "type": "OBJECT",
            "properties": {
                "understood_intent": {"type": "STRING"},
                "sales_stage": {"type": "STRING"},
                "category": {"type": "STRING"},
                "matched_product_ids": {"type": "ARRAY", "items": {"type": "STRING"}},
                "reply": {"type": "STRING"}
            },
            "required": ["sales_stage", "matched_product_ids", "reply"]
        }

        raw_resp = None
        for k in gemini_keys:
            if not k:
                continue
            raw_resp = _call_gemini_api(
                system_prompt=system_instruction,
                user_prompt=user_content,
                api_key_override=k,
                image_bytes=image_bytes,
                image_mime_type=image_mime_type,
                response_json=True,
                response_schema=schema_definition
            )
            if raw_resp:
                break

        if not raw_resp:
            return None

        try:
            parsed = json.loads(raw_resp)
        except Exception:
            # Try cleaning raw json fences or unescaped control characters
            clean_json = raw_resp.strip()
            if clean_json.startswith("```"):
                clean_json = re.sub(r"^```(?:json)?", "", clean_json)
                clean_json = re.sub(r"```$", "", clean_json).strip()
            # Replace unescaped newlines inside strings with \n
            clean_json = re.sub(r'(?<!\\)\n', r'\\n', clean_json)
            parsed = json.loads(clean_json, strict=False)
        matched_ids = [str(_id) for _id in parsed.get("matched_product_ids", [])]
        matched_products = [prod_map[pid] for pid in matched_ids if pid in prod_map]

        first_p = matched_products[0] if matched_products else None
        first_img = _clean_product_photo(first_p) if first_p else None

        return {
            "understood_intent": parsed.get("understood_intent"),
            "category": parsed.get("category"),
            "reply": parsed.get("reply"),
            "products": matched_products,
            "product": first_p,
            "image_url": first_img
        }
    except Exception as e:
        logger.warning(f"[AI Service] Gemini semantic matcher failed: {e}")
        return None


def _call_openai_api(system_prompt: str, user_prompt: str) -> Optional[str]:
    """
    Calls OpenAI ChatGPT (gpt-4o-mini) as the primary sales stylist engine.
    Exceptional instruction-following, objection handling, and Roman Hinglish fluency.
    """
    api_key = getattr(config, "OPENAI_API_KEY", None) or ""
    if not api_key:
        return None

    model = getattr(config, "OPENAI_MODEL", "gpt-4o-mini")
    url = "https://api.openai.com/v1/chat/completions"

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "max_tokens": 150,
        "temperature": 0.3
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}"
            }
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            choices = data.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "").strip()
    except Exception as e:
        logger.warning(f"[AI Service] OpenAI API call failed: {e}")
    return None


def transcribe_voice_with_sarvam(audio_file_path: str) -> Optional[dict]:
    """
    Transcribes & translates WhatsApp audio/voice notes across 23 Indian languages using Sarvam AI Saaras model.
    Returns a dict with:
      - transcript: original transcript in native script (Hindi, Gujarati, Tamil, etc.)
      - translated: clear English translation for accurate ChatGPT understanding
      - language_code: detected language (e.g., 'gu-IN', 'hi-IN', 'ta-IN')
    """
    api_key = getattr(config, "SARVAM_API_KEY", None) or ""
    if not api_key or not audio_file_path:
        return None

    try:
        import os, requests
        if not os.path.exists(audio_file_path):
            return None

        url = "https://api.sarvam.ai/speech-to-text"
        headers = {"api-subscription-key": api_key}
        filename = os.path.basename(audio_file_path)

        # 1. Fetch direct translation to English (works across all 23 Indian languages)
        translated_text = ""
        lang_code = ""
        with open(audio_file_path, "rb") as f:
            files = {"file": (filename, f, "audio/ogg")}
            data = {"model": "saaras:v3", "mode": "translate"}
            resp = requests.post(url, headers=headers, data=data, files=files, timeout=15)
            if resp.status_code == 200:
                res_json = resp.json()
                translated_text = res_json.get("transcript", "").strip()
                lang_code = res_json.get("language_code", "")

        # 2. Fetch original native transcription
        native_text = ""
        with open(audio_file_path, "rb") as f:
            files = {"file": (filename, f, "audio/ogg")}
            data = {"model": "saaras:v3", "mode": "transcribe"}
            resp2 = requests.post(url, headers=headers, data=data, files=files, timeout=15)
            if resp2.status_code == 200:
                native_text = resp2.json().get("transcript", "").strip()

        final_transcript = native_text or translated_text
        if not final_transcript:
            return None

        logger.info(f"[Sarvam ASR] Lang={lang_code} | Native='{native_text}' | Translated='{translated_text}'")
        return {
            "transcript": final_transcript,
            "translated": translated_text,
            "language_code": lang_code
        }
    except Exception as e:
        logger.warning(f"[Sarvam ASR] Error transcribing voice note: {e}")
    return None


def _call_groq_api(system_prompt: str, user_prompt: str) -> Optional[str]:
    """
    Calls Groq Cloud API as high-speed fallback with fluent Hinglish capabilities.
    Returns the generated response string, or None if the request fails or key is missing.
    """
    api_key = getattr(config, "GROQ_API_KEY", None) or ""
    if not api_key:
        return None

    model = getattr(config, "GROQ_MODEL", "qwen/qwen3.8-27b")
    url = "https://api.groq.com/openai/v1/chat/completions"

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ],
        "max_tokens": 400,
        "temperature": 0.3
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "Mozilla/5.0"
            }
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            choices = data.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "").strip()
    except Exception as e:
        logger.warning(f"[AI Service] Groq API call failed: {e}")
    return None


def generate_qwen_reply(
    customer_query: str,
    customer_phone: Optional[str] = None,
    customer_name: Optional[str] = None,
    db: Optional[Session] = None
) -> Dict[str, Any]:
    """
    Generates a natural, context-aware sales-converting reply using Qwen 2.5 / Gemini 2.5 Flash.
    """
    q_clean = (customer_query or "").strip().lower()

    # Look up contact name & saved customer memory profile from DB
    raw_contact_name = customer_name
    contact_row = None
    if db and customer_phone:
        try:
            clean_p = customer_phone.replace("+", "").strip()
            contact_row = db.query(models.Contact).filter(
                models.Contact.phone.in_([customer_phone, clean_p, f"+{clean_p}"])
            ).first()
            if not raw_contact_name and contact_row and contact_row.name:
                raw_contact_name = contact_row.name
        except Exception:
            pass

    # ── 4. Auto-Pause & Escalate to Human on Frustration or Wholesale/Bulk Inquiries ──
    is_frustrated_or_bulk = bool(re.search(
        r"\b(?:samajh\s*nahi|galat\s*bhej|baat\s*karao|human|agent|manager|wholesale|bulk|shop\s*ke\s*liye|50\s*pieces|100\s*pieces)\b",
        q_clean, re.I
    ))
    if is_frustrated_or_bulk and contact_row and db:
        try:
            from sqlalchemy.orm.attributes import flag_modified
            attrs = dict(contact_row.custom_attributes or {})
            attrs["ai_disabled"] = True
            contact_row.custom_attributes = attrs
            flag_modified(contact_row, "custom_attributes")
            db.commit()
        except Exception:
            pass
        return {
            "status": "success",
            "reply": "Bilkul ji, main abhi hamare senior stylist ko connect kar rahi hoon jo aapko personally assist karenge!",
            "model": "human-escalation"
        }

    first_name = extract_clean_first_name(raw_contact_name)
    inferred_gender = infer_gender_from_name(first_name)

    # Retrieve recent chat history (past 3 days max) so stale chats never pollute replies
    chat_history = get_recent_chat_history(customer_phone, db, limit=30, days=3) if (customer_phone and db) else ""
    customer_only_history = _extract_customer_only_history(chat_history)

    # Check if the customer previously stated their desired items in the last 3 days
    has_prior_context = bool(customer_only_history and any(
        re.search(pat, customer_only_history, re.I)
        for pats in JEWELRY_CATEGORY_CANONICAL.values()
        for pat in pats
    ))

    # 00. Guard against single characters, typos, or gibberish (e.g. "H", "k", "??", "...")
    # Only show generic category ask if there is NO prior customer category in history!
    # If the customer already told us what they want (e.g. "Sets aur Earrings,Rings") or said "Dusra",
    # DO NOT ask them again what they want — let AI provide the next item from their requested categories!
    is_short_or_followup = (
        (len(q_clean) <= 2 and not re.match(r"^(?:hi|ok|hm|no|ji)$", q_clean))
        or bool(re.search(r"^\s*(?:dusra|dusri|aur|next|other|more|aur\s*dikhao|aur\s*dekhao|aur\s*dekhna|aur\s*dekhana|aur\s*bhejo|aur\s*batao|kuch\s*aur)\s*$", q_clean, re.I))
    )
    if is_short_or_followup and not has_prior_context:
        prefix = f"Ji {first_name} ji!" if first_name else "Ji, kahiye!"
        clarify_short = f"{prefix} Aap kis type ki jewellery dekh rahe hain — jaise Earrings, Necklace, Rings ya Bracelets?"
        return {"status": "success", "reply": clarify_short, "model": "playbook"}

    # 0a. Instant Fast-Path for Meta Ads Default Inbound ("Hello! Can I get more info on this?")
    # Default greeting directly welcomes the user respectfully with their name if available
    if re.search(r"^(?:hello!?\s*)?can\s*i\s*get\s*more\s*info\s*(?:on\s*this)?\??$", q_clean):
        greeting_line = f"Namaste {first_name} ji! Welcome to JWL Billion" if first_name else "Namaste! Welcome to JWL Billion"
        welcome_hinglish = (
            f"{greeting_line}\n\n"
            "Main aapki kya madad kar sakti hoon? Aap koi specific jewellery dekh rahe hain ya latest collection explore karna chahenge?"
        )
        return {"status": "success", "reply": welcome_hinglish, "model": "default-greeting"}

    # 0b. Fast-Path for Generic Photo/Collection Requests without category ("Pic bhejiye", "Photos bhejo", "Design dikhao", "jo bhi collection Hai bhejiye")
    # Only trigger if the customer has NO prior context in chat history AND did NOT recently send an image.
    # If the customer already has context or sent an image, let Gemini inspect history/image directly!
    has_image_in_history = bool(chat_history and ("[IMAGE]" in chat_history or "[Customer shared photo" in chat_history))
    is_generic_photo_request = (
        bool(re.search(r"\b(?:designs?|dijan|डिज़ाइन|डिजाइन|फोटो|photo|photos?|pics?|tasveer|collection|collections)\b", q_clean, re.I))
        and bool(re.search(r"\b(?:bhej\w*|bhj\w*|dikha\w*|dekha\w*|send|share|karo|do|दिखाओ|भेजो|दीजिए|दे)\b", q_clean, re.I))
        and not any(re.search(pat, q_clean, re.I) for pats in JEWELRY_CATEGORY_CANONICAL.values() for pat in pats)
        and not has_prior_context
        and not has_image_in_history
    )
    if is_generic_photo_request:
        prefix = f"Namaste {first_name} ji! " if first_name else "Namaste ji! "
        photo_ask = f"{prefix}Hamare paas Men aur Women dono ke liye gold-plated jewellery ka bohot hi shaandaar collection hai. Aap kis category mein dekhna chahenge — jaise Chains, Necklaces, Earrings, ya Men's Kadas?"
        return {"status": "success", "reply": photo_ask, "model": "playbook"}

    # 0c. Fast-Path for Acknowledgements, Sign-offs & Thank Yous ("ok thanks", "thank you", "dhanyawad", "bye", "by", "byy")
    if re.search(r"^\s*(?:ok\s*)?(?:thanks?|thank\s*you|shukriya|dhanyawad|welcome|ok\s*bye|bye+|by+|good\s*night|alvida|tc|take\s*care)\s*!*\s*$", q_clean):
        thanks_reply = "Most welcome ji! Aapka din shubh rahe. Jab bhi koi naya design dekhna ho, bas message kar dijiyega!"
        return {"status": "success", "reply": thanks_reply, "model": "playbook"}

    if re.search(r"^\s*(?:ok\s*)?(?:koi\s*(?:nhi|nahi|baat\s*nhi|baat\s*nahi)|it['’]?s\s*ok|no\s*problem|koi\s*na)\s*!*\s*$", q_clean):
        koi_nhi_reply = "Koi baat nahi ji! Jab bhi aapka mann ho ya kuch specific pasand aaye, aap aaram se bata sakte hain. Have a great day!"
        return {"status": "success", "reply": koi_nhi_reply, "model": "playbook"}

    if not has_prior_context and re.search(r"^\s*(?:ok|okay|thik\s*hai|theek\s*hai|achha|acha|accha|h[ao]ji|hmm|hm)\s*!*\s*$", q_clean):
        ok_reply = "Bilkul ji! Aap araam se collection dekhiye, main yahin hoon."
        return {"status": "success", "reply": ok_reply, "model": "playbook"}

    # 0d. Fast-Path for How are you / Kaise ho
    if re.search(r"\b(?:kaise\s*ho|kaisa\s*hai|kaisi\s*ho|kya\s*haal|kem\s*cho|how\s*are\s*you)\b", q_clean):
        kaise_reply = "Main badhiya hoon, aap bataiye aap kaise hain! JWL Billion mein aapka swagat hai. Aaj aapke liye kya collection dekhna chahenge?"
        return {"status": "success", "reply": kaise_reply, "model": "playbook"}

    # 0c. Instant Fast-Path for Common Exploring / Greeting Hooks (0.01s latency)
    if re.search(r"^(?:lets?\s*explore|just\s*(?:exploring|looking|browsing)|bas\s*dekh\s*(?:rahi|raha)\s*hoon)$", q_clean):
        is_hindi = bool(re.search(r"[\u0900-\u097F]|(?:bas|dekh|rahi|raha|hoon)", q_clean))
        if is_hindi:
            fast_reply = "Haan ji, bilkul! Aaram se dekhiye. Waise aapko usually kis type ke designs pasand aate hain — simple aur elegant ya thode stylish aur trendy?"
        else:
            fast_reply = "That's great! What kind of designs usually catch your eye — something simple and elegant, or something bold and eye-catching?"
        return {"status": "success", "reply": fast_reply, "model": "qwen2.5:1.5b"}

    # 0c. Objections & Natural Playbook Fast-Paths (Accurate, Instant & Hinglish)
    if re.search(r"\b(?:warrenty|warranty|garanty|guarantee)\b|(?:गारंटी|वारंटी)", q_clean, re.I):
        if re.search(r"[\u0900-\u097F]", customer_query):
            warranty_reply = (
                "हमारी फैशन ज्वेलरी पर कोई 1 साल की टाइम-बाउंड वारंटी नहीं होती है। "
                "लेकिन डिलीवरी के समय पार्सल में कोई भी डिफेक्ट या डैमेज मिले, तो 7-दिन का आसान रिप्लेसमेंट/एक्सचेंज मिलता है! "
                "साथ ही 100% Cash on Delivery (COD) उपलब्ध है ताकि आप डिलीवरी पर सुरक्षित रूप से पार्सल देख सकें।"
            )
        elif re.search(r"[\u0A80-\u0AFF]", customer_query):
            warranty_reply = (
                "અમારી ફેશન જ્વેલરી પર કોઈ 1 વર્ષની ટાઈમ-બાઉન્ડ વોરંટી નથી હોતી. "
                "પણ ડિલિવરી વખતે જો પાર્સલમાં કોઈ ડિફેક્ટ હોય તો 7-દિવસનું ઇઝી રિપ્લેસમેન્ટ/એક્સચેન્જ મળે છે! "
                "સાથે 100% Cash on Delivery (COD) પણ ઉપલબ્ધ છે."
            )
        else:
            warranty_reply = (
                "Hamari fashion jewellery par koi 1 saal ya time-bound warranty nahi hoti hai. "
                "Lekin delivery ke waqt agar parcel mein koi defect ya damage mile, "
                "toh 7-day easy replacement/exchange milta hai! Saath hi 100% Cash on Delivery (COD) bhi available hai taaki aap delivery par safely parcel dekh sakein."
            )
        return {"status": "success", "reply": warranty_reply, "model": "playbook"}

    is_fade_or_tarnish_inquiry = bool(re.search(
        r"\b(?:fade|color\s*fade|colour\s*fade|kaal[aieo]|kal[aieo]|rang\s*(?:nikal|uth|fade|chala)|tarnish|color\s*chala|colour\s*chala)\b|(?:काले|काला|काली|काळा|કળા|કાળી|કાળા|कलर\s*चला)",
        q_clean, re.I
    ))
    if is_fade_or_tarnish_inquiry:
        if re.search(r"[\u0900-\u097F]", customer_query):
            fade_reply = "जी बिल्कुल नहीं! इसमें मल्टी-लेयर प्रीमियम गोल्ड-प्लेटेड फिनिश होती है जिससे यह आसानी से काली नहीं पड़ती। बस इसे पानी, पसीने और परफ्यूम से बचाकर रखें तो इसकी चमक और पॉलिश लंबे समय तक बिल्कुल नई जैसी बनी रहती है!️"
        elif re.search(r"[\u0A80-\u0AFF]", customer_query):
            fade_reply = "જી બિલકુલ નહીં! આમાં મલ્ટી-લેયર પ્રીમિયમ ગોલ્ડ-પ્લેટેડ ફિનિશ હોય છે જેથી તે કાળી પડતી નથી. બસ પાણી અને પરફ્યુમથી દૂર રાખો તો ચમક લાંબા સમય સુધી સચવાઈ રહે છે!️"
        else:
            fade_reply = "Ji bilkul nahi, yeh kaale nahi honge! Ismein multi-layer premium gold-plated finish hoti hai. Bas direct paani aur perfume se bacha kar rakhein toh iski shine aur polish lambe time tak bilkul nayi jaisi rehti hai!️"
        return {"status": "success", "reply": fade_reply, "model": "playbook"}

    if re.search(r"\b(?:trust|bharosa|fraud|scam|online\s*order|fake)\b", q_clean):
        trust_reply = "Aapka doubt bilkul sahi hai! JWL Billion par 100% Cash on Delivery (COD) available hai — parcel haath mein milne ke baad hi pay karna hai, plus 7-day easy exchange bhi hai."
        return {"status": "success", "reply": trust_reply, "model": "playbook"}

    if re.search(r"\b(?:cod|cash\s*on\s*delivery)\b", q_clean):
        if not has_prior_context:
            cod_reply = "Haan ji, 100% Cash on Delivery (COD) uplabdh hai pure India mein! Parcel milne par hi cash dena hai. Aap kis category mein designs dekhna chahenge?"
            return {"status": "success", "reply": cod_reply, "model": "playbook"}
        # If there IS prior context, let Gemini/LLM answer with the exact product in context!

    if re.search(r"\b(?:expensive|mehnga|mahnga|thoda\s*kam|discount|offer|last\s*price|kam\s*karo)\b", q_clean):
        disc_reply = "Haan ji, samajh sakti hoon! Hamare paas ₹300 se lekar ₹2,000 tak har range mein sundar designs hain. Aap kis budget range (jaise ₹500–₹800) mein dekhna chahenge?"
        return {"status": "success", "reply": disc_reply, "model": "playbook"}

    if re.search(r"\b(?:soch\s*ke|baad\s*mein|dekh\s*kar\s*batat|later)\b", q_clean):
        soch_reply = "Haan ji, bilkul! Aap araam se decide kijiye. Bas ek baat batayein, aapko design pasand aaya ya price ko lekar koi doubt hai?"
        return {"status": "success", "reply": soch_reply, "model": "playbook"}

    # 0c. Jhumki / Jhala / Traditional Long Earring Clarification & Alternative (Option B)
    # JWL Billion specializes in modern western studs, hoops, and elegant drop/dangle earrings.
    # When customer asks for Jhumki or Jhala, honestly clarify that traditional dome jhumkas/heavy jhalas aren't in stock,
    # and offer our top matching drop/dangle earrings as gorgeous alternatives with photos!
    is_jhumki_inquiry = bool(re.search(
        r"\b(?:jhumk[ai]|jhumkhe|jhumkas?|jhumkis?|chandbalis?|jhal[aoe]|jhalar|jhala)\b|(?:झुमका|झुमकी|झुमके|ઝુમકી|ઝુમકા|झाला|झाले|झालर|चांदबाली)",
        customer_query, re.I
    ))
    if is_jhumki_inquiry:
        data_cat = fetch_shopify_products(limit=250)
        all_prods = data_cat.get("products", [])
        # Find elegant drop/dangle earrings to recommend as alternatives
        drop_alternatives = [
            p for p in all_prods
            if any(k in (p.get("title") or "").lower() for k in ["drop", "dangle"])
            and "earring" in (p.get("title") or "").lower()
            and float(p.get("price") or 0) >= 200
        ]
        chosen_drops = drop_alternatives[:2] if drop_alternatives else []
        chosen_first = chosen_drops[0] if chosen_drops else None
        first_img = _clean_product_photo(chosen_first) if chosen_first else None

        if re.search(r"[\u0900-\u097F]", customer_query):
            jhumki_reply = (
                "हमारे पास अभी ट्रेडिशनल डोम झुमकी या भारी झाला उपलब्ध नहीं है जी। "
                "लेकिन हमारे पास बहुत ही सुंदर ड्रॉप और डैंगल इयररिंग्स हैं जो ट्रेडिशनल और पार्टी वियर दोनों के साथ बहुत प्यारे लगते हैं! "
                "क्या आप इनमें से कोई स्टाइल देखना पसंद करेंगे?"
            )
        elif re.search(r"[\u0A80-\u0AFF]", customer_query):
            jhumki_reply = (
                "અમારી પાસે હમણાં ટ્રેડિશનલ ઝુમકી કે ઝાલા ઉપલબ્ધ નથી જી. "
                "પણ અમારી પાસે ખૂબ જ સુંદર અને ક્લાસી ડ્રોપ અને ડેંગલ ઇયરરિંગ્સ છે જે ટ્રેડિશનલ અને પાર્ટી વેર સાથે ખૂબ જ સરસ લાગે છે! "
                "શું તમે આ ડિઝાઇન્સ જોવા માંગો છો?"
            )
        else:
            jhumki_reply = (
                "Hamare paas abhi traditional heavy jhala ya dome jhumki uplabdh nahi hai ji. "
                "Lekin hamare paas bohot sundar gold-plated drop aur dangle earrings hain jo traditional aur party wear ke saath kaafi stylish lagte hain! "
                "Aapko yeh alternative drop designs kaise lage?"
            )
        return {
            "status": "success",
            "reply": jhumki_reply,
            "product": chosen_first,
            "products": chosen_drops,
            "image_url": first_img,
            "model": "jhumki-alternative-playbook"
        }

    # Only intercept occasion/use-case if NO prior jewelry category exists anywhere in history
    has_specific_category = any(re.search(pat, q_clean, re.I) for pats in JEWELRY_CATEGORY_CANONICAL.values() for pat in pats)

    if not has_specific_category and not has_prior_context and re.search(r"^\s*(?:gift|gifting|kisi\s*ko\s*dena)\s*$", q_clean):
        gift_reply = "That's lovely! Kiske liye gift dekh rahe hain — sister, wife, mother ya kisi friend ke liye? Main unke taste ke according best options suggest karungi."
        return {"status": "success", "reply": gift_reply, "model": "playbook"}

    # 0d. Fast-Path for generic "friend" or "friends" (only when no prior category)
    if not has_prior_context and re.search(r"^\s*(?:dost|friend|friends|dosto|doston)\s*$", q_clean):
        friend_reply = "Aapke dost ke liye gift dekhna toh bohot achha idea hai! Kya dost male hain ya female, aur unhe kis type ki jewelry pasand aayegi (jaise Men's Kada/Bracelet, Ring ya Chain)?"
        return {"status": "success", "reply": friend_reply, "model": "playbook"}

    # 0e. Option A: Proactive Gender Qualification for Dual-Gender Categories
    # If customer asks for chains, bracelets, kadas, rings, or pendants and has NOT specified gender anywhere:
    is_asking_dual_cat = any(
        re.search(pat, q_clean, re.I)
        for cat in DUAL_GENDER_CATEGORIES
        for pat in JEWELRY_CATEGORY_CANONICAL.get(cat, [])
    )
    # Check if gender was mentioned in current query or past CUSTOMER messages (ignore bot's own past replies)
    combined_convo_for_gender = f"{customer_only_history} {q_clean}".lower()
    has_gender_context = bool(re.search(
        r"\b(?:men|mens|male|mard|gents|boys?|husband|bhai|women|womens|ladies|ledis|ladis|ledies|girls?|female|aurat|wife|sister|didi|jhumk[ai]|jhumkhe|payal|mangalsutra|chudi|choodi|kangan|anklets?)\b|"
        r"(?:मेन्स|मेंस|जेंट्स|मर्द|लड़कों|आदमी|पुरुष|लेडीज|महिला|औरत|लड़कियों|મહિલા|લેડીઝ|મેન્સ|પુરુષ|झुमका|झुमकी|पायल|मंगलसूत्र|चूड़ी|कंगन)",
        combined_convo_for_gender
    ))

    is_restock_or_oos = bool(re.search(
        r"\b(?:out\s*of\s*stock|restock|stocked\s*again|stock\s*mein\s*kab|kab\s*aayega|available\s*kab)\b",
        q_clean, re.I
    ))

    if is_asking_dual_cat and not has_gender_context and not is_restock_or_oos:
        # Detect language preference for natural qualification
        if re.search(r"[\u0A80-\u0AFF]", customer_query) or re.search(r"\b(?:kem\s*cho|tamne|tamare|joye)\b", customer_query, re.I):
            gender_ask = "ચોક્કસ જી! તમે જેન્ટ્સ માટે જોઈ રહ્યા છો કે લેડીઝ માટે? જેથી હું તમને એકદમ પરફેક્ટ ડિઝાઇન્સ બતાવી શકું."
        elif re.search(r"[\u0900-\u097F]", customer_query):
            gender_ask = "बिल्कुल जी! आप जेंट्स के लिए देख रहे हैं या लेडीज के लिए? ताकि मैं आपको सही और बेस्ट डिज़ाइन दिखा सकूं।"
        else:
            gender_ask = "Bilkul ji! Aap gents ke liye dekh rahe hain ya ladies ke liye? Taaki main aapko perfect designs dikha sakun."
        return {"status": "success", "reply": gender_ask, "model": "proactive-qualification"}

    # 1. Refuse forbidden/off-topic requests
    if is_forbidden_query(customer_query):
        is_hindi = any(bool(re.search(p, customer_query.lower(), re.I)) for p in HINDI_PATTERNS)
        refusal_msg = (
            "Main sirf JWL Billion jewelry aur store orders ke baare mein madad kar sakti hoon. Aapko kisi product design, delivery, ya order ke baare mein jaanna hai?"
            if is_hindi else
            "I can only assist with JWL Billion jewelry products, order tracking, and deliveries. How may I help you with our collections?"
        )
        return {
            "status": "refused",
            "reply": refusal_msg,
            "model": MODEL_NAME
        }

    # 2. Check for Inbound Customer Image attachment (in this turn or recent customer messages)
    inbound_image_bytes = None
    inbound_image_mime = None
    if db and customer_phone:
        try:
            clean_p = customer_phone.replace("+", "").replace(" ", "").replace("-", "")
            img_cutoff = datetime.utcnow() - timedelta(days=3)
            last_img_msg = (
                db.query(models.ChatMessage)
                .filter(
                    models.ChatMessage.customer_phone.in_([customer_phone, clean_p, f"+{clean_p}"]),
                    models.ChatMessage.sender_type == "CUSTOMER",
                    models.ChatMessage.created_at >= img_cutoff,
                    (models.ChatMessage.message_type == "image") | (models.ChatMessage.media_url.isnot(None))
                )
                .order_by(models.ChatMessage.created_at.desc())
                .first()
            )
            if last_img_msg and last_img_msg.media_url and any(last_img_msg.media_url.lower().endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp"]):
                # Resolve local file path
                rel_path = last_img_msg.media_url.lstrip("/")
                candidates = [
                    os.path.join("uploads", os.path.basename(rel_path)),
                    os.path.join("backend", "uploads", os.path.basename(rel_path)),
                    os.path.join("/app/uploads", os.path.basename(rel_path)),
                    rel_path,
                    os.path.join("backend", rel_path)
                ]
                for cpath in candidates:
                    if os.path.isfile(cpath):
                        with open(cpath, "rb") as imf:
                            inbound_image_bytes = imf.read()
                        ext = os.path.splitext(cpath)[1].lower()
                        inbound_image_mime = "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
                        logger.info(f"[AI Service] Successfully loaded customer image from {cpath} ({len(inbound_image_bytes)} bytes)")
                        break
        except Exception as img_err:
            logger.debug(f"[AI Service] Could not fetch customer image: {img_err}")

    # 3. DIRECT AI SEMANTIC & MULTIMODAL MATCHING PIPELINE
    # Inject saved customer memory and self-learned QA rules directly into the primary prompt
    saved_mem = ""
    if contact_row and isinstance(contact_row.custom_attributes, dict):
        saved_mem = str(contact_row.custom_attributes.get("ai_memory") or "")
    learned_rules = get_top_learned_interactions(db, limit=5)

    gemini_match = _call_gemini_semantic_match(
        customer_query=customer_query,
        chat_history=chat_history,
        image_bytes=inbound_image_bytes,
        image_mime_type=inbound_image_mime,
        customer_name=first_name,
        customer_gender=inferred_gender,
        learned_context=learned_rules,
        customer_memory=saved_mem
    )

    if gemini_match and gemini_match.get("reply"):
        clean_reply = re.sub(r"\(\s*(https?://[^\s\)]+)\s*\)", r"\1", gemini_match["reply"])
        rec_products = gemini_match.get("products") or []
        first_p = gemini_match.get("product") or (rec_products[0] if rec_products else None)
        first_img = gemini_match.get("image_url") or (_clean_product_photo(first_p) if first_p else None)

        # Auto-record out-of-stock / restock waiting items onto Contact.custom_attributes['waiting_for']
        if contact_row and db and (is_restock_or_oos or any(p.get("available") is False for p in rec_products) or re.search(r"\b(?:restock|notify|back\s*in\s*stock|out\s*of\s*stock)\b", clean_reply, re.I)):
            try:
                from sqlalchemy.orm.attributes import flag_modified
                oos_prods = [p for p in rec_products if p.get("available") is False]
                item_title = oos_prods[0].get("title") if oos_prods else ""
                if not item_title:
                    all_prods = fetch_shopify_products(limit=250).get("products", [])
                    q_and_r = f"{customer_query} {clean_reply}".lower()
                    for sp in sorted(all_prods, key=lambda x: len(x.get("title") or ""), reverse=True):
                        t = sp.get("title") or ""
                        if t and t.lower() in q_and_r:
                            item_title = t
                            break
                if not item_title:
                    item_title = (customer_query or "").strip()[:100]
                if item_title:
                    attrs = dict(contact_row.custom_attributes or {}) if isinstance(contact_row.custom_attributes, dict) else {}
                    w_list = [e for e in (attrs.get("waiting_for") or []) if isinstance(e, dict)]
                    if not any((e.get("item") or "").strip().lower() == item_title.lower() for e in w_list):
                        w_list.append({"item": item_title, "requested_at": datetime.utcnow().isoformat()})
                        attrs["waiting_for"] = w_list[-20:]
                        # Clear from resolved if customer asked again
                        attrs["waiting_for_resolved"] = [x for x in (attrs.get("waiting_for_resolved") or []) if str(x).strip().lower() != item_title.lower()]
                        contact_row.custom_attributes = attrs
                        flag_modified(contact_row, "custom_attributes")
                        db.commit()
            except Exception as wf_err:
                logger.debug(f"[AI Service] Could not save waiting_for item: {wf_err}")

        return {
            "status": "success",
            "reply": clean_reply,
            "product": first_p,
            "products": rec_products[:3],
            "image_url": first_img,
            "model": "gemini-2.5-flash-semantic"
        }

    # 4. Fallback: Retrieve live Shopify product context matching customer's inquiry
    product_context, top_matches = get_relevant_product_context(customer_query, chat_history)

    # Detect customer's preferred language and script dynamically
    combined_convo = f"{chat_history} {customer_query}".strip()
    
    # 1. Indic scripts detection
    if re.search(r"[\u0A80-\u0AFF]", customer_query):
        lang_pref = "Gujarati (reply in natural, polite Gujarati)"
    elif re.search(r"[\u0900-\u097F]", customer_query):
        lang_pref = "Hindi (reply in natural, polite Hindi)"
    elif re.search(r"[\u0B80-\u0BFF]", customer_query):
        lang_pref = "Tamil (reply in polite Tamil)"
    elif re.search(r"[\u0C00-\u0C7F]", customer_query):
        lang_pref = "Telugu (reply in polite Telugu)"
    elif re.search(r"[\u0C80-\u0CFF]", customer_query):
        lang_pref = "Kannada (reply in polite Kannada)"
    elif re.search(r"[\u0D00-\u0D7F]", customer_query):
        lang_pref = "Malayalam (reply in polite Malayalam)"
    elif re.search(r"[\u0980-\u09FF]", customer_query):
        lang_pref = "Bengali (reply in polite Bengali)"
    elif re.search(r"[\u0A00-\u0A7F]", customer_query):
        lang_pref = "Punjabi (reply in polite Punjabi)"
    elif re.search(r"[\u0B00-\u0B7F]", customer_query):
        lang_pref = "Odia (reply in polite Odia)"
    elif re.search(r"\b(?:kem\s*cho|majama|su\s*che|batao|karvu|tamare|tamne|shu|che|nathi|joye|chhe)\b", customer_query, re.I):
        lang_pref = "Gujarati (in Roman script / Gujlish)"
    # Only speak English if the customer explicitly wrote full multi-word English sentences (not just 'hi', 'pic', 'hello', 'ok')
    elif re.search(r"\b(?:can you|could you|please show|do you have|i want|looking for|what is the price|how much|send me|tell me)\b", customer_query, re.I):
        lang_pref = "English (reply in warm, professional English)"
    else:
        # Default for Indian WhatsApp customers is always warm conversational Hinglish (Hindi in English letters)
        lang_pref = "Conversational Hinglish (Hindi in Roman script)"

    prompt_parts = []
    if product_context:
        prompt_parts.append(product_context)
    else:
        # Explicit notification to the LLM that no matching products exist in the catalog
        prompt_parts.append(
            "Product Catalog Check: NO matching products or images are attached in this message. "
            "CRITICAL: NEVER say 'yeh rahe designs', 'pehla wala ya second wala', or pretend you sent photos when 0 images are attached! "
            "If the customer asked for a specific uncarried item, follow STRICT RULE #3."
        )
    if inferred_gender in ("female", "male"):
        gender_label = "Women's" if inferred_gender == "female" else "Men's"
        prompt_parts.append(
            f"Customer Gender Hint (from name): Likely {gender_label}. If they ask broadly for 'latest collection' or 'designs' without specifying gender, prioritize {gender_label} collection instead of asking 'Ladies ya Men's?'."
        )
    # ── 1. Customer Memory Profile (persisted preferences in Contact.custom_attributes) ──
    if contact_row and isinstance(contact_row.custom_attributes, dict):
        mem = contact_row.custom_attributes.get("ai_memory")
        if mem:
            prompt_parts.append(f"Saved Customer Memory Profile: {mem}")
    # ── 2. Visual Attribute Tagging & 3. Complete-the-Look Upselling ──
    prompt_parts.append(
        "UPSELLING & VISUAL STYLING: When a customer likes a necklace or mangalsutra, naturally suggest 1 matching earring or bracelet in the same gold/AD finish to complete the look (without being pushy). "
        "When describing a product, highlight its visual style (e.g. tear-drop, double-layer, floral, minimal, stone-studded) so it matches what they see in the photo."
    )
    if chat_history:
        prompt_parts.append(chat_history)

    # Ingest recent real human agent high-converting conversations if available
    learned_context = get_top_learned_interactions(db, limit=3)
    if learned_context:
        prompt_parts.append(learned_context)

    prompt_parts.append(
        f"New Customer Message: {customer_query}\n"
        f"Target Language: {lang_pref}\n"
        f"CRITICAL INSTRUCTION: Reply in the customer's own language ({lang_pref}). STRICT 1-TO-2 LINES MAXIMUM! Customers skip long paragraphs. Always speak as a woman with polite feminine grammar (e.g. 'karti hoon', 'bataungi'). DO NOT USE ANY PERSONAL NAME.\n"
        f"MANDATORY PRODUCT PRESENTATION: When Available Live Store Products are listed and the customer asks for designs, photos, or mentions a product/gender (e.g. 'aur design', 'ledis bhi', 'dikhao', 'men or women', 'ring'): You MUST actively recommend 1 or 2 specific designs with their EXACT product name, price in Rs, and Product Link from the listed products! Do NOT just ask what they like without giving designs, otherwise photos and links cannot be dispatched to the customer!\n"
        f"Female Stylist response:"
    )

    full_prompt = "\n\n".join(prompt_parts)

    # 4. Generate sales reply via Tiered Multi-AI Hierarchy:
    # ── Tier 1: Primary Google Gemini Flash (Native Hinglish & Multimodal) ──
    answer = None
    used_model = getattr(config, "GEMINI_MODEL", "gemini-2.5-flash")
    gemini_resp = _call_gemini_api(SALES_SYSTEM_PROMPT, full_prompt)
    if gemini_resp:
        answer = gemini_resp
    else:
        # ── Tier 1b: Secondary Google Gemini Fallback Key ──
        fallback_gemini_key = getattr(config, "GEMINI_FALLBACK_API_KEY", None)
        if fallback_gemini_key:
            logger.info("[AI Service] Primary Gemini unavailable; trying Secondary Gemini key...")
            gemini_resp_2 = _call_gemini_api(SALES_SYSTEM_PROMPT, full_prompt, api_key_override=fallback_gemini_key)
            if gemini_resp_2:
                answer = gemini_resp_2

        # ── Tier 1c: Tertiary Google Gemini Fallback Key (3rd key) ──
        if not answer:
            fallback_gemini_key_2 = getattr(config, "GEMINI_FALLBACK_API_KEY_2", None)
            if fallback_gemini_key_2:
                logger.info("[AI Service] Secondary Gemini rate-limited; trying 3rd Gemini key...")
                gemini_resp_3 = _call_gemini_api(SALES_SYSTEM_PROMPT, full_prompt, api_key_override=fallback_gemini_key_2)
                if gemini_resp_3:
                    answer = gemini_resp_3

        # ── Tier 1d: Quaternary Google Gemini Fallback Key (4th key) ──
        if not answer:
            fallback_gemini_key_3 = getattr(config, "GEMINI_FALLBACK_API_KEY_3", None)
            if fallback_gemini_key_3:
                logger.info("[AI Service] 3rd Gemini rate-limited; trying 4th Gemini key...")
                gemini_resp_4 = _call_gemini_api(SALES_SYSTEM_PROMPT, full_prompt, api_key_override=fallback_gemini_key_3)
                if gemini_resp_4:
                    answer = gemini_resp_4

        # ── Tier 1e: Quinary Google Gemini Fallback Key (5th key) ──
        if not answer:
            fallback_gemini_key_4 = getattr(config, "GEMINI_FALLBACK_API_KEY_4", None)
            if fallback_gemini_key_4:
                logger.info("[AI Service] 4th Gemini rate-limited; trying 5th Gemini key...")
                gemini_resp_5 = _call_gemini_api(SALES_SYSTEM_PROMPT, full_prompt, api_key_override=fallback_gemini_key_4)
                if gemini_resp_5:
                    answer = gemini_resp_5

    # ── Tier 2: OpenAI ChatGPT Fallback (Strict instruction following) ──
    if not answer:
        logger.info("[AI Service] Gemini engines unavailable; falling back to OpenAI ChatGPT...")
        openai_resp = _call_openai_api(SALES_SYSTEM_PROMPT, full_prompt)
        if openai_resp:
            answer = openai_resp
            used_model = getattr(config, "OPENAI_MODEL", "gpt-4o-mini")

    if not answer:
        # ── Tier 4: Groq High-Speed LPU Failover (0.2s sub-second response) ──
        logger.info("[AI Service] OpenAI and Gemini unavailable; failing over to Groq LPU...")
        groq_resp = _call_groq_api(SALES_SYSTEM_PROMPT, full_prompt)
        if groq_resp:
            answer = groq_resp
            used_model = getattr(config, "GROQ_MODEL", "qwen/qwen3.8-27b")

    if not answer:
        return {
            "status": "error",
            "error": "All AI inference engines failed",
            "reply": None,
            "model": used_model
        }

    try:
        # Clean any leftover meta tags or artifacts if present
        answer = re.sub(r"^(?:Riya|Maya|Consultant|JWL Stylist):\s*", "", answer, flags=re.I).strip()
        
        # Clean markdown link syntax: WhatsApp does not support markdown links like [here](https://...)
        # Convert [text](url) -> url so WhatsApp displays a clean, clickable preview link
        answer = re.sub(r'\[([^\]]+)\]\((https?://[^\s\)]+)\)', r'\2', answer)
        # Also clean broken markdown patterns like [Product Link](https://...) or [text]\s*\((https?://...)\)
        answer = re.sub(r'\[[^\]]*\]\s*\(?(https?://[^\s\)]+)\)?', r'\1', answer)

        # If LLM outputted literal placeholder like [Link], [here], [view] instead of the actual URL
        if re.search(r'\[(?:Link|here|view|details?|product|website|Product Link)\]', answer, re.I):
            fallback_target_url = (top_matches[0].get("product_url") or top_matches[0].get("shop_url")) if top_matches else "https://jwlbillion.com"
            answer = re.sub(r'\[(?:Link|here|view|details?|product|website|Product Link)\]', fallback_target_url, answer, flags=re.I)

        # Clean any accidental Karat references (18K, 22K, 24K, karat, carat)
        answer = re.sub(r'\b(?:18\s*k(?:arat)?|22\s*k(?:arat)?|24\s*k(?:arat)?)\b', 'premium', answer, flags=re.I)
        answer = re.sub(r'\b(?:karats?|carats?)\b', '', answer, flags=re.I)

        # STRICT URL & RECOMMENDATION VALIDATION (ZERO HALLUCINATION GATE):
        # 1. Fetch live published Shopify catalog handles to strictly verify existence
        live_catalog_data = fetch_shopify_products(limit=250)
        live_catalog_products = live_catalog_data.get("products", [])
        live_catalog_handles = {p.get("handle") for p in live_catalog_products if p.get("handle")}
        valid_urls = [m.get("product_url") for m in top_matches if m.get("product_url")]
        primary_verified_url = valid_urls[0] if valid_urls else "https://jwlbillion.com"

        # Sequential replacement counter: when multiple invalid URLs appear in text,
        # replace them sequentially with top_matches[0], top_matches[1], etc. so each item gets its real link!
        url_replacement_idx = 0

        # Helper to check if any extracted link is an authentic live Shopify product or collection
        def sanitize_any_store_link(match):
            nonlocal url_replacement_idx
            u = match.group(0).rstrip(".,;:!?")
            # If it's a specific product URL: check against verified live handles
            prod_match = re.search(r'/products/([a-zA-Z0-9_-]+)', u)
            if prod_match:
                slug = prod_match.group(1).lower()
                if slug in live_catalog_handles:
                    return f"https://jwlbillion.com/products/{slug}"
                # If not live in catalog, assign from top_matches sequentially
                if valid_urls:
                    assigned_url = valid_urls[url_replacement_idx % len(valid_urls)]
                    url_replacement_idx += 1
                    return assigned_url
                return "https://jwlbillion.com"

            # If it's a collection URL: check if it's a known valid collection
            coll_match = re.search(r'/collections/([a-zA-Z0-9_-]+)', u)
            if coll_match:
                cslug = coll_match.group(1).lower()
                if cslug in ["bangle", "chains", "womens-necklace", "jewelry-set", "womens-jewelers-set", "womens-earrings", "anklet", "all", "mens-collection", "womens-ring"]:
                    return f"https://jwlbillion.com/collections/{cslug}"
                elif cslug in ["necklace", "necklaces", "pendant", "pendants", "choker"]:
                    return "https://jwlbillion.com/collections/womens-necklace"
                elif cslug in ["earring", "earrings"]:
                    return "https://jwlbillion.com/collections/womens-earrings"
                elif cslug in ["bracelet", "bracelets", "kada", "kadas"]:
                    return "https://jwlbillion.com/collections/bangle"
                return "https://jwlbillion.com/collections/all"

            # Fallback for weird URLs like /ladies-earrings/... or hallucinated routes
            if u.startswith("https://jwlbillion.com"):
                if valid_urls:
                    assigned_url = valid_urls[url_replacement_idx % len(valid_urls)]
                    url_replacement_idx += 1
                    return assigned_url
                # Check if it was trying to point to an earring, bangle, chain, ring, etc.
                u_lower = u.lower()
                if "earring" in u_lower:
                    return "https://jwlbillion.com/collections/womens-earrings"
                elif "bangle" in u_lower:
                    return "https://jwlbillion.com/collections/bangle"
                elif "bracelet" in u_lower or "kada" in u_lower:
                    return "https://jwlbillion.com/collections/bangle"
                elif "chain" in u_lower:
                    return "https://jwlbillion.com/collections/chains"
                elif "ring" in u_lower:
                    return "https://jwlbillion.com/collections/womens-ring"
                elif "necklace" in u_lower or "pendant" in u_lower or "gale" in u_lower or "choker" in u_lower:
                    return "https://jwlbillion.com/collections/womens-necklace"
                return "https://jwlbillion.com"
            return u

        # Replace all store URLs with verified live URLs
        answer = re.sub(r'https?://(?:www\.)?jwlbillion\.com[^\s\)\],]+', sanitize_any_store_link, answer)

        # If LLM generated a product link or pitched a product without verified top_matches,
        # replace with a warm discovery question to build connection and qualify their requirement
        if not top_matches and (re.search(r'https?://jwlbillion\.com/products/[^\s\)\],]+', answer) or re.search(r'https?://jwlbillion\.com/collections/[^\s\)\],]+', answer)):
            logger.warning("[AI Service] Blocked hallucinated product recommendation with no live match.")
            answer = (
                "Hamare paas wedding, party aur daily wear ke liye bohot hi sundar gale ke necklaces aur chains uplabdh hain!\n\n"
                "Aap ladies ke liye dekh rahe hain ya gents ke liye? Aur simple lightweight look chahiye ya thoda heavy set?"
            )

        # Prevent weird halucinated repetitive names or phrases like "Keya, " at the start
        answer = re.sub(r'^(?:Keya|Kya),?\s*', '', answer, flags=re.I).strip()

        # Clean broken Hindi grammar patterns generated by small LLMs
        answer = re.sub(r'\b(?:kripya\s*kijiye|kripya\s*kijiye\s*ji),?\s*', 'Most welcome ji! ', answer, flags=re.I)
        answer = re.sub(r'\bkripya\b', '', answer, flags=re.I)
        answer = re.sub(r'\b(?:apna\s*aap|apne\s*aap),?\s*', '', answer, flags=re.I)
        answer = re.sub(r'\bhai\s+ya\s+₹', 'iska price ₹', answer, flags=re.I)
        answer = re.sub(r'\blikha\s+chahiye\b', 'dekhna chahenge', answer, flags=re.I)
        answer = re.sub(r'\blikha\b', 'dekhna', answer, flags=re.I)
        answer = re.sub(r'\bkarenga\b', 'karenge', answer, flags=re.I)
        answer = re.sub(r'\bdekhna\s+pasand\s+kareng[ae]\b', 'dekhna chahenge', answer, flags=re.I)
        answer = re.sub(r'\bpasand\s+karenga\b', 'pasand karenge', answer, flags=re.I)
        answer = re.sub(r'\bchahe\?', 'chahenge?', answer, flags=re.I)
        # Remove repeated customer phrases like "bhej dijiye" erroneously appended to product titles
        answer = re.sub(r'\b(?:bhej\s*dijiye|bhej\s*do|dikha\s*dijiye|dikha\s*do)\.?', '', answer, flags=re.I).strip()
        answer = re.sub(r'\s{2,}', ' ', answer).strip()

        # Determine products and images to send:
        # Collect all products that were actively mentioned, linked, or pitched in the AI's reply
        recommended_products = []
        for p in top_matches:
            p_title = (p.get("title") or "").strip()
            p_url = (p.get("product_url") or "").rstrip(".,;:!?")
            # 1. Match by URL in answer
            if p_url and p_url in answer:
                recommended_products.append(p)
            # 2. Match by full title in answer
            elif p_title and p_title.lower() in answer.lower():
                recommended_products.append(p)
            else:
                # 3. Match by major title keywords (handles bolding like *Golden Grace...*)
                title_words = [w.lower() for w in re.split(r'[^a-zA-Z0-9]+', p_title) if len(w) > 3]
                if title_words and sum(1 for w in title_words if w in answer.lower()) >= min(3, len(title_words)):
                    recommended_products.append(p)

        # Only attach recommended products if they were genuinely pitched or referenced in the AI's reply text!
        # NEVER dump products blindly if the customer was asking for support, order tracking, or general conversation.
        has_product_recommendation = bool(re.search(r'https?://(?:www\.)?jwlbillion\.com/products/', answer))
        if not has_product_recommendation:
            recommended_products = []

        # Keep unique products up to 3
        seen_p_ids = set()
        unique_rec_prods = []
        for p in recommended_products:
            p_id = p.get("id") or p.get("product_url")
            if p_id and p_id not in seen_p_ids:
                seen_p_ids.add(p_id)
                unique_rec_prods.append(p)

        first_prod = unique_rec_prods[0] if unique_rec_prods else None
        first_img = _clean_product_photo(first_prod) if first_prod else None

        return {
            "status": "success",
            "reply": answer,
            "image_url": first_img,
            "product": first_prod,
            "products": unique_rec_prods,
            "model": used_model
        }
    except Exception as e:
        logger.error(f"[AI Service] Post-processing reply failed: {e}")
        return {
            "status": "error",
            "error": str(e),
            "reply": None,
            "model": used_model
        }
