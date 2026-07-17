"""Path and run-id helpers for MetricCourt."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_.-]+")


def slugify_metric(metric_name: str) -> str:
    """Return a filesystem/log friendly metric slug."""
    slug = _SLUG_RE.sub("-", metric_name.strip()).strip("-._")
    return slug or "metric"


def make_run_id(metric_name: str, when: datetime | None = None) -> str:
    """Create a run id of the form ``YYYYMMDD-HHMMSS-<metric>``."""
    timestamp = (when or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"{timestamp}-{slugify_metric(metric_name)}"


def ensure_out_dir(out_dir: Path) -> Path:
    """Create (parents included) and return an output directory."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir
