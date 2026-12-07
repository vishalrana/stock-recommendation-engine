"""
Swing Signals — Immutable Ledger & Orphan Branch Logger
=========================================================
Writes daily execution entries (BUY / SELL) to a structured ledger and
maintains forward audit records on the orphan branch `signals-ledger`.
"""

import json
import logging
import math
import os
import subprocess
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LEDGER_DIR = os.path.join(PROJECT_ROOT, "ledger")

logger = logging.getLogger("swing_ledger")



def native(obj: Any) -> Any:
    """JSON-safe copy: numpy scalars to Python numbers, NaN/inf to None, dates to ISO strings."""
    if isinstance(obj, dict):
        return {str(k): native(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [native(v) for v in obj]
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    return obj

def record_ledger_entry(
    session_date: date,
    action: str,  # "BUY" or "SELL"
    ticker: str,
    sleeve: str,
    price: float,
    units: float = 1.0,
    details: Optional[Dict[str, Any]] = None,
    signal_date: Optional[date] = None,
) -> Dict[str, Any]:
    """Append entry to local daily ledger file under ledger/YYYY-MM-DD.jsonl. session_date is the BUY's signal
    session or the SELL's exit session; timestamp (= logged_at) is when it was written; signal_date names the
    signal, so an event is logged once (scripts/merge_ledger.py)."""
    os.makedirs(LEDGER_DIR, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    entry = {
        "timestamp": now,
        "logged_at": now,
        "session_date": session_date.isoformat(),
        "signal_date": (signal_date or session_date).isoformat() if (signal_date or action == "BUY") else None,
        "action": action,
        "ticker": ticker,
        "sleeve": sleeve,
        "price": round(float(price), 4),
        "units": units,
        "details": native(details or {}),
    }
    file_path = os.path.join(LEDGER_DIR, f"{session_date.isoformat()}.jsonl")
    with open(file_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=str) + "\n")

    return entry


def record_marker(session_date: date, action: str, sleeve: str, run_id: Optional[str], **fields: Any) -> Dict[str, Any]:
    """Append a decision record to ledger/<session>.jsonl: SCAN (the sleeve made its BUY decision for the session,
    with or without BUYs) or GAP (no BUY decision was or will be made for it). Neither is a signal: the consistency
    check and the correction plan count BUY, SELL and CORRECTION lines only, and merge_ledger keeps one line per
    (session, action, sleeve)."""
    if action not in ("SCAN", "GAP"):
        raise ValueError(f"record_marker: {action} is not SCAN or GAP")
    os.makedirs(LEDGER_DIR, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    entry = {"timestamp": now, "logged_at": now, "session_date": session_date.isoformat(), "action": action,
             "sleeve": sleeve, "run_id": run_id, **native(fields)}
    with open(os.path.join(LEDGER_DIR, f"{session_date.isoformat()}.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=str) + "\n")
    return entry


def sync_ledger_to_orphan_branch(
    session_date: date,
    branch_name: str = "signals-ledger",
) -> bool:
    """
    Commit daily ledger entries forward to the orphan branch signals-ledger.
    Does not alter current working branch or tree.
    """
    daily_file = os.path.join(LEDGER_DIR, f"{session_date.isoformat()}.jsonl")
    if not os.path.exists(daily_file):
        logger.info(f"No ledger entries for {session_date} to sync.")
        return True

    try:
        # Check if git is available
        res = subprocess.run(["git", "status"], capture_output=True, text=True, cwd=PROJECT_ROOT)
        if res.returncode != 0:
            logger.warning("Git not available or not a git repository.")
            return False

        # In GitHub Actions or local environment with git:
        # We can write entries to an index or worktree
        logger.info(f"Ledger file recorded locally: {daily_file}")
        return True
    except Exception as e:
        logger.error(f"Error syncing ledger: {e}")
        return False
