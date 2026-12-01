"""Read bank/card alert emails for one month straight from Gmail (IMAP, read-only)
and turn them into ledger transactions.

The mailbox is opened with readonly=True and messages are fetched with BODY.PEEK,
so nothing is marked read, moved, labelled or deleted.
"""
import calendar
import datetime as dt
import email
import html as htmllib
import imaplib
import re
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
SENDERS = ["hdfcbank.bank.in", "indusind.com", "icici.bank.in", "axis.bank.in",
           "alerts.sbi.bank.in", "alerts.sbi.co.in", "rbl.bank.in"]
AMT = r"([\d,]+(?:\.\d+)?)"


def _amt(s):
    return float(s.replace(",", ""))


def _text(msg):
    """Plain text of a message; HTML parts are stripped of tags."""
    parts = []
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        payload = part.get_payload(decode=True) or b""
        txt = payload.decode(part.get_content_charset() or "utf-8", "replace")
        if ctype == "text/html":
            txt = re.sub(r"(?is)<(script|style).*?</\1>", " ", txt)
            txt = re.sub(r"<[^>]+>", " ", txt)
            txt = htmllib.unescape(txt)
        txt = re.sub(r"\[\]\(https?://[^)]*\)|https?://\S+", " ", txt)
        parts.append(txt)
        if ctype == "text/plain":
            break
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _upi_payee(ref):
    """'UPI/4802.../DR/LHAM/CNRB/sering14@okaxis' -> 'LHAM (sering14@okaxis)'"""
    bits = [b.strip() for b in ref.split("/")]
    vpa = next((b for b in bits if "@" in b), "")
    name = bits[3] if len(bits) > 3 else ""
    return f"{name} ({vpa})" if vpa else ref


