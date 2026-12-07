"""Torch device selection shared by the encoders (added for Smart Labeler Local).

Upstream ProtoRCD only knows CUDA-else-CPU; this keeps Apple MPS when asked for it
and resolves "auto" to the best device present.
"""

from __future__ import annotations

import torch


def mps_available() -> bool:
    return getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available()


def pick_device(requested: str = "auto") -> str:
    """`requested` when it is available, else the best one: CUDA, then MPS, then CPU."""
    requested = (requested or "auto").lower()
    if requested.startswith("cuda") and torch.cuda.is_available():
        return requested
    if requested == "mps" and mps_available():
        return "mps"
    if requested == "cpu":
        return "cpu"
    return "cuda" if torch.cuda.is_available() else "mps" if mps_available() else "cpu"


def usable_device(device: str) -> str:
    """What an encoder asked to use `device` actually runs on."""
    if device == "cpu" or (device.startswith("cuda") and torch.cuda.is_available()):
        return device
    if device == "mps" and mps_available():
        return "mps"
    return "cpu"
