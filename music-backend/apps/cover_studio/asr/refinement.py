"""Segment construction, second-pass alignment, reference alignment, and flagged-line re-transcription."""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from ..lyrics_schema import (
    DEFAULT_STREAM_ID,
    PipelineTrace,
    assign_overlap_groups,
    classify_vocal_event,
    estimate_vocal_harmonicity,
    format_review_reason,
)
from .alignment import _enforce_non_overlapping_same_stream, _repair_aligned_words
from .engines import Qwen3ASREngine, WhisperLargeV3Engine
from .language_rules import (
    DEFAULT_MODEL_ID,
    _PUNCT_ONLY_RE,
    _alignment_covers_text,
    _has_foreign_script_drift,
    _infer_strong_script_lang,
    _is_suspected_latin_drift_in_non_latin,
    _is_vocalise_text,
    _needs_orthography_crosscheck,
    _vocalise_adds_occurrences,
    _vocalise_loses_occurrences,
    normalize_model_id,
)


def _build_segment_record(
    *,
    start: float,
    end: float,
    text: str,
    text_raw: str,
    stream_id: str,
    primary_lang: str,
    chunk_lang: str | None,
    source_variant: str,
    words: list[dict[str, Any]],
    timing_source: str,
    is_adlib_hint: bool | None = None,
) -> dict[str, Any]:
    from ..lyrics_service import infer_segment_script_lang

    ev_type, ev_adlib, lang_hint = classify_vocal_event(
        text, is_adlib_hint=is_adlib_hint, fallback_lang=chunk_lang or primary_lang
    )
    is_adlib = bool(ev_adlib is True or is_adlib_hint)
    if ev_type in ("humming", "unknown_vocal"):
        words = []
    seg_lang = (
        None
        if ev_type in ("humming", "unknown_vocal") or (ev_type == "vocable" and lang_hint is None)
        else infer_segment_script_lang(text, lang_hint or chunk_lang or primary_lang)
    )
    return {
        "start": round(start, 2),
        "end": round(max(start + 0.12, end), 2),
        "text": text,
        "text_raw": text_raw,
        "text_edited": None,
        "event_type": ev_type,
        "vocal_role": "lead" if (stream_id == DEFAULT_STREAM_ID and not is_adlib) else "backing",
        "is_adlib": ev_adlib if isinstance(ev_adlib, bool) else is_adlib,
        "stream_id": stream_id,
        "language": seg_lang,
        "lang": str(seg_lang or ""),
        "confidence": None,
        "low_confidence": False,
        "review_status": None,
        "review_reasons": [],
        "review_reason": None,
        "timing_source": timing_source if words else "asr_segment",
        "timing_granularity": "word" if words else ("region" if ev_type in ("humming", "unknown_vocal") else "line"),
        "source_audio_variant": source_variant,
        "words": words,
        "candidates": [],
    }


def _flag_untranscribed_vocal_chunk(
    *,
    chunk_audio: np.ndarray,
    start: float,
    end: float,
    rms_env: np.ndarray,
    vocal_floor: float,
    stream_id: str,
    trace: PipelineTrace,
) -> dict[str, Any] | None:
    """Emit an honest `unknown_vocal` review flag when ASR returns empty on clear singing."""
    from ..lyrics_service import segment_vocal_activity

    if (end - start) < 1.6 or chunk_audio.size < 6400:
        return None
    mr, ar = segment_vocal_activity(rms_env, vocal_floor, start, end)
    harm = estimate_vocal_harmonicity(chunk_audio)
    if ar < 0.55 or mr < max(vocal_floor * 3.5, 0.030) or harm["vocal_likely"] < 0.40:
        return None
    reasons = ["suspected_vocal_untranscribed", "vocal_like_heuristic_only"]
    trace.record_recovery(
        start=start,
        end=end,
        acoustic_stats={"mean_rms": round(mr, 4), "active_ratio": round(ar, 3), **harm},
        candidates=[],
        outcome="flagged_unknown_vocal",
    )
    return {
        "start": round(start, 2),
        "end": round(end, 2),
        "text": "",
        "text_raw": "",
        "text_edited": None,
        "event_type": "unknown_vocal",
        "vocal_role": "backing" if stream_id != DEFAULT_STREAM_ID else "unknown",
        "is_adlib": None,
        "stream_id": stream_id,
        "language": None,
        "lang": "",
        "confidence": None,
        "low_confidence": True,
        "review_status": "needs_review",
        "review_reasons": reasons,
        "review_reason": format_review_reason(reasons),
        "timing_source": "acoustic_region",
        "timing_granularity": "region",
        "source_audio_variant": "vocal_stem",
        "words": [],
        "candidates": [],
    }


