from __future__ import annotations

import bisect
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import requests
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from vvc.analysis.audio import clamp01, norm, pace_score
from vvc.analysis.translate import (
    PREFER_NLLB_LANGS,
    NllbTranslator,
    TranslationOutcome,
    normalize_iso_lang,
    to_nllb_code,
)
from vvc.languages import tokenize_caption_text
from vvc.config import HOOK_WINDOW_SEC
from vvc.core.events import LogFn
from vvc.models import Segment, Transcript, Word

logger = logging.getLogger("vvc.analysis.text")

# --------------------------------------------------------------------------- #
# Power words and question starters (ported from viral_clip_detector)
# --------------------------------------------------------------------------- #
POWER_WORDS: set[str] = {
    "secret", "secrets", "mistake", "mistakes", "never", "why", "stop", "insane",
    "crazy", "shocking", "truth", "nobody", "everyone", "warning", "hack", "hacks",
    "free", "proven", "biggest", "worst", "best", "fastest", "unbelievable", "wait",
    "watch", "exposed", "wrong", "dangerous", "banned", "illegal", "million",
    "millionaire", "money", "love", "hate", "fear", "dead", "killed", "destroyed",
    "changed", "win", "lose", "fail", "impossible", "unreal", "obsessed", "scary",
}

QUESTION_STARTERS: set[str] = {
    "why", "how", "what", "did", "do", "does", "have", "can", "are", "is",
    "who", "ever", "imagine", "ready", "guess",
}


@dataclass(frozen=True)
class TextScore:
    """Text-based hook, emotion, and pacing evaluation result."""
    score: float      # 0..100
    hook: float       # 0..100
    sentiment: float  # 0..100
    pacing: float     # 0..100
    wpm: float
    hook_text: str
    mode: str         # "llm" | "heuristic"


