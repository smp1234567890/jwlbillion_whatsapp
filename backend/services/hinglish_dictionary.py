"""
Hinglish and Regional Jewelry Vocabulary Dictionary for JWL Billion AI Assistant.
Centralizes vernacular synonyms, common phonetic misspellings, categories, materials, and intents.
"""

import re
from typing import Dict, List, Set, Tuple, Optional

# 1. Category Lexicon: Maps canonical jewelry categories to all known Hinglish, Devanagari, and phonetic terms
CATEGORY_SYNONYMS: Dict[str, List[str]] = {
    "necklace": [
        "necklace", "necklaces", "necjlace", "rani haar", "rani har", "ranihar", "ranihaar",
        "haar", "har", "harr", "choker", "pendant", "pendants",
        "pendent", "gala ka", "gale ka", "gale ki", "gale ke", "gala ke", "kanthi", "mala",
        "hasli", "hansli", "tanmaniya", "nallapusalu", "हार", "रानी हार", "नेकलेस", "पेंडेंट",
        "गले का", "गले की", "गले के", "હાર", "નેકલેસ"
    ],
    "mangalsutra": [
        "mangalsutra", "mangsutra", "manglshutr", "mangalsutr", "mangal sutra", "mangal sutr",
        "black beads", "मंगलसूत्र", "मंगल सूत्र", "મંગળસૂત્ર"
    ],
    "earring": [
        "earring", "earrings", "ear ring", "ear rings", "jhumka", "jhumki", "jhumkhe", "jhumkas",
        "jhumkis", "bali", "balis", "baliyan", "stud", "studs", "sui dhaaga", "suidhaaga",
        "kaan ke", "kan ke", "kaan ki", "kan ki", "latkan", "tops", "ear drop", "hangings",
        "jhala", "jhale", "jhalo", "jhalar", "jhal", "chandbali", "chandbalis",
        "झुमका", "झुमकी", "झुमके", "बाली", "इयररिंग", "इयरिंग्स", "कान के", "कान की", "सुई धागा",
        "झाला", "झाले", "झालर", "चांदबाली", "ઇયરરિંગ", "ઝુમકા", "બુટ્ટી", "ઝાલા"
    ],
    "bangle": [
        "bangle", "bangles", "banglez", "chudi", "choodi", "chudiya", "chudiyan", "choodiyan",
        "kangan", "kangans", "patla", "chuda", "choora", "bangals", "bangels",
        "चूड़ी", "चूड़ियां", "कंगन", "बैंगल", "બંગડી", "કંગન"
    ],
    "bracelet": [
        "bracelet", "bracelets", "breslet", "breslete", "braclet", "wristlet", "kada", "kade",
        "kara", "cuff", "hathphool", "haath ka", "hath ka", "ब्रेसलेट", "कड़ा", "કડો", "બ્રેસલેટ"
    ],
    "ring": [
        "ring", "rings", "finger ring", "anguthi", "angooti", "anguthis", "anguthiyan", "anguti",
        "chhalla", "viti", "mudrika", "अंगूठी", "रिंग", "વીંટી", "અંગૂઠી"
    ],
    "anklet": [
        "anklet", "anklets", "payal", "pajeb", "panjeb", "pair ke", "pair ki", "per ke", "ghungroo",
        "पायल", "पाजेब", "एंक्लेट", "પાયલ", "ઝાઝર"
    ],
    "chain": [
        "chain", "chains", "chen", "chene", "chane", "chaines", "galey ki chain", "gale ki chain",
        "चैन", "चेन", "ચેન", "ચૈન"
    ],
    "set": [
        "set", "sets", "combo", "combos", "jewellery set", "jewelry set", "necklace set",
        "complete set", "bridal set", "dulhan set", "सेट", "સેટ"
    ]
}

