"""Logging to logs/dnvr-YYYY-MM-DD.log and stderr."""
import logging
import sys
from datetime import date
from . import paths

_configured = False


def get(name="dnvr"):
    global _configured
    if not _configured:
        paths.LOGS.mkdir(parents=True, exist_ok=True)
        fmt = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        root = logging.getLogger("dnvr")
        root.setLevel(logging.INFO)
        fh = logging.FileHandler(paths.LOGS / f"dnvr-{date.today().isoformat()}.log", encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        sh.setLevel(logging.WARNING)
        root.addHandler(fh)
        root.addHandler(sh)
        _configured = True
    return logging.getLogger(name if name.startswith("dnvr") else f"dnvr.{name}")
