"""Devanagari -> casual Roman Urdu / Hinglish ("yaar kya ho raha hai").

Whisper transcribes spoken Urdu/Hindi in Devanagari (language="hi") with every
vowel written out, which makes a faithful romanisation possible. Urdu script
omits short vowels, so romanising it directly gives unreadable output.

Rules: consonant/vowel mapping, Hindi schwa deletion, chat-style spelling
(final "aa" -> "a", final "ee" -> "i", "ah" -> "eh" before a consonant) and a
dictionary of very common words spelled the way people actually type them.
"""
from __future__ import annotations

import re
import unicodedata

NUKTA = "़"
VIRAMA = "्"
ANUSVARA, CHANDRABINDU, VISARGA = "ं", "ँ", "ः"

CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "w",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
NUKTA_CONSONANTS = {"क": "q", "ख": "kh", "ग": "gh", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh", "य": "y"}
MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॅ": "e", "ॉ": "o",
}
VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऍ": "e", "ऑ": "o",
}
DIGITS = {chr(0x0966 + i): str(i) for i in range(10)}
INHERENT = "<a>"

# Common words, spelled the way they are usually typed in Roman Urdu.
COMMON = {
    "में": "mein", "मैं": "main", "हैं": "hain", "है": "hai", "नहीं": "nahi", "नही": "nahi",
    "यह": "yeh", "ये": "ye", "वह": "woh", "वो": "wo", "कि": "ke", "की": "ki", "के": "ke", "का": "ka",
    "भी": "bhi", "क्यों": "kyun", "क्यूं": "kyun", "क्यूँ": "kyun", "क्या": "kya", "हाँ": "haan", "हां": "haan",
    "यहाँ": "yahan", "यहां": "yahan", "वहाँ": "wahan", "वहां": "wahan", "कहाँ": "kahan", "कहां": "kahan",
    "तुम्हें": "tumhe", "उन्हें": "unhe", "इन्हें": "inhe", "हमें": "hamein", "मुझे": "mujhe", "तुझे": "tujhe",
    "और": "aur", "एक": "ek", "इस": "is", "उस": "us", "लिए": "liye", "लिये": "liye", "गया": "gaya",
    "गई": "gayi", "गए": "gaye", "दिया": "diya", "किया": "kiya", "हुआ": "hua", "हुई": "hui", "हुए": "hue",
    "अल्लाह": "Allah", "ख़ुदा": "khuda", "खुदा": "khuda", "यार": "yaar", "भाई": "bhai", "बहुत": "bohat",
    "अच्छा": "acha", "ठीक": "theek", "अब": "ab", "सब": "sab", "कुछ": "kuch", "मत": "mat", "पर": "par",
    "तो": "to", "जो": "jo", "सो": "so", "हम": "hum", "तुम": "tum", "आप": "aap", "वाला": "wala",
    "वाली": "wali", "वाले": "wale", "बात": "baat", "कैसे": "kaise", "ऐसे": "aise", "वैसे": "waise",
    "माशाअल्लाह": "MashaAllah", "इंशाअल्लाह": "InshaAllah", "सुभानअल्लाह": "SubhanAllah",
    "ज़बरदस्त": "zabardast", "कमाल": "kamaal", "हूँ": "hoon", "हूं": "hoon", "रहा": "raha", "रही": "rahi",
    "आ": "aa", "ज़िंदगी": "zindagi", "जिंदगी": "zindagi", "ज़िन्दगी": "zindagi",
    "रहे": "rahe", "पहले": "pehle", "कहा": "kaha", "मेरा": "mera", "मेरी": "meri", "मेरे": "mere",
    "तेरा": "tera", "तेरी": "teri", "तेरे": "tere", "उसका": "uska", "इसका": "iska", "चलो": "chalo",
}

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_EDGE = re.compile(r"^([^\wऀ-ॿ]*)(.*?)([^\wऀ-ॿ]*)$", re.S)
_VOWEL_CHARS = set("aeiou")