class OllamaClient:
    """Client for local Ollama LLM rating."""

    def __init__(self, url: str, model: str, log: LogFn) -> None:
        self.url = url.rstrip("/")
        self.model = model
        self.log = log

    def available(self) -> bool:
        """Check if Ollama server is running and pick an installed model automatically."""
        try:
            resp = requests.get(f"{self.url}/api/tags", timeout=1.5)
            if resp.status_code != 200:
                return False
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            if not models:
                return False
            base_target = self.model.split(":")[0].lower()
            matched = next((m for m in models if m.lower().startswith(base_target)), None)
            self.model = matched or models[0]
            return True
        except Exception:
            return False

    def rate(self, hook_text: str, full_text: str) -> float | None:
        """Query LLM to rate opening hook and narrative engagement (returns 0..100 or None)."""
        prompt = (
            "You are an expert short-form video editor for TikTok and YouTube Shorts.\n"
            f"Evaluate this opening hook (first 5s): \"{hook_text}\"\n"
            f"Full clip transcript: \"{full_text}\"\n\n"
            "Score on a 1-10 integer scale:\n"
            "- hook: How irresistibly does it grab attention in the first 3 seconds?\n"
            "- emotion: Emotional resonance or intensity\n"
            "- curiosity: Curiosity gap created\n\n"
            "Respond ONLY with a valid JSON object matching this exact schema:\n"
            "{\"hook\": 8, \"emotion\": 7, \"curiosity\": 9}"
        )

        try:
            resp = requests.post(
                f"{self.url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": 0.0},
                },
                timeout=30.0,
            )
            if resp.status_code != 200:
                return None

            body = resp.json()
            raw_response = body.get("response", "")
            data = json.loads(raw_response)

            h = float(data.get("hook", 5))
            e = float(data.get("emotion", 5))
            c = float(data.get("curiosity", 5))

            h = max(1.0, min(10.0, h))
            e = max(1.0, min(10.0, e))
            c = max(1.0, min(10.0, c))

            weighted = (0.50 * h + 0.25 * e + 0.25 * c) * 10.0
            return round(clamp01(weighted / 100.0) * 100.0, 1)
        except Exception as exc:
            self.log(f"Ollama rating error: {exc}")
            return None

    def translate_segments(
        self,
        texts: list[str],
        target_lang: str,
        source_lang: str | None,
        cancel: Any | None = None,
    ) -> list[str] | None:
        """Batch-translate segment texts into target_lang via local Ollama with retries and strict JSON checks."""
        if not texts:
            return []
        src_label = source_lang or "detected"
        chunk_size = 10
        backoff_delays = (0.5, 1.5)
        out: list[str] = []
        for i in range(0, len(texts), chunk_size):
            if cancel is not None:
                cancel.raise_if_cancelled()
            chunk = texts[i : i + chunk_size]
            prompt = (
                f"Translate each numbered line from '{src_label}' to language code '{target_lang}'. "
                "Keep the exact same number of items in the same order, concise and natural for short-form video captions.\n"
                f"Input JSON array: {json.dumps(chunk, ensure_ascii=False)}\n"
                'Respond ONLY with a valid JSON object: {"translations": ["..."]}'
            )
            chunk_result: list[str] | None = None
            max_attempts = 1 + len(backoff_delays)
            for attempt in range(max_attempts):
                if cancel is not None:
                    cancel.raise_if_cancelled()
                try:
                    resp = requests.post(
                        f"{self.url}/api/generate",
                        json={
                            "model": self.model,
                            "prompt": prompt,
                            "stream": False,
                            "format": "json",
                            "keep_alive": "5m",
                            "options": {"temperature": 0.1},
                        },
                        timeout=45.0,
                    )
                    if resp.status_code == 200:
                        data = json.loads(resp.json().get("response", ""))
                        items = data.get("translations") if isinstance(data, dict) else None
                        if (
                            isinstance(items, list)
                            and len(items) == len(chunk)
                            and all(isinstance(x, str) and (bool(x.strip()) or not orig.strip()) for x, orig in zip(items, chunk, strict=True))
                        ):
                            chunk_result = [x.strip() or orig for x, orig in zip(items, chunk, strict=True)]
                            break
                except Exception as exc:
                    if cancel is not None and cancel.is_set():
                        raise
                    self.log(f"Ollama translation attempt {attempt + 1}/{max_attempts} failed ({target_lang}): {exc}")
                if attempt < len(backoff_delays):
                    time.sleep(backoff_delays[attempt])
            if chunk_result is None:
                return None
            out.extend(chunk_result)
        return out


def retime_translated_segment(orig_seg: Segment, translated_text: str, *, language: str | None = None) -> Segment:
    """Distribute word timestamps proportionally across orig_seg's [start, end] window."""
    clean = " ".join(translated_text.split()).strip()
    if not clean:
        return orig_seg
    tokens = tokenize_caption_text(clean, language)
    if not tokens:
        return orig_seg
    t0 = float(orig_seg.start)
    t1 = max(t0 + 0.05, float(orig_seg.end))
    span = t1 - t0
    weights = [max(1, len(tok)) for tok in tokens]
    total_w = float(sum(weights))
    words: list[Word] = []
    cur = t0
    for tok, w in zip(tokens, weights, strict=True):
        dur = span * (w / total_w)
        nxt = min(t1, cur + dur)
        words.append(Word(text=tok, start=round(cur, 3), end=round(max(cur + 0.01, nxt), 3), prob=1.0))
        cur = nxt
    return Segment(text=clean, start=orig_seg.start, end=orig_seg.end, words=words)


