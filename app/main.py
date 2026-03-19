"""FastAPI main application for QC SWFL Interactive Checklist."""
import subprocess
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .db import (
    init_db, get_state, get_state_with_times, get_weekly_state,
    set_task, reset_session,
    get_history, get_session_detail, get_weeks_summary,
    get_months_available, get_monthly_sessions, get_monthly_task_freq,
    get_weekly_trend, get_monthly_task_state, set_monthly_task,
)
from .email_builder import build_weekly_html
from .parser import load_workbook_data, parse_monthly_checklist

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------
APP_DIR  = Path(__file__).parent
ROOT_DIR = APP_DIR.parent

EXCEL_SRC = (
    Path.home()
    / "OneDrive - Walmart Inc"
    / "Documents"
    / "QC SWFL - Copy test.xlsx"
)

DISPLAY_DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
SHIFTS       = ["S1", "S2", "S4", "S5"]

_QB = "https://wmtsc.quickbase.com/nav/app/bvb7izwpu/action/appoverview"
MONTHLY_TASKS = [
    {"name": "AOM Submission",                                         "url": None},
    {"name": "Banana Room Audit",                                       "url": None},
    {"name": "1:1 with Associates",                                     "url": None},
    {"name": "DC Review",                                               "url": None},
    {"name": "Validate Tool Box Audit Is Complete",                     "url": None},
    {"name": "One P1 Hazard Identification or Elimination per Month",   "url": _QB},
    {"name": "One Group Safety Activity per Month",                     "url": _QB},
    {"name": "One Safety Training Activity per Month",                  "url": _QB},
]

# Days each shift works — drives day filtering and weekly email
SHIFT_DAYS: dict[str, list[str]] = {
    "S1": ["TUE", "WED", "THU", "FRI"],
    "S2": ["TUE", "WED", "THU", "FRI"],
    "S4": ["SAT", "SUN", "MON"],
    "S5": ["SAT", "SUN", "MON"],
}

_TODAY_ABBR = {"SUN": "SUN", "MON": "MON", "TUE": "TUE",
               "WED": "WED", "THU": "THU", "FRI": "FRI", "SAT": "SAT"}

# WM FY2026 started Saturday Jan 31, 2026  (week 1 = Jan 31 – Feb 6)
_FY_START = date(2026, 1, 31)


def current_wm_week() -> int:
    """Return the current Walmart fiscal week number (1-based)."""
    today = date.today()
    delta = (today - _FY_START).days
    if delta < 0:
        return 1
    return (delta // 7) + 1


# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------
app = FastAPI(title="QC SWFL Checklist")
app.mount("/static", StaticFiles(directory=str(ROOT_DIR / "static")), name="static")


# ── WCNP health probes (required for Kubernetes deployment) ──────────────────
@app.get("/health", include_in_schema=False)
async def health():
    return {"status": "ok"}


@app.get("/ready", include_in_schema=False)
async def ready():
    """Readiness check — verify the DB is reachable."""
    try:
        from .db import DB_PATH
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        return {"status": "ready"}
    except Exception as exc:  # noqa: BLE001
        from fastapi import HTTPException
        raise HTTPException(status_code=503, detail=str(exc))
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))

_workbook_data: dict = {}


@app.on_event("startup")
async def startup():
    init_db()
    get_workbook()  # warm up the cache


# ---------------------------------------------------------------------------
# Excel helpers
# ---------------------------------------------------------------------------

def _ps_copy(src: Path, dst: Path) -> bool:
    cmd = ["powershell", "-Command",
           f"Copy-Item -Path '{src}' -Destination '{dst}' -Force"]
    return subprocess.run(cmd, capture_output=True, timeout=15).returncode == 0


def _load_excel() -> dict:
    try:
        return load_workbook_data(str(EXCEL_SRC))
    except PermissionError:
        pass
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        if _ps_copy(EXCEL_SRC, tmp_path):
            return load_workbook_data(str(tmp_path))
    finally:
        tmp_path.unlink(missing_ok=True)
    raise RuntimeError("Cannot read Excel file.")


def get_workbook() -> dict:
    global _workbook_data
    if not _workbook_data:
        _workbook_data = _load_excel()
    return _workbook_data


def find_sheet(wb: dict, name: str) -> dict | None:
    """Tolerant sheet lookup — exact then whitespace-stripped."""
    if name in wb:
        return wb[name]
    stripped = name.strip()
    for key in wb:
        if key.strip() == stripped:
            return wb[key]
    return None


def get_all_tasks(sheet_data: dict) -> dict[str, list]:
    return {s: t for s, t in sheet_data["sections"].items() if t}


def compute_progress(tasks_by_section: dict, state: dict) -> dict:
    all_tasks = [t for tasks in tasks_by_section.values() for t in tasks]
    total = len(all_tasks)
    done  = sum(1 for t in all_tasks if state.get(t["name"], False))
    pct   = int(done / total * 100) if total else 0
    return {"total": total, "done": done, "pct": pct}


