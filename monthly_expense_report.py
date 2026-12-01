#!/usr/bin/env python3
"""Monthly expense report mailer.

Builds an HTML summary of one month's spending and emails it through Gmail SMTP.
Transactions come either straight from the bank alert emails in Gmail (read-only
IMAP, REPORT_SOURCE=gmail, the default on Heroku) or from ledger.json
(REPORT_SOURCE=ledger, the file the nightly import keeps on the Mac).

Run daily from launchd/cron: it only sends on the last day of the month unless
--force or --month is given.

  python3 monthly_expense_report.py                 # send if today is the last day of the month
  python3 monthly_expense_report.py --dry-run       # write report-YYYY-MM.html, send nothing
  python3 monthly_expense_report.py --month 2026-11 --force   # send November's report now

Settings (environment variables / Heroku config vars, or report_config.json):
  REPORT_SOURCE               gmail (default) or ledger
  OWNER_NAME, OWNER_VPAS      your name / own UPI IDs (comma-separated), so money
                              sent to your own accounts counts as a transfer
  sender      / REPORT_SENDER   Gmail address that sends the mail
  recipients  / REPORT_TO       list (or comma-separated) of addresses to send to
The Gmail *app password* is read from the macOS Keychain
(service "expense-report-gmail", account = sender), or from GMAIL_APP_PASSWORD.
Only standard-library modules are used.
"""
import argparse
import calendar
import datetime as dt
import html
import json
import os
import re
import smtplib
import ssl
import subprocess
import time
import sys
from collections import defaultdict
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def load_dotenv(path=Path(__file__).resolve().parent / ".env"):
    """For local runs: read KEY=value lines from .env (Heroku uses config vars instead)."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger.json"
CONFIG = HERE / "report_config.json"
KEYCHAIN_SERVICE = "expense-report-gmail"
DASHBOARD_URL = "https://claude.ai/artifact/X69AAWVPUaEKcG7iHk3r47"

COLORS = ["#2563eb", "#16a34a", "#d97706", "#dc2626", "#7c3aed", "#0891b2",
          "#db2777", "#65a30d", "#ea580c", "#4f46e5", "#0d9488", "#9ca3af"]


# ---------- data ----------
def category(t):
    p, k = t["payee"].lower(), t["kind"]
    if k == "transfer": return "Transfers"
    if k == "bill_payment": return "Card bill payments"
    if k in ("investment", "mandate"): return "Investments & auto-debits"
    if k == "cash": return "Cash"
    if "bounce charge" in p: return "Bank fees"
    if k == "unconfirmed" or re.search(r"railway|air india|adani|lounge|irctc", p): return "Travel"
    if re.search(r"swiggy food|swiggy$|raz\*swiggy|rsp\*swiggy|pay\*swiggy|zomato", p): return "Food delivery"
    if re.search(r"instamart|blinkit|blink commerce|reliance fresh|grocery", p): return "Groceries"
    if re.search(r"youtube|netflix|openai|anthropic|adobe|apple|google ?play|diawi", p): return "Subscriptions"
    if re.search(r"airtel|vodafone|jio", p): return "Phone & internet"
    if re.search(r"amazon|silvers|flipkart|myntra", p): return "Shopping"
    if re.search(r"bookmyshow|bigtree", p): return "Entertainment"
    if t["bank"] == "IndusInd" or "upi" in p or "@" in p: return "UPI (shops & people)"
    return "Other"


def from_gmail(month):
    from gmail_source import fetch_month
    user = os.environ.get("REPORT_SENDER") or (json.loads(CONFIG.read_text()).get("sender") if CONFIG.exists() else None)
    if not user:
        sys.exit("Set REPORT_SENDER to the Gmail address to read and send from")
    vpas = [v.strip() for v in os.environ.get("OWNER_VPAS", "").split(",") if v.strip()]
    txns = fetch_month(month, user, app_password(user), os.environ.get("OWNER_NAME", ""), vpas)
    for t in txns:
        t["category"] = category(t)
        t["counted"] = t["kind"] in ("spend", "cash")
    return txns


def load_ledger(path=LEDGER):
    if not path.exists():
        sys.exit(f"Ledger not found: {path}")
    data = json.loads(path.read_text())
    months = data.get("months", data)
    return {m: (v["txns"] if isinstance(v, dict) else v) for m, v in months.items()}


def inr(x):
    """Indian digit grouping: 123456.7 -> ₹1,23,456.70"""
    neg = x < 0
    s = f"{abs(x):.2f}"
    whole, frac = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    out = f"₹{whole}" + ("" if frac == "00" else f".{frac}")
    return "-" + out if neg else out


def prev_month(m):
    y, mo = map(int, m.split("-"))
    return f"{y - 1}-12" if mo == 1 else f"{y}-{mo - 1:02d}"


def summarise(txns, month):
    y, mo = map(int, month.split("-"))
    days_in_month = calendar.monthrange(y, mo)[1]
    counted = [t for t in txns if t.get("counted")]
    spent = sum(t["amount"] for t in counted)
    by_cat, by_day, by_payee = defaultdict(float), defaultdict(float), defaultdict(float)
    for t in counted:
        by_cat[t["category"]] += t["amount"]
        by_day[int(t["date"][8:10])] += t["amount"]
        by_payee[t["payee"]] += t["amount"]
    not_counted = defaultdict(float)
    for t in txns:
        if not t.get("counted"):
            not_counted[t["category"]] += t["amount"]
    days_seen = max((int(t["date"][8:10]) for t in txns), default=days_in_month)
    return {
        "month": month,
        "label": dt.date(y, mo, 1).strftime("%B %Y"),
        "spent": spent,
        "count": len(counted),
        "per_day": spent / max(days_seen, 1),
        "days_in_month": days_in_month,
        "by_cat": sorted(by_cat.items(), key=lambda kv: -kv[1]),
        "by_day": [by_day.get(d, 0.0) for d in range(1, days_in_month + 1)],
        "top_payees": sorted(by_payee.items(), key=lambda kv: -kv[1])[:8],
        "biggest": sorted(counted, key=lambda t: -t["amount"])[:5],
        "not_counted": sorted(not_counted.items(), key=lambda kv: -kv[1]),
    }


# ---------- html ----------
def bar_rows(items, total, colors=True):
    rows = []
    top = max((v for _, v in items), default=1) or 1
    for i, (name, val) in enumerate(items):
        width = max(int(240 * val / top), 2)
        color = COLORS[i % len(COLORS)] if colors else "#2563eb"
        share = f"{100 * val / total:.0f}%" if total else ""
        rows.append(
            f'<tr><td style="padding:4px 8px 4px 0;white-space:nowrap">{html.escape(name)}</td>'
            f'<td style="padding:4px 0;width:250px"><div style="background:{color};height:12px;'
            f'width:{width}px;border-radius:3px"></div></td>'
            f'<td style="padding:4px 0 4px 8px;text-align:right;white-space:nowrap">{inr(val)}</td>'
            f'<td style="padding:4px 0 4px 8px;text-align:right;color:#6b7280">{share}</td></tr>')
    return "".join(rows)


def daily_chart(values):
    top = max(values) or 1
    cells = []
    for d, v in enumerate(values, 1):
        h = int(90 * v / top) if v else 0
        cells.append(
            f'<td style="vertical-align:bottom;padding:0 1px;text-align:center" title="{d}: {inr(v)}">'
            f'<div style="background:#2563eb;width:10px;height:{h}px;margin:0 auto;border-radius:2px 2px 0 0"></div>'
            f'<div style="font-size:9px;color:#9ca3af">{d if d in (1, 10, 20, len(values)) else "&nbsp;"}</div></td>')
    return f'<table cellspacing="0" cellpadding="0" style="height:110px"><tr>{"".join(cells)}</tr></table>'


def tile(label, value, sub=""):
    return (f'<td style="padding:12px 16px;background:#f3f4f6;border-radius:8px;width:25%">'
            f'<div style="font-size:12px;color:#6b7280">{label}</div>'
            f'<div style="font-size:20px;font-weight:600;color:#111827">{value}</div>'
            f'<div style="font-size:12px;color:#6b7280">{sub}</div></td>')


def build_html(s, prev):
    change = ""
    if prev and prev["spent"]:
        pct = 100 * (s["spent"] - prev["spent"]) / prev["spent"]
        arrow = "▲" if pct > 0 else "▼"
        change = f'{arrow} {abs(pct):.0f}% vs {prev["label"].split()[0]}'
    tiles = "".join([
        tile("Spent", inr(round(s["spent"])), change),
        tile("Transactions", str(s["count"])),
        tile("Per day", inr(round(s["per_day"]))),
        tile("Top category", html.escape(s["by_cat"][0][0]) if s["by_cat"] else "–",
             inr(round(s["by_cat"][0][1])) if s["by_cat"] else ""),
    ])
    biggest = "".join(
        f'<tr><td style="padding:3px 8px 3px 0;color:#6b7280">{t["date"][8:10]}/{t["date"][5:7]}</td>'
        f'<td style="padding:3px 8px 3px 0">{html.escape(t["payee"])}</td>'
        f'<td style="padding:3px 8px 3px 0;color:#6b7280">{html.escape(t["bank"])} {html.escape(t["account"])}</td>'
        f'<td style="padding:3px 0;text-align:right">{inr(t["amount"])}</td></tr>' for t in s["biggest"])
    moved = "".join(
        f'<tr><td style="padding:3px 8px 3px 0">{html.escape(c)}</td>'
        f'<td style="padding:3px 0;text-align:right">{inr(v)}</td></tr>' for c, v in s["not_counted"])
    h2 = 'style="font-size:15px;margin:24px 0 8px;color:#111827"'
    return f"""<!doctype html><html><body style="margin:0;background:#ffffff">