def build_translations_with_status(
    transcript: Transcript,
    target_languages: tuple[str, ...],
    llm: OllamaClient | None,
    nllb: NllbTranslator | None = None,
    cancel: Any | None = None,
    on_progress: Any | None = None,
    log: Any | None = None,
) -> TranslationOutcome:
    """Pre-generate timed Transcript entries using 100% local Ollama + offline NLLB fallback chain."""
    source_lang = normalize_iso_lang(transcript.language)
    translations: dict[str, Transcript] = {"auto": transcript}
    if source_lang is not None:
        translations[source_lang] = transcript

    if transcript.is_empty:
        for lang in target_languages:
            norm_lang = normalize_iso_lang(lang)
            if norm_lang is not None:
                translations.setdefault(norm_lang, Transcript(language=norm_lang, segments=[]))
        return TranslationOutcome(translations=translations, engine_used="source", unavailable_reason=None)

    seg_texts = [seg.text for seg in transcript.segments]
    total = max(1, len(target_languages))
    engines_used: set[str] = set()
    last_reason: str | None = None
    chunk_size = 10

    for idx, raw_lang in enumerate(target_languages):
        if cancel is not None:
            cancel.raise_if_cancelled()
        lang = normalize_iso_lang(raw_lang)
        if lang is None:
            last_reason = "unsupported_language"
            continue
        if on_progress is not None:
            on_progress(idx / total, f"Preparing captions ({lang})...")
        if source_lang is not None and lang == source_lang:
            translations[lang] = transcript
            engines_used.add("source")
            continue

        nllb_ok = (
            nllb is not None
            and nllb.available()
            and source_lang is not None
            and to_nllb_code(source_lang) is not None
            and to_nllb_code(lang) is not None
        )
        ollama_ok = llm is not None

        if not nllb_ok and not ollama_ok:
            if source_lang is None or to_nllb_code(source_lang) is None or to_nllb_code(lang) is None:
                last_reason = "unsupported_language"
            elif nllb is not None and not nllb.available():
                last_reason = "nllb_not_installed"
            else:
                last_reason = "ollama_offline"
            if log is not None:
                log(f"Offline translation skipped for '{lang}' ({last_reason})")
            continue

        prefer_nllb = nllb_ok and (
            lang in PREFER_NLLB_LANGS or (source_lang is not None and source_lang in PREFER_NLLB_LANGS)
        )
        order = ("nllb", "ollama") if prefer_nllb else ("ollama", "nllb")

        translated_all: list[str] = []
        failed = False
        for c_start in range(0, len(seg_texts), chunk_size):
            if cancel is not None:
                cancel.raise_if_cancelled()
            chunk = seg_texts[c_start : c_start + chunk_size]
            chunk_out: list[str] | None = None
            for eng in order:
                if eng == "ollama" and ollama_ok and llm is not None:
                    chunk_out = llm.translate_segments(chunk, target_lang=lang, source_lang=source_lang, cancel=cancel)
                    if chunk_out is not None and len(chunk_out) == len(chunk):
                        engines_used.add("ollama")
                        break
                    chunk_out = None
                elif eng == "nllb" and nllb_ok and nllb is not None:
                    chunk_out = nllb.translate_segments(chunk, target_lang=lang, source_lang=source_lang, cancel=cancel)
                    if chunk_out is not None and len(chunk_out) == len(chunk):
                        engines_used.add("nllb")
                        break
                    chunk_out = None
            if chunk_out is None:
                failed = True
                break
            translated_all.extend(chunk_out)

        if failed or len(translated_all) != len(transcript.segments):
            last_reason = "translation_failed"
            if log is not None:
                log(f"Offline translation failed for '{lang}'; keeping source captions")
            continue

        new_segs = [
            retime_translated_segment(seg, txt, language=lang)
            for seg, txt in zip(transcript.segments, translated_all, strict=True)
        ]
        translations[lang] = Transcript(language=lang, segments=new_segs)

    if on_progress is not None:
        on_progress(1.0, "Captions ready")

    non_source = engines_used - {"source"}
    if len(non_source) > 1:
        engine_used = "mixed"
    elif len(non_source) == 1:
        engine_used = next(iter(non_source))
    elif "source" in engines_used and last_reason is None:
        engine_used = "source"
    else:
        engine_used = "none"

    return TranslationOutcome(
        translations=translations,
        engine_used=engine_used,
        unavailable_reason=last_reason if engine_used == "none" else None,
    )


