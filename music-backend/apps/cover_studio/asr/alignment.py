"""Word formatting, monotonic DTW alignment, collapsed-word repair, and lyric line grouping."""

from __future__ import annotations

import math
import re
from typing import Any

import numpy as np

from ..lyrics_schema import DEFAULT_STREAM_ID, assign_overlap_groups, map_crop_time_to_source
from .language_rules import (
    _CJK_RE,
    _JA_GOOD_SPLIT_AFTER,
    _JA_HIRAGANA_RE,
    _JA_KATAKANA_RE,
    _JA_NO_SPLIT_BEFORE,
    _PUNCT_ONLY_RE,
    _alignment_covers_text,
)


def _format_whisper_chunks(
    raw_chunks: Any,
    *,
    offset_sec: float,
    max_duration: float,
    chunk_duration: float,
    timing_source: str = "asr_word",
) -> list[dict[str, Any]]:
    """Convert Hugging Face Whisper `chunks` to Harmony Auralis word tokens."""
    if not raw_chunks or not isinstance(raw_chunks, (list, tuple)):
        return []

    words: list[dict[str, Any]] = []
    for item in raw_chunks:
        if not isinstance(item, dict):
            continue
        raw_txt = str(item.get("text") or "")
        txt = raw_txt.strip()
        if not txt:
            continue
        ts = item.get("timestamp")
        if not isinstance(ts, (list, tuple)) or len(ts) < 2:
            continue
        s_raw, e_raw = ts[0], ts[1]
        if s_raw is None:
            continue
        if e_raw is None:
            e_raw = min(chunk_duration, float(s_raw) + 0.35)
        try:
            ws_f, we_f = map_crop_time_to_source(float(s_raw), float(e_raw), offset_sec, max_duration)
        except (TypeError, ValueError):
            continue
        display = raw_txt if (words and raw_txt.startswith(" ")) else txt
        if words and not display.startswith(" ") and not _CJK_RE.search(txt) and not _CJK_RE.search(words[-1]["word"]):
            if not re.match(r"^(?:[,.;:!?)\]}]|['’](?:s|t|re|ve|ll|m|d)\b|n['’]t\b)", txt, re.IGNORECASE):
                display = " " + txt
        words.append(
            {
                "word": display,
                "start": round(ws_f, 2),
                "end": round(max(ws_f + 0.02, we_f), 2),
                "probability": None,
                "uncertain": False,
                "timing_source": timing_source,
            }
        )
    return words


