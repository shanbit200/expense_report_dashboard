"""End-to-end check of fetch_month + report with a fake read-only IMAP server."""
import email.message, imaplib, os, sys, unittest
import gmail_source

def mk(sender, subj, body, date, html=False):
    m = email.message.EmailMessage()
    m["From"], m["Subject"], m["Date"], m["Message-ID"] = sender, subj, date, f"<{abs(hash(body))}@x>"
    if html: m.set_content(f"<html><body><p>{body}</p><a href='https://x.y/z'>x</a></body></html>", subtype="html")
    else: m.set_content(body)
    return m.as_bytes()

MSGS = {
 "hdfcbank.bank.in": [mk("HDFC <alerts@hdfcbank.bank.in>", "A payment was made using your Credit Card",
   "Rs. 316.00 has been debited from your HDFC Bank Credit Card ending 6370 towards Swiggy on 17 Oct, 2026 at 17:41:29.", "Sat, 17 Oct 2026 12:11:29 +0000", html=True)],
 "rbl.bank.in": [mk("RBL <RBLAlerts@rbl.bank.in>", "Card swiped",
   "INR5,819.62 spent at INDIAN RAILWAYS SERVIC on RBL Bank credit card (5605) on 30-10-2026.", "Fri, 30 Oct 2026 02:44:15 +0000"),
   mk("RBL <alerts@rbl.bank.in>", "One-Time Password", "526241 is your One-Time Password (OTP) for INR 1965.30", "Fri, 30 Oct 2026 02:40:00 +0000")],
}
calls = []
class FakeIMAP:
    def __init__(self, host): pass
    def login(self, u, p): calls.append(("login", u))
    def select(self, box, readonly=False): calls.append(("select", readonly)); return "OK", [b"1"]
    def search(self, _c, *crit):
        dom = crit[crit.index("FROM") + 1]; self.cur = MSGS.get(dom, [])
        return "OK", [" ".join(str(i + 1) for i in range(len(self.cur))).encode()]
    def fetch(self, num, what):
        calls.append(("fetch", what)); return "OK", [(b"x", self.cur[int(num) - 1])]
    def logout(self): pass

class T(unittest.TestCase):
    def test_fetch(self):
        imaplib.IMAP4_SSL = FakeIMAP
        tx = gmail_source.fetch_month("2026-10", "me@gmail.com", "pw")
        self.assertEqual([(t["payee"], t["amount"], t["date"], t["time"]) for t in tx],
                         [("Swiggy", 316.0, "2026-10-17", "17:41"), ("Indian Railways", 5819.62, "2026-10-30", "08:14")])
        self.assertIn(("select", True), calls)                       # mailbox opened read-only
        self.assertTrue(all(c[1] == "(BODY.PEEK[])" for c in calls if c[0] == "fetch"))  # never marks read
if __name__ == "__main__":
    unittest.main()