def translate_single_language(
    transcript: Transcript,
    target_language: str,
    llm: OllamaClient | None,
    nllb: NllbTranslator | None = None,
    cancel: Any | None = None,
    on_progress: Any | None = None,
    log: Any | None = None,
) -> tuple[Transcript | None, str, str | None]:
    """Translate `transcript` into a single `target_language`, returning `(translated_tr, engine_used, unavailable_reason)`."""
    norm_target = normalize_iso_lang(target_language)
    if norm_target is None:
        return None, "none", "unsupported_language"
    outcome = build_translations_with_status(
        transcript=transcript,
        target_languages=(norm_target,),
        llm=llm,
        nllb=nllb,
        cancel=cancel,
        on_progress=on_progress,
        log=log,
    )
    return outcome.translations.get(norm_target), outcome.engine_used, outcome.unavailable_reason


def build_multilang_translations(
    transcript: Transcript,
    target_languages: tuple[str, ...],
    llm: OllamaClient | None,
    nllb: NllbTranslator | None = None,
    cancel: Any | None = None,
    on_progress: Any | None = None,
    log: Any | None = None,
) -> dict[str, Transcript]:
    """Return pre-generated timed Transcript dict for target_languages."""
    return build_translations_with_status(
        transcript=transcript,
        target_languages=target_languages,
        llm=llm,
        nllb=nllb,
        cancel=cancel,
        on_progress=on_progress,
        log=log,
    ).translations


