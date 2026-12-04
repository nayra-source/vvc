"""Offline local translation via CTranslate2 NLLB-200 and ISO/FLORES-200 routing."""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vvc.core.events import CancelToken
from vvc.languages import (
    LANGUAGE_REGISTRY,
    get_nllb_code,
    normalize_lang_code,
)
from vvc.models import Transcript

logger = logging.getLogger("vvc.analysis.translate")

# Mapping from Whisper / ISO-639-1 codes to NLLB FLORES-200 language codes (derived from central registry).
ISO_TO_NLLB: dict[str, str] = {
    code: spec.nllb_code
    for code, spec in LANGUAGE_REGISTRY.items()
    if spec.nllb_code is not None
}

# Quality routing table: languages where NLLB is preferred over small Ollama models (e.g. qwen2.5:3b)
# when NLLB is installed locally.
PREFER_NLLB_LANGS: frozenset[str] = frozenset(
    code for code, spec in LANGUAGE_REGISTRY.items() if spec.prefer_nllb
)

REQUIRED_NLLB_FILES: tuple[str, ...] = (
    "config.json",
    "model.bin",
    "shared_vocabulary.txt",
    "tokenizer.json",
)


def normalize_iso_lang(code: str | None) -> str | None:
    """Normalize an ISO-639-1 / Whisper language code, returning None if empty/auto."""
    return normalize_lang_code(code)


def to_nllb_code(iso_code: str | None) -> str | None:
    """Map an ISO-639-1 / Whisper language code to a FLORES-200 code, or None if unsupported."""
    return get_nllb_code(iso_code)


@dataclass(frozen=True)
class TranslationOutcome:
    """Result of building translations for a transcript."""

    translations: dict[str, Transcript]
    engine_used: str  # "ollama" | "nllb" | "mixed" | "none" | "source"
    unavailable_reason: str | None = None  # "ollama_offline" | "nllb_not_installed" | "unsupported_language" | "translation_failed"


_NLLB_CACHE_LOCK = threading.Lock()
_NLLB_CACHE: dict[tuple[str, str, str], tuple[Any, Any]] = {}


def clear_nllb_cache() -> None:
    """Clear cached CTranslate2 NLLB translator/tokenizer instances."""
    with _NLLB_CACHE_LOCK:
        _NLLB_CACHE.clear()


class NllbTranslator:
    """100% offline NLLB-200 distilled (600M) translator backed by CTranslate2 + tokenizers."""

    def __init__(
        self,
        model_dir: Path,
        device: str = "cpu",
        compute_type: str = "int8",
    ) -> None:
        self.model_dir = Path(model_dir)
        self.device = device
        self.compute_type = compute_type

    def available(self) -> bool:
        """Return True when required model files exist and ctranslate2 + tokenizers are importable."""
        if not self.model_dir.is_dir():
            return False
        for fname in REQUIRED_NLLB_FILES:
            fpath = self.model_dir / fname
            if not fpath.is_file() or fpath.stat().st_size <= 0:
                return False
        try:
            import ctranslate2  # noqa: F401
            import tokenizers  # noqa: F401
        except Exception:
            return False
        return True

    def _load(self) -> tuple[Any, Any]:
        key = (str(self.model_dir.resolve()), self.device, self.compute_type)
        with _NLLB_CACHE_LOCK:
            cached = _NLLB_CACHE.get(key)
        if cached is not None:
            return cached

        import ctranslate2
        from tokenizers import Tokenizer

        cores = os.cpu_count() or 4
        intra_threads = max(2, cores - 2) if self.device == "cpu" else 0
        translator = ctranslate2.Translator(
            str(self.model_dir),
            device=self.device,
            compute_type=self.compute_type,
            intra_threads=intra_threads,
        )
        tokenizer = Tokenizer.from_file(str(self.model_dir / "tokenizer.json"))
        with _NLLB_CACHE_LOCK:
            _NLLB_CACHE[key] = (translator, tokenizer)
        return translator, tokenizer

    def translate_segments(
        self,
        texts: list[str],
        target_lang: str,
        source_lang: str | None,
        cancel: CancelToken | None = None,
    ) -> list[str] | None:
        """Translate a list of segment texts offline using NLLB-200 CT2.

        Returns None if source/target language is unsupported, model is missing, or translation fails.
        """
        if not texts:
            return []
        src_nllb = to_nllb_code(source_lang)
        tgt_nllb = to_nllb_code(target_lang)
        if src_nllb is None or tgt_nllb is None:
            return None
        if not self.available():
            return None

        try:
            translator, tokenizer = self._load()
        except Exception as exc:
            logger.warning("Failed to load NLLB model: %s", exc)
            return None

        batch_size = 8
        out: list[str] = []
        try:
            for i in range(0, len(texts), batch_size):
                if cancel is not None:
                    cancel.raise_if_cancelled()
                chunk = texts[i : i + batch_size]
                batch_tokens: list[list[str]] = []
                for txt in chunk:
                    enc = tokenizer.encode(txt, add_special_tokens=False)
                    toks = [tokenizer.id_to_token(tid) for tid in enc.ids]
                    toks = [t for t in toks if t is not None]
                    batch_tokens.append([src_nllb, *toks, "</s>"])

                target_prefixes = [[tgt_nllb] for _ in chunk]
                results = translator.translate_batch(
                    batch_tokens,
                    target_prefix=target_prefixes,
                    beam_size=4,
                    max_decoding_length=256,
                )
                if len(results) != len(chunk):
                    return None
                for orig, res in zip(chunk, results, strict=True):
                    hyp = list(res.hypotheses[0]) if res.hypotheses else []
                    if hyp and hyp[0] == tgt_nllb:
                        hyp = hyp[1:]
                    if hyp and hyp[-1] == "</s>":
                        hyp = hyp[:-1]
                    out_ids = [tokenizer.token_to_id(t) for t in hyp]
                    clean_ids = [int(tid) for tid in out_ids if tid is not None]
                    decoded = str(tokenizer.decode(clean_ids, skip_special_tokens=True)).strip()
                    out.append(decoded or orig)
            return out
        except Exception as exc:
            if cancel is not None and cancel.is_set():
                raise
            logger.warning("NLLB translation error (%s -> %s): %s", src_nllb, tgt_nllb, exc)
            return None
