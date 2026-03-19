"""Build a styled weekly HTML email that mirrors the dashboard UI."""
from datetime import datetime

# WM brand colours (inline-safe for email clients)
_BLUE    = "#0053e2"
_SPARK   = "#ffc220"
_GREEN   = "#2a8703"
_RED     = "#ea1100"
_GRAY_BG = "#f3f4f6"
_GRAY_TX = "#6b7280"
_WHITE   = "#ffffff"

# Section emoji map
_SECTION_ICON = {
    "Pre Shift":     "\u2600\ufe0f",   # ☀️
    "In Shift":      "\u26a1",          # ⚡
    "End of Shift":  "\U0001f319",      # 🌙
    "Weekly Tasks":  "\U0001f4c5",      # 📅
}


def _cell(content: str, bg: str = _WHITE,
          align: str = "left", pad: str = "8px 12px",
          extra: str = "") -> str:
    return (
        f'<td bgcolor="{bg}" style="padding:{pad};vertical-align:middle;'
        f'text-align:{align};{extra}">{content}</td>'
    )


def _progress_pct(total_done: int, total_tasks: int) -> int:
    return int(total_done / total_tasks * 100) if total_tasks else 0


def _header_html(wm_week: int, shift: str, sheet: str,
                 date_str: str, days: list[str]) -> str:
    day_range = f"{days[0]} – {days[-1]}" if len(days) > 1 else days[0]
    return f"""
<table width="100%" cellpadding="0" cellspacing="0" style="border-radius:12px 12px 0 0;overflow:hidden;">
  <tr>
    <td bgcolor="{_BLUE}" style="padding:20px 24px;">
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td>
            <div style="display:inline-block;background:{_SPARK};border-radius:50%;
                        width:36px;height:36px;text-align:center;line-height:36px;
                        font-size:18px;vertical-align:middle;margin-right:12px;">&#9733;</div>
            <span style="color:{_WHITE};font-size:20px;font-weight:bold;
                         font-family:Arial,sans-serif;vertical-align:middle;">
              QC SWFL Checklist
            </span>
          </td>
          <td align="right" style="color:{_SPARK};font-size:13px;
                                    font-family:Arial,sans-serif;">
            {date_str}
          </td>
        </tr>
        <tr><td colspan="2" style="padding-top:10px;">
          <table cellpadding="0" cellspacing="0">
            <tr>
              <td style="background:{_SPARK};color:{_BLUE};font-weight:bold;
                          font-size:13px;padding:4px 10px;border-radius:20px;
                          font-family:Arial,sans-serif;">WK{wm_week}</td>
              <td width="8"></td>
              <td style="background:rgba(255,255,255,0.2);color:{_WHITE};
                          font-weight:bold;font-size:13px;padding:4px 10px;
                          border-radius:20px;font-family:Arial,sans-serif;">{shift}</td>
              <td width="8"></td>
              <td style="color:#93c5fd;font-size:12px;font-family:Arial,sans-serif;
                          padding:4px 8px;">{sheet.strip()}</td>
              <td width="8"></td>
              <td style="color:#93c5fd;font-size:12px;font-family:Arial,sans-serif;
                          padding:4px 8px;">Days: {day_range}</td>
            </tr>
          </table>
        </td></tr>
      </table>
    </td>
  </tr>
</table>"""


def _progress_html(done: int, total: int) -> str:
    pct   = _progress_pct(done, total)
    color = _GREEN if pct == 100 else _BLUE
    bar_w = max(pct, 2)  # minimum visible width
    badge = ' &#10003; COMPLETE!' if pct == 100 else ''
    return f"""
<table width="100%" cellpadding="0" cellspacing="0"
  style="margin:0;background:{_WHITE};border:1px solid #e5e7eb;border-top:none;">
  <tr>
    <td style="padding:16px 24px;">
      <table width="100%" cellpadding="0" cellspacing="0">
        <tr>
          <td style="font-family:Arial,sans-serif;font-size:13px;
                     font-weight:bold;color:#374151;">
            &#128202; Overall Progress
          </td>
          <td align="right" style="font-family:Arial,sans-serif;font-size:14px;
                                    font-weight:bold;color:{color};">
            {done}/{total} tasks &nbsp;({pct}%){badge}
          </td>
        </tr>
        <tr><td colspan="2" style="padding-top:8px;">
          <table width="100%" cellpadding="0" cellspacing="0"
            style="background:#e5e7eb;border-radius:6px;height:10px;">
            <tr>
              <td width="{bar_w}%" bgcolor="{color}"
                style="border-radius:6px;height:10px;"></td>
              <td></td>
            </tr>
          </table>
        </td></tr>
      </table>
    </td>
  </tr>
</table>"""