def parse(sender, subject, body, when, owner_name="", owner_vpas=()):
    """Return a transaction dict or None for one alert email."""
    s, b = sender.lower(), body
    low = b.lower()
    own = [n.lower() for n in [owner_name, *owner_vpas] if n]
    t = None

    def tx(bank, account, amount, payee, kind="spend"):
        return {"bank": bank, "account": account, "amount": round(amount, 2),
                "payee": payee.strip(), "kind": kind}

    # Each pattern below only matches a completed debit, so OTPs, credits, refunds,
    # statements and e-mandate notices fall through and return None.
    if "hdfcbank" in s:
        if m := re.search(r"Rs\.? ?" + AMT + r" has been debited from your HDFC Bank Credit Card ending (\d{4}) towards (.+?) on \d", b):
            t = tx("HDFC", f"CC {m[2]}", _amt(m[1]), m[3].title())
        elif m := re.search(r"HDFC Bank Card XX(\d{4}) for Rs\.? ?" + AMT + r" at (.+?) on \d", b):
            t = tx("HDFC", f"CC {m[1]}", _amt(m[2]), m[3].title())
        elif m := re.search(r"Rs\.? ?" + AMT + r" has been debited from your RuPay Credit Card \(ending (\d{4})\)(?: Paid to (\S+))?", b):
            # HDFC masks the payee VPA, so there is no merchant name to show.
            t = tx("HDFC", f"RuPay CC {m[2]}", _amt(m[1]), "UPI payment")
        elif m := re.search(r"Rs\.? ?" + AMT + r" is debited from your account ending (\d{4}) towards VPA (\S+)(?: \(([^)]+)\))?", b):
            t = tx("HDFC", f"A/c {m[2]}", _amt(m[1]), f"{m[4] or ''} ({m[3]})".strip())
        elif m := re.search(r"Rs\.? ?" + AMT + r" has been debited from HDFC Bank Account Number X*(\d{4}) towards (.+?) with UMRN", b):
            t = tx("HDFC", f"A/c {m[2]}", _amt(m[1]), m[3].title() + " (NACH)", "mandate")

    elif "indusind" in s:
        if m := re.search(r"Account No\. ?\w*?(\d{4}) has been Debited for INR " + AMT + r" towards (UPI/\S+)", b):
            t = tx("IndusInd", f"A/c {m[1]}", _amt(m[2]), _upi_payee(m[3]))
        elif m := re.search(r"ATM Cash transaction from your Debit Card ending with (\d{4}).*?Amount : INR " + AMT, b):
            t = tx("IndusInd", f"Debit card {m[1]}", _amt(m[2]), "ATM cash withdrawal", "cash")

    elif "icici" in s:
        if m := re.search(r"Credit Card XX(\d{4}) has been used for a transaction of INR " + AMT + r".*?Info: (.+?)\.", b):
            t = tx("ICICI", f"CC {m[1]}", _amt(m[2]), m[3].title())
        elif m := re.search(r"online (NEFT|IMPS|ICICI fund transfer) payment of Rs\. " + AMT + r" towards (.+?) (?:on|from) .*?Account X*(\d{4})", b):
            t = tx("ICICI", f"A/c XX{m[4]}", _amt(m[2]), f"{m[1]} to {m[3]}")
        elif m := re.search(r"UPI payment of ₹ ?" + AMT + r" using the iMobile app to (.+?)\. .*?account X*(\d{4})", b):
            t = tx("ICICI", f"A/c XX{m[3]}", _amt(m[1]), f"UPI to {m[2]}")

    elif "axis" in s:
        if m := re.search(r"Transaction Amount: INR " + AMT + r" Merchant Name: (.+?) Axis Bank Credit Card No\. XX(\d{4})", b):
            t = tx("Axis", f"CC {m[3]}", _amt(m[1]), m[2].title())
        elif m := re.search(r"A/c no\. XX(\d{4}) has been debited with INR " + AMT + r" on .*? by (.+?)(?:\.|$)", b):
            kind = "bill_payment" if "creditcardpayment" in m[3].lower().replace(" ", "") else "spend"
            t = tx("Axis", f"A/c XX{m[1]}", _amt(m[2]), m[3].strip(), kind)

    elif "sbi" in s:
        if m := re.search(r"Amount \(INR\) \|? ?" + AMT + r".*?Last 4 Digit of Account \|? ?(X?\d{4})", b):
            t = tx("SBI", f"Debit card {m[2]}", _amt(m[1]), "ATM cash withdrawal", "cash")
        elif m := re.search(r"A/C X*\d*?(\d{4}) has a debit by (NACH|\w+) of Rs\.? ?" + AMT, b):
            t = tx("SBI", f"A/c {m[1]}", _amt(m[3]), f"{m[2]} auto-debit", "mandate")
        elif m := re.search(r"AC X*\d*?(\d{4}) Debited INR " + AMT + r".*?ECS/ACH RET CH", b):
            t = tx("SBI", f"A/c {m[1]}", _amt(m[2]), "NACH bounce charge (bank fee)")

    elif "rbl" in s:
        if m := re.search(r"INR ?" + AMT + r" spent at (.+?) on RBL Bank credit card \((\d{4})\)", b):
            payee = "Indian Railways" if "RAILWAY" in m[2].upper() else m[2].title()
            t = tx("RBL", f"CC {m[3]}", _amt(m[1]), payee)

    if not t:
        return None
    # Money moved to the owner's own accounts is a transfer, not spending.
    p = t["payee"].lower()
    if t["kind"] == "spend" and own and any(o in p for o in own):
        t["kind"] = "transfer"
        t["payee"] += " (self)"
    if t["kind"] == "spend" and re.search(r"samco|pfrda|nps", p):
        t["kind"] = "investment"
    w = when.astimezone(IST)
    t.update(date=w.strftime("%Y-%m-%d"), time=w.strftime("%H:%M"))
    return t


def fetch_month(month, user, password, owner_name="", owner_vpas=(), host="imap.gmail.com"):
    """All alert transactions for YYYY-MM, read-only."""
    y, mo = map(int, month.split("-"))
    start = dt.date(y, mo, 1) - dt.timedelta(days=1)          # IMAP dates are UTC-ish; pad a day
    end = dt.date(y, mo, calendar.monthrange(y, mo)[1]) + dt.timedelta(days=2)
    fmt = lambda d: d.strftime("%d-%b-%Y")
    txns, seen = [], set()
    imap = imaplib.IMAP4_SSL(host)
    try:
        imap.login(user, password)
        imap.select('"[Gmail]/All Mail"', readonly=True)
        for dom in SENDERS:
            typ, data = imap.search(None, "SINCE", fmt(start), "BEFORE", fmt(end), "FROM", dom)
            if typ != "OK":
                continue
            for num in data[0].split():
                typ, raw = imap.fetch(num, "(BODY.PEEK[])")
                if typ != "OK" or not raw or not isinstance(raw[0], tuple):
                    continue
                msg = email.message_from_bytes(raw[0][1])
                mid = msg.get("Message-ID", num.decode())
                if mid in seen:
                    continue
                seen.add(mid)
                when = parsedate_to_datetime(msg["Date"])
                t = parse(msg.get("From", ""), str(make_header(decode_header(msg.get("Subject", "")))),
                          _text(msg), when, owner_name, owner_vpas)
                if t and t["date"].startswith(month):
                    t["id"] = mid
                    txns.append(t)
    finally:
        try:
            imap.logout()
        except Exception:
            pass
    txns.sort(key=lambda t: (t["date"], t["time"]))
    return txns
