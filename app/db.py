"""SQLite persistence layer for QC SWFL checklist completions."""
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "swfl.db"


def init_db() -> None:
    """Create tables if they don't exist yet."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _conn() as cx:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS completions (
                wm_week   INTEGER NOT NULL,
                shift     TEXT    NOT NULL,
                sheet     TEXT    NOT NULL,
                day       TEXT    NOT NULL,
                task_name TEXT    NOT NULL,
                checked   INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT   NOT NULL,
                PRIMARY KEY (wm_week, shift, sheet, day, task_name)
            )
        """)
        cx.execute("""
            CREATE INDEX IF NOT EXISTS idx_session
            ON completions (wm_week, shift, sheet, day)
        """)
        # Recreate monthly table if schema is outdated (shift missing from PK)
        schema = cx.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='monthly_task_completions'"
        ).fetchone()
        needs_recreate = (
            schema is None or
            'shift' not in (schema[0] or '') or
            'PRIMARY KEY (year, month, shift' not in (schema[0] or '')
        )
        if needs_recreate:
            cx.execute("DROP TABLE IF EXISTS monthly_task_completions")
        cx.execute("""
            CREATE TABLE IF NOT EXISTS monthly_task_completions (
                year       INTEGER NOT NULL,
                month      INTEGER NOT NULL,
                shift      TEXT    NOT NULL DEFAULT 'S1',
                task_name  TEXT    NOT NULL,
                checked    INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT    NOT NULL,
                PRIMARY KEY (year, month, shift, task_name)
            )
        """)


@contextmanager
def _conn():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Write helpers
# ---------------------------------------------------------------------------

def set_task(wm_week: int, shift: str, sheet: str,
             day: str, task_name: str, checked: bool) -> None:
    """Upsert a single task completion."""
    now = datetime.now().isoformat(timespec="seconds")
    with _conn() as cx:
        cx.execute("""
            INSERT INTO completions (wm_week, shift, sheet, day, task_name, checked, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (wm_week, shift, sheet, day, task_name)
            DO UPDATE SET checked=excluded.checked, updated_at=excluded.updated_at
        """, (wm_week, shift, sheet, day, task_name, int(checked), now))


def reset_session(wm_week: int, shift: str, sheet: str, day: str) -> None:
    """Clear all task completions for one session."""
    with _conn() as cx:
        cx.execute("""
            DELETE FROM completions
            WHERE wm_week=? AND shift=? AND sheet=? AND day=?
        """, (wm_week, shift, sheet, day))


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------

def _fmt_time(iso: str) -> str:
    """Convert ISO timestamp to '9:05 AM' (Windows-safe, no %-I)."""
    try:
        dt = datetime.fromisoformat(iso)
        h  = dt.hour % 12 or 12
        m  = dt.strftime("%M")
        ap = "AM" if dt.hour < 12 else "PM"
        return f"{h}:{m} {ap}"
    except Exception:
        return ""


def get_state(wm_week: int, shift: str, sheet: str, day: str) -> dict[str, bool]:
    """Return {task_name: bool} for the given session."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT task_name, checked FROM completions
            WHERE wm_week=? AND shift=? AND sheet=? AND day=?
        """, (wm_week, shift, sheet, day)).fetchall()
    return {r["task_name"]: bool(r["checked"]) for r in rows}


def get_state_with_times(wm_week: int, shift: str,
                         sheet: str, day: str) -> dict[str, dict]:
    """Return {task_name: {checked, time}} — used for checklist timestamps."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT task_name, checked, updated_at FROM completions
            WHERE wm_week=? AND shift=? AND sheet=? AND day=?
        """, (wm_week, shift, sheet, day)).fetchall()
    return {
        r["task_name"]: {
            "checked": bool(r["checked"]),
            "time":    _fmt_time(r["updated_at"]) if r["checked"] else "",
        }
        for r in rows
    }


def get_weekly_state(wm_week: int, shift: str,
                     sheet: str, days: list[str]) -> dict[str, dict]:
    """Return {day: {task_name: {checked, time}}} for all shift days."""
    result: dict[str, dict] = {d: {} for d in days}
    with _conn() as cx:
        for day in days:
            rows = cx.execute("""
                SELECT task_name, checked, updated_at FROM completions
                WHERE wm_week=? AND shift=? AND sheet=? AND day=?
            """, (wm_week, shift, sheet, day)).fetchall()
            for r in rows:
                result[day][r["task_name"]] = {
                    "checked": bool(r["checked"]),
                    "time":    _fmt_time(r["updated_at"]) if r["checked"] else "",
                }
    return result


def get_history(limit: int = 200) -> list[dict]:
    """Return distinct sessions ordered by most recent first."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT
                wm_week, shift, sheet, day,
                SUM(checked)  AS done,
                COUNT(*)      AS total,
                MAX(updated_at) AS last_updated
            FROM completions
            GROUP BY wm_week, shift, sheet, day
            HAVING done > 0
            ORDER BY last_updated DESC
            LIMIT ?
        """, (limit,)).fetchall()
    return [
        {
            "wm_week":      r["wm_week"],
            "shift":        r["shift"],
            "sheet":        r["sheet"],
            "day":          r["day"],
            "done":         r["done"],
            "total":        r["total"],
            "pct":          int(r["done"] / r["total"] * 100) if r["total"] else 0,
            "last_updated": r["last_updated"],
        }
        for r in rows
    ]


