"""Songscription recognition backends and shared lyric segmentation/alignment.

Qwen3-ASR recognizes singing by default, then uses Whisper to align that text.
Whisper remains available as an alternative recognition backend.
Neither backend guarantees recognition of every vocal syllable.

This module acts as the stable public facade over `cover_studio.asr.*` submodules
(`language_rules`, `alignment`, `engines`, `refinement`, `pipeline_helpers`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import numpy as np

from .asr.alignment import (
    _dtw_path,
    _enforce_non_overlapping_same_stream,
    _find_vocal_offset_after,
    _format_whisper_chunks,
    _group_words_into_lyric_lines,
    _has_collapsed_words,
    _repair_aligned_words,
    _split_plain_text_into_lines,
    _split_tokens_to_words,
    _word_syllable_weight,
)
from .asr.engines import Qwen3ASREngine, WhisperLargeV3Engine, _parse_qwen_raw_output
from .asr.language_rules import (
    DEFAULT_MODEL_ID,
    ISO_TO_WHISPER_LANG,
    MODEL_REPO_BY_ID,
    QWEN3_ASR_ID,
    QWEN3_ASR_REPO,
    SONGSCRIPTION_MODEL_SPECS,
    WHISPER_LANG_TO_ISO,
    WHISPER_LARGE_V3_REPO,
    _CJK_RE,
    _JA_GOOD_SPLIT_AFTER,
    _JA_HIRAGANA_RE,
    _JA_KATAKANA_RE,
    _JA_NO_SPLIT_BEFORE,
    _LATIN_SCRIPT_LANGS,
    _NON_LATIN_DRIFT_RE,
    _NON_LATIN_SCRIPT_LANGS,
    _OTHER_NON_CJK_SCRIPT_RE,
    _PUNCT_ONLY_RE,
    _VOCAL_TOKEN_RE,
    _alignment_covers_text,
    _detect_song_language_consensus,
    _has_foreign_script_drift,
    _infer_strong_script_lang,
    _infer_title_language_hint,
    _is_suspected_latin_drift_in_non_latin,
    _is_vocalise_text,
    _needs_orthography_crosscheck,
    _select_language_probe_chunks,
    _vocalise_adds_occurrences,
    _vocalise_loses_occurrences,
    _vocalise_tokens,
    iso_to_whisper_lang,
    normalize_model_id,
    whisper_lang_to_iso,
)
from .asr.pipeline_helpers import (
    _apply_language_drift_and_orthography_guard,
    _reconcile_reference_lyrics,
)
from .asr.refinement import (
    _build_segment_record,
    _flag_untranscribed_vocal_chunk,
    _refine_line_with_second_pass_aligner,
    align_reference_lines_with_whisper,
    refine_segments_with_music_asr,
)
from .engine import Cancelled
from .lyrics_schema import (
    DEFAULT_STREAM_ID,
    PipelineTrace,
    assign_overlap_groups,
    format_review_reason,
)


def create_music_asr_engine(
    model_id: str, *, log: Callable[[str], None] = lambda _m: None,
) -> WhisperLargeV3Engine | Qwen3ASREngine:
    """Select the requested recognizer without silently substituting another model."""
    eff_model = normalize_model_id(model_id)
    if eff_model == QWEN3_ASR_ID:
        return Qwen3ASREngine(log=log)
    return WhisperLargeV3Engine(model_id=eff_model, log=log)


def run_music_asr_pipeline(
    *,
    asr_audio: np.ndarray,
    duration: float,
    vocal_isolated: bool,
    rms_env: np.ndarray,
    vocal_floor: float,
    requested_lang: str,
    model_id: str,
    progress: Callable[[float | None, str], None],
    should_stop: Callable[[], bool],
    log: Callable[[str], None],
    audio_sha1: str = "",
    track_title: str = "",
    mode: str = "extract",
    user_lyrics_text: str = "",
    pure_vocal_audio: np.ndarray | None = None,
    original_audio: np.ndarray | None = None,
) -> dict[str, Any]:
    """Recognize singing with the selected backend and preserve alignment provenance."""
    from .lyrics_service import (
        HALLUCINATION_PATTERNS,
        NOISE_ONLY_PATTERN,
        _align_vocalise_to_envelope,
        _clean_vocalise_text,
        _extract_vocal_regions,
        _is_mostly_vocalise,
        _is_runaway_token_loop,
        _norm_text_for_cmp,
        _split_long_regions_at_pauses,
        language_label,
        sanitize_runaway_repetition,
        segment_vocal_activity,
    )

    eff_model = normalize_model_id(model_id)
    req_lang = (requested_lang or "auto").strip().lower()
    forced_iso = req_lang if (req_lang and req_lang != "auto") else None
    source_variant = "vocal_stem" if vocal_isolated else "original_mix"
    progress(0.40, "recognizing_lyrics")

    asr = create_music_asr_engine(eff_model, log=log)
    try:
        trace = PipelineTrace(
            model_id=eff_model,
            requested_lang=req_lang,
            vocal_isolated=vocal_isolated,
            audio_sha1=audio_sha1,
        )
        trace.config = {
            "mode": eff_model,
            "asr_repo": asr.repo_id,
            "alignment_repo": WHISPER_LARGE_V3_REPO,
        }

        regions = (
            _extract_vocal_regions(rms_env, vocal_floor, duration)
            if vocal_isolated
            else _split_long_regions_at_pauses([(0.0, duration)], rms_env, duration)
        ) or _split_long_regions_at_pauses([(0.0, duration)], rms_env, duration)

        valid_chunks: list[tuple[int, float, float, np.ndarray]] = []
        for idx, (reg_s, reg_e) in enumerate(regions):
            s_i, e_i = max(0, int(reg_s * 16000)), min(asr_audio.shape[0], int(reg_e * 16000))
            if e_i - s_i >= 3200:
                valid_chunks.append((idx, reg_s, reg_e, asr_audio[s_i:e_i]))

        # Detect song-level language consensus across multiple spread-out vocal chunks when auto
        song_iso = forced_iso
        locked_decode_iso = forced_iso
        if song_iso is None and valid_chunks:
            song_iso, lang_consensus_share, locked_decode_iso, probe_probs = _detect_song_language_consensus(
                asr=asr, valid_chunks=valid_chunks, track_title=track_title,
            )
            trace.config["language_consensus"] = {
                "dominant": song_iso,
                "share": lang_consensus_share,
                "locked_decode_lang": locked_decode_iso,
                "probe_votes": probe_probs,
            }
            if locked_decode_iso:
                log(
                    f"Ngôn ngữ chủ đạo phát hiện tự động: {language_label(locked_decode_iso)} "
                    f"(đồng thuận {int(round(lang_consensus_share * 100))}%) — khóa ngôn ngữ để tránh nhận nhầm đa ngôn ngữ."
                )
            elif song_iso:
                log(
                    f"Phát hiện bài hát đa ngôn ngữ (chính: {language_label(song_iso)}, "
                    f"{int(round(lang_consensus_share * 100))}%) — giữ chế độ nhận diện linh hoạt."
                )

        out_segments: list[dict[str, Any]] = []
        lang_counts: dict[str, int] = {}
        total_chunks = max(1, len(valid_chunks))
        processed = 0

        def _split_chunk_for_loop_retry(cs: float, ce: float, depth: int) -> list[tuple[float, float]]:
            max_s = 8.5 if depth == 0 else 5.0
            min_s = 4.2 if depth == 0 else 2.4
            parts = _split_long_regions_at_pauses([(cs, ce)], rms_env, duration, max_chunk_sec=max_s, min_chunk_sec=min_s)
            if len(parts) >= 2:
                return parts
            mid_lo, mid_hi = cs + (ce - cs) * 0.28, cs + (ce - cs) * 0.72
            if rms_env.size > 0 and mid_hi > mid_lo + 0.2:
                i0 = max(0, min(rms_env.size - 1, int(round(mid_lo * 20.0))))
                i1 = max(i0 + 1, min(rms_env.size, int(round(mid_hi * 20.0))))
                cut = round((i0 + int(np.argmin(rms_env[i0:i1]))) * 0.05, 2)
                if cs + 1.5 <= cut <= ce - 1.5:
                    return [(round(cs, 2), cut), (cut, round(ce, 2))]
            mid = round((cs + ce) * 0.5, 2)
            return [(round(cs, 2), mid), (mid, round(ce, 2))]

        def _process_chunk(chunk_idx: int, reg_s: float, reg_e: float, arr: np.ndarray, *, depth: int = 0) -> None:
            if should_stop():
                raise Cancelled()
            chunk_dur = max(0.1, reg_e - reg_s)
            decode_lang_arg = forced_iso or locked_decode_iso if eff_model == QWEN3_ASR_ID else (forced_iso or song_iso)
            wres = asr.transcribe_chunk(
                arr,
                offset_sec=reg_s,
                total_duration=duration,
                language_iso=decode_lang_arg,
                want_timestamps=True,
            )
            chunk_lang = forced_iso or wres.get("language") or song_iso or "en"
            raw_txt = str(wres.get("text") or "").strip()
            loop_trimmed = False

            wres, raw_txt, chunk_lang = _apply_language_drift_and_orthography_guard(
                asr=asr,
                arr=arr,
                reg_s=reg_s,
                reg_e=reg_e,
                duration=duration,
                chunk_dur=chunk_dur,
                expected_lang=forced_iso or locked_decode_iso,
                decode_lang_arg=decode_lang_arg,
                wres=wres,
                raw_txt=raw_txt,
                chunk_lang=chunk_lang,
                trace=trace,
            )

            if raw_txt and _is_runaway_token_loop(raw_txt, duration_sec=chunk_dur):
                # 1. Long chunk hit autoregressive repetition loop -> split at energy valleys & re-transcribe!
                if chunk_dur > 7.5 and depth < 2:
                    sub_spans = _split_chunk_for_loop_retry(reg_s, reg_e, depth)
                    if len(sub_spans) >= 2:
                        log(
                            f"Phát hiện vòng lặp âm tiết tại {reg_s:.1f}–{reg_e:.1f}s — "
                            f"chia nhỏ thành {len(sub_spans)} đoạn để đọc lại chính xác..."
                        )
                        for sub_s, sub_e in sub_spans:
                            si, ei = max(0, int(sub_s * 16000)), min(asr_audio.shape[0], int(sub_e * 16000))
                            if ei - si >= 3200:
                                _process_chunk(chunk_idx, sub_s, sub_e, asr_audio[si:ei], depth=depth + 1)
                        return

                # 2. Short sub-chunk still looped on Qwen -> cross-check with already-loaded Whisper aligner
                whisper_fallback = getattr(asr, "_aligner", None)
                if isinstance(asr, Qwen3ASREngine) and whisper_fallback is not None and callable(getattr(whisper_fallback, "transcribe_chunk", None)):
                    try:
                        alt = whisper_fallback.transcribe_chunk(
                            arr,
                            offset_sec=reg_s,
                            total_duration=duration,
                            language_iso=forced_iso or song_iso or chunk_lang,
                            want_timestamps=True,
                        )
                        alt_txt = str(alt.get("text") or "").strip()
                        if (
                            alt_txt
                            and not NOISE_ONLY_PATTERN.match(alt_txt)
                            and not HALLUCINATION_PATTERNS.match(alt_txt)
                            and not _is_runaway_token_loop(alt_txt, duration_sec=chunk_dur)
                        ):
                            wres = alt
                            raw_txt = alt_txt
                            chunk_lang = forced_iso or alt.get("language") or chunk_lang
                    except Exception:
                        pass

                # 3. Still looped -> cleanly trim degenerate tail (preserving lexical prefix) or reject pure spam
                if raw_txt and _is_runaway_token_loop(raw_txt, duration_sec=chunk_dur):
                    trimmed, loop_trimmed = sanitize_runaway_repetition(raw_txt, duration_sec=chunk_dur)
                    trace.record_change(
                        stage="asr_loop_guard",
                        action="trimmed" if trimmed else "dropped",
                        reason="runaway_repetition_loop",
                        start=reg_s,
                        end=reg_e,
                        before=raw_txt[:160],
                        after=trimmed[:160],
                    )
                    raw_txt = trimmed
                    if raw_txt:
                        realigned = asr.force_align_chunk(
                            arr,
                            raw_txt,
                            offset_sec=reg_s,
                            total_duration=duration,
                            language_iso=chunk_lang,
                        )
                        wres = {
                            **wres,
                            "text": raw_txt,
                            "words": realigned,
                            "timing_source": "forced_aligner" if realigned else "asr_segment",
                        }
                    else:
                        wres = {**wres, "text": "", "words": []}

            trace.record_chunk(
                index=chunk_idx,
                start=reg_s,
                end=reg_e,
                detected_lang=wres.get("language"),
                detected_lang_prob=None,
                decode_lang=chunk_lang,
                source_audio_variant=source_variant,
            )
            if raw_txt:
                trace.record_raw_asr(
                    chunk_index=chunk_idx, start=reg_s, end=reg_e, text=raw_txt, language=chunk_lang
                )
            if (
                not raw_txt
                or NOISE_ONLY_PATTERN.match(raw_txt)
                or HALLUCINATION_PATTERNS.match(raw_txt)
                or _is_runaway_token_loop(raw_txt, duration_sec=chunk_dur)
            ):
                if vocal_isolated:
                    flagged = _flag_untranscribed_vocal_chunk(
                        chunk_audio=arr,
                        start=reg_s,
                        end=reg_e,
                        rms_env=rms_env,
                        vocal_floor=vocal_floor,
                        stream_id=DEFAULT_STREAM_ID,
                        trace=trace,
                    )
                    if flagged is not None:
                        out_segments.append(flagged)
                return

            raw_w = list(wres.get("words") or [])
            incomplete_alignment = bool(raw_w and not _alignment_covers_text(raw_w, raw_txt))
            words = _repair_aligned_words(raw_w, rms_env, vocal_floor, reg_e)
            line_tuples = (
                _group_words_into_lyric_lines(
                    words, raw_txt, reg_s, reg_e, is_vocalise_chunk=_is_mostly_vocalise(raw_txt)
                )
                if words
                else _split_plain_text_into_lines(raw_txt, reg_s, reg_e)
            )

            is_mixed_so_far = len(lang_counts) > 1
            dom_lang = max(lang_counts, key=lambda k: lang_counts[k]) if lang_counts else chunk_lang
            for l_txt, ls, le, lw in line_tuples:
                collapsed_line = bool(lw and len(lw) >= 2 and (le - ls) <= 0.16)
                raw_in_line = [w for w in raw_w if (ls - 0.15) <= float(w["start"]) <= (le + 0.15)]
                ls, le, lw = _refine_line_with_second_pass_aligner(
                    asr=asr,
                    asr_audio=asr_audio,
                    line_text=l_txt,
                    ls=ls,
                    le=le,
                    stage1_words=lw,
                    raw_words_had_collapse=_has_collapsed_words(raw_in_line),
                    reg_s=reg_s,
                    reg_e=reg_e,
                    duration=duration,
                    lang_iso=chunk_lang,
                    rms_env=rms_env,
                    vocal_floor=vocal_floor,
                )
                mr, ar = segment_vocal_activity(rms_env, vocal_floor, ls, le)
                quiet_vocal = vocal_isolated and ar < 0.08 and mr < vocal_floor * 0.9
                clean_lang = dom_lang if len(re.sub(r"\W+", "", l_txt)) <= 2 else chunk_lang
                cleaned, is_adlib = _clean_vocalise_text(
                    l_txt, clean_lang, allow_rhythmic=True, is_mixed=is_mixed_so_far
                )
                if not cleaned or NOISE_ONLY_PATTERN.match(cleaned) or HALLUCINATION_PATTERNS.match(cleaned):
                    continue
                if _norm_text_for_cmp(cleaned) != _norm_text_for_cmp(l_txt):
                    lw = []
                rec = _build_segment_record(
                    start=ls,
                    end=le,
                    text=cleaned,
                    text_raw=l_txt,
                    stream_id=DEFAULT_STREAM_ID,
                    primary_lang=chunk_lang,
                    chunk_lang=chunk_lang,
                    source_variant=source_variant,
                    words=lw,
                    timing_source=(lw[0].get("timing_source") or wres.get("timing_source") or "asr_word") if lw else "asr_segment",
                    is_adlib_hint=is_adlib,
                )
                if loop_trimmed or quiet_vocal or collapsed_line or incomplete_alignment:
                    rec["low_confidence"] = True
                    rec["review_status"] = "needs_review"
                    reasons_l: list[str] = []
                    if loop_trimmed:
                        reasons_l.append("asr_repetition_loop_trimmed")
                    if quiet_vocal:
                        reasons_l.append("weak_vocal_activity")
                    elif collapsed_line or incomplete_alignment:
                        reasons_l.append("vocal_timing_unresolved")
                    rec["review_reasons"] = reasons_l
                    rec["review_reason"] = format_review_reason(reasons_l)
                if rec.get("language"):
                    lg = str(rec["language"])
                    lang_counts[lg] = lang_counts.get(lg, 0) + 1
                if (
                    (rec.get("event_type") in ("vocable", "humming") or rec.get("is_adlib") is True)
                    and vocal_isolated
                    and pure_vocal_audio is not None
                    and (float(rec["end"]) - float(rec["start"])) >= 0.55
                ):
                    from .vocal_recovery import expand_collapsed_vocalise_with_asr

                    exp = expand_collapsed_vocalise_with_asr(
                        asr=asr,
                        text=str(rec["text"]),
                        full_vocal_16k=pure_vocal_audio,
                        start=float(rec["start"]),
                        end=float(rec["end"]),
                        vocal_floor=vocal_floor,
                        duration=duration,
                        language_iso=forced_iso or chunk_lang,
                        original_audio=original_audio,
                        should_stop=should_stop,
                    )
                    if exp is not None:
                        exp_txt, exp_words = exp
                        rec["text"] = exp_txt
                        rec["text_raw"] = exp_txt
                        rec["words"] = exp_words
                        if exp_words:
                            rec["start"] = round(float(exp_words[0]["start"]), 2)
                            rec["end"] = round(float(exp_words[-1]["end"]), 2)
                            rec["timing_source"] = str(exp_words[0].get("timing_source") or "acoustic_region")
                            rec["timing_granularity"] = "word"
                        else:
                            rec["timing_source"] = "asr_segment"
                            rec["timing_granularity"] = "line"
                out_segments.extend(_align_vocalise_to_envelope(rec, rms_env, vocal_floor, duration))

        for idx, reg_s, reg_e, arr in valid_chunks:
            _process_chunk(idx, reg_s, reg_e, arr, depth=0)
            processed += 1
            progress(round(0.45 + 0.29 * min(1.0, processed / total_chunks), 3), "recognizing_lyrics")

        all_segments = _enforce_non_overlapping_same_stream(
            sorted(out_segments, key=lambda s: (float(s["start"]), float(s["end"])))
        )
        all_segments = assign_overlap_groups(all_segments)

        if req_lang and req_lang != "auto":
            primary_lang, lang_conf = req_lang, 1.0
            detected_languages = [{"code": primary_lang, "name": language_label(primary_lang), "probability": 1.0}]
        elif lang_counts:
            total_c = sum(lang_counts.values())
            ranked = sorted(lang_counts.items(), key=lambda kv: kv[1], reverse=True)
            primary_lang = ranked[0][0]
            lang_conf = round(ranked[0][1] / max(1, total_c), 4)
            detected_languages = [
                {"code": c, "name": language_label(c), "probability": round(cnt / max(1, total_c), 4)}
                for c, cnt in ranked[:4]
                if cnt / max(1, total_c) >= 0.05
            ]
        else:
            primary_lang, lang_conf = song_iso or "en", 0.0
            detected_languages = []

        diagnostics = trace.to_dict()
        if mode == "extract":
            from .vocal_recovery import merge_recovered_vocal_events, recover_vocals_with_asr

            if should_stop():
                raise Cancelled()
            progress(0.78, "reviewing_vocals")
            recovered, recovery_stats = recover_vocals_with_asr(
                asr=asr, segments=all_segments,
                full_vocal_16k=pure_vocal_audio if pure_vocal_audio is not None else asr_audio,
                rms_env=rms_env, vocal_floor=vocal_floor, duration=duration,
                primary_lang=primary_lang, vocal_isolated=vocal_isolated,
                original_audio=original_audio, should_stop=should_stop, log=log,
            )
            diagnostics["adlib_recovery"] = recovery_stats
            all_segments = assign_overlap_groups(sorted(
                merge_recovered_vocal_events(all_segments, recovered),
                key=lambda seg: (float(seg["start"]), float(seg["end"])),
            ))
        anchors = [vw for seg in all_segments for vw in (seg.get("words") or [])]
        progress(0.84, "aligning_timestamps")

        all_segments, anchors, primary_lang, lang_conf, detected_languages = _reconcile_reference_lyrics(
            mode=mode,
            user_lyrics_text=user_lyrics_text,
            track_title=track_title,
            asr=asr,
            asr_audio=asr_audio,
            duration=duration,
            all_segments=all_segments,
            anchors=anchors,
            rms_env=rms_env,
            vocal_floor=vocal_floor,
            source_variant=source_variant,
            req_lang=req_lang,
            primary_lang=primary_lang,
            lang_conf=lang_conf,
            detected_languages=detected_languages,
            diagnostics=diagnostics,
            align_reference_fn=align_reference_lines_with_whisper,
            log=log,
        )

        diagnostics["recognition_engine"] = asr.repo_id
        diagnostics["word_alignment"] = (
            "whisper-large-v3-dtw" if any(w.get("timing_source") == "forced_aligner" for w in anchors)
            else "whisper-native-word" if anchors else "segment"
        )
        return {
            "language": primary_lang,
            "language_name": language_label(primary_lang),
            "language_confidence": round(float(lang_conf), 4),
            "detected_languages": detected_languages,
            "raw_segments": all_segments,
            "raw_asr_segments": trace.raw_asr_segments,
            "diagnostics": diagnostics,
            "anchors": anchors,
            "rms_env": rms_env,
            "vocal_floor": vocal_floor,
        }
    finally:
        asr.close()
