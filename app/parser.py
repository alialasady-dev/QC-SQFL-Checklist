"""Excel parser for QC SWFL (Standard Work For Leaders) workbook."""
import openpyxl
from typing import Any

DAYS = ["SAT", "SUN", "MON", "TUE", "WED", "THU", "FRI"]
MONTHS = ["Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan"]
QUARTERS = ["Q1", "Q2", "Q3", "Q4"]

SECTION_HEADERS = {"Pre Shift", "In Shift", "End of Shift", "Weekly Tasks"}

# Column indices (0-based)
COL_TASK = 1        # B
COL_INTERFACE = 2   # C
COL_AWI = 3         # D
COL_SAT = 4         # E - start of daily day columns
COL_MONTHLY = 12    # M - start of monthly tasks
COL_MONTH_START = 13  # N - start of month checkboxes


def _bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().upper() in ("TRUE", "YES", "X", "1")
    return bool(val) if val is not None else False


def _cell_url(cell) -> str:
    """Extract hyperlink URL from an openpyxl cell, or empty string."""
    if cell.hyperlink:
        target = cell.hyperlink.target or ""
        # Skip local file:// links — they won’t work in a browser for other users
        if target.startswith("file://") or target.startswith("file:///"):
            return ""
        return target.strip()
    return ""


def _is_section_header(row_vals: list) -> str | None:
    """Return section name if this row is a section header, else None."""
    task_val = row_vals[COL_TASK] if len(row_vals) > COL_TASK else None
    if task_val and isinstance(task_val, str):
        name = task_val.strip()
        if name in SECTION_HEADERS:
            return name
    return None


def _parse_task_row(row_vals: list, row_cells: list) -> dict | None:
    """Parse a task row into a task dict (with hyperlink URLs)."""
    if len(row_vals) <= COL_TASK:
        return None
    task_name = row_vals[COL_TASK]
    if not task_name or not isinstance(task_name, str) or not task_name.strip():
        return None
    if task_name.strip() in SECTION_HEADERS:
        return None

    def _txt(col: int) -> str:
        if len(row_vals) <= col or not row_vals[col]:
            return ""
        v = str(row_vals[col]).strip()
        return "" if v in ("-", "None") else v

    def _url(col: int) -> str:
        if len(row_cells) <= col:
            return ""
        return _cell_url(row_cells[col])

    interface     = _txt(COL_INTERFACE)
    interface_url = _url(COL_INTERFACE)
    awi           = _txt(COL_AWI)
    awi_url       = _url(COL_AWI)

    # Some task names themselves carry a hyperlink (e.g. Validate Thermometer...)
    task_url = _url(COL_TASK)

    days: dict[str, bool] = {}
    for i, day in enumerate(DAYS):
        col_idx = COL_SAT + i
        days[day] = _bool(row_vals[col_idx]) if len(row_vals) > col_idx else False

    return {
        "name":          task_name.strip(),
        "interface":     interface,
        "interface_url": interface_url,
        "awi":           awi,
        "awi_url":       awi_url,
        "task_url":      task_url,
        "days":          days,
        "applies_all_days": all(days.values()),
    }


def _parse_monthly_task(row_vals: list) -> dict | None:
    """Parse a monthly task from col M area."""
    if len(row_vals) <= COL_MONTHLY:
        return None
    name = row_vals[COL_MONTHLY]
    if not name or not isinstance(name, str) or not name.strip():
        return None
    skip = {"Monthly Tasks", "Month", "AOM Submission", "Task Critical To",
            "Quarterly/Annual Tasks"}
    if name.strip() in skip:
        return None

    months: dict[str, bool] = {}
    for i, month in enumerate(MONTHS):
        col_idx = COL_MONTH_START + i
        months[month] = _bool(row_vals[col_idx]) if len(row_vals) > col_idx else False

    return {
        "name":           name.strip(),
        "months":         months,
        "checked_months": [m for m, v in months.items() if v],
    }


