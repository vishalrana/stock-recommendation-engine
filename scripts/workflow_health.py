"""
Workflow health check (.github/workflows/workflow_health.yml: GitHub cron 15:07 UTC, and the Vercel
trigger's health job, 15:10 UTC)
===================================================================================================
A session S is due by its deadline, its next open (09:30 ET on the next NYSE session; D10, 2026-12-09:
nothing is decided after it). Each run checks the last 10 sessions whose
deadline has passed (CHECKED_SESSIONS). It fails, so GitHub emails the owner, and writes a job summary when:
  - a scheduled workflow is not active. GitHub disables a public repo's scheduled workflows after
    60 days without activity (disabled_inactivity): those are re-enabled through the API and still
    reported. One disabled by hand (disabled_manually) is reported and never re-enabled;
  - a checked session has an unrecorded miss:
      Ideas: no scan_log row at all (a non-success row is a recorded gap);
      swing: a sleeve with neither a BUY decision (a SCAN or BUY line in ledger/<S>.jsonl on the
      signals-ledger branch) nor a GAP line. A later session's processing never counts for S;
  - a weekly run is missing at the next day's check: Saturday's parity replay and forward-test review,
    Sunday's earnings refresh and cache-tools run (on a month's first Sunday, the rebuild must have run
    and passed).
It warns, without failing, on recorded gaps; when a session's nightly or swing was not done by its
deadline, whatever triggered the run (scan_log updated_at, else created_at; the SCAN line's decided_at);
and from 14 days before the GH_DISPATCH_TOKEN expiry recorded in CLAUDE.md.
With APPRISE_URLS set, the same text also goes out through Apprise.
"""

import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import requests
import yaml

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

UTC = dt.timezone.utc
REPO = os.environ.get("GITHUB_REPOSITORY", "vishalrana/stock-recommendation-engine")
WEEKLY = ("parity_replay.yml", "refresh_earnings.yml", "price_refresh_timing.yml", "forward_test_review.yml")
CHECKED_SESSIONS = 10
SLEEVES = ("T", "E", "N", "P", "I")
LEDGER_REF = "origin/signals-ledger"
TOKEN_WARN_DAYS = 14
TOKEN_EXPIRY = re.compile(r"GH_DISPATCH_TOKEN[^\n]*?expires (\d{4}-\d{2}-\d{2})")


def deadline_session(now: dt.datetime) -> dt.date:
    """The latest NYSE session whose nightly and swing were due (by its next open) by `now`."""
    from src.utils.market_date import is_nyse_session, latest_completed_session
    s = latest_completed_session(now)
    while deadline_of(s) > now:
        s -= dt.timedelta(days=1)
        while not is_nyse_session(s):
            s -= dt.timedelta(days=1)
    return s


def checked_sessions(now: dt.datetime, n: int = CHECKED_SESSIONS) -> List[dt.date]:
    """The last n NYSE sessions whose deadline has passed, oldest first."""
    from src.utils.market_date import is_nyse_session
    out = [deadline_session(now)]
    while len(out) < n:
        s = out[-1] - dt.timedelta(days=1)
        while not is_nyse_session(s):
            s -= dt.timedelta(days=1)
        out.append(s)
    return out[::-1]


def deadline_of(session: dt.date) -> dt.datetime:
    """The session's next open (D10): DST and holidays from the NYSE calendar; early closes never move it."""
    from src.utils.market_date import next_open_utc
    return next_open_utc(session)


def crons(root: str = PROJECT_ROOT) -> Dict[str, List[str]]:
    """Workflow file name -> its schedule crons (PyYAML reads the bare key `on` as True)."""
    out = {}
    for path in sorted(glob.glob(os.path.join(root, ".github", "workflows", "*.yml"))):
        with open(path, encoding="utf-8") as f:
            doc = yaml.safe_load(f) or {}
        on = doc.get("on", doc.get(True)) or {}
        sched = on.get("schedule") if isinstance(on, dict) else None
        if sched:
            out[os.path.basename(path)] = [s["cron"] for s in sched]
    return out


