"""Checks the alert parsers against real alert wording (amounts/accounts anonymised where needed)."""
import datetime as dt, unittest
from gmail_source import parse
W = dt.datetime(2026, 10, 19, 13, 3, tzinfo=dt.timezone.utc)
OWN = dict(owner_name="SHANTANU PATRA", owner_vpas=("hanbit200@icici",))
CASES = [
 ("alerts@hdfcbank.bank.in", "A payment was made using your Credit Card",
  "Dear Customer, Greetings from HDFC Bank. We would like to inform you that Rs. 316.00 has been debited from your HDFC Bank Credit Card ending 6370 towards Swiggy on 17 Oct, 2026 at 17:41:29. To check",
  ("HDFC", "CC 6370", 316.0, "Swiggy", "spend")),
 ("alerts@hdfcbank.bank.in", "A charge just happened on your Credit Card without OTP",
  "Dear Customer, Thank you for using your HDFC Bank Card XX6266 for Rs. 649.0 at NETFLIX on 18-10-2026 00:33:30. Authorization code",
  ("HDFC", "CC 6266", 649.0, "Netflix", "spend")),
 ("alerts@hdfcbank.bank.in", "You have done a UPI txn. Check details!",
  "Transaction Details: Rs.1480.00 has been debited from your RuPay Credit Card (ending 4091) Paid to ***************1388@hdfcbank Date: 19-10-26",
  ("HDFC", "RuPay CC 4091", 1480.0, "UPI payment", "spend")),
 ("alerts@hdfcbank.bank.in", "You have done a UPI txn. Check details!",
  "Rs.1902.00 is debited from your account ending 1436 towards VPA royksurajjsme@ibl (SURAJ KUMAR) on 13-10-26.",
  ("HDFC", "A/c 1436", 1902.0, "SURAJ KUMAR (royksurajjsme@ibl)", "spend")),
 ("alerts@hdfcbank.bank.in", "Account update",
  "Dear Customer, Rs.2000.00 has been debited from HDFC Bank Account Number XXXXXXXXXX1436 towards INDIAN CLEARING CORP/11561328 with UMRN HDFC70117",
  ("HDFC", "A/c 1436", 2000.0, "Indian Clearing Corp/11561328 (NACH)", "mandate")),
 ("indusind_bank@indusind.com", "IndusInd Bank Transaction Alert",
  "Your IndusInd Bank Account No. 15XXXXXX8696 has been Debited for INR 5600.00 towards UPI/480261460475/DR/LHAM/CNRB/sering14@okaxis . The",
  ("IndusInd", "A/c 8696", 5600.0, "LHAM (sering14@okaxis)", "spend")),
 ("indusind_bank@indusind.com", "IndusInd Bank Transaction Alert",
  "Your IndusInd Bank Account No. 15XXXXXX8696 has been Debited for INR 6000.00 towards UPI/171711029428/DR/SHAN/ICIC/hanbit200@icici . The",
  ("IndusInd", "A/c 8696", 6000.0, "SHAN (hanbit200@icici) (self)", "transfer")),
 ("indusind_bank@indusind.com", "IndusInd Bank Transaction Alert",
  "Your IndusInd Bank Account No. 15XXXXXX8696 has been Credited for INR 3234.00 towards UPI/217440594160/CR/BAND/BDBL/x@ybl", None),
 ("indusind_bank@indusind.com", "Important : Transaction Alert from IndusInd Bank",
  "ATM Cash transaction from your Debit Card ending with 1172 was successful. Details of transaction are as follows: Terminal Name : +SBI BALLYGUNGE Amount : INR 9,500.00 Transaction",
  ("IndusInd", "Debit card 1172", 9500.0, "ATM cash withdrawal", "cash")),
 ("credit_cards@icici.bank.in", "Transaction alert for your ICICI Bank Credit Card",
  "Your ICICI Bank Credit Card XX9003 has been used for a transaction of INR 37152.00 on Oct 14, 2026 at 06:52:42. Info: AMAZON PAY IN E COMMERCE. The Available",
  ("ICICI", "CC 9003", 37152.0, "Amazon Pay In E Commerce", "spend")),
 ("customernotification@icici.bank.in", "NEFT transaction",
  "You have made an online NEFT payment of Rs. 10000.00 towards SHANTANU PATRA on Oct 17, 2026 at 06:26 pm from your ICICI Bank Savings Account XXXX0680. The",
  ("ICICI", "A/c XX0680", 10000.0, "NEFT to SHANTANU PATRA (self)", "transfer")),
 ("customernotification@icici.bank.in", "Alert for transaction",
  "You have successfully made a UPI payment of ₹10000 using the iMobile app to PFRDANPS. The payment was initiated from your ICICI bank account XXXXXXXX0680 through",
  ("ICICI", "A/c XX0680", 10000.0, "UPI to PFRDANPS", "investment")),
 ("credit_cards@icici.bank.in", "Payment received",
  "We have received payment of INR 63050.43 on your ICICI Bank Credit Card account 4315 XXXX XXXX 9003", None),
 ("alerts@axis.bank.in", "INR 81.8 spent on credit card no. XX5205",
  "Transaction Amount: INR 81.8 Merchant Name: BIGTREE ENT Axis Bank Credit Card No. XX5205",
  ("Axis", "CC 5205", 81.8, "Bigtree Ent", "spend")),
 ("alerts@axis.bank.in", "Debit transaction alert",
  "your A/c no. XX4404 has been debited with INR 10526.69 on 17-10-2026 07:57:46 IST by CreditCard Payment XX 0142",
  ("Axis", "A/c XX4404", 10526.69, "CreditCard Payment XX 0142", "bill_payment")),
 ("donotreply.sbiatm@alerts.sbi.co.in", "Transaction alert",
  "| Bank | SBI | | ATM ID | U1BF | | Amount (INR) | 2000.00 | | Last 4 Digit of Account | X2212 | | Transaction Type | CASH WITHDRAWAL |",
  ("SBI", "Debit card X2212", 2000.0, "ATM cash withdrawal", "cash")),
 ("cbsalerts.sbi@alerts.sbi.bank.in", "CBSSBI ALERT",
  "Dear Customer, Your A/C XXXXX713851 has a debit by NACH of Rs 2000.00 on 26/10/26. Avl Bal",
  ("SBI", "A/c 3851", 2000.0, "NACH auto-debit", "mandate")),
 ("cbsalerts.sbi@alerts.sbi.bank.in", "CBSSBI ALERT",
  "Your AC XXXXX713851 Debited INR 295.00 on 26/10/26 -ECS/ACH RET CH. Avl Bal",
  ("SBI", "A/c 3851", 295.0, "NACH bounce charge (bank fee)", "spend")),
 ("cbsalerts.sbi@alerts.sbi.bank.in", "CBSSBI ALERT",
  "ECS/NACH dishonored in Acc XXXXX713851 due to insufficient funds. Rs.295.00 debited to account as return charges.", None),
 ("RBLAlerts@rbl.bank.in", "Your RBL Bank Credit Card has just been swiped",
  "INR5,819.62 spent at INDIAN RAILWAYS SERVIC on RBL Bank credit card (5605) on 30-11-2026.",
  ("RBL", "CC 5605", 5819.62, "Indian Railways", "spend")),
 ("alerts@rbl.bank.in", "One-Time Password for your online transaction",
  "526241 is your One-Time Password (OTP) for the online transaction for INR 1965.30 at Indian Railways Service on your RBL Bank Credit Card ending 5605.", None),
 ("alerts@hdfcbank.bank.in", "OTP For online Ecom Transaction",
  "400178 is the OTP for the transaction of INR 2399.00 at ANTHROPIC initiated using your HDFC Bank Card ending 6266.", None),
 ("alerts@hdfcbank.bank.in", "Account update",
  "There is an upcoming E-mandate (Auto payment) of INR 149.00 for Youtube. Amount will be debited from your HDFC Bank Credit Card ending 6266 on 01/11/2026.", None),
]
class T(unittest.TestCase):
    def test_all(self):
        for sender, subj, body, want in CASES:
            with self.subTest(body=body[:60]):
                t = parse(sender, subj, body, W, **OWN)
                got = None if t is None else (t["bank"], t["account"], t["amount"], t["payee"], t["kind"])
                self.assertEqual(got, want)
    def test_ist(self):
        t = parse(*CASES[0][:3], W)
        self.assertEqual((t["date"], t["time"]), ("2026-10-19", "18:33"))
if __name__ == "__main__":
    unittest.main()
