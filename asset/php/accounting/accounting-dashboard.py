#!/usr/bin/env python3
"""
Trust-Admin Accounting Dashboard
Renders Trust-Main includes/meta.php, header.php, sidebar.php, and footer.php
with Accounts Receivable and Accounts Payable management.
"""

import html
import os
import sqlite3
import subprocess
from pathlib import Path

TRUST_MAIN_ROOT = Path(os.environ.get("TRUST_MAIN_ROOT", Path(__file__).resolve().parent))
INCLUDES_DIR = TRUST_MAIN_ROOT / "includes"
DB_PATH = Path(os.environ.get("ACCOUNTING_DB_PATH", TRUST_MAIN_ROOT / "accounting.db"))


def render_php_include(php_file: Path, role: str = "trustadmin") -> str:
    """Executes a PHP include file from Trust-Main/includes/ and returns its HTML output."""
    if not php_file.exists():
        return f"<!-- Missing include: {html.escape(str(php_file))} -->"

    runner_code = f"""
    $_GET['role'] = {repr(role)};
    if (session_status() === PHP_SESSION_NONE) {{
        @session_start();
    }}
    $_SESSION['role'] = {repr(role)};
    chdir({repr(str(TRUST_MAIN_ROOT))});
    require {repr(str(php_file))};
    """
    proc = subprocess.run(
        ["php", "-r", runner_code],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        err = html.escape(proc.stderr.strip())
        return f"<!-- PHP render error in {html.escape(php_file.name)}: {err} -->"
    return proc.stdout


def load_ledger_entries(db_path: Path) -> tuple[list[sqlite3.Row], int, int]:
    if not db_path.exists():
        return [], 0, 0

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_type TEXT NOT NULL CHECK(entry_type IN ('AR', 'AP')),
                counterparty_name TEXT NOT NULL,
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                paid_cents INTEGER NOT NULL DEFAULT 0 CHECK(paid_cents >= 0),
                status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN', 'PARTIAL', 'PAID')),
                access_token TEXT NOT NULL,
                account_id TEXT NOT NULL,
                legal_name TEXT NOT NULL,
                description TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        rows = conn.execute("SELECT * FROM invoices ORDER BY id DESC").fetchall()
    finally:
        conn.close()

    ar_open_cents = 0
    ap_open_cents = 0
    for row in rows:
        due = max(0, int(row["amount_cents"]) - int(row["paid_cents"]))
        if row["entry_type"] == "AR":
            ar_open_cents += due
        elif row["entry_type"] == "AP":
            ap_open_cents += due

    return rows, ar_open_cents, ap_open_cents


def format_usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def build_rows_html(rows: list[sqlite3.Row], entry_type: str) -> str:
    filtered = [r for r in rows if r["entry_type"] == entry_type]
    if not filtered:
        label = "Accounts Receivable" if entry_type == "AR" else "Accounts Payable"
        return (
            f"<tr><td colspan='6' style='padding:0.75rem;text-align:center;'>"
            f"No {html.escape(label)} entries found.</td></tr>"
        )

    out = []
    for r in filtered:
        total_cents = int(r["amount_cents"])
        paid_cents = int(r["paid_cents"])
        due_cents = max(0, total_cents - paid_cents)
        out.append(
            "<tr>"
            f"<td>#{int(r['id'])}</td>"
            f"<td>{html.escape(str(r['counterparty_name']))}</td>"
            f"<td>{html.escape(str(r['description']))}</td>"
            f"<td>{format_usd(total_cents)}</td>"
            f"<td>{format_usd(due_cents)}</td>"
            f"<td>{html.escape(str(r['status']))}</td>"
            "</tr>"
        )
    return "".join(out)


def build_dashboard_html(view: str = "ar") -> str:
    active_view = view.lower() if view.lower() in {"ar", "ap"} else "ar"
    rows, ar_open_cents, ap_open_cents = load_ledger_entries(DB_PATH)

    meta_html = render_php_include(INCLUDES_DIR / "meta.php", role="trustadmin")
    header_html = render_php_include(INCLUDES_DIR / "header.php", role="trustadmin")
    sidebar_html = render_php_include(INCLUDES_DIR / "sidebar.php", role="trustadmin")
    footer_html = render_php_include(INCLUDES_DIR / "footer.php", role="trustadmin")

    ar_table_rows = build_rows_html(rows, "AR")
    ap_table_rows = build_rows_html(rows, "AP")

    ar_display = "block" if active_view == "ar" else "none"
    ap_display = "block" if active_view == "ap" else "none"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
{meta_html}
  <title>Trust-Admin Accounting Dashboard</title>
  <style>
    .accounting-shell {{ padding: 1.25rem; }}
    .accounting-options {{ display: flex; gap: 0.75rem; margin: 1rem 0; }}
    .accounting-option-btn {{
      padding: 0.6rem 1.1rem;
      border: 1px solid #38bdf8;
      background: rgba(56, 189, 248, 0.12);
      color: inherit;
      font-weight: 600;
      cursor: pointer;
      border-radius: 4px;
    }}
    .accounting-option-btn.active {{
      background: #38bdf8;
      color: #0f172a;
    }}
    .accounting-totals {{ display: flex; gap: 1.5rem; margin-bottom: 1rem; font-family: monospace; }}
    .ledger-table {{ width: 100%; border-collapse: collapse; margin-top: 0.5rem; }}
    .ledger-table th, .ledger-table td {{
      border: 1px solid rgba(148, 163, 184, 0.25);
      padding: 0.5rem 0.65rem;
      text-align: left;
    }}
  </style>
</head>
<body>
{header_html}
  <div class="app-layout">
{sidebar_html}
    <main class="main-content accounting-shell">
      <h1>Trust-Admin Accounting Dashboard</h1>
      <p>Software administration ledger for Plaid-processed receivables and payables.</p>

      <div class="accounting-totals">
        <div><strong>Accounts Receivable Open:</strong> {format_usd(ar_open_cents)}</div>
        <div><strong>Accounts Payable Open:</strong> {format_usd(ap_open_cents)}</div>
      </div>

      <div class="accounting-options" role="tablist" aria-label="Accounting Options">
        <button type="button"
                id="btn-ar"
                class="accounting-option-btn {'active' if active_view == 'ar' else ''}"
                onclick="switchAccountingOption('ar')">
          Accounts Receivable
        </button>
        <button type="button"
                id="btn-ap"
                class="accounting-option-btn {'active' if active_view == 'ap' else ''}"
                onclick="switchAccountingOption('ap')">
          Accounts Payable
        </button>
      </div>

      <section id="panel-ar" style="display: {ar_display};">
        <h2>Accounts Receivable</h2>
        <table class="ledger-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Counterparty</th>
              <th>Description</th>
              <th>Total</th>
              <th>Balance Due</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {ar_table_rows}
          </tbody>
        </table>
      </section>

      <section id="panel-ap" style="display: {ap_display};">
        <h2>Accounts Payable</h2>
        <table class="ledger-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Counterparty</th>
              <th>Description</th>
              <th>Total</th>
              <th>Balance Due</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {ap_table_rows}
          </tbody>
        </table>
      </section>
    </main>
  </div>
{footer_html}
  <script>
    function switchAccountingOption(option) {{
      const isAr = option === 'ar';
      document.getElementById('panel-ar').style.display = isAr ? 'block' : 'none';
      document.getElementById('panel-ap').style.display = isAr ? 'none' : 'block';
      document.getElementById('btn-ar').classList.toggle('active', isAr);
      document.getElementById('btn-ap').classList.toggle('active', !isAr);
    }}
  </script>
</body>
</html>
"""


def main() -> None:
    query = os.environ.get("QUERY_STRING", "")
    selected_view = "ar"
    for part in query.split("&"):
        if part.startswith("view="):
            selected_view = part.split("=", 1)[1]

    html_output = build_dashboard_html(view=selected_view)
    if "REQUEST_METHOD" in os.environ:
        print("Content-Type: text/html; charset=utf-8\n")
    print(html_output)


if __name__ == "__main__":
    main()
