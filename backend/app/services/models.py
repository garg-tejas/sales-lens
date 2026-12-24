"""
Model manager: pre-loads and caches GPU models at startup so they stay resident
in VRAM across requests.  All inference runs under torch.inference_mode().
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from app.config import settings

if TYPE_CHECKING:
    from faster_whisper import WhisperModel
    from pyannote.audio import Pipeline
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger("saleslens.models")

_whisper: WhisperModel | None = None
_diarization: Pipeline | None = None
_embedder: SentenceTransformer | None = None
# Jobs and Q&A requests run on different threads; load each model only once.
_load_lock = threading.RLock()


def torch_device(requested: str) -> str:
    """Use the requested device, or the CPU when CUDA is configured but absent."""
    if requested.startswith("cuda"):
        import torch

        if not torch.cuda.is_available():
            logger.warning("CUDA is unavailable, using the CPU instead of %s", requested)
            return "cpu"
    return requested


def whisper_runtime(device: str, compute_type: str) -> tuple[str, str]:
    """float16 is GPU-only in CTranslate2, so a CPU fallback also switches to int8."""
    if device.startswith("cuda"):
        import ctranslate2

        if ctranslate2.get_cuda_device_count() == 0:
            logger.warning("CUDA is unavailable, running Whisper on the CPU with int8")
            device = "cpu"
    if device == "cpu" and "float16" in compute_type:
        compute_type = "int8"
    return device, compute_type


def get_whisper() -> WhisperModel:
    global _whisper
    with _load_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel

            device, compute_type = whisper_runtime(
                settings.whisper_device, settings.whisper_compute_type
            )
            logger.info(
                "Loading Whisper model: size=%s device=%s compute=%s",
                settings.whisper_model_size,
                device,
                compute_type,
            )
            _whisper = WhisperModel(
                settings.whisper_model_size,
                device=device,
                compute_type=compute_type,
                cpu_threads=4,
                num_workers=settings.max_concurrent_jobs,
            )
            logger.info("Whisper model loaded and cached on %s", device)
        return _whisper


def get_diarization() -> Pipeline | None:
    global _diarization
    if not settings.hf_token:
        return None
    with _load_lock:
        if _diarization is None:
            import torch
            from pyannote.audio import Pipeline

            device = torch_device(settings.diarization_device)
            logger.info(
                "Loading diarization pipeline: %s on %s", settings.diarization_model, device
            )
            try:
                # pyannote.audio 4 renamed use_auth_token to token.
                pipeline = Pipeline.from_pretrained(
                    settings.diarization_model, token=settings.hf_token
                )
                if pipeline is None:
                    raise RuntimeError("the model is gated or the token has no access to it")
                pipeline.to(torch.device(device))
            except Exception:
                logger.exception("Failed to load the diarization pipeline")
                return None
            _diarization = pipeline
            logger.info("Diarization pipeline loaded and cached on %s", device)
        return _diarization


def get_embedder() -> SentenceTransformer:
    global _embedder
    with _load_lock:
        if _embedder is None:
            from sentence_transformers import SentenceTransformer

            device = torch_device(settings.embedding_device)
            logger.info("Loading embedding model: %s on %s", settings.embedding_model, device)
            _embedder = SentenceTransformer(settings.embedding_model, device=device)
            logger.info("Embedding model loaded and cached on %s", device)
        return _embedder


def clear_gpu_cache() -> None:
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        logger.debug(
            "GPU cache cleared. Allocated: %.1f MB",
            torch.cuda.memory_allocated() / 1024**2,
        )