# 2. Material & Finish Lexicon
MATERIAL_SYNONYMS: Dict[str, List[str]] = {
    "gold": [
        "sona", "sone ka", "sone ki", "sone ke", "gold", "golden", "gold plated", "micro gold",
        "yellow gold", "gulabi sona", "rose gold", "सोना", "सोने का", "સોનું"
    ],
    "silver": [
        "chandi", "chandi ka", "chandi ki", "silver", "silver finish", "silver plated",
        "oxodised", "oxidized", "चांदी", "चाંદી"
    ],
    "diamond": [
        "heera", "diamond", "american diamond", "ad", "cz", "cubic zirconia", "zircon",
        "stone", "stones", "हीरा", "ડાયમંડ"
    ]
}

# 3. Intent & Action Lexicon
INTENT_SYNONYMS: Dict[str, List[str]] = {
    "show": [
        "dikhao", "dikho", "dekhao", "dekho", "dikha", "dekha", "dekhna", "dekhana",
        "batao", "btao", "batana", "bataiye", "bhejo", "bhejiye", "bhej do", "bhjo",
        "send", "share", "दिखाओ", "दिखाइए", "भेजो", "बताओ", "બતાવો", "મોકલો"
    ],
    "price": [
        "kitne ka", "kitna", "kitne", "rate", "prize", "price", "kimat", "keemat",
        "cost", "starting", "range", "shuruat", "कितने का", "कीमत", "ભાવ", "કેટલાનું"
    ],
    "order": [
        "chahiye", "chiya", "chahie", "mangwana", "lena hai", "kharidna", "order",
        "book", "lena", "चाहिए", "लेना है", "ऑर्डर", "જોઈએ"
    ]
}

# 4. Common Conversational Words for Language Detection
ALL_HINGLISH_WORDS: Set[str] = {
    "kya", "keya", "kia", "h", "hai", "hain", "he", "ho", "batao", "bhejo", "dikhao",
    "dekhao", "dikho", "dekho", "dikha", "dekha", "chahiye", "chiya", "chahie", "muje",
    "mujhe", "hum", "hume", "apka", "aapka", "kripya", "kitna", "kitne", "kaise", "kaha",
    "kab", "nahi", "bhai", "bhaiya", "didi", "kaisa", "kaisi", "ye", "yeh", "wo", "woh",
    "wale", "wali", "wala", "mil", "milega", "milegi", "shukriya", "dhanyawad", "dekhna",
    "soch", "ke", "batati", "batata", "achha", "acha", "sahi", "bilkul", "aur", "kuch",
    "kisko", "kiske", "apne", "liye", "sona", "chandi", "rani", "haar", "har", "gala",
    "gale", "kaan", "pair", "haath", "hath", "anguthi", "jhumka", "payal", "chudi", "kangan"
}


def detect_categories(text: str) -> List[str]:
    """Detects jewelry categories from free-form text using the Hinglish dictionary."""
    t_lower = (text or "").lower()
    matches = []
    for category, synonyms in CATEGORY_SYNONYMS.items():
        for syn in synonyms:
            pattern = r"\b" + re.escape(syn) + r"\b" if syn.isascii() else re.escape(syn)
            if re.search(pattern, t_lower, re.IGNORECASE):
                matches.append(category)
                break
    return matches


def detect_materials(text: str) -> List[str]:
    """Detects materials/finishes from free-form text."""
    t_lower = (text or "").lower()
    matches = []
    for material, synonyms in MATERIAL_SYNONYMS.items():
        for syn in synonyms:
            pattern = r"\b" + re.escape(syn) + r"\b" if syn.isascii() else re.escape(syn)
            if re.search(pattern, t_lower, re.IGNORECASE):
                matches.append(material)
                break
    return matches


def is_hinglish_or_indic(text: str) -> bool:
    """Checks whether the input text contains Indic script or Roman Hinglish vocabulary."""
    if not text:
        return False
    # Check for Devanagari or Gujarati Unicode ranges
    if re.search(r"[\u0900-\u097F\u0A80-\u0AFF]", text):
        return True
    # Check for any matched word in Roman vocabulary
    words = set(re.findall(r"\b[a-zA-Z]+\b", text.lower()))
    return bool(words.intersection(ALL_HINGLISH_WORDS))
