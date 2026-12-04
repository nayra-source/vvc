"""Offline Hindi (Devanagari) to natural Hinglish (Roman) transliteration with word-timestamp preservation."""
from __future__ import annotations

import dataclasses
import re
import unicodedata

from vvc.models import Segment, Transcript, Word

# High-frequency natural Hinglish word overrides (Devanagari -> casual Roman spelling)
_HINGLISH_LEXICON: dict[str, str] = {
    "आप": "aap",
    "आपका": "aapka",
    "आपकी": "aapki",
    "आपके": "aapke",
    "आपको": "aapko",
    "क्या": "kya",
    "क्यों": "kyun",
    "क्योंकि": "kyunki",
    "कैसे": "kaise",
    "कैसा": "kaisa",
    "कैसी": "kaisi",
    "कब": "kab",
    "कहाँ": "kahan",
    "कहां": "kahan",
    "कौन": "kaun",
    "किसका": "kiska",
    "किसको": "kisko",
    "कितना": "kitna",
    "कितने": "kitne",
    "कितनी": "kitni",
    "मैं": "main",
    "में": "mein",
    "मे": "mein",
    "मेरा": "mera",
    "मेरी": "meri",
    "मेरे": "mere",
    "मुझे": "mujhe",
    "मुझको": "mujhko",
    "हम": "hum",
    "हमारा": "hamara",
    "हमारी": "hamari",
    "हमारे": "hamare",
    "हमें": "humein",
    "तुम": "tum",
    "तुम्हारा": "tumhara",
    "तुम्हारी": "tumhari",
    "तुम्हें": "tumhein",
    "तू": "tu",
    "तेरा": "tera",
    "तेरी": "teri",
    "यह": "yeh",
    "ये": "ye",
    "वह": "woh",
    "वो": "wo",
    "इस": "is",
    "उस": "us",
    "इन": "in",
    "उन": "un",
    "इसका": "iska",
    "उसका": "uska",
    "कोई": "koi",
    "कुछ": "kuch",
    "सब": "sab",
    "सभी": "sabhi",
    "खुद": "khud",
    "ख़ुद": "khud",
    "अपना": "apna",
    "अपनी": "apni",
    "अपने": "apne",
    "है": "hai",
    "हैं": "hain",
    "हैँ": "hain",
    "हूँ": "hoon",
    "हूं": "hoon",
    "हो": "ho",
    "था": "tha",
    "थी": "thi",
    "थे": "the",
    "थीं": "thin",
    "गा": "ga",
    "गी": "gi",
    "गे": "ge",
    "कर": "kar",
    "करो": "karo",
    "करना": "karna",
    "करता": "karta",
    "करती": "karti",
    "करते": "karte",
    "किया": "kiya",
    "किये": "kiye",
    "होगा": "hoga",
    "होगी": "hogi",
    "होंगे": "honge",
    "हुआ": "hua",
    "हुई": "hui",
    "हुए": "hue",
    "गया": "gaya",
    "गयी": "gayi",
    "गई": "gayi",
    "गये": "gaye",
    "गए": "gaye",
    "रहा": "raha",
    "रही": "rahi",
    "रहे": "rahe",
    "सकता": "sakta",
    "सकती": "sakti",
    "सकते": "sakte",
    "चाहिए": "chahiye",
    "पता": "pata",
    "जाना": "jana",
    "आना": "aana",
    "देना": "dena",
    "लेना": "lena",
    "बोलना": "bolna",
    "देखो": "dekho",
    "देखना": "dekhna",
    "सुनो": "suno",
    "बताओ": "batao",
    "नहीं": "nahi",
    "नही": "nahi",
    "ना": "na",
    "मत": "mat",
    "और": "aur",
    "या": "ya",
    "पर": "par",
    "लेकिन": "lekin",
    "मगर": "magar",
    "भी": "bhi",
    "ही": "hi",
    "तो": "toh",
    "को": "ko",
    "से": "se",
    "का": "ka",
    "की": "ki",
    "के": "ke",
    "ने": "ne",
    "तक": "tak",
    "साथ": "saath",
    "लिए": "liye",
    "लिये": "liye",
    "बारे": "baare",
    "बहुत": "bahut",
    "अच्छा": "accha",
    "अच्छी": "acchi",
    "अच्छे": "acche",
    "ठीक": "theek",
    "नाम": "naam",
    "काम": "kaam",
    "बात": "baat",
    "लोग": "log",
    "दिन": "din",
    "साल": "saal",
    "समय": "samay",
    "ज़िन्दगी": "zindagi",
    "जिंदगी": "zindagi",
    "दुनिया": "duniya",
    "प्यार": "pyaar",
    "दोस्त": "dost",
    "घर": "ghar",
    "पैसा": "paisa",
    "पैसे": "paise",
    "वीडियो": "video",
    "फ़ोन": "phone",
    "फोन": "phone",
    "चैनल": "channel",
    "लाइक": "like",
    "शेयर": "share",
    "सब्सक्राइब": "subscribe",
    "कमेंट": "comment",
    "टाइम": "time",
    "प्रॉब्लम": "problem",
    "सिस्टम": "system",
    "इंटरनेट": "internet",
    "मार्केट": "market",
    "बिज़नेस": "business",
    "स्कूल": "school",
    "कॉलेज": "college",
    "ऑफिस": "office",
    "स्टोरी": "story",
    "नमस्ते": "namaste",
    "शुक्रिया": "shukriya",
    "धन्यवाद": "dhanyavaad",
    "ज़रा": "zara",
    "जरा": "zara",
    "रुको": "ruko",
    "अभी": "abhi",
    "आज": "aaj",
    "कल": "kal",
    "यहाँ": "yahan",
    "यहां": "yahan",
    "वहाँ": "wahan",
    "वहां": "wahan",
    "सिर्फ": "sirf",
    "सिर्फ़": "sirf",
    "बस": "bas",
    "अगर": "agar",
    "जब": "jab",
    "तब": "tab",
    "फिर": "phir",
    "एक": "ek",
    "दो": "do",
    "तीन": "teen",
    "कहते": "kehte",
    "बनो": "bano",
}

