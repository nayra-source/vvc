"""Central language registry: single source of truth for ASR, translation, script validation, RTL, and fonts."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageSpec:
    """Metadata and pipeline behavior for a supported language."""

    code: str
    name: str
    asr_code: str | None
    nllb_code: str | None
    script: str
    unicode_ranges: tuple[tuple[int, int], ...]
    rtl: bool = False
    font_script: str = "latin"
    word_split_mode: str = "space"  # "space" | "cjk"
    post_process: str = "none"  # "none" | "hinglish"
    recommended_whisper_model: str = "base"
    prefer_nllb: bool = False
    ui_visible: bool = True
    preview_words: tuple[str, ...] = ("WAIT", "UNTIL", "YOU", "SEE", "THIS")


_LATIN_RANGES: tuple[tuple[int, int], ...] = (
    (0x0041, 0x005A),  # A-Z
    (0x0061, 0x007A),  # a-z
    (0x00C0, 0x024F),  # Latin-1 Supplement + Extended-A/B
    (0x1E00, 0x1EFF),  # Latin Extended Additional
)

_CYRILLIC_RANGES: tuple[tuple[int, int], ...] = (
    (0x0400, 0x04FF),  # Cyrillic
    (0x0500, 0x052F),  # Cyrillic Supplement
)

_DEVANAGARI_RANGES: tuple[tuple[int, int], ...] = (
    (0x0900, 0x097F),  # Devanagari
    (0xA8E0, 0xA8FF),  # Devanagari Extended
)

_BENGALI_RANGES: tuple[tuple[int, int], ...] = ((0x0980, 0x09FF),)
_GURMUKHI_RANGES: tuple[tuple[int, int], ...] = ((0x0A00, 0x0A7F),)
_GUJARATI_RANGES: tuple[tuple[int, int], ...] = ((0x0A80, 0x0AFF),)
_ORIYA_RANGES: tuple[tuple[int, int], ...] = ((0x0B00, 0x0B7F),)
_TAMIL_RANGES: tuple[tuple[int, int], ...] = ((0x0B80, 0x0BFF),)
_TELUGU_RANGES: tuple[tuple[int, int], ...] = ((0x0C00, 0x0C7F),)
_KANNADA_RANGES: tuple[tuple[int, int], ...] = ((0x0C80, 0x0CFF),)
_MALAYALAM_RANGES: tuple[tuple[int, int], ...] = ((0x0D00, 0x0D7F),)

_ARABIC_RANGES: tuple[tuple[int, int], ...] = (
    (0x0600, 0x06FF),  # Arabic
    (0x0750, 0x077F),  # Arabic Supplement
    (0x08A0, 0x08FF),  # Arabic Extended-A
    (0xFB50, 0xFDFF),  # Arabic Presentation Forms-A
    (0xFE70, 0xFEFF),  # Arabic Presentation Forms-B
)

_HANGUL_RANGES: tuple[tuple[int, int], ...] = (
    (0xAC00, 0xD7AF),  # Hangul Syllables
    (0x1100, 0x11FF),  # Hangul Jamo
    (0x3130, 0x318F),  # Hangul Compatibility Jamo
)

_JAPANESE_RANGES: tuple[tuple[int, int], ...] = (
    (0x3040, 0x309F),  # Hiragana
    (0x30A0, 0x30FF),  # Katakana
    (0x31F0, 0x31FF),  # Katakana Phonetic Extensions
    (0x4E00, 0x9FFF),  # CJK Unified Ideographs
    (0x3400, 0x4DBF),  # CJK Extension A
    (0xFF65, 0xFF9F),  # Halfwidth Katakana
)

_CHINESE_RANGES: tuple[tuple[int, int], ...] = (
    (0x4E00, 0x9FFF),  # CJK Unified Ideographs
    (0x3400, 0x4DBF),  # CJK Extension A
    (0xF900, 0xFAFF),  # CJK Compatibility Ideographs
)


LANGUAGE_REGISTRY: dict[str, LanguageSpec] = {
    "en": LanguageSpec(
        code="en",
        name="English",
        asr_code="en",
        nllb_code="eng_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="base",
        preview_words=("WAIT", "UNTIL", "YOU", "SEE", "THIS"),
    ),
    "es": LanguageSpec(
        code="es",
        name="Spanish",
        asr_code="es",
        nllb_code="spa_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="small",
        preview_words=("ESPERA", "HASTA", "VER", "ESTO"),
    ),
    "fr": LanguageSpec(
        code="fr",
        name="French",
        asr_code="fr",
        nllb_code="fra_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="small",
        preview_words=("ATTENDS", "DE", "VOIR", "ÇA"),
    ),
    "de": LanguageSpec(
        code="de",
        name="German",
        asr_code="de",
        nllb_code="deu_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="small",
        preview_words=("WARTE", "BIS", "DU", "DAS", "SIEHST"),
    ),
    "pt": LanguageSpec(
        code="pt",
        name="Portuguese",
        asr_code="pt",
        nllb_code="por_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="small",
        preview_words=("ESPERE", "ATÉ", "VER", "ISSO"),
    ),
    "it": LanguageSpec(
        code="it",
        name="Italian",
        asr_code="it",
        nllb_code="ita_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="small",
        preview_words=("ASPETTA", "DI", "VEDERE", "QUESTO"),
    ),
    "tr": LanguageSpec(
        code="tr",
        name="Turkish",
        asr_code="tr",
        nllb_code="tur_Latn",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        recommended_whisper_model="small",
        preview_words=("BUNU", "GÖRENE", "KADAR", "BEKLE"),
    ),
    "hi-latn": LanguageSpec(
        code="hi-latn",
        name="Hinglish (Roman)",
        asr_code="hi",
        nllb_code="hin_Deva",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        font_script="latin",
        post_process="hinglish",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("RUKO", "ZARA", "YEH", "DEKHO"),
    ),
    "hi-deva": LanguageSpec(
        code="hi-deva",
        name="Hindi (Devanagari)",
        asr_code="hi",
        nllb_code="hin_Deva",
        script="devanagari",
        unicode_ranges=_DEVANAGARI_RANGES,
        font_script="devanagari",
        post_process="none",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("रुको", "ज़रा", "यह", "देखो"),
    ),
    "hi": LanguageSpec(
        code="hi",
        name="Hinglish (Roman)",
        asr_code="hi",
        nllb_code="hin_Deva",
        script="latin",
        unicode_ranges=_LATIN_RANGES,
        font_script="latin",
        post_process="hinglish",
        recommended_whisper_model="small",
        prefer_nllb=True,
        ui_visible=False,
        preview_words=("RUKO", "ZARA", "YEH", "DEKHO"),
    ),
    "ur": LanguageSpec(
        code="ur",
        name="Urdu",
        asr_code="ur",
        nllb_code="urd_Arab",
        script="arabic",
        unicode_ranges=_ARABIC_RANGES,
        rtl=True,
        font_script="arabic",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("ذرا", "رکو", "یہ", "دیکھو"),
    ),
    "ja": LanguageSpec(
        code="ja",
        name="Japanese",
        asr_code="ja",
        nllb_code="jpn_Jpan",
        script="japanese",
        unicode_ranges=_JAPANESE_RANGES,
        font_script="cjk_jp",
        word_split_mode="cjk",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("これ", "を", "見て", "みて"),
    ),
    "ko": LanguageSpec(
        code="ko",
        name="Korean",
        asr_code="ko",
        nllb_code="kor_Hang",
        script="hangul",
        unicode_ranges=_HANGUL_RANGES,
        font_script="cjk_kr",
        word_split_mode="space",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("이걸", "꼭", "보세요"),
    ),
    "zh": LanguageSpec(
        code="zh",
        name="Chinese (Simplified)",
        asr_code="zh",
        nllb_code="zho_Hans",
        script="chinese",
        unicode_ranges=_CHINESE_RANGES,
        font_script="cjk_sc",
        word_split_mode="cjk",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("等等", "你看", "这个"),
    ),
    "zh-tw": LanguageSpec(
        code="zh-tw",
        name="Chinese (Traditional)",
        asr_code="zh",
        nllb_code="zho_Hant",
        script="chinese",
        unicode_ranges=_CHINESE_RANGES,
        font_script="cjk_tc",
        word_split_mode="cjk",
        recommended_whisper_model="small",
        prefer_nllb=True,
        ui_visible=False,
        preview_words=("等等", "你看", "這個"),
    ),
    "ar": LanguageSpec(
        code="ar",
        name="Arabic",
        asr_code="ar",
        nllb_code="arb_Arab",
        script="arabic",
        unicode_ranges=_ARABIC_RANGES,
        rtl=True,
        font_script="arabic",
        recommended_whisper_model="small",
        prefer_nllb=True,
        preview_words=("انتظر", "حتى", "ترى", "هذا"),
    ),
    "ru": LanguageSpec(
        code="ru",
        name="Russian",
        asr_code="ru",
        nllb_code="rus_Cyrl",
        script="cyrillic",
        unicode_ranges=_CYRILLIC_RANGES,
        font_script="cyrillic",
        recommended_whisper_model="small",
        preview_words=("ПОДОЖДИ", "ПОКА", "УВИДИШЬ", "ЭТО"),
    ),
    # Additional NLLB-supported languages (not in main UI dropdown by default)
    "zh-cn": LanguageSpec(
        code="zh-cn",
        name="Chinese (Simplified)",
        asr_code="zh",
        nllb_code="zho_Hans",
        script="chinese",
        unicode_ranges=_CHINESE_RANGES,
        font_script="cjk_sc",
        word_split_mode="cjk",
        recommended_whisper_model="small",
        prefer_nllb=True,
        ui_visible=False,
    ),
    "nl": LanguageSpec(
        code="nl", name="Dutch", asr_code="nl", nllb_code="nld_Latn",
        script="latin", unicode_ranges=_LATIN_RANGES, ui_visible=False,
    ),
    "pl": LanguageSpec(
        code="pl", name="Polish", asr_code="pl", nllb_code="pol_Latn",
        script="latin", unicode_ranges=_LATIN_RANGES, ui_visible=False,
    ),
    "uk": LanguageSpec(
        code="uk", name="Ukrainian", asr_code="uk", nllb_code="ukr_Cyrl",
        script="cyrillic", unicode_ranges=_CYRILLIC_RANGES, font_script="cyrillic",
        recommended_whisper_model="small", ui_visible=False,
    ),
    "vi": LanguageSpec(
        code="vi", name="Vietnamese", asr_code="vi", nllb_code="vie_Latn",
        script="latin", unicode_ranges=_LATIN_RANGES, recommended_whisper_model="small", ui_visible=False,
    ),
    "id": LanguageSpec(
        code="id", name="Indonesian", asr_code="id", nllb_code="ind_Latn",
        script="latin", unicode_ranges=_LATIN_RANGES, ui_visible=False,
    ),
    "th": LanguageSpec(
        code="th", name="Thai", asr_code="th", nllb_code="tha_Thai",
        script="thai", unicode_ranges=((0x0E00, 0x0E7F),), word_split_mode="cjk",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "te": LanguageSpec(
        code="te", name="Telugu", asr_code="te", nllb_code="tel_Telu",
        script="telugu", unicode_ranges=_TELUGU_RANGES, font_script="telugu",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "ta": LanguageSpec(
        code="ta", name="Tamil", asr_code="ta", nllb_code="tam_Taml",
        script="tamil", unicode_ranges=_TAMIL_RANGES, font_script="tamil",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "bn": LanguageSpec(
        code="bn", name="Bengali", asr_code="bn", nllb_code="ben_Beng",
        script="bengali", unicode_ranges=_BENGALI_RANGES, font_script="bengali",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "as": LanguageSpec(
        code="as", name="Assamese", asr_code="as", nllb_code="asm_Beng",
        script="bengali", unicode_ranges=_BENGALI_RANGES, font_script="bengali",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "mr": LanguageSpec(
        code="mr", name="Marathi", asr_code="mr", nllb_code="mar_Deva",
        script="devanagari", unicode_ranges=_DEVANAGARI_RANGES, font_script="devanagari",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "gu": LanguageSpec(
        code="gu", name="Gujarati", asr_code="gu", nllb_code="guj_Gujr",
        script="gujarati", unicode_ranges=_GUJARATI_RANGES, font_script="gujarati",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "or": LanguageSpec(
        code="or", name="Odia", asr_code=None, nllb_code="ory_Orya",
        script="oriya", unicode_ranges=_ORIYA_RANGES, font_script="oriya",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "kn": LanguageSpec(
        code="kn", name="Kannada", asr_code="kn", nllb_code="kan_Knda",
        script="kannada", unicode_ranges=_KANNADA_RANGES, font_script="kannada",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "ml": LanguageSpec(
        code="ml", name="Malayalam", asr_code="ml", nllb_code="mal_Mlym",
        script="malayalam", unicode_ranges=_MALAYALAM_RANGES, font_script="malayalam",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
    "pa": LanguageSpec(
        code="pa", name="Punjabi", asr_code="pa", nllb_code="pan_Guru",
        script="gurmukhi", unicode_ranges=_GURMUKHI_RANGES, font_script="gurmukhi",
        recommended_whisper_model="small", prefer_nllb=True, ui_visible=False,
    ),
}

UI_LANGUAGE_ORDER: tuple[str, ...] = (
    "en", "hi-deva", "hi-latn", "zh", "ja", "ko",
)


def migrate_legacy_language(code: str | None, hindi_caption_style: str | None = None) -> str | None:
    """Migrate legacy 'hi' + hindi_caption_style settings to 'hi-latn' / 'hi-deva'."""
    if code is None:
        return None
    cleaned = code.strip().lower().replace("_", "-")
    if not cleaned or cleaned == "auto":
        return None
    if cleaned == "hi":
        style = (hindi_caption_style or "hinglish").strip().lower()
        return "hi-deva" if style == "devanagari" else "hi-latn"
    return normalize_lang_code(cleaned)


def resolve_caption_language(settings_or_code: object) -> LanguageSpec | None:
    """Resolve the active LanguageSpec from AnalysisSettings or a language code string."""
    if isinstance(settings_or_code, str) or settings_or_code is None:
        return get_language(settings_or_code)
    lang = getattr(settings_or_code, "language", None)
    hi_style = getattr(settings_or_code, "hindi_caption_style", None)
    migrated = migrate_legacy_language(lang, hi_style)
    return get_language(migrated)


def get_ui_language_catalog() -> list[dict[str, object]]:
    """Return UI language dropdown entries derived directly from the central registry."""
    items: list[dict[str, object]] = [
        {
            "id": "auto",
            "label": "Auto-detect",
            "asr_code": None,
            "nllb_code": None,
            "script": "auto",
            "rtl": False,
            "cjk": False,
            "post_process": "none",
            "preview_words": ["WAIT", "UNTIL", "YOU", "SEE", "THIS"],
        }
    ]
    for code in UI_LANGUAGE_ORDER:
        spec = LANGUAGE_REGISTRY.get(code)
        if spec is None or not spec.ui_visible:
            continue
        items.append(
            {
                "id": spec.code,
                "label": spec.name,
                "asr_code": spec.asr_code,
                "nllb_code": spec.nllb_code,
                "script": spec.script,
                "rtl": spec.rtl,
                "cjk": spec.word_split_mode == "cjk",
                "post_process": spec.post_process,
                "preview_words": list(spec.preview_words),
            }
        )
    return items


def normalize_lang_code(code: str | None) -> str | None:
    """Normalize an ISO-639-1 / Whisper language code, returning None if empty or 'auto'."""
    if code is None:
        return None
    cleaned = code.strip().lower().replace("_", "-")
    if not cleaned or cleaned == "auto":
        return None
    if cleaned in LANGUAGE_REGISTRY:
        return cleaned
    base = cleaned.split("-", 1)[0]
    return base or None


def get_language(code: str | None) -> LanguageSpec | None:
    """Return the LanguageSpec for a language code, or None for auto/unknown."""
    norm = normalize_lang_code(code)
    if norm is None:
        return None
    return LANGUAGE_REGISTRY.get(norm)


def get_asr_code(code: str | None) -> str | None:
    """Return the Whisper ASR language code for a user language selection (None = auto-detect)."""
    norm = normalize_lang_code(code)
    if norm is None:
        return None
    spec = LANGUAGE_REGISTRY.get(norm)
    return spec.asr_code if spec is not None else norm


def get_nllb_code(code: str | None) -> str | None:
    """Return the FLORES-200 NLLB language code, or None if unsupported."""
    spec = get_language(code)
    return spec.nllb_code if spec is not None else None


def is_rtl_language(code: str | None) -> bool:
    """Return True if the language is written right-to-left (e.g., Arabic, Urdu)."""
    spec = get_language(code)
    return spec.rtl if spec is not None else False


def is_cjk_language(code: str | None) -> bool:
    """Return True if the language uses non-space-delimited CJK segmentation."""
    spec = get_language(code)
    return spec.word_split_mode == "cjk" if spec is not None else False


def recommended_model_for_language(
    code: str | None,
    configured_model: str,
    *,
    auto_upgrade: bool = True,
) -> str:
    """Return the effective Whisper model name for the target language.

    When `auto_upgrade` is True and `configured_model` is the lightweight default ('base'),
    non-English / weak languages automatically step up to `spec.recommended_whisper_model`
    (typically 'small') for reliable multilingual accuracy. Explicit user choices (e.g.
    'medium', 'large-v3', 'tiny') are respected.
    """
    if not auto_upgrade or configured_model != "base":
        return configured_model
    spec = get_language(code)
    if spec is None:
        return configured_model
    return spec.recommended_whisper_model


def _in_ranges(cp: int, ranges: tuple[tuple[int, int], ...]) -> bool:
    return any(lo <= cp <= hi for lo, hi in ranges)


def _is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        (0x3040 <= cp <= 0x30FF)  # Hiragana + Katakana
        or (0x3400 <= cp <= 0x4DBF)  # CJK Ext A
        or (0x4E00 <= cp <= 0x9FFF)  # CJK Unified
        or (0xF900 <= cp <= 0xFAFF)  # CJK Compatibility
    )


def tokenize_caption_text(text: str, language: str | None = None, *, cjk_chunk_size: int = 3) -> list[str]:
    """Split caption text into word-like tokens, segmenting unspaced CJK runs into short readable chunks."""
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return []
    raw_tokens = cleaned.split(" ")
    cjk_mode = is_cjk_language(language) or any(_is_cjk_char(ch) for ch in cleaned)
    if not cjk_mode:
        return raw_tokens

    cjk_punct = set("，。！？、；：「」『』（）【】…—,.!?")
    out: list[str] = []
    for tok in raw_tokens:
        cjk_count = sum(1 for ch in tok if _is_cjk_char(ch))
        if cjk_count <= cjk_chunk_size + 1:
            out.append(tok)
            continue
        buf: list[str] = []
        for ch in tok:
            buf.append(ch)
            if ch in cjk_punct or len(buf) >= cjk_chunk_size:
                # Avoid leaving a lone punctuation mark as its own token
                if ch in cjk_punct and len(buf) == 1 and out:
                    out[-1] = out[-1] + ch
                else:
                    out.append("".join(buf))
                buf = []
        if buf:
            if len(buf) == 1 and buf[0] in cjk_punct and out:
                out[-1] = out[-1] + buf[0]
            else:
                out.append("".join(buf))
    return [t for t in out if t]


def detect_dominant_font_script(text: str | None = None, language: str | None = None) -> str:
    """Return the dominant font_script for caption text, using `language` as secondary hint."""
    spec = get_language(language)
    hint = spec.font_script if spec is not None else "latin"

    if not text:
        return hint

    script_ranges: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
        ("devanagari", _DEVANAGARI_RANGES),
        ("bengali", _BENGALI_RANGES),
        ("gurmukhi", _GURMUKHI_RANGES),
        ("gujarati", _GUJARATI_RANGES),
        ("oriya", _ORIYA_RANGES),
        ("tamil", _TAMIL_RANGES),
        ("telugu", _TELUGU_RANGES),
        ("kannada", _KANNADA_RANGES),
        ("malayalam", _MALAYALAM_RANGES),
        ("arabic", _ARABIC_RANGES),
        ("cjk_kr", _HANGUL_RANGES),
        ("cjk_jp_kana", ((0x3040, 0x309F), (0x30A0, 0x30FF), (0x31F0, 0x31FF), (0xFF65, 0xFF9F))),
        ("cjk_han", _CHINESE_RANGES),
        ("cyrillic", _CYRILLIC_RANGES),
    )

    counts: dict[str, int] = {}
    for ch in text:
        cp = ord(ch)
        if cp < 0x0400:
            continue
        for script_key, ranges in script_ranges:
            if _in_ranges(cp, ranges):
                counts[script_key] = counts.get(script_key, 0) + 1
                break

    if not counts:
        return hint

    if counts.get("cjk_jp_kana", 0) > 0:
        counts["cjk_jp"] = counts.pop("cjk_jp_kana") + counts.pop("cjk_han", 0)
    elif "cjk_han" in counts:
        # Han-only text uses the language code as hint; default without hint is cjk_sc.
        han_key = hint if hint in ("cjk_jp", "cjk_sc", "cjk_tc", "cjk_kr") else "cjk_sc"
        counts[han_key] = counts.pop("cjk_han")

    return max(counts.items(), key=lambda item: item[1])[0]


def validate_script(
    text: str,
    code: str,
    *,
    hindi_style: str = "hinglish",
    min_ratio: float = 0.70,
) -> tuple[bool, float, str]:
    """Check whether `text` matches the expected Unicode script for `code`.

    Returns `(ok, ratio, reason)` where `ratio` is the fraction of letter characters
    in the expected script ranges. For Hindi in Hinglish mode, any Devanagari or Arabic
    character causes immediate failure.
    """
    norm = normalize_lang_code(code)
    if norm is None:
        return True, 1.0, "auto"
    spec = LANGUAGE_REGISTRY.get(norm)
    if spec is None:
        return True, 1.0, "unknown_lang"

    if norm == "hi":
        norm = "hi-deva" if hindi_style == "devanagari" else "hi-latn"
        spec = LANGUAGE_REGISTRY[norm]

    expected_ranges = spec.unicode_ranges

    letters = [ch for ch in text if unicodedata.category(ch).startswith("L")]
    if not letters:
        return False, 0.0, "no_letters"

    if norm == "hi-latn":
        for ch in letters:
            cp = ord(ch)
            if _in_ranges(cp, _DEVANAGARI_RANGES) or _in_ranges(cp, _ARABIC_RANGES):
                return False, 0.0, "unexpected_devanagari_or_arabic_in_hinglish"
    elif norm == "hi-deva":
        for ch in letters:
            if _in_ranges(ord(ch), _ARABIC_RANGES):
                return False, 0.0, "unexpected_arabic_in_hindi_devanagari"

    matched = sum(1 for ch in letters if _in_ranges(ord(ch), expected_ranges))
    ratio = matched / len(letters)
    if ratio < min_ratio:
        return False, ratio, f"script_mismatch:{ratio:.2f}<{min_ratio:.2f}"
    return True, ratio, "ok"
