"""Model registry, language/script drift heuristics, consensus voting, and vocalise guards."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

import numpy as np

from ..lyrics_schema import classify_vocal_event, normalize_vocable_elongation

WHISPER_LARGE_V3_REPO = "openai/whisper-large-v3"
QWEN3_ASR_ID = "qwen3-asr-1.7b"
QWEN3_ASR_REPO = "Qwen/Qwen3-ASR-1.7B"

MODEL_REPO_BY_ID: dict[str, str] = {
    "whisper-large-v3": WHISPER_LARGE_V3_REPO,
    QWEN3_ASR_ID: QWEN3_ASR_REPO,
}

SONGSCRIPTION_MODEL_SPECS: tuple[dict[str, str], ...] = (
    {
        "id": QWEN3_ASR_ID,
        "label": "Qwen3-ASR 1.7B + Whisper Align (Khuyên dùng · Nhận dạng giọng hát trên GPU)",
    },
    {
        "id": "whisper-large-v3",
        "label": "Whisper Large v3 (OpenAI · Chạy thuần GPU không cần API)",
    },
)

DEFAULT_MODEL_ID = QWEN3_ASR_ID

ISO_TO_WHISPER_LANG: dict[str, str] = {
    "en": "english",
    "zh": "chinese",
    "yue": "cantonese",
    "ja": "japanese",
    "ko": "korean",
    "vi": "vietnamese",
    "fr": "french",
    "es": "spanish",
    "de": "german",
    "it": "italian",
    "pt": "portuguese",
    "ru": "russian",
    "th": "thai",
    "id": "indonesian",
}

WHISPER_LANG_TO_ISO: dict[str, str] = {v: k for k, v in ISO_TO_WHISPER_LANG.items()}
WHISPER_LANG_TO_ISO["mandarin"] = "zh"

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_NON_LATIN_DRIFT_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
    r"\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u0900-\u097f\u0370-\u03ff]"
)
_OTHER_NON_CJK_SCRIPT_RE = re.compile(r"[\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u0900-\u097f\u0370-\u03ff]")
_LATIN_SCRIPT_LANGS = frozenset(
    {"en", "vi", "fr", "es", "de", "it", "pt", "id", "nl", "sv", "da", "fi", "pl", "cs", "fil", "ms", "hu", "ro", "tr"}
)
_NON_LATIN_SCRIPT_LANGS = frozenset({"ja", "ko", "zh", "yue", "th", "ru", "uk", "mk", "ar", "fa", "hi", "el"})
_JA_HIRAGANA_RE = re.compile(r"[\u3041-\u3096]")
_JA_KATAKANA_RE = re.compile(r"[\u30a1-\u30f6ー]")
_JA_NO_SPLIT_BEFORE = frozenset("っゃゅょぁぃぅぇぉーをがはにでのともへてただな")
_JA_GOOD_SPLIT_AFTER = frozenset("はがをにでともへてねよなのかさぞ")
_PUNCT_ONLY_RE = re.compile(r"^[\s\.,!?;:'\"\-~…♪♫()\[\]【】「」『』、。！？・]+$")
_VOCAL_TOKEN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]|[^\W_]+", re.UNICODE)


def _infer_strong_script_lang(text: str, current_iso: str = "") -> str:
    """Correct obvious language mislabels using unmistakable Unicode & JIS/GB2312 script evidence."""
    from ..lyrics_service import (
        ARABIC_CHAR,
        CYRILLIC_CHAR,
        DEVANAGARI_CHAR,
        GREEK_CHAR,
        JA_KANA,
        KO_HANGUL,
        TH_THAI,
        VI_DIACRITICS,
        ZH_HAN,
        has_japanese_exclusive_kanji,
        has_simplified_chinese_exclusive,
    )

    norm = unicodedata.normalize("NFC", str(text or ""))
    if not norm:
        return current_iso
    cur = (current_iso or "").strip().lower()
    if JA_KANA.search(norm):
        return "ja"
    if KO_HANGUL.search(norm):
        return "ko"
    if TH_THAI.search(norm):
        return "th"
    if CYRILLIC_CHAR.search(norm):
        return cur if cur in ("ru", "uk", "mk", "bg", "sr") else "ru"
    if ARABIC_CHAR.search(norm):
        return cur if cur in ("ar", "fa", "ur") else "ar"
    if DEVANAGARI_CHAR.search(norm):
        return "hi"
    if GREEK_CHAR.search(norm):
        return "el"
    if VI_DIACRITICS.search(norm):
        return "vi"
    if ZH_HAN.search(norm):
        has_jp_k = has_japanese_exclusive_kanji(norm)
        has_zh_s = has_simplified_chinese_exclusive(norm)
        if has_jp_k and not has_zh_s:
            return "ja"
        if has_zh_s and not has_jp_k:
            return "zh"
        if cur not in ("ja", "ko", "zh", "yue"):
            return "zh"
    return current_iso


def _infer_title_language_hint(track_title: str) -> str | None:
    """Return a gentle language prior ONLY for unmistakable native scripts in the NFC-normalized track title."""
    from ..lyrics_service import (
        ARABIC_CHAR,
        CYRILLIC_CHAR,
        DEVANAGARI_CHAR,
        GREEK_CHAR,
        JA_KANA,
        KO_HANGUL,
        TH_THAI,
        VI_DIACRITICS,
        has_japanese_exclusive_kanji,
        has_simplified_chinese_exclusive,
    )

    raw = unicodedata.normalize("NFC", str(track_title or "")).strip()
    if not raw:
        return None
    if JA_KANA.search(raw):
        return "ja"
    if KO_HANGUL.search(raw):
        return "ko"
    if TH_THAI.search(raw):
        return "th"
    if CYRILLIC_CHAR.search(raw):
        return "ru"
    if ARABIC_CHAR.search(raw):
        return "ar"
    if DEVANAGARI_CHAR.search(raw):
        return "hi"
    if GREEK_CHAR.search(raw):
        return "el"
    if VI_DIACRITICS.search(raw):
        return "vi"
    has_jp_k = has_japanese_exclusive_kanji(raw)
    has_zh_s = has_simplified_chinese_exclusive(raw)
    if has_jp_k and not has_zh_s:
        return "ja"
    if has_zh_s and not has_jp_k:
        return "zh"
    if "ß" in raw:
        return "de"
    if any(ch in raw for ch in ("ñ", "Ñ", "¿", "¡")):
        return "es"
    return None


def _has_foreign_script_drift(text: str, expected_lang: str | None) -> bool:
    """Detect unmistakable cross-language script hallucinations across all writing systems."""
    from ..lyrics_service import (
        ARABIC_CHAR,
        CYRILLIC_CHAR,
        DEVANAGARI_CHAR,
        JA_KANA,
        KO_HANGUL,
        TH_THAI,
        ZH_HAN,
        has_japanese_exclusive_kanji,
        has_simplified_chinese_exclusive,
    )

    if not text or not expected_lang or expected_lang == "auto":
        return False
    lang = expected_lang.strip().lower()
    norm = unicodedata.normalize("NFC", text)
    compact = re.sub(r"[\s\.,!?;:'\"\-~…♪♫()\[\]【】「」『』、。！？・]+", "", norm)
    if not compact:
        return False
    if lang in _LATIN_SCRIPT_LANGS:
        return bool(_NON_LATIN_DRIFT_RE.search(compact))
    if lang == "ja":
        if KO_HANGUL.search(compact) or _OTHER_NON_CJK_SCRIPT_RE.search(compact):
            return True
        if has_simplified_chinese_exclusive(compact):
            return True
        han_hits = len(ZH_HAN.findall(compact))
        return han_hits >= 5 and not JA_KANA.search(compact) and not has_japanese_exclusive_kanji(compact)
    if lang == "ko":
        if _OTHER_NON_CJK_SCRIPT_RE.search(compact):
            return True
        cjk_hits = len(_CJK_RE.findall(compact))
        return cjk_hits >= 2 and not KO_HANGUL.search(compact)
    if lang in ("zh", "yue"):
        return bool(
            JA_KANA.search(compact)
            or KO_HANGUL.search(compact)
            or _OTHER_NON_CJK_SCRIPT_RE.search(compact)
            or has_japanese_exclusive_kanji(compact)
        )
    if lang == "th":
        return bool(
            _CJK_RE.search(compact)
            or KO_HANGUL.search(compact)
            or CYRILLIC_CHAR.search(compact)
            or ARABIC_CHAR.search(compact)
            or DEVANAGARI_CHAR.search(compact)
        )
    if lang in ("ru", "uk", "mk"):
        return bool(
            _CJK_RE.search(compact)
            or KO_HANGUL.search(compact)
            or TH_THAI.search(compact)
            or ARABIC_CHAR.search(compact)
            or DEVANAGARI_CHAR.search(compact)
        )
    if lang in ("ar", "fa"):
        return bool(
            _CJK_RE.search(compact)
            or KO_HANGUL.search(compact)
            or TH_THAI.search(compact)
            or CYRILLIC_CHAR.search(compact)
            or DEVANAGARI_CHAR.search(compact)
        )
    if lang == "hi":
        return bool(
            _CJK_RE.search(compact)
            or KO_HANGUL.search(compact)
            or TH_THAI.search(compact)
            or CYRILLIC_CHAR.search(compact)
            or ARABIC_CHAR.search(compact)
        )
    if lang == "el":
        return bool(
            _CJK_RE.search(compact)
            or KO_HANGUL.search(compact)
            or TH_THAI.search(compact)
            or CYRILLIC_CHAR.search(compact)
            or ARABIC_CHAR.search(compact)
            or DEVANAGARI_CHAR.search(compact)
        )
    return False


def _is_suspected_latin_drift_in_non_latin(text: str, expected_lang: str | None) -> bool:
    """Detect pure-Latin / Romanized hallucinations inside any non-Latin song."""
    if not text or expected_lang not in _NON_LATIN_SCRIPT_LANGS:
        return False
    norm = unicodedata.normalize("NFC", text)
    if _NON_LATIN_DRIFT_RE.search(norm):
        return False
    if _is_vocalise_text(norm):
        return False
    latin_words = re.findall(r"[A-Za-z][A-Za-z'’-]*", norm)
    return len(latin_words) >= 2


def _needs_orthography_crosscheck(text: str, expected_lang: str | None) -> bool:
    """Detect phonetic-only ASR outputs lacking native orthography (e.g. pure-Hiragana JA or toneless VI)."""
    from ..lyrics_service import JA_KANA, VI_DIACRITICS, ZH_HAN

    if not text or not expected_lang or expected_lang == "auto":
        return False
    norm = unicodedata.normalize("NFC", text).strip()
    if not norm or _is_vocalise_text(norm):
        return False
    lang = expected_lang.strip().lower()
    if lang == "ja":
        kana_cnt = len(JA_KANA.findall(norm))
        return kana_cnt >= 10 and not ZH_HAN.search(norm)
    if lang == "vi":
        latin_words = re.findall(r"[A-Za-z]+", norm)
        return len(latin_words) >= 4 and not VI_DIACRITICS.search(norm)
    return False


def _select_language_probe_chunks(
    valid_chunks: list[tuple[int, float, float, np.ndarray]],
    max_probes: int = 5,
) -> list[tuple[int, float, float, np.ndarray]]:
    """Sample up to `max_probes` strongest vocal chunks spread across the entire song."""
    if not valid_chunks:
        return []
    if len(valid_chunks) <= max_probes:
        return list(valid_chunks)
    n = len(valid_chunks)
    selected: list[tuple[int, float, float, np.ndarray]] = []
    for b in range(max_probes):
        lo = (b * n) // max_probes
        hi = max(lo + 1, ((b + 1) * n) // max_probes)
        bucket = valid_chunks[lo:hi]
        best = max(
            bucket,
            key=lambda item: (
                1 if (item[2] - item[1]) >= 3.0 else 0,
                float(np.sqrt(np.mean(np.square(item[3], dtype=np.float64)) + 1e-12))
                * min(15.0, max(0.5, item[2] - item[1])),
            ),
        )
        selected.append(best)
    return selected


def _detect_song_language_consensus(
    *,
    asr: Any,
    valid_chunks: list[tuple[int, float, float, np.ndarray]],
    track_title: str = "",
) -> tuple[str | None, float, str | None, dict[str, float]]:
    """Estimate dominant song language using multi-chunk acoustic voting across the whole track."""
    probes = _select_language_probe_chunks(valid_chunks, max_probes=5)
    if not probes:
        title_hint = _infer_title_language_hint(track_title)
        return title_hint, (1.0 if title_hint else 0.0), title_hint, ({title_hint: 1.0} if title_hint else {})

    acoustic_detector = getattr(asr, "detect_language_acoustic", None)
    votes: dict[str, float] = {}
    total_audio_weight = 0.0

    for _idx, reg_s, reg_e, arr in probes:
        rms = float(np.sqrt(np.mean(np.square(arr, dtype=np.float64)) + 1e-12))
        weight = max(0.05, rms * min(15.0, max(1.0, reg_e - reg_s)))
        iso: str | None = None
        if callable(acoustic_detector):
            try:
                cand = acoustic_detector(arr)
                if isinstance(cand, str) and len(cand.strip()) >= 2:
                    iso = cand.strip().lower()
            except Exception:
                iso = None
        if not iso:
            try:
                cand = asr.detect_language(arr)
                if isinstance(cand, str) and len(cand.strip()) >= 2:
                    iso = cand.strip().lower()
            except Exception:
                iso = None
        if iso and iso != "auto":
            votes[iso] = votes.get(iso, 0.0) + weight
            total_audio_weight += weight

    title_hint = _infer_title_language_hint(track_title)
    if title_hint and total_audio_weight > 0.0:
        votes[title_hint] = votes.get(title_hint, 0.0) + 0.25 * total_audio_weight

    total_weight = sum(votes.values())
    if total_weight <= 0.0:
        return title_hint, (1.0 if title_hint else 0.0), title_hint, ({title_hint: 1.0} if title_hint else {})

    ranked = sorted(votes.items(), key=lambda kv: kv[1], reverse=True)
    dominant_iso, top_weight = ranked[0]
    share = top_weight / total_weight
    norm_probs = {code: round(w / total_weight, 4) for code, w in ranked[:4]}
    locked_iso = dominant_iso if share >= 0.55 else None
    return dominant_iso, round(share, 4), locked_iso, norm_probs


def _vocalise_tokens(text: str) -> list[str]:
    """Return vocalise/scat tokens with their occurrence count intact."""
    return [normalize_vocable_elongation(m.group()).casefold() for m in _VOCAL_TOKEN_RE.finditer(text or "")]


def _is_vocalise_text(text: str) -> bool:
    event_type, is_adlib, _ = classify_vocal_event(text)
    return event_type in ("vocable", "humming") or is_adlib is True


def _vocalise_loses_occurrences(source: str, candidate: str) -> bool:
    """Detect a candidate that dropped one or more sung vocalise occurrences."""
    if not _is_vocalise_text(source):
        return False
    source_tokens = _vocalise_tokens(source)
    candidate_tokens = _vocalise_tokens(candidate)
    if not source_tokens:
        return False
    return len(candidate_tokens) < len(source_tokens)


def _vocalise_adds_occurrences(source: str, candidate: str) -> bool:
    """Return true only when candidate adds occurrences of the same syllables."""
    if not (_is_vocalise_text(source) and _is_vocalise_text(candidate)):
        return False
    source_tokens, candidate_tokens = _vocalise_tokens(source), _vocalise_tokens(candidate)
    if len(candidate_tokens) <= len(source_tokens):
        return False
    source_counts, candidate_counts = Counter(source_tokens), Counter(candidate_tokens)
    return all(candidate_counts[token] >= count for token, count in source_counts.items())


def _alignment_covers_text(words: list[dict[str, Any]], text: str) -> bool:
    """Alignment may omit tokens; compare ordered characters including repeats."""
    normalize = lambda value: re.sub(r"[\W_]+", "", value.casefold())
    return normalize("".join(str(w.get("word") or "") for w in words)) == normalize(text)


def normalize_model_id(raw: str | None) -> str:
    """Keep supported model IDs; map unknown or legacy IDs to the existing default."""
    val = str(raw or "").strip().lower()
    if val in MODEL_REPO_BY_ID:
        return val
    return DEFAULT_MODEL_ID


def iso_to_whisper_lang(iso_code: str | None) -> str | None:
    if not iso_code or iso_code in ("auto", ""):
        return None
    low = iso_code.strip().lower()
    if low in ISO_TO_WHISPER_LANG:
        return ISO_TO_WHISPER_LANG[low]
    if low in WHISPER_LANG_TO_ISO:
        return low
    return low if len(low) >= 2 else None


def whisper_lang_to_iso(whisper_lang: str | None, fallback: str = "en") -> str:
    if not whisper_lang:
        return fallback
    low = str(whisper_lang).strip().lower().strip("<|>")
    if low in ISO_TO_WHISPER_LANG:
        return low
    if low in WHISPER_LANG_TO_ISO:
        return WHISPER_LANG_TO_ISO[low]
    return low if len(low) == 2 and low.isalpha() else fallback