def get_session_detail(wm_week: int, shift: str,
                       sheet: str, day: str) -> list[dict]:
    """Return all tasks for a specific session (for history detail view)."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT task_name, checked, updated_at FROM completions
            WHERE wm_week=? AND shift=? AND sheet=? AND day=?
            ORDER BY task_name
        """, (wm_week, shift, sheet, day)).fetchall()
    return [{"task_name": r["task_name"], "checked": bool(r["checked"]),
             "updated_at": r["updated_at"]} for r in rows]


def get_weeks_summary() -> list[dict]:
    """High-level per-week summary for the history page."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT
                wm_week, shift,
                SUM(checked)  AS done,
                COUNT(*)      AS recorded,
                MAX(updated_at) AS last_updated
            FROM completions
            GROUP BY wm_week, shift
            ORDER BY wm_week DESC, shift
        """).fetchall()
    return [dict(r) for r in rows]


def get_monthly_task_state(year: int, month: int,
                           shift: str = 'S1') -> dict[str, dict]:
    """Return {task_name: {checked, updated_at}} for the given month+shift."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT task_name, checked, updated_at
            FROM monthly_task_completions
            WHERE year=? AND month=? AND shift=?
        """, (year, month, shift)).fetchall()
    return {
        r["task_name"]: {
            "checked":    bool(r["checked"]),
            "updated_at": r["updated_at"],
        }
        for r in rows
    }


def set_monthly_task(year: int, month: int, shift: str,
                     task_name: str, checked: bool) -> str:
    """Upsert a monthly task completion. Returns the updated_at timestamp."""
    now = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
    with _conn() as cx:
        cx.execute("""
            INSERT INTO monthly_task_completions
                (year, month, shift, task_name, checked, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(year, month, shift, task_name)
            DO UPDATE SET checked=excluded.checked,
                          updated_at=excluded.updated_at
        """, (year, month, shift, task_name, int(checked), now))
    return now
    return now


def get_months_available() -> list[dict]:
    """Return distinct year/month combos that have data, newest first."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT DISTINCT
                CAST(strftime('%Y', updated_at) AS INTEGER) AS yr,
                CAST(strftime('%m', updated_at) AS INTEGER) AS mo
            FROM completions
            WHERE checked = 1
            ORDER BY yr DESC, mo DESC
        """).fetchall()
    return [{"year": r["yr"], "month": r["mo"]} for r in rows]


def get_monthly_sessions(year: int, month: int,
                         shift: str | None = None) -> list[dict]:
    """All sessions that had at least one completion in the given calendar month."""
    prefix = f"{year:04d}-{month:02d}"
    with _conn() as cx:
        rows = cx.execute("""
            SELECT
                wm_week, shift, sheet, day,
                SUM(checked)          AS done,
                COUNT(*)              AS recorded,
                MAX(updated_at)       AS last_updated
            FROM completions
            WHERE updated_at LIKE ? || '%'
              AND (? IS NULL OR shift = ?)
            GROUP BY wm_week, shift, sheet, day
            HAVING done > 0
            ORDER BY wm_week, shift, day
        """, (prefix, shift, shift)).fetchall()
    return [dict(r) for r in rows]


def get_monthly_task_freq(year: int, month: int,
                          shift: str | None = None) -> list[dict]:
    """How many sessions each task was completed in during the month."""
    prefix = f"{year:04d}-{month:02d}"
    with _conn() as cx:
        rows = cx.execute("""
            SELECT
                task_name,
                COUNT(DISTINCT wm_week||'|'||shift||'|'||day) AS sessions_done,
                COUNT(DISTINCT
                    CASE WHEN checked=0 THEN wm_week||'|'||shift||'|'||day END
                ) AS sessions_missed
            FROM completions
            WHERE updated_at LIKE ? || '%'
              AND (? IS NULL OR shift = ?)
            GROUP BY task_name
            ORDER BY sessions_done DESC, task_name
        """, (prefix, shift, shift)).fetchall()
    return [dict(r) for r in rows]


def get_weekly_trend(year: int, month: int,
                     shift: str | None = None) -> list[dict]:
    """Per WM-week totals for bar chart data."""
    prefix = f"{year:04d}-{month:02d}"
    with _conn() as cx:
        rows = cx.execute("""
            SELECT
                wm_week, shift,
                SUM(checked) AS done,
                COUNT(*)     AS recorded
            FROM completions
            WHERE updated_at LIKE ? || '%'
              AND (? IS NULL OR shift = ?)
            GROUP BY wm_week, shift
            ORDER BY wm_week, shift
        """, (prefix, shift, shift)).fetchall()
    return [dict(r) for r in rows]

    """Aggregate by week+shift for the sidebar history tree."""
    with _conn() as cx:
        rows = cx.execute("""
            SELECT
                wm_week, shift,
                COUNT(DISTINCT sheet||'|'||day) AS sessions,
                SUM(checked)  AS total_done,
                MAX(updated_at) AS last_updated
            FROM completions
            GROUP BY wm_week, shift
            ORDER BY wm_week DESC, shift
        """).fetchall()
    return [dict(r) for r in rows]