def _parse_quarterly_task(row_vals: list, q_cols: list[int]) -> dict | None:
    """Parse a quarterly task. q_cols = list of 4 column indices for Q1–Q4."""
    if len(row_vals) <= COL_MONTHLY:
        return None
    name = row_vals[COL_MONTHLY]
    if not name or not isinstance(name, str) or not name.strip():
        return None
    quarters: dict[str, bool] = {}
    for i, q in enumerate(QUARTERS):
        col_idx = q_cols[i] if i < len(q_cols) else -1
        quarters[q] = _bool(row_vals[col_idx]) if col_idx >= 0 and len(row_vals) > col_idx else False
    return {"name": name.strip(), "quarters": quarters}


def parse_sheet(ws) -> dict:
    """Parse a single worksheet into structured data."""
    sections: dict[str, list] = {
        "Pre Shift": [],
        "In Shift": [],
        "End of Shift": [],
        "Weekly Tasks": [],
    }
    monthly_tasks: list = []
    quarterly_tasks: list = []
    week_label = ""
    current_section = "Pre Shift"
    in_quarterly = False
    q_cols: list[int] = []

    # Iterate with cell objects (not values_only) so we can read hyperlinks
    for i, row_cells in enumerate(ws.iter_rows(), start=1):
        row_vals = [cell.value for cell in row_cells]

        # Detect week label from row 2
        if i == 2 and len(row_vals) > 4 and row_vals[4]:
            week_label = str(row_vals[4]).strip()

        # Detect quarterly column positions from row 20 area
        if i == 20 and len(row_vals) > COL_MONTHLY:
            if row_vals[COL_MONTHLY] and "Quarterly" in str(row_vals[COL_MONTHLY]):
                in_quarterly = True
                for ci, val in enumerate(row_vals):
                    if val in ("Q1", "Q2", "Q3", "Q4"):
                        q_cols.append(ci)

        # Check for section headers
        section = _is_section_header(row_vals)
        if section:
            current_section = section
            if section == "In Shift":
                in_quarterly = True
            if section in ("End of Shift", "Weekly Tasks"):
                in_quarterly = False
            continue

        # Parse daily task
        task = _parse_task_row(row_vals, list(row_cells))
        if task and current_section in sections:
            sections[current_section].append(task)

        # Parse monthly / quarterly from col M
        if in_quarterly and q_cols:
            qt = _parse_quarterly_task(row_vals, q_cols)
            if qt:
                quarterly_tasks.append(qt)
        elif not in_quarterly:
            mt = _parse_monthly_task(row_vals)
            if mt:
                monthly_tasks.append(mt)

    return {
        "week_label":      week_label,
        "sections":        sections,
        "monthly_tasks":   monthly_tasks,
        "quarterly_tasks": quarterly_tasks,
    }


def load_workbook_data(path: str) -> dict:
    """Load all sheets from the workbook."""
    wb = openpyxl.load_workbook(path, data_only=True)
    result = {}
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        result[sheet_name] = parse_sheet(ws)
    return result


# Fallback URL for tasks that link to local files (e.g. safety tracker)
_QUICKBASE_URL = "https://wmtsc.quickbase.com/nav/app/bvb7izwpu/action/appoverview"


def parse_monthly_checklist(path: str) -> list[dict]:
    """Extract task name + optional hyperlink from 'Monthly Checklist' sheet.

    Returns a list of dicts: {name: str, url: str | None}
    - https:// links are kept as-is
    - file:// links are replaced with the QuickBase safety tracker URL
    """
    wb = openpyxl.load_workbook(path)
    if 'Monthly Checklist' not in wb.sheetnames:
        return []
    ws = wb['Monthly Checklist']
    tasks = []
    for row in ws.iter_rows(min_row=3):
        cell = row[0]
        val  = cell.value
        if val and str(val).strip():
            url = None
            if cell.hyperlink:
                target = cell.hyperlink.target or ''
                if target.startswith('https://') or target.startswith('http://'):
                    url = target
                elif target.startswith('file://'):
                    # local file — swap in the QuickBase URL
                    url = _QUICKBASE_URL
            tasks.append({"name": str(val).strip(), "url": url})
    return tasks
