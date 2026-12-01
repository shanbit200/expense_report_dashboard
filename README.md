# expense_report_dashboard: monthly expense report on Heroku

Each night Heroku Scheduler runs `python monthly_expense_report.py --send-at 23:45`. On the
last day of the month (India time) it waits until 11:45 PM IST, then reads that month's bank and card alert emails from Gmail, which
it can only read and never change, and emails you the report. On every other day it
does nothing.

## Files
- `monthly_expense_report.py`: builds the report and sends it (Gmail SMTP)
- `gmail_source.py`: reads alerts over IMAP and parses HDFC, IndusInd, ICICI, Axis, SBI and RBL
- `test_parsers.py`, `test_gmail_fetch.py`: run `python -m unittest` before deploying

## Running locally
Copy `.env.example` to `.env`, fill in your Gmail settings, then run
`python3 monthly_expense_report.py --month 2026-11 --dry-run`.

## One-time setup (Heroku)
1. **Gmail app password.** Turn on 2-Step Verification, then create one at
   https://myaccount.google.com/apppasswords. The same password is used to read alerts
   (IMAP) and send the report (SMTP).
2. **Create the app and set config vars** (Heroku CLI, from this folder):
   ```bash
   git init && git add . && git commit -m "Monthly expense report"
   heroku create expense-report-dashboard   # Heroku names allow only a-z, 0-9 and -
   heroku config:set REPORT_SENDER=you@gmail.com REPORT_TO=you@gmail.com \
       OWNER_NAME="YOUR NAME" OWNER_VPAS="yourupi@icici" REPORT_SOURCE=gmail
   heroku config:set GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx   # type it yourself
   git push heroku main                       # or: git push heroku master
   ```
3. **Schedule it:**
   ```bash
   heroku addons:create scheduler:standard
   heroku addons:open scheduler
   ```
   Add a job with the command `python monthly_expense_report.py --send-at 23:45`, set to run
   **every day at 6:00 PM UTC** (11:30 PM IST). Scheduler can only start jobs on the hour or
   half hour, so on the last day the job waits 15 minutes and sends at 11:45 PM IST; on other
   days it exits at once. Scheduler jobs run on one-off dynos, so the app needs
   an Eco or Basic dyno plan. No web dyno is needed.

## Try it
```bash
heroku run "python monthly_expense_report.py --month 2026-11 --dry-run"   # builds the report, sends nothing
heroku run "python monthly_expense_report.py --month 2026-11 --force"     # sends November's report now
heroku logs --source app --tail
```