def _refine_line_with_second_pass_aligner(
    *,
    asr: WhisperLargeV3Engine | Qwen3ASREngine,
    asr_audio: np.ndarray,
    line_text: str,
    ls: float,
    le: float,
    stage1_words: list[dict[str, Any]],
    raw_words_had_collapse: bool,
    reg_s: float,
    reg_e: float,
    duration: float,
    lang_iso: str | None,
    rms_env: np.ndarray,
    vocal_floor: float,
) -> tuple[float, float, list[dict[str, Any]]]:
    """Run fast Stage-2 single-sentence cross-attention DTW alignment only when Stage-1 had >= 2 collapsed tokens."""
    if not stage1_words or not raw_words_had_collapse or len(stage1_words) < 3:
        return ls, le, stage1_words

    a_s = max(0, int(max(reg_s, ls - 0.12) * 16000))
    a_e = min(asr_audio.shape[0], int(min(reg_e, le + 0.12) * 16000))
    if a_e - a_s < 3200:
        return ls, le, stage1_words

    fine_raw = asr.force_align_chunk(
        asr_audio[a_s:a_e],
        line_text,
        offset_sec=a_s / 16000.0,
        total_duration=duration,
        language_iso=lang_iso,
    )
    if not fine_raw or not _alignment_covers_text(fine_raw, line_text):
        return ls, le, stage1_words

    fine_rep = _repair_aligned_words(fine_raw, rms_env, vocal_floor, min(reg_e, le + 0.06))
    fine_rep[0]["word"] = str(fine_rep[0]["word"]).lstrip()
    new_s = round(max(reg_s, float(fine_rep[0]["start"])), 2)
    new_e = round(min(reg_e, max(new_s + 0.10, float(fine_rep[-1]["end"]))), 2)
    return new_s, new_e, fine_rep


def align_reference_lines_with_whisper(
    *,
    asr: WhisperLargeV3Engine | Qwen3ASREngine,
    asr_audio: np.ndarray,
    duration: float,
    lines: list[dict[str, Any]],
    primary_lang: str,
    rms_env: np.ndarray,
    vocal_floor: float,
    source_variant: str,
) -> list[dict[str, Any]]:
    """Force-align verified reference or user-provided lyric lines directly to vocal audio."""
    from ..lyrics_service import infer_segment_script_lang

    if not lines:
        return []

    n_lines = len(lines)
    aligned_segments: list[dict[str, Any]] = []
    prev_end_bound = 0.0

    for idx, item in enumerate(lines):
        txt = str(item.get("text") or "").strip()
        if not txt or _PUNCT_ONLY_RE.match(txt):
            continue

        est_s = max(0.0, float(item.get("start") or 0.0))
        next_est_s = (
            max(est_s + 0.5, float(lines[idx + 1].get("start") or (est_s + 4.0)))
            if idx + 1 < n_lines
            else duration
        )
        raw_end = item.get("end")
        if raw_end is not None:
            est_e = max(est_s + 0.4, min(duration, float(raw_end)))
        else:
            est_e = max(est_s + 0.5, min(duration, next_est_s, est_s + 12.0))

        win_s = max(0.0, max(prev_end_bound - 0.15, est_s - 0.55))
        win_e = min(duration, min(next_est_s + 0.35, est_e + 0.55))
        if win_e - win_s < 0.35:
            win_e = min(duration, win_s + 1.5)

        line_lang = infer_segment_script_lang(txt, primary_lang or "en")
        s_i = max(0, int(win_s * 16000))
        e_i = min(asr_audio.shape[0], int(win_e * 16000))

        words: list[dict[str, Any]] = []
        if e_i - s_i >= 2400:
            raw_w = asr.force_align_chunk(
                asr_audio[s_i:e_i],
                txt,
                offset_sec=s_i / 16000.0,
                total_duration=duration,
                language_iso=line_lang,
            )
            if raw_w and _alignment_covers_text(raw_w, txt):
                words = _repair_aligned_words(raw_w, rms_env, vocal_floor, win_e)
                if words:
                    words[0]["word"] = str(words[0]["word"]).lstrip()

        if words:
            ls = round(max(0.0, float(words[0]["start"])), 2)
            le = round(min(duration, max(ls + 0.15, float(words[-1]["end"]))), 2)
            timing_source = "forced_aligner"
        else:
            ls = round(est_s, 2)
            le = round(min(duration, max(ls + 0.25, est_e)), 2)
            timing_source = "reference_synced"

        rec = _build_segment_record(
            start=ls,
            end=le,
            text=txt,
            text_raw=txt,
            stream_id=str(item.get("stream_id") or DEFAULT_STREAM_ID),
            primary_lang=primary_lang,
            chunk_lang=line_lang,
            source_variant=source_variant,
            words=words,
            timing_source=timing_source,
        )
        if item.get("section"):
            rec["section"] = item["section"]
        if not words:
            rec.update(
                low_confidence=True,
                review_status="needs_review",
                review_reasons=["vocal_timing_unresolved"],
                review_reason=format_review_reason(["vocal_timing_unresolved"]),
            )
        aligned_segments.append(rec)
        prev_end_bound = max(prev_end_bound, le)

    return assign_overlap_groups(_enforce_non_overlapping_same_stream(aligned_segments))


