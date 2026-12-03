"""Paths + thresholds. DATA_DIR can be overridden (tests use a temp dir)."""
import os
from pathlib import Path

ROOT = Path(__file__).parent


def data_dir() -> Path:
    d = Path(os.environ.get("UTILICO_DATA_DIR", ROOT / "data"))
    d.mkdir(parents=True, exist_ok=True)
    return d


SYSTEMS = ("ccb", "mdm", "oms", "crm", "gl", "jira")


def db_path(system: str) -> Path:
    return data_dir() / f"{system}.db"


AUDIT_DB = lambda: data_dir() / "audit.db"          # noqa: E731  (only writable DB)
CHECKPOINT_DB = lambda: data_dir() / "checkpoints.db"  # noqa: E731

CONFIDENCE_THRESHOLD = 0.80   # below this -> always needs DRI approval

PORTAL_DB = lambda: data_dir() / "portal.db"   # customer portal's own writable store (disputes, callbacks)
# Valid bills also need human sign-off (CSR validates -> CSM approves). Set UTILICO_APPROVE_ALL=0 to auto-clear clean cases.
REQUIRE_APPROVAL_FOR_ALL = os.environ.get("UTILICO_APPROVE_ALL", "1") == "1"
CARE_PHONE = "0800 123 4567"