<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;max-width:680px;margin:0 auto;padding:20px;color:#374151;font-size:14px">
<h1 style="font-size:22px;margin:0 0 4px;color:#111827">Expense report · {s["label"]}</h1>
<div style="color:#6b7280;margin-bottom:16px">From bank and card alert emails. Spending = purchases and ATM cash; transfers, investments, auto-debits and card bills are listed separately.</div>
<table width="100%" cellspacing="8" cellpadding="0" style="margin:0 -8px"><tr>{tiles}</tr></table>
<h2 {h2}>Spending by day</h2>{daily_chart(s["by_day"])}
<h2 {h2}>By category</h2><table cellspacing="0" cellpadding="0">{bar_rows(s["by_cat"], s["spent"])}</table>
<h2 {h2}>Where the money went</h2><table cellspacing="0" cellpadding="0">{bar_rows(s["top_payees"], s["spent"], colors=False)}</table>
<h2 {h2}>Biggest single spends</h2><table cellspacing="0" cellpadding="0" width="100%">{biggest}</table>
<h2 {h2}>Moved but not counted as spending</h2><table cellspacing="0" cellpadding="0">{moved or '<tr><td>None</td></tr>'}</table>
<p style="margin-top:24px"><a href="{DASHBOARD_URL}" style="color:#2563eb">Open the full dashboard</a></p>
</div></body></html>"""


def build_text(s):
    lines = [f"Expense report - {s['label']}", "",
             f"Spent: {inr(round(s['spent']))} across {s['count']} transactions ({inr(round(s['per_day']))}/day)", "",
             "By category:"]
    lines += [f"  {c}: {inr(round(v))}" for c, v in s["by_cat"]]
    lines += ["", f"Dashboard: {DASHBOARD_URL}"]
    return "\n".join(lines)


# ---------- mail ----------
def load_config():
    cfg = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    sender = os.environ.get("REPORT_SENDER") or cfg.get("sender")
    to = os.environ.get("REPORT_TO") or cfg.get("recipients") or sender
    if isinstance(to, str):
        to = [a.strip() for a in to.split(",") if a.strip()]
    if not sender:
        sys.exit(f"No sender configured: set REPORT_SENDER or 'sender' in {CONFIG.name}")
    return sender, to


def app_password(sender):
    pw = os.environ.get("GMAIL_APP_PASSWORD")
    if pw:
        return pw
    if sys.platform == "darwin":
        try:
            return subprocess.run(
                ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", sender, "-w"],
                check=True, capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            pass
    sys.exit("GMAIL_APP_PASSWORD is not set.\n"
             "  Heroku: heroku config:set -a <app> GMAIL_APP_PASSWORD=<16-char app password>\n"
             "  Local:  add GMAIL_APP_PASSWORD=... to the .env file next to this script")


def send(subject, html_body, text_body, sender, recipients):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, ", ".join(recipients)
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, app_password(sender))
        smtp.send_message(msg)


# ---------- main ----------
def is_last_day(d):
    return (d + dt.timedelta(days=1)).month != d.month


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", help="YYYY-MM to report on (default: current month)")
    ap.add_argument("--force", action="store_true", help="send even if today is not the last day of the month")
    ap.add_argument("--dry-run", action="store_true", help="write the HTML report to a file instead of sending")
    ap.add_argument("--ledger", type=Path, default=LEDGER)
    ap.add_argument("--source", choices=["gmail", "ledger"], help="where transactions come from (default: REPORT_SOURCE or gmail)")
    ap.add_argument("--send-at", default=os.environ.get("REPORT_SEND_AT"),
                    help="HH:MM in IST: on the last day, wait until this time before building and sending "
                         "(Heroku Scheduler only starts jobs on the hour or half hour)")
    args = ap.parse_args()

    today = dt.datetime.now(IST).date()
    scheduled = not (args.force or args.dry_run or args.month)
    if scheduled and not is_last_day(today):
        print(f"{today}: not the last day of the month, nothing to send.")
        return
    if scheduled and args.send_at:
        hh, mm = map(int, args.send_at.split(":"))
        target = dt.datetime.combine(today, dt.time(hh, mm), IST)
        wait = (target - dt.datetime.now(IST)).total_seconds()
        if wait > 0:
            print(f"Last day of the month: waiting {wait / 60:.0f} min until {args.send_at} IST", flush=True)
            time.sleep(wait)

    month = args.month or today.strftime("%Y-%m")
    source = args.source or os.environ.get("REPORT_SOURCE", "gmail")
    if source == "gmail":
        cur, p = from_gmail(month), from_gmail(prev_month(month))
    else:
        months = load_ledger(args.ledger)
        cur, p = months.get(month), months.get(prev_month(month))
    if not cur:
        sys.exit(f"No transactions found for {month} (source: {source})")
    s = summarise(cur, month)
    prev = summarise(p, prev_month(month)) if p else None
    html_body, text_body = build_html(s, prev), build_text(s)
    subject = f"Expense report {s['label']}: {inr(round(s['spent']))} spent"

    if args.dry_run:
        out = Path(os.environ.get("REPORT_OUT_DIR", HERE)) / f"report-{month}.html"
        out.write_text(html_body)
        print(f"Dry run: wrote {out}\nSubject: {subject}")
        return
    sender, recipients = load_config()
    send(subject, html_body, text_body, sender, recipients)
    print(f"Sent '{subject}' to {', '.join(recipients)}")


if __name__ == "__main__":
    main()