def refine_segments_with_music_asr(
    *,
    segments: list[dict[str, Any]],
    target_indices: list[int],
    pure_vocal: np.ndarray,
    crisp_blend: np.ndarray,
    duration: float,
    has_vocal_stem: bool,
    decode_lang: str | None,
    model_id: str = DEFAULT_MODEL_ID,
    label_prefix: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Re-transcribe flagged/selected lines with the selected recognition backend."""
    from .. import music_asr_engine as facade
    from ..lyrics_service import (
        HALLUCINATION_PATTERNS,
        NOISE_ONLY_PATTERN,
        _clean_vocalise_text,
        _is_runaway_token_loop,
        _norm_text_for_cmp,
        infer_segment_script_lang,
        sanitize_runaway_repetition,
    )

    eff_model = normalize_model_id(model_id)
    pfx = f"{label_prefix} · " if label_prefix else ""
    asr = facade.create_music_asr_engine(eff_model)
    try:
        updated = [dict(s) for s in segments]
        results: list[dict[str, Any]] = []

        inferred_song_lang: str | None = None
        if not decode_lang:
            script_votes: Counter[str] = Counter()
            for s_item in updated:
                s_txt = str(s_item.get("text") or "").strip()
                if not s_txt:
                    continue
                strong = _infer_strong_script_lang(s_txt, "")
                if strong:
                    script_votes[strong] += 1
            if script_votes:
                top_code, top_cnt = script_votes.most_common(1)[0]
                if top_cnt >= 2 or top_cnt == sum(script_votes.values()):
                    inferred_song_lang = top_code

        for idx in target_indices:
            seg = updated[idx]
            seg_id = int(seg.get("id") or (idx + 1))
            seg_s = max(0.0, float(seg.get("start") or 0.0))
            seg_e = max(seg_s + 0.15, float(seg.get("end") or (seg_s + 2.0)))
            old_text = str(seg.get("text") or "").strip()
            old_norm = _norm_text_for_cmp(old_text)
            old_is_vocalise = (
                seg.get("event_type") in ("vocable", "humming")
                or seg.get("is_adlib") is True
                or _is_vocalise_text(old_text)
            )
            seg_lang = (
                decode_lang
                or inferred_song_lang
                or _infer_strong_script_lang(old_text, str(seg.get("language") or seg.get("lang") or ""))
                or None
            )

            cs, ce = seg_s, min(duration, seg_e)
            s_i, e_i = max(0, int(cs * 16000)), min(pure_vocal.shape[0], int(ce * 16000))
            if e_i - s_i < 3200:
                results.append(
                    {
                        "id": seg_id,
                        "old_text": old_text,
                        "new_text": old_text,
                        "old_confidence": 0.0,
                        "new_confidence": 0.0,
                        "improved": False,
                        "changed": False,
                        "auto_resolved": False,
                        "variant": "Đoạn âm thanh quá ngắn",
                    }
                )
                continue

            cands: list[dict[str, Any]] = []
            chosen_text, chosen_variant, chosen_lang = "", "", seg_lang
            chosen_v_key = "vocal_stem" if has_vocal_stem else "original_mix"
            chosen_words: list[dict[str, Any]] = []
            variants = (
                (
                    (f"{pfx}{asr.repo_id} (Kênh vocal)", pure_vocal[s_i:e_i], "vocal_stem"),
                    (f"{pfx}{asr.repo_id} (Vocal + Mix)", crisp_blend[s_i:e_i], "vocal_mix_blend"),
                )
                if has_vocal_stem
                else ((f"{pfx}{asr.repo_id} (Bản gốc)", pure_vocal[s_i:e_i], "original_mix"),)
            )
            for v_lbl, arr, v_key in variants:
                w_out = asr.transcribe_chunk(
                    arr, offset_sec=cs, total_duration=duration, language_iso=seg_lang, want_timestamps=True
                )
                txt = str(w_out.get("text") or "").strip()
                clip_dur = max(0.1, ce - cs)
                if txt and seg_lang and isinstance(asr, Qwen3ASREngine):
                    drift_s = _has_foreign_script_drift(txt, seg_lang)
                    drift_l = (
                        not drift_s
                        and _is_suspected_latin_drift_in_non_latin(txt, seg_lang)
                        and asr.detect_language_acoustic(arr) == seg_lang
                    )
                    ortho_need = (
                        not drift_s
                        and not drift_l
                        and _needs_orthography_crosscheck(txt, seg_lang)
                        and (seg_lang == "ja" or asr.detect_language_acoustic(arr) == seg_lang)
                    )
                    if drift_s or drift_l or ortho_need:
                        wf = getattr(asr, "_aligner", None)
                        if wf is not None and callable(getattr(wf, "transcribe_chunk", None)):
                            try:
                                from ..lyrics_service import VI_DIACRITICS, ZH_HAN

                                alt = wf.transcribe_chunk(
                                    arr, offset_sec=cs, total_duration=duration, language_iso=seg_lang, want_timestamps=True
                                )
                                alt_t = str(alt.get("text") or "").strip()
                                ortho_ok = (
                                    not ortho_need
                                    or (seg_lang == "ja" and bool(ZH_HAN.search(alt_t)))
                                    or (seg_lang == "vi" and bool(VI_DIACRITICS.search(alt_t)))
                                )
                                if (
                                    alt_t
                                    and ortho_ok
                                    and not NOISE_ONLY_PATTERN.match(alt_t)
                                    and not HALLUCINATION_PATTERNS.match(alt_t)
                                    and not _is_runaway_token_loop(alt_t, duration_sec=clip_dur)
                                    and not _has_foreign_script_drift(alt_t, seg_lang)
                                    and not (drift_l and _is_suspected_latin_drift_in_non_latin(alt_t, seg_lang))
                                ):
                                    w_out = alt
                                    txt = alt_t
                            except Exception:
                                pass
                trimmed_ref = False
                if txt and _is_runaway_token_loop(txt, duration_sec=clip_dur):
                    txt, trimmed_ref = sanitize_runaway_repetition(txt, duration_sec=clip_dur)
                if not txt or _is_runaway_token_loop(txt, duration_sec=clip_dur) or NOISE_ONLY_PATTERN.match(txt) or HALLUCINATION_PATTERNS.match(txt):
                    continue
                raw_words = [] if trimmed_ref else list(w_out.get("words") or [])
                words_in = [
                    w
                    for w in _repair_aligned_words(raw_words, None, 0.005, ce)
                    if (seg_s - 0.25) <= ((float(w["start"]) + float(w["end"])) * 0.5) <= (seg_e + 0.25)
                ]
                if words_in and _alignment_covers_text(words_in, txt):
                    words_in[0] = {**words_in[0], "word": str(words_in[0]["word"]).lstrip()}
                else:
                    words_in = []
                cleaned, _ = _clean_vocalise_text(txt, w_out.get("language") or seg_lang or "en", allow_rhythmic=True)
                if not cleaned:
                    continue
                ev_c, _, lg_c = classify_vocal_event(cleaned, fallback_lang=w_out.get("language") or seg_lang)
                if (
                    has_vocal_stem
                    and not trimmed_ref
                    and (old_is_vocalise or ev_c in ("vocable", "humming"))
                    and clip_dur >= 0.55
                ):
                    from ..vocal_recovery import expand_collapsed_vocalise_with_asr

                    exp_ref = expand_collapsed_vocalise_with_asr(
                        asr=asr,
                        text=cleaned,
                        full_vocal_16k=pure_vocal,
                        start=cs,
                        end=ce,
                        vocal_floor=0.005,
                        duration=duration,
                        language_iso=seg_lang,
                        original_audio=crisp_blend,
                    )
                    if exp_ref is not None:
                        cleaned, words_in = exp_ref
                        txt = cleaned
                        ev_c, _, lg_c = classify_vocal_event(cleaned, fallback_lang=w_out.get("language") or seg_lang)
                cands.append(
                    {
                        "candidate_id": f"rt-{eff_model}-{seg_id}-{len(cands) + 1}",
                        "text": cleaned,
                        "event_type": ev_c,
                        "language": lg_c or w_out.get("language"),
                        "source_audio_variant": v_key if has_vocal_stem else "original_mix",
                        "config": {"engine": asr.repo_id, "variant": v_lbl},
                        "status": "pending",
                    }
                )
                if old_is_vocalise and _vocalise_loses_occurrences(old_text, cleaned):
                    continue
                if not chosen_text:
                    chosen_text, chosen_variant, chosen_v_key = cleaned, v_lbl, v_key
                    chosen_lang = lg_c or w_out.get("language") or seg_lang
                    chosen_words = words_in if _norm_text_for_cmp(cleaned) == _norm_text_for_cmp(txt) else []
                elif old_is_vocalise and _vocalise_adds_occurrences(chosen_text, cleaned):
                    chosen_text, chosen_variant, chosen_v_key = cleaned, v_lbl, v_key
                    chosen_lang = lg_c or w_out.get("language") or seg_lang
                    chosen_words = words_in if _norm_text_for_cmp(cleaned) == _norm_text_for_cmp(txt) else []

            if cands:
                for c in cands:
                    if c["text"] == chosen_text:
                        c["status"] = "accepted"
                        break
                seg["candidates"] = cands

            if chosen_text:
                changed = _norm_text_for_cmp(chosen_text) != old_norm
                ev_new, adlib_new, lang_new = classify_vocal_event(chosen_text, fallback_lang=chosen_lang or "en")
                seg.setdefault("text_raw", old_text)
                seg["text"] = chosen_text
                seg["event_type"] = ev_new
                if adlib_new is not None:
                    seg["is_adlib"] = adlib_new
                seg["words"] = [] if ev_new in ("humming", "unknown_vocal") else chosen_words
                res_lang = (
                    None
                    if ev_new in ("humming", "unknown_vocal") or (ev_new == "vocable" and lang_new is None)
                    else infer_segment_script_lang(chosen_text, lang_new or chosen_lang or "en")
                )
                seg["language"], seg["lang"] = res_lang, str(res_lang or "")
                seg["timing_source"] = (seg["words"][0].get("timing_source") or "asr_word") if seg["words"] else "asr_segment"
                seg["timing_granularity"] = "word" if seg["words"] else ("region" if ev_new in ("humming", "unknown_vocal") else "line")
                seg["source_audio_variant"] = chosen_v_key
                seg["low_confidence"] = False
                seg["review_status"] = "verified" if len(cands) >= 2 and len({c["text"].lower() for c in cands}) == 1 else "needs_review"
                results.append(
                    {
                        "id": seg_id,
                        "old_text": old_text,
                        "new_text": chosen_text,
                        "old_confidence": 0.0,
                        "new_confidence": 0.0,
                        "improved": changed or seg["review_status"] == "verified",
                        "changed": changed,
                        "auto_resolved": seg["review_status"] == "verified",
                        "variant": chosen_variant,
                        "candidates": cands,
                    }
                )
            else:
                results.append(
                    {
                        "id": seg_id,
                        "old_text": old_text,
                        "new_text": old_text,
                        "old_confidence": 0.0,
                        "new_confidence": 0.0,
                        "improved": False,
                        "changed": False,
                        "auto_resolved": False,
                        "variant": "Giữ nguyên bản cũ",
                        "candidates": cands,
                    }
                )
        return updated, results
    finally:
        asr.close()