def _units(word: str) -> list[dict]:
    """Split a Devanagari word into [{c: consonant, v: vowel|INHERENT|''}] units."""
    units: list[dict] = []
    chars = unicodedata.normalize("NFD", word)
    i = 0
    while i < len(chars):
        ch = chars[i]
        if ch in CONSONANTS:
            cons = CONSONANTS[ch]
            if i + 1 < len(chars) and chars[i + 1] == NUKTA:
                cons = NUKTA_CONSONANTS.get(ch, cons)
                i += 1
            vowel = INHERENT
            if i + 1 < len(chars):
                nxt = chars[i + 1]
                if nxt in MATRAS:
                    vowel = MATRAS[nxt]
                    i += 1
                elif nxt == VIRAMA:
                    vowel = ""
                    i += 1
            units.append({"c": cons, "v": vowel, "n": False, "base": ch})
        elif ch in VOWELS:
            units.append({"c": "", "v": VOWELS[ch], "n": False})
        elif ch in (ANUSVARA, CHANDRABINDU):
            if units:
                units[-1]["n"] = True
        elif ch == VISARGA:
            units.append({"c": "h", "v": "", "n": False})
        elif ch in DIGITS:
            units.append({"c": DIGITS[ch], "v": "", "n": False})
        elif ch == NUKTA:  # nukta written after the vowel sign
            if units and units[-1].get("base") in NUKTA_CONSONANTS:
                units[-1]["c"] = NUKTA_CONSONANTS[units[-1]["base"]]
        elif ch in MATRAS:  # stray vowel sign: attach to the previous consonant
            if units and units[-1]["c"] and units[-1]["v"] in (INHERENT, ""):
                units[-1]["v"] = MATRAS[ch]
            else:
                units.append({"c": "", "v": MATRAS[ch], "n": False})
        else:
            units.append({"c": ch, "v": "", "n": False})
        i += 1
    return units


def _delete_schwas(units: list[dict]) -> None:
    n = len(units)
    if n == 0:
        return
    if n > 1 and units[-1]["v"] == INHERENT and not units[-1]["n"]:
        units[-1]["v"] = ""
    # Medial: V C[a] C V  ->  V C C V   (scan right to left)
    for i in range(n - 2, 0, -1):
        u = units[i]
        if u["v"] != INHERENT or u["n"] or not u["c"]:
            continue
        prev_has_vowel = units[i - 1]["v"] not in ("",)
        nxt = units[i + 1]
        if prev_has_vowel and nxt["c"] and nxt["v"] not in ("",):
            u["v"] = ""
    # The "ja"/"jn" conjunct is pronounced "gy".
    for i in range(n - 1):
        if units[i]["c"] == "j" and units[i]["v"] == "" and units[i + 1]["c"] == "n":
            units[i]["c"], units[i + 1]["c"] = "g", "y"


def _join(units: list[dict]) -> str:
    vowel_count = sum(1 for u in units if u["v"])
    out = []
    for i, u in enumerate(units):
        v = "a" if u["v"] == INHERENT else u["v"]
        last = i == len(units) - 1
        if v == "aa" and vowel_count > 1 and not last:
            v = "a"
        if last and v == "aa" and not u["n"]:
            v = "a"
        if last and v == "ee":
            v = "i"
        if last and v == "oo" and not u["n"]:
            v = "u"
        out.append(u["c"] + v)
        if u["n"]:
            nxt = units[i + 1]["c"] if not last else ""
            out.append("m" if nxt[:1] in ("p", "b", "m") and nxt else "n")
    s = "".join(out)
    s = s.replace("chchh", "chh").replace("chch", "ch")
    s = re.sub(r"(?<![aeiou])ah(?=[bcdfgjklmnpqrstvwxyz])", "eh", s)
    return s


def romanize_word(word: str) -> str:
    """Romanise one token, keeping any punctuation around it."""
    if not _DEVANAGARI.search(word):
        return word
    word = word.replace("॥", ".").replace("।", ".")
    m = _EDGE.match(word)
    lead, core, trail = (m.group(1), m.group(2), m.group(3)) if m else ("", word, "")
    key = unicodedata.normalize("NFC", core)
    if key in COMMON:
        return lead + COMMON[key] + trail
    units = _units(core)
    _delete_schwas(units)
    return lead + _join(units) + trail


def romanize_words(words: list[dict]) -> list[dict]:
    return [{**w, "word": romanize_word(w["word"])} for w in words]


def has_devanagari(words: list[dict]) -> bool:
    return any(_DEVANAGARI.search(w.get("word", "")) for w in words[:200])


def has_arabic_script(words: list[dict]) -> bool:
    return any(re.search(r"[؀-ۿ]", w.get("word", "")) for w in words[:200])
