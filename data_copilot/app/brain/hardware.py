"""Rule-of-thumb hardware estimates for running a local (Ollama) model.

Memory needed ≈ model file size × 1.2 (runtime buffers) + ~1 GB (context / KV
cache at Ollama's default context length). These are estimates for guidance;
longer contexts and parallel requests need more. The app cannot see the
user's real GPU (it may be running in Docker), so we don't claim a fit.
"""
from __future__ import annotations

import math

SYSTEM_RAM_STEPS = (8, 16, 32, 64, 128, 256, 512)
OS_HEADROOM_GB = 3  # OS + browser + this app

# Tier follows the whole-machine RAM recommendation, so label and numbers agree.
TIERS = (
    # (system RAM GB, key, label, summary)
    (8, "light", "Light", "Runs on most modern laptops."),
    (16, "medium", "Medium", "Needs a 16 GB machine, or a GPU for best speed."),
    (32, "heavy", "Heavy", "Needs a 32 GB machine or a high-end GPU."),
    (64, "very_heavy", "Very heavy", "Needs a 64 GB workstation or a large-memory GPU."),
    (math.inf, "server", "Server-class", "Needs server hardware or multiple GPUs."),
)


def estimate_requirements(size_bytes: int | None) -> dict | None:
    if not size_bytes:
        return None
    size_gb = size_bytes / 1e9
    need_gb = math.ceil(size_gb * 1.2 + 1)
    system_ram = next((t for t in SYSTEM_RAM_STEPS if t >= need_gb + OS_HEADROOM_GB), None)
    _, key, label, summary = next(t for t in TIERS if (system_ram or math.inf) <= t[0])
    return {
        "memory_gb": need_gb,          # memory the model itself needs
        "gpu_vram_gb": need_gb,        # to run fully on a GPU (fast)
        "system_ram_gb": system_ram,   # whole-machine RAM for CPU-only (slower); None = beyond 512 GB
        "tier": key,
        "tier_label": label,
        "summary": summary,
    }
