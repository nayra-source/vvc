from __future__ import annotations

import bisect
import json
import logging
import re
from dataclasses import dataclass

import requests
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

from vvc.analysis.audio import clamp01, norm, pace_score
from vvc.config import HOOK_WINDOW_SEC
from vvc.core.events import LogFn
from vvc.models import Transcript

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