def _section_html(section_name: str, tasks: list[dict],
                  days: list[str], weekly_state: dict) -> str:
    icon  = _SECTION_ICON.get(section_name, "&#128205;")
    rows  = ""
    done_count = 0
    total_count = len(tasks) * len(days)

    # Alternating row colours for readability
    for i, task in enumerate(tasks):
        row_bg = "#f9fafb" if i % 2 == 0 else _WHITE
        day_cells = ""
        for day in days:
            tstate = weekly_state.get(day, {}).get(task["name"], {})
            if tstate.get("checked"):
                done_count += 1
                ts    = tstate.get("time", "")
                inner = (
                    f'<div style="color:{_GREEN};font-size:14px;font-weight:bold;">&#10003;</div>'
                    f'<div style="color:{_GREEN};font-size:10px;">{ts}</div>'
                )
                day_cells += (
                    f'<td bgcolor="#f0faf0" style="padding:6px 8px;text-align:center;'
                    f'border-left:1px solid #e5e7eb;border-bottom:1px solid #f0f0f0;">'
                    f'{inner}</td>'
                )
            else:
                day_cells += (
                    f'<td bgcolor="{row_bg}" style="padding:6px 8px;text-align:center;'
                    f'border-left:1px solid #e5e7eb;border-bottom:1px solid #f0f0f0;'
                    f'color:#d1d5db;font-size:13px;">&#8212;</td>'
                )
        rows += (
            f'<tr>'
            f'<td bgcolor="{row_bg}" style="padding:7px 12px;font-family:Arial,sans-serif;'
            f'font-size:12px;color:#374151;border-bottom:1px solid #f0f0f0;">'
            f'{task["name"]}</td>'
            f'{day_cells}</tr>'
        )

    # Day header row
    day_headers = "".join(
        f'<th style="padding:6px 10px;text-align:center;font-family:Arial,sans-serif;'
        f'font-size:11px;font-weight:bold;color:{_WHITE};border-left:1px solid rgba(255,255,255,0.2);'
        f'min-width:60px;">{d}</th>'
        for d in days
    )
    sec_pct  = int(done_count / total_count * 100) if total_count else 0
    sec_clr  = _GREEN if sec_pct == 100 else _SPARK

    return f"""
<table width="100%" cellpadding="0" cellspacing="0"
  style="margin-top:12px;border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;">
  <tr>
    <th align="left" bgcolor="{_BLUE}"
      style="padding:10px 14px;font-family:Arial,sans-serif;font-size:13px;
             font-weight:bold;color:{_WHITE};">
      {icon} {section_name}
    </th>
    {day_headers}
    <th bgcolor="{_BLUE}" align="right"
      style="padding:10px 12px;font-family:Arial,sans-serif;font-size:11px;
             color:{sec_clr};white-space:nowrap;">
      {done_count}/{len(tasks) * len(days)} ({sec_pct}%)
    </th>
  </tr>
  {rows}
</table>"""


def build_weekly_html(
    wm_week: int,
    shift: str,
    sheet: str,
    days: list[str],
    tasks_by_section: dict,
    weekly_state: dict,
) -> tuple[str, str]:
    """Return (html_email_str, subject_str)."""
    date_str    = datetime.now().strftime("%B %d, %Y")
    date_short  = datetime.now().strftime("%m/%d/%Y")

    # Compute overall totals
    all_tasks  = [t for tasks in tasks_by_section.values() for t in tasks]
    total      = len(all_tasks) * len(days)
    total_done = sum(
        1 for t in all_tasks for d in days
        if weekly_state.get(d, {}).get(t["name"], {}).get("checked")
    )

    sections_html = "".join(
        _section_html(sec, tasks, days, weekly_state)
        for sec, tasks in tasks_by_section.items()
        if tasks
    )

    pct     = _progress_pct(total_done, total)
    subject = (
        f"QC SWFL \u2013 WK{wm_week} {shift} | {sheet.strip()} | "
        f"{date_short} | {total_done}/{total} Complete ({pct}%)"
    )

    html = f"""
<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:{_GRAY_BG};font-family:Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" bgcolor="{_GRAY_BG}">
  <tr><td align="center" style="padding:20px 10px;">
    <table width="640" cellpadding="0" cellspacing="0"
      style="max-width:640px;width:100%;">

      <tr><td>{_header_html(wm_week, shift, sheet, date_str, days)}</td></tr>
      <tr><td>{_progress_html(total_done, total)}</td></tr>

      <tr><td style="padding:0 0 8px;">
        {sections_html}
      </td></tr>

      <!-- Footer -->
      <tr><td style="padding:16px 0;text-align:center;color:{_GRAY_TX};
                      font-size:11px;font-family:Arial,sans-serif;">
        QC SWFL Automated Checklist &mdash; WK{wm_week} {shift} &mdash; {date_str}<br>
        Generated by QC SWFL Web App
      </td></tr>

    </table>
  </td></tr>
</table>
</body></html>"""

    return html, subject