def _base_ctx(request: Request, **extra) -> dict:
    """Common template context."""
    return {
        "request":    request,
        "today":      datetime.now().strftime("%B %d, %Y"),
        "wm_week":    current_wm_week(),
        **extra,
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    wb          = get_workbook()
    sheets      = list(wb.keys())
    today_abbr  = datetime.now().strftime("%a").upper()[:3]
    selected_day    = _TODAY_ABBR.get(today_abbr, "MON")
    selected_sheet  = sheets[0] if sheets else ""
    selected_shift  = "S1"
    wm_week         = current_wm_week()
    return templates.TemplateResponse("index.html", _base_ctx(
        request,
        active_page="checklist",
        sheets=sheets,
        days=DISPLAY_DAYS,
        shifts=SHIFTS,
        shift_days=SHIFT_DAYS,
        selected_sheet=selected_sheet,
        selected_day=selected_day,
        selected_shift=selected_shift,
        wm_week=wm_week,
    ))


@app.get("/checklist", response_class=HTMLResponse)
async def get_checklist(
    request: Request,
    sheet: str,
    day: str,
    wm_week: int = 0,
    shift: str = "S1",
):
    if wm_week <= 0:
        wm_week = current_wm_week()
    wb = get_workbook()
    sheet_data = find_sheet(wb, sheet)
    if sheet_data is None:
        return HTMLResponse("<p class='p-4 text-red-600'>Sheet not found.</p>",
                            status_code=404)
    tasks_by_section = get_all_tasks(sheet_data)
    state_times = get_state_with_times(wm_week, shift, sheet.strip(), day)
    state       = {k: v["checked"] for k, v in state_times.items()}
    timestamps  = {k: v["time"]    for k, v in state_times.items()}
    progress    = compute_progress(tasks_by_section, state)
    return templates.TemplateResponse("checklist.html", {
        "request":          request,
        "sheet":            sheet,
        "day":              day,
        "wm_week":          wm_week,
        "shift":            shift,
        "week_label":       sheet_data.get("week_label", ""),
        "tasks_by_section": tasks_by_section,
        "state":            state,
        "timestamps":       timestamps,
        "progress":         progress,
        "monthly_tasks":    sheet_data.get("monthly_tasks", []),
    })


@app.post("/toggle", response_class=HTMLResponse)
async def toggle_task(
    request: Request,
    sheet:     Annotated[str, Form()],
    day:       Annotated[str, Form()],
    task_name: Annotated[str, Form()],
    wm_week:   Annotated[int, Form()] = 0,
    shift:     Annotated[str, Form()] = "S1",
    checked:   Annotated[str, Form()] = "false",
):
    if wm_week <= 0:
        wm_week = current_wm_week()
    is_checked = checked.lower() == "true"
    set_task(wm_week, shift, sheet.strip(), day, task_name, is_checked)

    state    = get_state(wm_week, shift, sheet.strip(), day)
    wb       = get_workbook()
    sd       = find_sheet(wb, sheet)
    tasks    = get_all_tasks(sd) if sd else {}
    progress = compute_progress(tasks, state)
    return templates.TemplateResponse(
        "progress_bar.html", {"request": request, "progress": progress}
    )


@app.post("/reset", response_class=HTMLResponse)
async def reset_checklist(
    request:  Request,
    sheet:    Annotated[str, Form()],
    day:      Annotated[str, Form()],
    wm_week:  Annotated[int, Form()] = 0,
    shift:    Annotated[str, Form()] = "S1",
):
    if wm_week <= 0:
        wm_week = current_wm_week()
    reset_session(wm_week, shift, sheet.strip(), day)
    wb = get_workbook()
    sheet_data = find_sheet(wb, sheet)
    if sheet_data is None:
        return HTMLResponse("<p class='p-4 text-red-600'>Sheet not found.</p>",
                            status_code=404)
    tasks_by_section = get_all_tasks(sheet_data)
    state      = {}
    timestamps = {}
    progress   = compute_progress(tasks_by_section, state)
    return templates.TemplateResponse("checklist.html", {
        "request":          request,
        "sheet":            sheet,
        "day":              day,
        "wm_week":          wm_week,
        "shift":            shift,
        "week_label":       sheet_data.get("week_label", ""),
        "tasks_by_section": tasks_by_section,
        "state":            state,
        "timestamps":       timestamps,
        "progress":         progress,
        "monthly_tasks":    sheet_data.get("monthly_tasks", []),
    })


@app.post("/reload", response_class=HTMLResponse)
async def reload_workbook(request: Request):
    global _workbook_data
    _workbook_data = {}
    try:
        get_workbook()
        msg, ok = "Excel reloaded successfully!", True
    except Exception as exc:
        msg, ok = f"Reload failed: {exc}", False

    wb     = get_workbook() if ok else {}
    sheets = list(wb.keys())
    wm_week = current_wm_week()
    return templates.TemplateResponse("index.html", _base_ctx(
        request,
        sheets=sheets,
        days=DISPLAY_DAYS,
        shifts=SHIFTS,
        shift_days=SHIFT_DAYS,
        selected_sheet=sheets[0] if sheets else "",
        selected_day=_TODAY_ABBR.get(
            datetime.now().strftime("%a").upper()[:3], "MON"),
        selected_shift="S1",
        wm_week=wm_week,
        flash=msg,
        flash_ok=ok,
    ))


@app.get("/history", response_class=HTMLResponse)
async def history_page(request: Request):
    weeks_summary = get_weeks_summary()
    history       = get_history(limit=300)
    return templates.TemplateResponse("history.html", _base_ctx(
        request,
        weeks_summary=weeks_summary,
        history=history,
        shifts=SHIFTS,
        active_page="history",
    ))


@app.get("/monthly", response_class=HTMLResponse)
async def monthly_checklist(
    request: Request,
    year:  int | None = None,
    month: int | None = None,
    shift: str        = "S1",
):
    import calendar as _cal
    now   = datetime.now()
    year  = year  or now.year
    month = month or now.month
    shift = shift if shift in SHIFTS else "S1"

    # Load tasks straight from the Excel Monthly Checklist sheet
    excel_path    = str(EXCEL_SRC)
    monthly_tasks = parse_monthly_checklist(excel_path) or MONTHLY_TASKS
    state         = get_monthly_task_state(year, month, shift)

    done_count  = sum(1 for v in state.values() if v["checked"])
    total_count = len(monthly_tasks)
    done_pct    = int(done_count / total_count * 100) if total_count else 0
    # Build month options for selector (last 6 + next 2 months)
    month_options = []
    for delta in range(-5, 3):
        import datetime as _dt
        d = (now.replace(day=1) + _dt.timedelta(days=32 * delta)).replace(day=1)
        month_options.append({"year": d.year, "month": d.month,
                               "label": d.strftime("%B %Y")})
    month_options.sort(key=lambda x: (x["year"], x["month"]))

    return templates.TemplateResponse("monthly.html", _base_ctx(
        request,
        active_page="monthly",
        year=year, month=month,
        month_name=_cal.month_name[month],
        shift=shift,
        shifts=SHIFTS,
        monthly_tasks=monthly_tasks,
        monthly_task_state=state,
        done_count=done_count,
        total_count=total_count,
        done_pct=done_pct,
        month_options=month_options,
    ))


@app.post("/monthly/toggle-task", response_class=HTMLResponse)
async def toggle_monthly_task(
    request:   Request,
    year:      int = Form(...),
    month:     int = Form(...),
    shift:     str = Form("S1"),
    task_name: str = Form(...),
    checked:   str = Form("false"),   # receive as string to avoid FastAPI bool quirks
):
    is_checked = checked.lower() in ("true", "1", "yes", "on")
    updated_at = set_monthly_task(year, month, shift, task_name, is_checked)
    # Look up url from the task list so the link button persists after toggle
    excel_path    = str(EXCEL_SRC)
    monthly_tasks = parse_monthly_checklist(excel_path) or MONTHLY_TASKS
    task_url = next((t["url"] for t in monthly_tasks if t["name"] == task_name), None)
    return templates.TemplateResponse("monthly_task_row.html", {
        "request":    request,
        "task_name":  task_name,
        "task_url":   task_url,
        "checked":    is_checked,
        "updated_at": updated_at,
        "year":       year,
        "month":      month,
        "shift":      shift,
    })


@app.get("/history/detail")
async def history_detail(wm_week: int, shift: str, sheet: str, day: str):
    wb = get_workbook()
    sd = find_sheet(wb, sheet)
    tasks_by_section = get_all_tasks(sd) if sd else {}
    state    = get_state(wm_week, shift, sheet.strip(), day)
    progress = compute_progress(tasks_by_section, state)
    return JSONResponse({
        "wm_week":  wm_week,
        "shift":    shift,
        "sheet":    sheet,
        "day":      day,
        "progress": progress,
        "sections": [
            {
                "name":  section,
                "tasks": [
                    {"name": t["name"],
                     "done": state.get(t["name"], False)}
                    for t in tasks
                ]
            }
            for section, tasks in tasks_by_section.items()
        ],
    })


@app.get("/email-weekly")
async def email_weekly(sheet: str, wm_week: int = 0, shift: str = "S1"):
    """Return a styled HTML weekly summary combining all shift days."""
    if wm_week <= 0:
        wm_week = current_wm_week()
    days = SHIFT_DAYS.get(shift, SHIFT_DAYS["S1"])
    wb   = get_workbook()
    sd   = find_sheet(wb, sheet)
    if sd is None:
        return JSONResponse({"error": "Sheet not found"}, status_code=404)
    tasks_by_section = get_all_tasks(sd)
    weekly_state     = get_weekly_state(wm_week, shift, sheet.strip(), days)
    html, subject    = build_weekly_html(
        wm_week, shift, sheet.strip(), days, tasks_by_section, weekly_state
    )
    return JSONResponse({"html": html, "subject": subject})