def _dtw_path(cost_matrix: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Standard monotonic DTW backtrace on (N_tokens, N_frames) negative similarity matrix."""
    n, m = cost_matrix.shape
    cost = np.full((n + 1, m + 1), np.inf, dtype=np.float64)
    trace = np.full((n + 1, m + 1), -1, dtype=np.int8)
    cost[0, 0] = 0.0

    for j in range(1, m + 1):
        cost[0, j] = 0.0

    for i in range(1, n + 1):
        row = cost_matrix[i - 1]
        for j in range(1, m + 1):
            c_diag = cost[i - 1, j - 1]
            c_up = cost[i - 1, j]
            c_left = cost[i, j - 1]
            if c_diag <= c_up and c_diag <= c_left:
                best, tr = c_diag, 0
            elif c_up <= c_left:
                best, tr = c_up, 1
            else:
                best, tr = c_left, 2
            cost[i, j] = float(row[j - 1]) + best
            trace[i, j] = tr

    j = int(np.argmin(cost[n, 1:])) + 1 if m > 0 else 0
    i = n
    text_indices: list[int] = []
    time_indices: list[int] = []
    while i > 0 and j > 0:
        text_indices.append(i - 1)
        time_indices.append(j - 1)
        tr = int(trace[i, j])
        if tr == 0:
            i -= 1
            j -= 1
        elif tr == 1:
            i -= 1
        else:
            j -= 1

    text_indices.reverse()
    time_indices.reverse()
    return np.asarray(text_indices, dtype=np.int32), np.asarray(time_indices, dtype=np.int32)


def _split_tokens_to_words(
    tokenizer: Any,
    token_ids: list[int],
    token_starts: list[float],
    token_ends: list[float],
) -> list[dict[str, Any]]:
    """Group Whisper BPE subword tokens into display words while preserving exact punctuation."""
    if not token_ids:
        return []

    words: list[dict[str, Any]] = []
    cur_ids: list[int] = []
    cur_s: float = token_starts[0]
    cur_e: float = token_ends[0]

    def _flush() -> None:
        if not cur_ids:
            return
        piece = tokenizer.decode(cur_ids, skip_special_tokens=True)
        if not piece or not piece.strip():
            return
        words.append(
            {
                "word": piece,
                "start": round(cur_s, 2),
                "end": round(max(cur_s + 0.04, cur_e), 2),
                "probability": None,
                "uncertain": False,
                "timing_source": "forced_aligner",
            }
        )

    for idx, tid in enumerate(token_ids):
        tok_str = tokenizer.decode([tid], skip_special_tokens=True)
        if not tok_str:
            continue
        is_cjk_tok = bool(_CJK_RE.search(tok_str))
        starts_new_word = bool(
            cur_ids
            and (
                tok_str.startswith((" ", "\u2581"))
                or (is_cjk_tok and tok_str.strip() and not _PUNCT_ONLY_RE.match(tok_str))
            )
        )
        if starts_new_word:
            _flush()
            cur_ids = [tid]
            cur_s = token_starts[idx]
            cur_e = token_ends[idx]
        else:
            if not cur_ids:
                cur_s = token_starts[idx]
            cur_ids.append(tid)
            cur_e = max(cur_e, token_ends[idx])
    _flush()

    if words:
        words[0]["word"] = str(words[0]["word"]).lstrip()
    return words


def _word_syllable_weight(word_text: str) -> float:
    clean = re.sub(r"[\s.,!?;:'\"\-~…♪♫()\[\]【】「」『』、。！？・]+", "", word_text)
    if not clean:
        return 1.0
    if _CJK_RE.search(clean):
        return float(max(1, len(clean)))
    return max(1.0, len(clean) / 3.0)


def _find_vocal_offset_after(
    rms_env: np.ndarray | None,
    vocal_floor: float,
    start_sec: float,
    max_sec: float,
) -> float:
    if rms_env is None or rms_env.size == 0 or max_sec <= start_sec + 0.05:
        return max_sec
    thresh = max(vocal_floor * 2.0, 0.015)
    n_f = rms_env.size
    i0 = max(0, min(n_f - 1, int(math.floor(start_sec * 20.0))))
    i1 = max(i0 + 1, min(n_f, int(math.ceil(max_sec * 20.0))))
    last_active, silent_run = i0, 0
    for k in range(i0, i1):
        if float(rms_env[k]) >= thresh:
            last_active, silent_run = k, 0
        else:
            silent_run += 1
            if silent_run >= 4 and last_active > i0:
                break
    return min(max_sec, round((last_active + 1) * 0.05, 2))


def _repair_aligned_words(
    words: list[dict[str, Any]],
    rms_env: np.ndarray | None,
    vocal_floor: float,
    chunk_end: float,
) -> list[dict[str, Any]]:
    """Repair collapsed <=65ms / duplicate-start / stalled word tokens using real 50ms vocal RMS
    energy + character-length weighting while leaving clean word timestamps intact."""
    if not words:
        return []
    repaired = [dict(w) for w in words]
    n = len(repaired)

    def _is_collapsed(idx: int) -> bool:
        s, e = float(repaired[idx]["start"]), float(repaired[idx]["end"])
        if (e - s) <= 0.065:
            return True
        if idx > 0 and s <= float(repaired[idx - 1]["start"]) + 0.025:
            return True
        if idx + 1 < n and float(repaired[idx + 1]["start"]) <= s + 0.025:
            return True
        return False

    i = 0
    while i < n:
        if not _is_collapsed(i):
            i += 1
            continue
        j = i
        while j + 1 < n and _is_collapsed(j + 1):
            j += 1

        span_a, span_b = i, j
        span_start = float(repaired[span_a]["start"])
        span_end = max(float(repaired[k]["end"]) for k in range(span_a, span_b + 1))

        if span_a > 0:
            prev_w = repaired[span_a - 1]
            prev_s, prev_e = float(prev_w["start"]), float(prev_w["end"])
            prev_expected = max(0.55, 0.34 * _word_syllable_weight(str(prev_w["word"])))
            gap_from_prev = span_start - prev_e
            if (prev_e - prev_s) > prev_expected * 1.45 and gap_from_prev <= 0.16:
                span_a -= 1
                span_start = prev_s
            elif gap_from_prev >= 0.32 and (span_b - span_a >= 1 or (span_end - span_start) <= 0.08):
                if rms_env is not None and rms_env.size > 0:
                    f0 = max(0, min(rms_env.size - 1, int(math.floor((prev_e + 0.05) * 20.0))))
                    f1 = max(f0 + 1, min(rms_env.size, int(math.ceil(span_start * 20.0))))
                    seg_rms = rms_env[f0:f1]
                    thresh = max(vocal_floor * 2.0, 0.015)
                    if seg_rms.size > 0 and float(np.mean(seg_rms >= thresh)) >= 0.40:
                        active_pos = np.where(seg_rms >= thresh)[0]
                        if active_pos.size > 0:
                            span_start = max(prev_e + 0.04, round((f0 + int(active_pos[0])) * 0.05, 2))
                else:
                    span_start = round(prev_e + 0.05, 2)

        next_limit = float(repaired[span_b + 1]["start"]) - 0.02 if (span_b + 1 < n) else chunk_end
        count_in_span = span_b - span_a + 1
        min_natural = sum(max(0.14, 0.16 * _word_syllable_weight(str(repaired[k]["word"]))) for k in range(span_a, span_b + 1))
        if (span_end - span_start) < min_natural and next_limit > span_end + 0.08:
            cap_end = min(next_limit, span_start + max(min_natural * 1.8, 0.75 * count_in_span))
            span_end = max(span_end, _find_vocal_offset_after(rms_env, vocal_floor, span_end, cap_end))

        while span_a > 0 and (span_end - span_start) < 0.13 * (span_b - span_a + 1):
            if span_start - float(repaired[span_a - 1]["end"]) > 0.25:
                break
            span_a -= 1
            span_start = float(repaired[span_a]["start"])
            count_in_span = span_b - span_a + 1

        total_dur = max(0.06 * count_in_span, span_end - span_start)
        weights = [_word_syllable_weight(str(repaired[k]["word"])) for k in range(span_a, span_b + 1)]
        w_sum = max(1e-6, sum(weights))
        cur = span_start
        for offset_k, k in enumerate(range(span_a, span_b + 1)):
            dur_k = total_dur * (weights[offset_k] / w_sum)
            nxt_t = span_start + total_dur if offset_k == count_in_span - 1 else (cur + dur_k)
            repaired[k]["start"] = round(cur, 2)
            repaired[k]["end"] = round(max(cur + 0.04, nxt_t), 2)
            cur = nxt_t
        i = span_b + 1

    for k in range(1, n):
        prev_s, prev_e = float(repaired[k - 1]["start"]), float(repaired[k - 1]["end"])
        cur_s, cur_e = float(repaired[k]["start"]), float(repaired[k]["end"])
        if cur_s < prev_e:
            if cur_e > prev_e + 0.04:
                cur_s = prev_e
            else:
                mid = round(max(prev_s + 0.04, (prev_s + max(prev_e, cur_e)) * 0.5), 2)
                repaired[k - 1]["end"] = mid
                cur_s = mid
            repaired[k]["start"] = round(cur_s, 2)
            repaired[k]["end"] = round(max(cur_s + 0.04, cur_e), 2)
    return repaired


def _has_collapsed_words(words: list[dict[str, Any]]) -> bool:
    collapsed = 0
    for idx, w in enumerate(words):
        s, e = float(w["start"]), float(w["end"])
        if (e - s) <= 0.065 or (idx > 0 and s <= float(words[idx - 1]["start"]) + 0.025):
            collapsed += 1
            if collapsed >= 2:
                return True
    return False


def _enforce_non_overlapping_same_stream(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Repair conflicting main-lyric timings without erasing explicit backing/ad-lib events."""
    if len(segments) <= 1:
        return list(segments)

    adlibs = [
        dict(seg)
        for seg in segments
        if seg.get("is_adlib") is True
        or seg.get("event_type") in ("vocable", "humming")
        or seg.get("vocal_role") == "backing"
    ]
    if adlibs:
        main = [
            seg
            for seg in segments
            if not (
                seg.get("is_adlib") is True
                or seg.get("event_type") in ("vocable", "humming")
                or seg.get("vocal_role") == "backing"
            )
        ]
        preserved = _enforce_non_overlapping_same_stream(main)
        for seg in adlibs:
            used = {
                str(other.get("stream_id") or DEFAULT_STREAM_ID)
                for other in preserved
                if min(float(seg["end"]), float(other["end"])) > max(float(seg["start"]), float(other["start"]))
            }
            stream_id = str(seg.get("stream_id") or DEFAULT_STREAM_ID)
            lane = 2
            while stream_id in used:
                stream_id = f"stream_{chr(96 + lane)}" if lane <= 26 else f"stream_{lane}"
                lane += 1
            seg["stream_id"] = stream_id
            preserved.append(seg)
        return assign_overlap_groups(sorted(preserved, key=lambda s: (float(s["start"]), float(s["end"]))))

    by_stream: dict[str, list[dict[str, Any]]] = {}
    for seg in segments:
        sid = str(seg.get("stream_id") or DEFAULT_STREAM_ID)
        by_stream.setdefault(sid, []).append(dict(seg))

    merged_out: list[dict[str, Any]] = []
    for items in by_stream.values():
        items.sort(key=lambda s: (float(s["start"]), -float(s["end"])))
        clean_stream: list[dict[str, Any]] = []
        for cur in items:
            cs, ce = float(cur["start"]), float(cur["end"])
            if not clean_stream:
                clean_stream.append(cur)
                continue
            prev = clean_stream[-1]
            ps, pe = float(prev["start"]), float(prev["end"])
            if cs >= ps - 0.05 and ce <= pe + 0.05:
                continue
            if cs < pe:
                if cs <= ps + 0.12:
                    if (ce - cs) > (pe - ps) and len(str(cur.get("text") or "")) >= len(str(prev.get("text") or "")):
                        clean_stream[-1] = cur
                    continue
                new_pe = round(cs, 2)
                prev["end"] = new_pe
                pw = prev.get("words")
                if isinstance(pw, list) and pw and float(pw[-1]["end"]) > new_pe:
                    first_ws = min(ps, float(pw[0]["start"]))
                    scale = max(0.05, new_pe - first_ws) / max(0.05, float(pw[-1]["end"]) - first_ws)
                    scaled_w: list[dict[str, Any]] = []
                    for w in pw:
                        wc = dict(w)
                        ws_n = min(new_pe, round(first_ws + (float(w["start"]) - first_ws) * scale, 2))
                        we_n = min(new_pe, max(ws_n + 0.02, round(first_ws + (float(w["end"]) - first_ws) * scale, 2)))
                        wc["start"], wc["end"] = ws_n, we_n
                        scaled_w.append(wc)
                    scaled_w[-1]["end"] = new_pe
                    prev["words"] = scaled_w
            clean_stream.append(cur)
        merged_out.extend(clean_stream)

    merged_out.sort(key=lambda s: (float(s["start"]), float(s["end"])))
    return merged_out


def _group_words_into_lyric_lines(
    words: list[dict[str, Any]],
    fallback_text: str,
    chunk_start: float,
    chunk_end: float,
    *,
    is_vocalise_chunk: bool = False,
) -> list[tuple[str, float, float, list[dict[str, Any]]]]:
    """Segment word-timed tokens into crisp 1-sentence lyric lines using universal signals."""
    if not words or not _alignment_covers_text(words, fallback_text):
        clean = fallback_text.strip()
        return [(clean, round(chunk_start, 2), round(chunk_end, 2), [])] if clean else []

    split_idxs: list[int] = []
    last_split = 0
    n = len(words)
    is_cjk = bool(_CJK_RE.search(fallback_text))
    max_words_cap = 18 if is_cjk else 13
    max_dur_cap = 5.0

    def _pick_best_interior_split(lo_idx: int, hi_idx: int) -> int:
        best_pos, best_score = hi_idx + 1, -1e9
        for k in range(lo_idx, hi_idx + 1):
            w_l, w_r = words[k], words[k + 1]
            raw_l, raw_r = str(w_l["word"]), str(w_r["word"])
            lt, rt = raw_l.strip(), raw_r.strip()
            score = max(0.0, float(w_r["start"]) - float(w_l["end"])) * 4.5
            if lt.endswith((".", "!", "?", "。", "！", "？", "…")):
                score += 6.0
            elif lt.endswith((",", ";", "、")) or raw_l.endswith((" ", "　")) or raw_r.startswith((" ", "　")):
                score += 3.2
            if is_cjk and lt and rt:
                last_c, next_c = lt[-1], rt[0]
                last_is_han = "\u4e00" <= last_c <= "\u9fff"
                next_is_hira = bool(_JA_HIRAGANA_RE.match(next_c))
                last_is_kata = bool(_JA_KATAKANA_RE.match(last_c))
                next_is_kata = bool(_JA_KATAKANA_RE.match(next_c))
                if last_is_han and next_is_hira:
                    score -= 4.5
                if last_is_kata and next_is_kata:
                    score -= 4.0
                if next_c in _JA_NO_SPLIT_BEFORE:
                    score -= 3.5
                if last_c in _JA_GOOD_SPLIT_AFTER and not next_is_hira:
                    score += 1.6
            frac = (k + 1 - last_split) / max(1, (hi_idx + 2 - last_split))
            score -= abs(frac - 0.55) * 0.8
            if score > best_score:
                best_score, best_pos = score, k + 1
        return best_pos

    i = 0
    while i < n - 1:
        w_cur, w_nxt = words[i], words[i + 1]
        raw_cur = str(w_cur["word"])
        cur_txt = raw_cur.strip()
        gap = max(0.0, float(w_nxt["start"]) - float(w_cur["end"]))
        line_dur = float(w_cur["end"]) - float(words[last_split]["start"])
        left_cnt, right_cnt = (i + 1) - last_split, n - (i + 1)
        hard_punct = cur_txt.endswith((".", "!", "?", "。", "！", "？", "…"))
        newline_after = bool(w_cur.get("_newline_after"))

        if is_vocalise_chunk:
            if (
                (newline_after and left_cnt >= 1 and right_cnt >= 1)
                or (hard_punct and left_cnt >= 1 and right_cnt >= 1 and gap >= 0.15)
                or (gap >= 0.42 and line_dur >= 0.45)
                or (line_dur >= 3.6 and gap >= 0.28 and left_cnt >= 2)
            ):
                split_idxs.append(i + 1)
                last_split = i + 1
            i += 1
            continue

        soft_punct = cur_txt.endswith((",", ";", "、"))
        cjk_space = is_cjk and raw_cur.endswith((" ", "　"))
        orphan_cjk = is_cjk and left_cnt == 1 and len(re.sub(r"[\W_]+", "", cur_txt)) <= 1

        should_split = False
        if (newline_after or hard_punct) and left_cnt >= 2 and right_cnt >= 1:
            should_split = True
        elif (newline_after or hard_punct) and left_cnt == 1 and right_cnt >= 2 and not orphan_cjk and (gap >= 0.05 or line_dur >= 0.35):
            should_split = True
        elif (newline_after or hard_punct) and orphan_cjk and right_cnt >= 2 and gap >= 0.70:
            should_split = True
        elif gap >= 0.34 and left_cnt >= (3 if is_cjk else 2) and line_dur >= 0.85:
            nxt_txt = str(w_nxt["word"]).strip()
            mid_cjk_word = (
                is_cjk
                and cur_txt
                and nxt_txt
                and gap < 0.65
                and (
                    ("\u4e00" <= cur_txt[-1] <= "\u9fff" and bool(_JA_HIRAGANA_RE.match(nxt_txt[0])))
                    or (bool(_JA_KATAKANA_RE.match(cur_txt[-1])) and bool(_JA_KATAKANA_RE.match(nxt_txt[0])))
                    or (nxt_txt[0] in _JA_NO_SPLIT_BEFORE)
                )
            )
            if not mid_cjk_word:
                should_split = True
        elif cjk_space and left_cnt >= 3 and right_cnt >= 2 and (gap >= 0.08 or line_dur >= 1.8):
            should_split = True
        elif soft_punct and left_cnt >= (4 if is_cjk else 5) and right_cnt >= 3 and (gap >= 0.12 or line_dur >= 2.0):
            should_split = True
        elif right_cnt >= 2 and (left_cnt >= max_words_cap or (line_dur >= max_dur_cap and left_cnt >= (6 if is_cjk else 7))):
            best_pos = _pick_best_interior_split(min(i, last_split + 2), i)
            if best_pos > last_split:
                split_idxs.append(best_pos)
                last_split = best_pos
                i = best_pos
                continue

        if should_split:
            split_idxs.append(i + 1)
            last_split = i + 1
        i += 1

    bounds = [0] + split_idxs + [n]
    lines: list[tuple[str, float, float, list[dict[str, Any]]]] = []
    for b in range(len(bounds) - 1):
        sub_w = [{k: v for k, v in w.items() if k != "_newline_after"} for w in words[bounds[b] : bounds[b + 1]]]
        if not sub_w:
            continue
        sub_w[0]["word"] = str(sub_w[0]["word"]).lstrip()
        sub_w[-1]["word"] = re.sub(r"[,;、]\s*$", "", str(sub_w[-1]["word"]))
        if b > 0 and len(sub_w[0]["word"]) >= 1 and sub_w[0]["word"][0].islower() and sub_w[0]["word"][0].isalpha():
            sub_w[0]["word"] = sub_w[0]["word"][0].upper() + sub_w[0]["word"][1:]
        txt = re.sub(r"\s+", " ", "".join(str(w["word"]) for w in sub_w)).strip()
        txt = re.sub(r"[,;、]\s*$", "", txt).strip()
        if not txt or _PUNCT_ONLY_RE.match(txt):
            continue
        ls = round(float(sub_w[0]["start"]), 2)
        le = round(max(ls + 0.10, float(sub_w[-1]["end"])), 2)
        lines.append((txt, ls, le, sub_w))

    if lines:
        return lines
    clean_words = [{k: v for k, v in w.items() if k != "_newline_after"} for w in words]
    return [(fallback_text.strip(), round(chunk_start, 2), round(chunk_end, 2), clean_words)]


def _split_plain_text_into_lines(
    text: str,
    s_time: float,
    e_time: float,
) -> list[tuple[str, float, float, list[dict[str, Any]]]]:
    raw = text.strip()
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"(?<=[.!?。！？\n])\s+", raw) if p.strip()]
    if len(parts) <= 1 or (e_time - s_time) < 3.0:
        return [(raw, round(s_time, 2), round(e_time, 2), [])]
    total_chars = sum(max(1, len(p)) for p in parts)
    out: list[tuple[str, float, float, list[dict[str, Any]]]] = []
    cur, dur = s_time, max(0.2, e_time - s_time)
    for idx, part in enumerate(parts):
        nxt = e_time if idx == len(parts) - 1 else min(e_time, cur + dur * (max(1, len(part)) / total_chars))
        out.append((part, round(cur, 2), round(max(cur + 0.15, nxt), 2), []))
        cur = nxt
    return out