_INDEP_VOWELS: dict[str, str] = {
    "अ": "a",
    "आ": "aa",
    "इ": "i",
    "ई": "ee",
    "उ": "u",
    "ऊ": "oo",
    "ऋ": "ri",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
    "ऑ": "o",
    "ऍ": "e",
}

_MATRAS: dict[str, str] = {
    "ा": "aa",
    "ि": "i",
    "ी": "ee",
    "ु": "u",
    "ू": "oo",
    "ृ": "ri",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
    "ॉ": "o",
    "ॅ": "e",
}

_CONSONANTS: dict[str, str] = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "n",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "n",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
    # Precomposed nukta characters
    "क़": "q",
    "ख़": "kh",
    "ग़": "gh",
    "ज़": "z",
    "ड़": "d",
    "ढ़": "dh",
    "फ़": "f",
    "य़": "y",
}

_NUKTA_MAP: dict[str, str] = {
    "क": "q",
    "ख": "kh",
    "ग": "gh",
    "ज": "z",
    "ड": "d",
    "ढ": "dh",
    "फ": "f",
    "य": "y",
}

_DEVANAGARI_DIGITS: dict[str, str] = {
    "०": "0", "१": "1", "२": "2", "३": "3", "४": "4",
    "५": "5", "६": "6", "७": "7", "८": "8", "९": "9",
}

_VIRAMA = "्"
_NUKTA = "़"
_ANUSVARA = "ं"
_CHANDRABINDU = "ँ"
_VISARGA = "ः"
_LABIAL_CONSONANTS = frozenset({"प", "फ", "ब", "भ", "म"})

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_WORD_EDGE_PUNCT_RE = re.compile(r"^([^\w\u0900-\u097F]*)(.*?)([^\w\u0900-\u097F]*)$")


def contains_devanagari(text: str) -> bool:
    """Return True if text contains any Devanagari Unicode characters."""
    return bool(_DEVANAGARI_RE.search(text))


