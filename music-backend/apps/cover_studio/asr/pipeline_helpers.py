"""Helper stages for Songscription ASR pipeline: drift/orthography guards and reference lyrics alignment."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import numpy as np

from ..lyrics_schema import PipelineTrace, assign_overlap_groups
from .engines import Qwen3ASREngine
from .language_rules import (
    _has_foreign_script_drift,
    _is_suspected_latin_drift_in_non_latin,
    _needs_orthography_crosscheck,
)


def _apply_language_drift_and_orthography_guard(
    *,
    asr: Any,
    arr: np.ndarray,
    reg_s: float,
    reg_e: float,
    duration: float,
    chunk_dur: float,
    expected_lang: str | None,
    decode_lang_arg: str | None,
    wres: dict[str, Any],
    raw_txt: str,
    chunk_lang: str,
    trace: PipelineTrace,
) -> tuple[dict[str, Any], str, str]:
    """Guard Qwen chunks against cross-language drift and upgrade pure-Hiragana/toneless-VI orthography."""
    if not (raw_txt and expected_lang and isinstance(asr, Qwen3ASREngine)):
        return wres, raw_txt, chunk_lang

    from ..lyrics_service import (
        HALLUCINATION_PATTERNS,
        NOISE_ONLY_PATTERN,
        VI_DIACRITICS,
        ZH_HAN,
        _is_runaway_token_loop,
    )

    has_script_drift = _has_foreign_script_drift(raw_txt, expected_lang)
    has_non_latin_drift = False
    if not has_script_drift and _is_suspected_latin_drift_in_non_latin(raw_txt, expected_lang):
        ac_lang = asr.detect_language_acoustic(arr)
        has_non_latin_drift = ac_lang == expected_lang

    if has_script_drift or has_non_latin_drift:
        before_drift = raw_txt
        # Step 1: If decoded unconstrained, retry Qwen with explicit language lock
        if decode_lang_arg is None:
            retry = asr.transcribe_chunk(
                arr,
                offset_sec=reg_s,
                total_duration=duration,
                language_iso=expected_lang,
                want_timestamps=True,
            )
            retry_txt = str(retry.get("text") or "").strip()
            if retry_txt and not _has_foreign_script_drift(retry_txt, expected_lang):
                wres = retry
                raw_txt = retry_txt
                chunk_lang = expected_lang
                has_script_drift = False
                has_non_latin_drift = _is_suspected_latin_drift_in_non_latin(raw_txt, expected_lang)

        # Step 2: If Qwen STILL drifted into foreign script, cross-check with Whisper Large v3
        if has_script_drift or has_non_latin_drift:
            whisper_fallback = getattr(asr, "_aligner", None)
            if whisper_fallback is not None and callable(getattr(whisper_fallback, "transcribe_chunk", None)):
                try:
                    alt = whisper_fallback.transcribe_chunk(
                        arr,
                        offset_sec=reg_s,
                        total_duration=duration,
                        language_iso=expected_lang,
                        want_timestamps=True,
                    )
                    alt_txt = str(alt.get("text") or "").strip()
                    if (
                        alt_txt
                        and not NOISE_ONLY_PATTERN.match(alt_txt)
                        and not HALLUCINATION_PATTERNS.match(alt_txt)
                        and not _is_runaway_token_loop(alt_txt, duration_sec=chunk_dur)
                        and not _has_foreign_script_drift(alt_txt, expected_lang)
                        and not (has_non_latin_drift and _is_suspected_latin_drift_in_non_latin(alt_txt, expected_lang))
                    ):
                        wres = alt
                        raw_txt = alt_txt
                        chunk_lang = expected_lang
                except Exception:
                    pass

        if raw_txt != before_drift:
            trace.record_change(
                stage="language_drift_guard",
                action="retranscribed",
                reason=f"foreign_script_drift_expected_{expected_lang}",
                start=reg_s,
                end=reg_e,
                before=before_drift[:160],
                after=raw_txt[:160],
            )

    # Step 3: Acoustic orthography upgrade when Qwen falls back to pure-Hiragana (JA)
    # or toneless ASCII (VI) — cross-check with already-loaded Whisper Large v3 for real
    # Kanji / diacritics without any hardcoded/dummy substitution.
    if _needs_orthography_crosscheck(raw_txt, expected_lang):
        should_probe = expected_lang == "ja" or (
            expected_lang == "vi" and asr.detect_language_acoustic(arr) == "vi"
        )
        whisper_fallback = getattr(asr, "_aligner", None)
        if (
            should_probe
            and whisper_fallback is not None
            and callable(getattr(whisper_fallback, "transcribe_chunk", None))
        ):
            try:
                alt = whisper_fallback.transcribe_chunk(
                    arr,
                    offset_sec=reg_s,
                    total_duration=duration,
                    language_iso=expected_lang,
                    want_timestamps=True,
                )
                alt_txt = str(alt.get("text") or "").strip()
                orig_compact = re.sub(r"[\s\W_]+", "", raw_txt, flags=re.UNICODE)
                alt_compact = re.sub(r"[\s\W_]+", "", alt_txt, flags=re.UNICODE)
                ortho_improved = (
                    (expected_lang == "ja" and bool(ZH_HAN.search(alt_txt)))
                    or (expected_lang == "vi" and bool(VI_DIACRITICS.search(alt_txt)))
                )
                if (
                    alt_txt
                    and ortho_improved
                    and len(alt_compact) >= max(4, int(len(orig_compact) * 0.5))
                    and not NOISE_ONLY_PATTERN.match(alt_txt)
                    and not HALLUCINATION_PATTERNS.match(alt_txt)
                    and not _is_runaway_token_loop(alt_txt, duration_sec=chunk_dur)
                    and not _has_foreign_script_drift(alt_txt, expected_lang)
                ):
                    before_ortho = raw_txt
                    wres = alt
                    raw_txt = alt_txt
                    chunk_lang = expected_lang
                    trace.record_change(
                        stage="orthography_crosscheck",
                        action="upgraded_script",
                        reason=f"whisper_orthography_upgrade_{expected_lang}",
                        start=reg_s,
                        end=reg_e,
                        before=before_ortho[:160],
                        after=raw_txt[:160],
                    )
            except Exception:
                pass

    return wres, raw_txt, chunk_lang


def _reconcile_reference_lyrics(
    *,
    mode: str,
    user_lyrics_text: str,
    track_title: str,
    asr: Any,
    asr_audio: np.ndarray,
    duration: float,
    all_segments: list[dict[str, Any]],
    anchors: list[dict[str, Any]],
    rms_env: np.ndarray,
    vocal_floor: float,
    source_variant: str,
    req_lang: str,
    primary_lang: str,
    lang_conf: float,
    detected_languages: list[dict[str, Any]],
    diagnostics: dict[str, Any],
    align_reference_fn: Callable[..., list[dict[str, Any]]],
    log: Callable[[str], None],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str, float, list[dict[str, Any]]]:
    """Word-level DTW forced alignment with Whisper Large v3 for user lyrics or audio-verified reference."""
    from ..lyrics_service import align_user_lyrics_to_anchors, language_label, parse_user_lyrics

    if mode == "align" and user_lyrics_text.strip():
        user_lines = parse_user_lyrics(user_lyrics_text)
        if user_lines:
            rough_segs, _ = align_user_lyrics_to_anchors(
                user_lines=user_lines,
                anchors=anchors,
                rms_env=rms_env,
                vocal_floor=vocal_floor,
                duration=duration,
                primary_lang=primary_lang,
            )
            ref_aligned = align_reference_fn(
                asr=asr,
                asr_audio=asr_audio,
                duration=duration,
                lines=[
                    {
                        "text": s["text"],
                        "start": s["start"],
                        "end": s["end"],
                        "section": s.get("section"),
                        "stream_id": s.get("stream_id"),
                    }
                    for s in rough_segs
                ],
                primary_lang=primary_lang,
                rms_env=rms_env,
                vocal_floor=vocal_floor,
                source_variant=source_variant,
            )
            if ref_aligned:
                all_segments = ref_aligned
                anchors = [vw for seg in all_segments for vw in (seg.get("words") or [])]
                diagnostics["reference_lyrics"] = {
                    "source": "user_aligned_whisper",
                    "line_count": len(all_segments),
                }
        return all_segments, anchors, primary_lang, lang_conf, detected_languages

    if mode == "extract" and track_title.strip() and all_segments:
        from ..lyrics_reference import find_verified_reference_lyrics

        ref_match = find_verified_reference_lyrics(
            track_title=track_title,
            duration=duration,
            asr_segments=all_segments,
            log=log,
        )
        if ref_match is not None:
            ref_lines_input: list[dict[str, Any]] = []
            if len(ref_match.get("synced_lines") or []) >= 4:
                offset = float(ref_match.get("time_offset") or 0.0)
                for item in ref_match["synced_lines"]:
                    st = max(0.0, min(duration - 0.2, float(item["start"]) + offset))
                    ref_lines_input.append({"start": st, "text": item["text"]})
            elif str(ref_match.get("plain_text") or "").strip():
                parsed_plain = parse_user_lyrics(str(ref_match["plain_text"]))
                if parsed_plain:
                    rough_segs, _ = align_user_lyrics_to_anchors(
                        user_lines=parsed_plain,
                        anchors=anchors,
                        rms_env=rms_env,
                        vocal_floor=vocal_floor,
                        duration=duration,
                        primary_lang=primary_lang,
                    )
                    ref_lines_input = [
                        {"start": s["start"], "end": s["end"], "text": s["text"], "section": s.get("section")}
                        for s in rough_segs
                    ]

            if ref_lines_input:
                log(f"Đang căn chỉnh từng từ bằng openai/whisper-large-v3 ({len(ref_lines_input)} câu)...")
                ref_aligned = align_reference_fn(
                    asr=asr,
                    asr_audio=asr_audio,
                    duration=duration,
                    lines=ref_lines_input,
                    primary_lang=primary_lang,
                    rms_env=rms_env,
                    vocal_floor=vocal_floor,
                    source_variant=source_variant,
                )
                if ref_aligned:
                    from ..vocal_recovery import merge_recovered_vocal_events

                    vocal_extras = [
                        seg for seg in all_segments
                        if seg.get("is_adlib") is True or seg.get("event_type") in ("vocable", "humming", "unknown_vocal")
                        or seg.get("vocal_role") == "backing"
                        or "candidate_pending" in (seg.get("review_reasons") or [])
                    ]
                    all_segments = assign_overlap_groups(
                        sorted(
                            merge_recovered_vocal_events(ref_aligned, vocal_extras),
                            key=lambda seg: (float(seg["start"]), float(seg["end"])),
                        )
                    )
                    anchors = [vw for seg in all_segments for vw in (seg.get("words") or [])]
                    if not (req_lang and req_lang != "auto"):
                        ref_lc: dict[str, int] = {}
                        for seg in all_segments:
                            slg = str(seg.get("language") or "").strip()
                            if slg:
                                ref_lc[slg] = ref_lc.get(slg, 0) + 1
                        if ref_lc:
                            tot_r = sum(ref_lc.values())
                            rnk = sorted(ref_lc.items(), key=lambda kv: kv[1], reverse=True)
                            primary_lang = rnk[0][0]
                            lang_conf = round(rnk[0][1] / max(1, tot_r), 4)
                            detected_languages = [
                                {"code": c, "name": language_label(c), "probability": round(cnt / max(1, tot_r), 4)}
                                for c, cnt in rnk[:4]
                                if cnt / max(1, tot_r) >= 0.05
                            ]
                    diagnostics["reference_lyrics"] = {
                        "source": ref_match["source"],
                        "track_name": ref_match["track_name"],
                        "artist_name": ref_match["artist_name"],
                        "match_score": ref_match["match_score"],
                        "time_offset": ref_match["time_offset"],
                        "line_count": len(all_segments),
                    }

    return all_segments, anchors, primary_lang, lang_conf, detected_languages