def last_fire(cron: str, now: dt.datetime) -> dt.datetime:
    """The latest time at or before `now` (UTC) that `cron` fires.
    shortcut: fixed minute and hour, '*' day of month and month, day-of-week lists or ranges only
    (every cron in this repo, checked by a test); a cron with steps needs a real parser."""
    minute, hour, dom, month, dow = cron.split()
    assert dom == "*" and month == "*", cron
    days = set()
    for part in ("0-6" if dow == "*" else dow).split(","):
        a, _, b = part.partition("-")
        days |= {d % 7 for d in range(int(a), int(b or a) + 1)}      # cron: 0 and 7 are Sunday
    t = now.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
    while t > now or t.isoweekday() % 7 not in days:
        t -= dt.timedelta(days=1)
    return t


def _ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


class GitHub:
    """The few Actions API calls the check needs (GITHUB_TOKEN; actions: write to re-enable)."""

    def __init__(self, token: Optional[str], repo: str = REPO):
        self.s = requests.Session()
        self.s.headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"
        self.base = f"https://api.github.com/repos/{repo}"

    def get(self, path: str, **params) -> dict:
        r = self.s.get(self.base + path, params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def put(self, path: str) -> None:
        self.s.put(self.base + path, timeout=30).raise_for_status()

    def workflows(self) -> List[dict]:
        return self.get("/actions/workflows", per_page=100)["workflows"]

    def runs(self, workflow: str, since: dt.datetime) -> List[dict]:
        return self.get(f"/actions/workflows/{workflow}/runs", per_page=100,
                        created=f">={since:%Y-%m-%dT%H:%M:%SZ}").get("workflow_runs", [])

    def jobs(self, run_id: int) -> List[dict]:
        return self.get(f"/actions/runs/{run_id}/jobs").get("jobs", [])


def check_states(gh, scheduled: Dict[str, List[str]]) -> List[str]:
    """Problems with the scheduled workflows' states; re-enables those GitHub disabled for inactivity."""
    fails = []
    by_name = {os.path.basename(w["path"]): w for w in gh.workflows()}
    for name in sorted(scheduled):
        w = by_name.get(name)
        if w is None:
            fails.append(f"{name}: not registered with GitHub Actions")
        elif w["state"] == "disabled_inactivity":
            gh.put(f"/actions/workflows/{w['id']}/enable")
            fails.append(f"{name}: GitHub disabled it after 60 days without repository activity; re-enabled through the API")
        elif w["state"] != "active":
            fails.append(f"{name}: state {w['state']}; not re-enabled (only inactivity is undone automatically)")
    return fails


def _rebuilt(gh, run: dict) -> bool:
    """A first-Sunday cache-tools run that ran the rebuild step and passed its checks."""
    steps = [s for j in gh.jobs(run["id"]) for s in j.get("steps", [])]
    return run.get("conclusion") == "success" and any(s["name"] == "Run" and s["conclusion"] == "success" for s in steps)


def check_weekly(gh, scheduled: Dict[str, List[str]], now: dt.datetime) -> List[str]:
    """Weekly runs missing at the next day's check (a slot at least 24 hours old with no run since)."""
    fails = []
    for name in WEEKLY:
        for cron in scheduled.get(name, []):
            due = last_fire(cron, now - dt.timedelta(days=1))
            runs = [r for r in gh.runs(name, due) if r.get("conclusion") != "cancelled"]   # a cancelled run did nothing
            if not runs:
                fails.append(f"{name}: no run since its {due:%a %Y-%m-%d %H:%M} UTC slot")
            elif name == "price_refresh_timing.yml" and due.day <= 7 and not any(
                    _rebuilt(gh, r) for r in runs if r["event"] == "schedule"):
                fails.append(f"{name}: the first-Sunday rebuild of {due:%Y-%m-%d} did not run or failed its checks")
    return fails


def _when(value: Optional[str]) -> Optional[dt.datetime]:
    return _ts(value) if value else None


def check_nightly(client, sessions: Sequence[dt.date]) -> Tuple[List[str], List[str], Dict[dt.date, str]]:
    """(fails, warns, notes per session) from scan_log: success; a not-success row is a recorded gap (a warning);
    no row is an unrecorded miss. A success written after the session's deadline warns."""
    rows = (client.table("scan_log").select("*").gte("scan_date", sessions[0].isoformat())
            .lte("scan_date", sessions[-1].isoformat()).execute().data or [])
    by = {str(r["scan_date"])[:10]: r for r in rows}
    fails, warns, notes = [], [], {}
    for s in sessions:
        r = by.get(s.isoformat())
        if r is None:
            fails.append(f"nightly: session {s} has no scan_log row (an unrecorded miss)")
            notes[s] = "nightly: no row"
        elif r["status"] != "success":
            warns.append(f"nightly: session {s} is a recorded gap ({r['status']}): {(r.get('error_message') or '')[:160]}")
            notes[s] = f"nightly: {r['status']}"
        else:
            done = _when(r.get("updated_at")) or _when(r.get("created_at"))
            if done is not None and done > deadline_of(s):
                warns.append(f"nightly: session {s} done at {done:%Y-%m-%d %H:%M} UTC, after its deadline "
                             f"({deadline_of(s):%Y-%m-%d %H:%M} UTC)")
            notes[s] = "nightly: success"
    return fails, warns, notes


def ledger_reader(ref: str = LEDGER_REF) -> Callable[[dt.date], List[dict]]:
    """A session's ledger lines on the signals-ledger branch ([] when the session has no file)."""
    def read(session: dt.date) -> List[dict]:
        p = subprocess.run(["git", "show", f"{ref}:ledger/{session.isoformat()}.jsonl"], capture_output=True,
                           text=True, encoding="utf-8", cwd=PROJECT_ROOT)
        if p.returncode != 0:
            if "does not exist in" in p.stderr:
                return []
            raise RuntimeError(f"git show {ref}: {p.stderr.strip()[:200]}")
        return [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
    return read


def check_swing(read_ledger: Callable[[dt.date], List[dict]], sessions: Sequence[dt.date]
                ) -> Tuple[List[str], List[str], Dict[dt.date, str]]:
    """(fails, warns, notes per session) from each session's own ledger file: every sleeve needs a BUY decision
    (a SCAN line, or a BUY line) or a GAP line; neither is an unrecorded miss. A decision made after the
    session's deadline (SCAN decided_at, else the line's logged_at) warns."""
    fails, warns, notes = [], [], {}
    for s in sessions:
        decided: Dict[str, Optional[dt.datetime]] = {}
        gaps: Dict[str, str] = {}
        for e in read_ledger(s):
            sl, action = e.get("sleeve"), e.get("action")
            if sl not in SLEEVES:
                continue
            if action in ("SCAN", "BUY"):
                t = (_when(e.get("decided_at")) if action == "SCAN" else None) or _when(e.get("logged_at"))
                prev = decided.get(sl)
                decided[sl] = t if prev is None else (min(prev, t) if t is not None else prev)
            elif action == "GAP":
                gaps.setdefault(sl, e.get("reason") or "")
        missing = [sl for sl in SLEEVES if sl not in decided and sl not in gaps]
        gap_only = [sl for sl in SLEEVES if sl not in decided and sl in gaps]
        late = [sl for sl, t in decided.items() if t is not None and t > deadline_of(s)]
        if missing:
            fails.append(f"swing: session {s} has no BUY decision or GAP line for sleeve(s) {', '.join(missing)} "
                         f"(an unrecorded miss)")
        if gap_only:
            warns.append(f"swing: session {s} is a recorded gap for sleeve(s) {', '.join(gap_only)}: {gaps[gap_only[0]][:160]}")
        if late:
            warns.append(f"swing: session {s} decided after its deadline ({deadline_of(s):%Y-%m-%d %H:%M} UTC) "
                         f"for sleeve(s) {', '.join(sorted(late))}")
        notes[s] = (f"swing: decided {''.join(sl for sl in SLEEVES if sl in decided) or '-'}, "
                    f"gap {''.join(gap_only) or '-'}" + (f", missing {''.join(missing)}" if missing else ""))
    return fails, warns, notes


def token_expiry_warning(today: dt.date, claude_md: str) -> Optional[str]:
    """A warning from TOKEN_WARN_DAYS before the GH_DISPATCH_TOKEN expiry recorded in CLAUDE.md."""
    m = TOKEN_EXPIRY.search(claude_md)
    if not m:
        return "GH_DISPATCH_TOKEN: no expiry date recorded in CLAUDE.md"
    expiry = dt.date.fromisoformat(m.group(1))
    left = (expiry - today).days
    if left > TOKEN_WARN_DAYS:
        return None
    return (f"GH_DISPATCH_TOKEN expires on {expiry} ({'expired' if left < 0 else f'in {left} days'}): rotate it "
            f"(docs/operations.md, External trigger)")


def notify(text: str, failed: bool) -> str:
    """Send through Apprise when APPRISE_URLS is set; say so when it is not."""
    urls = [u.strip() for u in os.environ.get("APPRISE_URLS", "").split(",") if u.strip()]
    if not urls:
        return "APPRISE_URLS is not set: no Apprise message (GitHub's failed-run email is the alert)."
    import apprise
    ap = apprise.Apprise()
    for u in urls:
        ap.add(u)
    ok = ap.notify(title=f"Workflow health: {'FAILED' if failed else 'warnings'}", body=text)
    return "Apprise: sent." if ok else "Apprise: sending failed."


def run_checks(gh, client, now: dt.datetime, sessions: Sequence[dt.date], scheduled: Dict[str, List[str]],
               read_ledger: Callable[[dt.date], List[dict]], claude_md: str) -> Tuple[List[str], List[str], List[str]]:
    """(fails, warns, notes). A check that cannot run is a failure (fail closed)."""
    fails, warns, notes = [], [], []
    for name, fn in (("workflow states", lambda: check_states(gh, scheduled)),
                     ("weekly runs", lambda: check_weekly(gh, scheduled, now))):
        try:
            fails += fn()
        except Exception as e:
            fails.append(f"{name}: the check could not run ({type(e).__name__}: {e})")
    per: Dict[dt.date, List[str]] = {s: [] for s in sessions}
    for name, fn in (("nightly", lambda: check_nightly(client, sessions)),
                     ("swing", lambda: check_swing(read_ledger, sessions))):
        try:
            f, w, n = fn()
            fails += f
            warns += w
            for s, x in n.items():
                per[s].append(x)
        except Exception as e:
            fails.append(f"{name}: the check could not run ({type(e).__name__}: {e})")
    w = token_expiry_warning(now.date(), claude_md)
    if w:
        warns.append(w)
    notes += [f"{s}: {'; '.join(per[s])}" for s in sessions if per[s]]
    return fails, warns, notes


def summary(now: dt.datetime, sessions: Sequence[dt.date], fails: List[str], warns: List[str], notes: List[str],
            sent: str) -> str:
    lines = [f"### Workflow health {now:%Y-%m-%d %H:%M} UTC: {'FAILED' if fails else 'OK'}", "",
             f"Sessions checked: {sessions[0]} to {sessions[-1]} (the last {len(sessions)} whose deadline, the next "
             f"open, has passed).", ""]
    for title, items in (("Failures", fails), ("Warnings (no failure)", warns), ("Checked", notes)):
        if items:
            lines += [f"**{title}**", ""] + [f"- {x}" for x in items] + [""]
    return "\n".join(lines + [sent, ""])


def main() -> int:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
    from jobs.supabase_client import get_client
    now = dt.datetime.now(UTC)
    sessions = checked_sessions(now)
    gh, client = GitHub(os.environ.get("GITHUB_TOKEN")), get_client()
    with open(os.path.join(PROJECT_ROOT, "CLAUDE.md"), encoding="utf-8") as f:
        claude_md = f.read()
    fails, warns, notes = run_checks(gh, client, now, sessions, crons(), ledger_reader(), claude_md)
    text = summary(now, sessions, fails, warns, notes, "")
    sent = notify(text, bool(fails)) if (fails or warns) else "No failures or warnings: no message sent."
    text = summary(now, sessions, fails, warns, notes, sent)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