def _transliterate_devanagari_word(word: str) -> str:
    """Transliterate a single Devanagari word to natural Hinglish."""
    nfc = unicodedata.normalize("NFC", word)
    if nfc in _HINGLISH_LEXICON:
        return _HINGLISH_LEXICON[nfc]

    # Parse into phonetic units: (rom_cons, vowel_rom, is_inherent_schwa, ends_with_virama)
    # Using a simple state machine over characters
    out_parts: list[tuple[str, bool, bool]] = []  # (text, is_inherent_a, is_matra_aa_or_ee)
    i = 0
    n = len(nfc)
    while i < n:
        ch = nfc[i]
        if ch in _DEVANAGARI_DIGITS:
            out_parts.append((_DEVANAGARI_DIGITS[ch], False, False))
            i += 1
            continue
        if ch == "।":
            out_parts.append((".", False, False))
            i += 1
            continue
        if ch == "॥":
            out_parts.append((".", False, False))
            i += 1
            continue
        if ch in _INDEP_VOWELS:
            v = _INDEP_VOWELS[ch]
            i += 1
            nasal = ""
            if i < n and nfc[i] in (_ANUSVARA, _CHANDRABINDU):
                nasal = "n"
                i += 1
            out_parts.append((v + nasal, False, False))
            continue

        if ch in _CONSONANTS:
            cons = _CONSONANTS[ch]
            i += 1
            if i < n and nfc[i] == _NUKTA:
                cons = _NUKTA_MAP.get(ch, cons)
                i += 1

            # Special conjuncts: क्ष, त्र, ज्ञ
            if ch == "क" and i + 1 < n and nfc[i] == _VIRAMA and nfc[i + 1] == "ष":
                cons = "ksh"
                i += 2
            elif ch == "त" and i + 1 < n and nfc[i] == _VIRAMA and nfc[i + 1] == "र":
                cons = "tr"
                i += 2
            elif ch == "ज" and i + 1 < n and nfc[i] == _VIRAMA and nfc[i + 1] == "ञ":
                cons = "gy"
                i += 2

            if i < n and nfc[i] == _VIRAMA:
                i += 1
                out_parts.append((cons, False, False))
                continue

            if i < n and nfc[i] in _MATRAS:
                matra_ch = nfc[i]
                vowel = _MATRAS[matra_ch]
                i += 1
                nasal = ""
                if i < n and nfc[i] in (_ANUSVARA, _CHANDRABINDU):
                    next_c = nfc[i + 1] if i + 1 < n else ""
                    nasal = "m" if next_c in _LABIAL_CONSONANTS else "n"
                    i += 1
                elif i < n and nfc[i] == _VISARGA:
                    nasal = "h"
                    i += 1
                is_final_pos = i >= n
                if is_final_pos and matra_ch == "ा":
                    vowel = "a"
                elif is_final_pos and matra_ch == "ी":
                    vowel = "i"
                elif is_final_pos and matra_ch == "ू":
                    vowel = "u"
                out_parts.append((cons + vowel + nasal, False, False))
                continue

            # Inherent schwa 'a'
            nasal = ""
            if i < n and nfc[i] in (_ANUSVARA, _CHANDRABINDU):
                next_c = nfc[i + 1] if i + 1 < n else ""
                nasal = "m" if next_c in _LABIAL_CONSONANTS else "n"
                i += 1
            elif i < n and nfc[i] == _VISARGA:
                nasal = "h"
                i += 1

            is_word_final = i >= n
            if is_word_final and not nasal and len(out_parts) >= 1:
                # Word-final schwa deletion in Hindi (e.g., नाम -> naam, घर -> ghar)
                out_parts.append((cons, False, False))
            else:
                out_parts.append((cons + "a" + nasal, not nasal, False))
            continue

        if ch in (_ANUSVARA, _CHANDRABINDU):
            out_parts.append(("n", False, False))
            i += 1
            continue

        # Pass through ASCII/Latin/other characters unchanged
        out_parts.append((ch, False, False))
        i += 1

    # Medial schwa deletion: in sequences >= 3 syllables, drop inherent 'a' before a full CV syllable
    # when preceded by a vowel-ending syllable (e.g., स-क-ता -> sakta, आ-प-का -> aapka).
    if len(out_parts) >= 3:
        rebuilt: list[str] = []
        for idx, (txt, is_schwa, _) in enumerate(out_parts):
            if (
                is_schwa
                and 0 < idx < len(out_parts) - 1
                and txt.endswith("a")
                and len(txt) >= 2
            ):
                # Drop medial schwa if previous part ended with a vowel and next part has a vowel
                prev_txt = rebuilt[-1] if rebuilt else ""
                if prev_txt and prev_txt[-1] in "aeiou":
                    rebuilt.append(txt[:-1])
                    continue
            rebuilt.append(txt)
        return "".join(rebuilt)

    return "".join(part for part, _, _ in out_parts)


def transliterate_word_to_hinglish(text: str) -> str:
    """Transliterate a single caption word (preserving leading/trailing punctuation and non-Hindi words)."""
    if not text or not contains_devanagari(text):
        return text
    m = _WORD_EDGE_PUNCT_RE.match(text)
    if not m:
        return _transliterate_devanagari_word(text)
    prefix, core, suffix = m.group(1), m.group(2), m.group(3)
    # Normalize Hindi danda in suffix
    suffix = suffix.replace("।", ".").replace("॥", ".")
    if not core or not contains_devanagari(core):
        return f"{prefix}{core}{suffix}"
    return f"{prefix}{_transliterate_devanagari_word(core)}{suffix}"


def transliterate_text_to_hinglish(text: str) -> str:
    """Transliterate a Hindi/mixed-language string to natural Roman Hinglish."""
    if not text or not contains_devanagari(text):
        return text
    tokens = text.split(" ")
    return " ".join(transliterate_word_to_hinglish(tok) for tok in tokens)


def transliterate_transcript_to_hinglish(transcript: Transcript) -> Transcript:
    """Convert a Devanagari Hindi Transcript to Roman Hinglish, preserving all word timestamps."""
    if transcript.is_empty:
        return transcript

    new_segments: list[Segment] = []
    for seg in transcript.segments:
        new_words: list[Word] = [
            dataclasses.replace(w, text=transliterate_word_to_hinglish(w.text))
            for w in seg.words
        ]
        if new_words:
            new_text = " ".join(w.text for w in new_words if w.text)
        else:
            new_text = transliterate_text_to_hinglish(seg.text)
        new_segments.append(
            dataclasses.replace(seg, text=new_text, words=new_words)
        )
    return dataclasses.replace(transcript, segments=new_segments)
