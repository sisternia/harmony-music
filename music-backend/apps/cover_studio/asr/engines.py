"""Concrete GPU recognition backends: WhisperLargeV3Engine and Qwen3ASREngine."""

from __future__ import annotations

import gc
import math
import re
from collections.abc import Callable
from typing import Any

import numpy as np

from ..lyrics_schema import map_crop_time_to_source
from .alignment import _dtw_path, _format_whisper_chunks, _split_tokens_to_words
from .language_rules import (
    ISO_TO_WHISPER_LANG,
    MODEL_REPO_BY_ID,
    QWEN3_ASR_ID,
    QWEN3_ASR_REPO,
    _infer_strong_script_lang,
    iso_to_whisper_lang,
    normalize_model_id,
    whisper_lang_to_iso,
)


class WhisperLargeV3Engine:
    """Official Hugging Face Transformers wrapper for `openai/whisper-large-v3`
    with native word-level timestamps and cross-attention DTW forced alignment."""

    def __init__(
        self,
        *,
        model_id: str = "whisper-large-v3",
        log: Callable[[str], None] = lambda _m: None,
    ) -> None:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        self.model_id = normalize_model_id(model_id)
        if self.model_id == QWEN3_ASR_ID:
            raise ValueError("Use Qwen3ASREngine for Qwen recognition, not the Whisper wrapper.")
        self.repo_id = MODEL_REPO_BY_ID[self.model_id]
        self._log = log
        self.device = "cuda:0" if torch.cuda.is_available() else "cpu"
        self.dtype = torch.float16 if torch.cuda.is_available() else torch.float32

        log(f"Đang nạp {self.repo_id} ({self.device}, {str(self.dtype).split('.')[-1]})...")
        self.model = AutoModelForSpeechSeq2Seq.from_pretrained(
            self.repo_id,
            torch_dtype=self.dtype,
            low_cpu_mem_usage=True,
            use_safetensors=True,
            attn_implementation="eager",
        )
        self.model.to(self.device)
        self.model.eval()
        self.processor = AutoProcessor.from_pretrained(self.repo_id)
        self.pipe = pipeline(
            "automatic-speech-recognition",
            model=self.model,
            tokenizer=self.processor.tokenizer,
            feature_extractor=self.processor.feature_extractor,
            torch_dtype=self.dtype,
            device=self.device,
        )

    def detect_language_safe(self, audio_16k: np.ndarray) -> str | None:
        if self.model is None or self.processor is None or audio_16k.size < 1600:
            return None
        try:
            import torch

            sample = audio_16k[: 30 * 16000].astype(np.float32, copy=False)
            inputs = self.processor(sample, sampling_rate=16000, return_tensors="pt")
            feats = inputs.input_features.to(self.device, dtype=self.dtype)
            with torch.no_grad():
                lang_ids = self.model.detect_language(feats)
            lang_tok = self.processor.tokenizer.decode([int(lang_ids[0].item())], skip_special_tokens=False)
            iso = whisper_lang_to_iso(lang_tok, fallback="")
            return iso or None
        except Exception as exc:
            logger = getattr(self, "_log", None)
            if callable(logger):
                logger(f"Whisper detect_language gặp lỗi ({type(exc).__name__}); bỏ qua phiếu acoustic.")
            return None

    def detect_language(self, audio_16k: np.ndarray) -> str:
        return self.detect_language_safe(audio_16k) or "en"

    def transcribe_chunk(
        self,
        chunk_16k: np.ndarray,
        *,
        offset_sec: float,
        total_duration: float,
        language_iso: str | None = None,
        want_timestamps: bool = True,
    ) -> dict[str, Any]:
        if self.pipe is None or chunk_16k.size < 1600:
            return {"text": "", "language": language_iso or "en", "words": [], "timing_source": "asr_segment"}

        arr = chunk_16k.astype(np.float32, copy=False)
        chunk_dur = float(arr.shape[0]) / 16000.0
        det_iso = language_iso or self.detect_language(arr)
        w_lang = iso_to_whisper_lang(det_iso)

        gen_kwargs: dict[str, Any] = {
            "task": "transcribe",
            "condition_on_prev_tokens": False,
            "compression_ratio_threshold": 2.4,
            "logprob_threshold": -1.0,
            "no_speech_threshold": 0.6,
            "temperature": (0.0, 0.2, 0.4),
        }
        if w_lang:
            gen_kwargs["language"] = w_lang

        audio_input = {"array": arr, "sampling_rate": 16000}
        try:
            res = self.pipe(
                audio_input,
                return_timestamps="word" if want_timestamps else True,
                generate_kwargs=gen_kwargs,
            )
        except Exception:
            res = self.pipe(
                audio_input,
                return_timestamps=True,
                generate_kwargs={k: v for k, v in gen_kwargs.items() if k != "temperature"},
            )

        raw_text = str((res or {}).get("text") or "").strip()
        raw_chunks = (res or {}).get("chunks") or []
        words = (
            _format_whisper_chunks(
                raw_chunks,
                offset_sec=offset_sec,
                max_duration=total_duration,
                chunk_duration=chunk_dur,
                timing_source="asr_word",
            )
            if want_timestamps
            else []
        )
        return {
            "text": raw_text,
            "language": det_iso,
            "language_raw": w_lang or det_iso,
            "words": words,
            "timing_source": "asr_word" if words else "asr_segment",
        }

    def force_align_chunk(
        self,
        chunk_16k: np.ndarray,
        text: str,
        *,
        offset_sec: float,
        total_duration: float,
        language_iso: str | None,
    ) -> list[dict[str, Any]]:
        """Word-level forced alignment directly via `openai/whisper-large-v3` cross-attention DTW."""
        clean_text = text.strip()
        if self.model is None or self.processor is None or not clean_text or chunk_16k.size < 1600:
            return []

        try:
            import torch
            from scipy.ndimage import median_filter

            arr = chunk_16k[: 30 * 16000].astype(np.float32, copy=False)
            chunk_dur = float(arr.shape[0]) / 16000.0
            n_frames = max(2, min(1500, int(math.ceil(chunk_dur * 50.0))))

            tokenizer = self.processor.tokenizer
            w_lang = iso_to_whisper_lang(language_iso) or "english"
            prefix_ids = [
                int(tid)
                for _pos, tid in tokenizer.get_decoder_prompt_ids(language=w_lang, task="transcribe", no_timestamps=True)
            ]
            sot_id = int(tokenizer.convert_tokens_to_ids("<|startoftranscript|>"))
            prefix = [sot_id] + prefix_ids
            text_ids = tokenizer.encode(" " + clean_text, add_special_tokens=False)
            if not text_ids:
                return []
            eot_id = int(tokenizer.eos_token_id)
            dec_ids = torch.tensor([prefix + text_ids + [eot_id]], dtype=torch.long, device=self.device)

            inputs = self.processor(arr, sampling_rate=16000, return_tensors="pt")
            feats = inputs.input_features.to(self.device, dtype=self.dtype)

            with torch.no_grad():
                outputs = self.model(
                    input_features=feats,
                    decoder_input_ids=dec_ids,
                    output_attentions=True,
                    return_dict=True,
                )

            cross_attns = outputs.cross_attentions
            if not cross_attns:
                return []

            align_heads = getattr(self.model.generation_config, "alignment_heads", None)
            if not align_heads:
                n_layers = len(cross_attns)
                n_heads = int(cross_attns[0].shape[1])
                align_heads = [[l_i, h_i] for l_i in range(max(0, n_layers - 6), n_layers) for h_i in range(n_heads)]

            t_start = len(prefix)
            t_end = t_start + len(text_ids)
            selected = [
                cross_attns[int(layer)][0, int(head), t_start:t_end, :n_frames].float()
                for layer, head in align_heads
                if int(layer) < len(cross_attns)
            ]
            if not selected:
                return []

            weights = torch.stack(selected, dim=0)
            std, mean = torch.std_mean(weights, dim=-1, keepdim=True, unbiased=False)
            weights = (weights - mean) / (std + 1e-6)
            weights_np = weights.cpu().numpy()
            if n_frames >= 7:
                weights_np = median_filter(weights_np, size=(1, 1, 7))
            matrix = weights_np.mean(axis=0)

            text_idx, time_idx = _dtw_path(-matrix)
            if text_idx.size == 0:
                return []

            n_tok = len(text_ids)
            tok_starts: list[float] = []
            tok_ends: list[float] = []
            last_t = 0.0
            for ti in range(n_tok):
                hits = time_idx[text_idx == ti]
                if hits.size > 0:
                    s_local = float(hits[0]) * 0.02
                    e_local = float(hits[-1] + 1) * 0.02
                    last_t = e_local
                else:
                    s_local = last_t
                    e_local = min(chunk_dur, last_t + 0.06)
                ws_f, we_f = map_crop_time_to_source(s_local, e_local, offset_sec, total_duration)
                tok_starts.append(ws_f)
                tok_ends.append(we_f)

            return _split_tokens_to_words(tokenizer, text_ids, tok_starts, tok_ends)
        except Exception:
            return []

    def close(self) -> None:
        self.pipe = None
        self.model = None
        self.processor = None
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass


