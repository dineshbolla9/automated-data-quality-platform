"""Download the UCI #498 incident event log (CC BY 4.0) for the real-data demo.

Usage: python scripts/download_uci_incidents.py [target_dir]   (default: data/real)
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/498/incident+management+process+enriched+event+log.zip"
CSV = "incident_event_log.csv"
SHA256 = "fd184bbfd62329cfe093e99da2ea7071905f2ead91900b448eb2635870821bef"


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "data/real")
    target.mkdir(parents=True, exist_ok=True)
    csv = target / CSV
    if not csv.exists():
        zpath = target / "uci498.zip"
        with urllib.request.urlopen(URL, timeout=120) as r, zpath.open("wb") as out:
            shutil.copyfileobj(r, out)
        with zipfile.ZipFile(zpath) as zf:
            zf.extract(CSV, target)
    digest = hashlib.sha256(csv.read_bytes()).hexdigest()
    if digest != SHA256:
        raise SystemExit(f"checksum mismatch: {digest}")
    print(f"{csv} verified")


if __name__ == "__main__":
    main()