class TextScorer:
    """Fast, precomputed heuristic text scorer with VADER sentiment and binary-search word indexing."""

    def __init__(self, transcript: Transcript) -> None:
        self.transcript = transcript
        self.words = transcript.all_words()
        self.word_mids = [(w.start + w.end) * 0.5 for w in self.words]

        # VADER initialization
        vader = SentimentIntensityAnalyzer()
        self.segment_sentiments: list[float] = []
        for s in transcript.segments:
            # Emotional intensity = absolute compound polarity
            score = abs(vader.polarity_scores(s.text)["compound"])
            self.segment_sentiments.append(score)

        self.segment_starts = [s.start for s in transcript.segments]
        self.segment_ends = [s.end for s in transcript.segments]

        lang = (transcript.language or "").lower()
        self.is_english = lang.startswith("en") or lang == ""

    def score(self, t0: float, t1: float) -> TextScore:
        """Compute heuristic hook, emotional sentiment, and pacing score for time window [t0, t1]."""
        if not self.words:
            return TextScore(
                score=20.0,
                hook=20.0,
                sentiment=20.0,
                pacing=20.0,
                wpm=0.0,
                hook_text="",
                mode="heuristic",
            )

        # Slice words in window [t0, t1] by midpoint using bisect
        i0 = bisect.bisect_left(self.word_mids, t0)
        i1 = bisect.bisect_right(self.word_mids, t1)
        words = self.words[i0:i1]

        if not words:
            return TextScore(
                score=20.0,
                hook=20.0,
                sentiment=20.0,
                pacing=20.0,
                wpm=0.0,
                hook_text="",
                mode="heuristic",
            )

        # Compute WPM
        speech_dur = max(words[-1].end - words[0].start, 1.0)
        wpm = round((len(words) / speech_dur) * 60.0, 1)

        # Hook words within first HOOK_WINDOW_SEC seconds
        hook_cutoff = t0 + HOOK_WINDOW_SEC
        hook_words = [w for w in words if (w.start + w.end) * 0.5 <= hook_cutoff]
        hook_tokens = [re.sub(r"[^\w]", "", w.text.lower()) for w in hook_words]
        hook_tokens = [tok for tok in hook_tokens if tok]

        hook_text = " ".join(w.text for w in hook_words).strip()
        all_tokens = [re.sub(r"[^\w]", "", w.text.lower()) for w in words]
        all_tokens = [tok for tok in all_tokens if tok]

        # ------------------------------------------------------------------- #
        # Heuristic Hook Scoring (0..100)
        # Ported from viral_clip_detector.HookAnalyzer._heuristic_score
        # ------------------------------------------------------------------- #
        pts_pw = 0.0
        pts_q = 0.0
        pts_num = 0.0
        pts_fast = 0.0
        pts_punchy = 0.0

        if self.is_english:
            # Power words in hook (up to 30 pts)
            pw_count = sum(1 for tok in hook_tokens if tok in POWER_WORDS)
            pts_pw = min(30.0, pw_count * 15.0)

            # Question or mystery in hook (up to 20 pts)
            has_q = any(tok in QUESTION_STARTERS for tok in hook_tokens[:4]) or ("?" in hook_text)
            pts_q = 20.0 if has_q else 0.0

            # Numbers in hook (up to 10 pts)
            has_num = any(re.search(r"\d", tok) for tok in hook_tokens)
            pts_num = 10.0 if has_num else 0.0

            # Fast speech start (< 0.8s silence at start -> up to 15 pts)
            first_delay = max(0.0, words[0].start - t0)
            pts_fast = 15.0 * (1.0 - norm(first_delay, 0.0, 1.5))

            # Punchy opening sentence length (ideal 5-10 words -> up to 25 pts)
            hook_wc = len(hook_words)
            dist = abs(hook_wc - 8)
            pts_punchy = 25.0 * (1.0 - norm(float(dist), 0.0, 12.0))

            hook_pts = pts_pw + pts_q + pts_num + pts_fast + pts_punchy
        else:
            # Non-English transcripts: eliminate English lexicon-dependent components
            first_delay = max(0.0, words[0].start - t0)
            pts_fast = 40.0 * (1.0 - norm(first_delay, 0.0, 1.5))

            hook_wc = len(hook_words)
            dist = abs(hook_wc - 8)
            pts_punchy = 60.0 * (1.0 - norm(float(dist), 0.0, 12.0))
            hook_pts = pts_fast + pts_punchy

        hook_score = clamp01(hook_pts / 100.0) * 100.0

        # ------------------------------------------------------------------- #
        # Sentiment Intensity Scoring (0..100)
        # Mean |compound| blended with max intensity across overlapping segments
        # ------------------------------------------------------------------- #
        intensities: list[float] = []
        for s_idx, (s_start, s_end) in enumerate(zip(self.segment_starts, self.segment_ends, strict=False)):
            if s_end >= t0 and s_start <= t1:
                intensities.append(self.segment_sentiments[s_idx])

        if intensities:
            mean_int = float(sum(intensities) / len(intensities))
            max_int = float(max(intensities))
            blended_int = 0.60 * mean_int + 0.40 * max_int
            sentiment_score = norm(blended_int, 0.05, 0.85) * 100.0
        else:
            sentiment_score = 30.0

        # ------------------------------------------------------------------- #
        # Pacing Score (0..100)
        # ------------------------------------------------------------------- #
        pacing_score = pace_score(wpm) * 100.0

        # Final Heuristic Blend: 50% hook + 25% sentiment + 25% pacing
        final_score = 0.50 * hook_score + 0.25 * sentiment_score + 0.25 * pacing_score

        return TextScore(
            score=round(final_score, 1),
            hook=round(hook_score, 1),
            sentiment=round(sentiment_score, 1),
            pacing=round(pacing_score, 1),
            wpm=wpm,
            hook_text=hook_text,
            mode="heuristic",
        )


def llm_blend(heuristic: TextScore, llm_score: float | None) -> TextScore:
    """Blend heuristic text score with LLM hook score (65% LLM, 35% heuristic)."""
    if llm_score is None:
        return heuristic

    blended = 0.65 * llm_score + 0.35 * heuristic.score
    return TextScore(
        score=round(blended, 1),
        hook=round(llm_score, 1),
        sentiment=heuristic.sentiment,
        pacing=heuristic.pacing,
        wpm=heuristic.wpm,
        hook_text=heuristic.hook_text,
        mode="llm",
    )