def _parse_qwen_raw_output(raw: str, forced_language: str | None = None) -> tuple[str, str]:
    """Remove Qwen metadata without the SDK's destructive repetition cleanup."""
    text = raw.strip()
    if "<asr_text>" not in text:
        return forced_language or "", text
    metadata, text = text.split("<asr_text>", 1)
    match = re.search(r"^\s*language\s+(.+?)\s*$", metadata, re.MULTILINE | re.IGNORECASE)
    language = forced_language or (match.group(1).strip() if match else "")
    return ("" if language.casefold() == "none" else language), text.strip()


class Qwen3ASREngine:
    """Singing ASR; Whisper aligns Qwen's text without rewriting it."""

    _LANGUAGES = {
        **{code: name.title() for code, name in ISO_TO_WHISPER_LANG.items()},
        "ar": "Arabic", "ms": "Malay", "nl": "Dutch", "sv": "Swedish",
        "da": "Danish", "fi": "Finnish", "pl": "Polish", "cs": "Czech",
        "fil": "Filipino", "fa": "Persian", "el": "Greek", "hu": "Hungarian",
        "mk": "Macedonian", "ro": "Romanian", "tr": "Turkish", "hi": "Hindi",
    }

    def __init__(self, *, log: Callable[[str], None] = lambda _m: None) -> None:
        try:
            from qwen_asr import Qwen3ASRModel
        except ImportError as exc:
            raise RuntimeError(
                "Qwen3-ASR chưa được cài trong môi trường Songscription. "
                "Cài qwen-asr==0.0.6 hoặc triển khai lại worker Modal; "
                "chọn Whisper Large v3 nếu muốn dùng môi trường hiện tại."
            ) from exc
        import torch

        self.model_id = QWEN3_ASR_ID
        self.repo_id = QWEN3_ASR_REPO
        self._log = log
        self._aligner: WhisperLargeV3Engine | None = None
        self._alignment_unavailable = False
        self.device = "cuda:0" if torch.cuda.is_available() else "cpu"
        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
        log(f"Đang nạp {self.repo_id} ({self.device})...")
        self.model = Qwen3ASRModel.from_pretrained(
            self.repo_id,
            dtype=dtype,
            device_map=self.device,
            max_inference_batch_size=1,
            max_new_tokens=320,
        )

    @classmethod
    def _language_name(cls, language_iso: str | None) -> str | None:
        if not language_iso or language_iso == "auto":
            return None
        low = language_iso.strip().lower()
        if low in cls._LANGUAGES:
            return cls._LANGUAGES[low]
        return next((name for name in cls._LANGUAGES.values() if name.lower() == low), None)

    @classmethod
    def _language_iso(cls, detected: str, fallback: str = "en") -> str:
        first = detected.split(",", 1)[0].strip().lower()
        return next((code for code, name in cls._LANGUAGES.items() if name.lower() == first), fallback)

    def _build_whisper_aligner(self) -> WhisperLargeV3Engine:
        from .. import music_asr_engine as facade

        return facade.WhisperLargeV3Engine(model_id="whisper-large-v3", log=self._log)

    def detect_language_acoustic(self, audio_16k: np.ndarray) -> str | None:
        if self._alignment_unavailable or audio_16k.size < 1600:
            return None
        if self._aligner is None:
            try:
                self._aligner = self._build_whisper_aligner()
            except Exception as exc:
                self._alignment_unavailable = True
                self._log(
                    f"Không nạp được bộ nhận diện ngôn ngữ Whisper ({type(exc).__name__}); "
                    "dùng nhận diện đa đoạn của Qwen."
                )
                return None
        try:
            for attr in ("detect_language_safe", "detect_language"):
                detector = getattr(self._aligner, attr, None)
                if callable(detector):
                    iso = detector(audio_16k)
                    if isinstance(iso, str) and len(iso.strip()) >= 2:
                        return iso.strip().lower()
            return None
        except Exception:
            return None

    def detect_language(self, audio_16k: np.ndarray) -> str:
        return self.transcribe_chunk(
            audio_16k,
            offset_sec=0.0,
            total_duration=audio_16k.size / 16000.0,
            want_timestamps=False,
        )["language"]

    def transcribe_chunk(
        self,
        chunk_16k: np.ndarray,
        *,
        offset_sec: float,
        total_duration: float,
        language_iso: str | None = None,
        want_timestamps: bool = True,
    ) -> dict[str, Any]:
        if self.model is None or chunk_16k.size < 1600:
            return {"text": "", "language": language_iso or "en", "words": [], "timing_source": "asr_segment"}
        infer = getattr(self.model, "_infer_asr", None)
        if not callable(infer):
            raise RuntimeError("Qwen runtime không tương thích: cần qwen-asr==0.0.6 với raw inference.")
        import torch

        language_name = self._language_name(language_iso)
        with torch.inference_mode():
            result = infer(
                contexts=[""],
                wavs=[chunk_16k.astype(np.float32, copy=False)],
                languages=[language_name],
            )
        if not isinstance(result, list) or not result or not isinstance(result[0], str):
            raise RuntimeError("Qwen runtime trả dữ liệu raw không hợp lệ; kiểm tra qwen-asr==0.0.6.")
        from ..lyrics_service import _is_runaway_token_loop

        raw_lang, text = _parse_qwen_raw_output(result[0], language_name)
        raw_iso = self._language_iso(raw_lang, fallback="")
        if language_iso:
            lang = language_iso
        else:
            lang = _infer_strong_script_lang(text, raw_iso) or "en"
        chunk_dur = chunk_16k.size / 16000.0
        skip_align_loop = bool(text and _is_runaway_token_loop(text, duration_sec=chunk_dur))
        words = (
            self.force_align_chunk(
                chunk_16k,
                text,
                offset_sec=offset_sec,
                total_duration=total_duration,
                language_iso=lang,
            )
            if (text and want_timestamps and not skip_align_loop)
            else []
        )
        return {
            "text": text,
            "language": lang,
            "language_raw": raw_lang,
            "words": words,
            "timing_source": "forced_aligner" if words else "asr_segment",
        }

    def force_align_chunk(
        self,
        chunk_16k: np.ndarray,
        text: str,
        *,
        offset_sec: float,
        total_duration: float,
        language_iso: str | None,
    ) -> list[dict[str, Any]]:
        if self._alignment_unavailable or not text.strip():
            return []
        try:
            if self._aligner is None:
                self._aligner = self._build_whisper_aligner()
            return self._aligner.force_align_chunk(
                chunk_16k,
                text,
                offset_sec=offset_sec,
                total_duration=total_duration,
                language_iso=language_iso,
            )
        except Exception as exc:
            self._alignment_unavailable = True
            self._log(f"Không nạp được bộ căn thời gian Whisper ({type(exc).__name__}); giữ lời Qwen và mốc theo đoạn.")
            return []

    def close(self) -> None:
        self.model = None
        if self._aligner is not None:
            self._aligner.close()
            self._aligner = None
        gc.collect()

