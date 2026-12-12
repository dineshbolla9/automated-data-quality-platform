"""Product settings (prefix DQ_), on top of the shared core settings (prefix APP_)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class ServiceSettings:
    data_dir: Path
    max_upload_mb: int = 50
    run_worker: bool = True
    worker_poll_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> ServiceSettings:
        data_dir = Path(os.getenv("DQ_DATA_DIR", str(ROOT / "data" / "tenants"))).expanduser()
        return cls(
            data_dir=data_dir if data_dir.is_absolute() else ROOT / data_dir,
            max_upload_mb=int(os.getenv("DQ_MAX_UPLOAD_MB", "50")),
            run_worker=os.getenv("DQ_RUN_WORKER", "true").lower() in {"1", "true", "yes"},
            worker_poll_seconds=float(os.getenv("DQ_WORKER_POLL_SECONDS", "2")),
        )
