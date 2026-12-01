"""Container-aware memory reporting.

The free Render instance has a hard 512 MB ceiling and the service idles around
442 MB, so the fold-in's one-off ~86 MB of PyTorch autograd allocation is enough
to get the worker OOM-killed. An OOM kill is a SIGKILL: no exception, no
response, no CORS headers - the browser just reports a failed request. The only
defence is to look at the headroom before starting and decline if it is too
thin.

`resource.getrusage` reports the *process* peak, not the container's current
usage, so on Linux we read the cgroup files instead and keep getrusage as the
last-resort fallback for macOS development.
"""

from __future__ import annotations

import ctypes
import logging
import resource
import sys
from pathlib import Path

logger = logging.getLogger("movierec")

_CGROUP_V2_CURRENT = Path("/sys/fs/cgroup/memory.current")
_CGROUP_V2_MAX = Path("/sys/fs/cgroup/memory.max")
_CGROUP_V2_PEAK = Path("/sys/fs/cgroup/memory.peak")
_CGROUP_V1_USAGE = Path("/sys/fs/cgroup/memory/memory.usage_in_bytes")
_CGROUP_V1_LIMIT = Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")

# Anything at or above this is a "no limit" sentinel rather than a real ceiling.
_NO_LIMIT = 1 << 50


def _read_int(path: Path) -> int | None:
    try:
        raw = path.read_text().strip()
    except (OSError, ValueError):
        return None
    if raw == "max":
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def rss_bytes() -> int:
    """Current memory in use, preferring the container's own accounting."""
    for path in (_CGROUP_V2_CURRENT, _CGROUP_V1_USAGE):
        value = _read_int(path)
        if value is not None:
            return value
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def limit_bytes() -> int | None:
    """The container's memory ceiling, or None when unconstrained."""
    for path in (_CGROUP_V2_MAX, _CGROUP_V1_LIMIT):
        value = _read_int(path)
        if value is not None and value < _NO_LIMIT:
            return value
    return None


def peak_bytes() -> int | None:
    return _read_int(_CGROUP_V2_PEAK)


def headroom_bytes() -> int | None:
    """Free memory before the ceiling, or None if there is no ceiling to hit."""
    limit = limit_bytes()
    if limit is None:
        return None
    return max(0, limit - rss_bytes())


def trim() -> None:
    """Hand freed glibc arena pages back to the OS. A no-op off Linux."""
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def _mb(value: int | None) -> float | None:
    return None if value is None else round(value / (1024 * 1024), 1)


def report() -> dict:
    return {
        "rss_mb": _mb(rss_bytes()),
        "limit_mb": _mb(limit_bytes()),
        "peak_mb": _mb(peak_bytes()),
        "headroom_mb": _mb(headroom_bytes()),
    }
