# B2B Medical Clinic Email Outreach Bot

An automated, CAN-SPAM compliant email outreach system tailored for contacting US medical clinics. Designed for non-technical operation: **you never need to edit any code**. Everything is controlled through plain text files, spreadsheets, and one-click launchers.

---

## 1. Quick Start Guide (One-Click Launch)

### On Windows
Double-click **`run.bat`**. 
- On first launch, it automatically sets up dependencies.
- It displays a menu where you can start sending, preview in dry-run mode, or send a test email to yourself.

### On macOS / Linux
Double-click **`run.command`** (or open Terminal and run `./run.command`).

---

## 2. Where Files Go & What They Do

All files live directly in this folder:

| File Name | Purpose | What You Put In It |
| :--- | :--- | :--- |
| **`.env`** | Gmail credentials | Your Gmail email address and 16-character App Password. |
| **`config.txt`** | Bot settings | Your name, business address, daily cap, and outreach mode. |
| **`clinics_email_outreach.csv`** | Your contact list | The list of clinics to email (must include `EMAIL` and `CLINIC NAME`). |
| **`template_cold.txt`** | Cold outreach email templates | Subject lines and body variants for clinics you have not called yet. |
| **`template_called.txt`** | Follow-up email templates | Subject lines and body variants for clinics you have already phoned. |
| **`signature.txt`** | Email signature | Your custom signature with contact info, website, and confidentiality notice. |
| **`sent_emails.csv`** | Send history *(auto-created)* | Tracks every email sent so no address is ever emailed twice. |
| **`suppression.csv`** | Blocked list *(auto-created)* | Automatically stores opt-outs and bounced addresses. |
| **`bot_state.json`** | State tracker *(auto-created)* | Remembers your warm-up day and daily sending count. |
| **`report_YYYY-MM-DD.txt`** | Run reports *(auto-created)* | Daily summary of sends, replies, bounces, and opt-outs. |
| **`bot.log`** | Execution log *(auto-created)* | Detailed technical log of all bot actions. |

---

## 3. How to Create a Gmail App Password

Google requires an **App Password** for automated email sending (your regular login password will not work).

1. Log in to your Google Account at [https://myaccount.google.com/](https://myaccount.google.com/).
2. On the left navigation pane, click **Security**.
3. Under *"How you sign in to Google"*, make sure **2-Step Verification** is turned ON.
4. In the search bar at the top of the Google Account page, search for **App Passwords** (or navigate to [https://myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)).
5. Under *"App name"*, enter **Email Bot** and click **Create**.
6. Google will generate a **16-character code** (e.g. `abcd efgh ijkl mnop`).
7. Open **`.env`** in Notepad and paste it:
   ```env
   GMAIL_ADDRESS=usman.h@fivebitsolutions.com
   GMAIL_APP_PASSWORD=abcd efgh ijkl mnop
   ```
8. Save and close the file.

---

## 4. Configuring the Bot (`config.txt`)

Open `config.txt` in any text editor to adjust settings:

```ini
# Your display name
sender_name=Usman Haider

# Physical address for CAN-SPAM legal compliance (appears in every email footer)
business_address=123 Business Way, Suite 100, New York, NY 10001

# Daily sending cap (hard-capped at 50 max)
daily_cap=50

# Set to 'yes' if you have already phoned these clinics, or 'no' for cold outreach
all_contacts_were_called=no
```

- **`all_contacts_were_called`**: If set to `yes`, the bot uses `template_called.txt`. If `no`, it uses `template_cold.txt`.
- **`daily_cap`**: The maximum number of emails you wish to send in a day. It is strictly hard-capped at 50/day.

---

## 5. Contact List & Automatic Cleaning (`clinics_email_outreach.csv`)

The bot reads `clinics_email_outreach.csv`. The expected columns are:
`EMAIL, PHONE, CLINIC NAME, ZIPCODE, STATE, OWNER NAME`

### Automatic Cleaning Built Into the Bot:
- **Ignores unneeded columns**: Only uses `EMAIL`, `CLINIC NAME`, and `STATE`.
- **Never uses OWNER NAME**: The greeting is always strictly `"Hello"` (or `"Hello,"`)—never an owner's personal name.
- **Normalizes emails**: Strips whitespace, converts to lowercase, and removes malformed emails.
- **Filters non-clinic domains**: Automatically skips addresses containing `apta.org` (e.g., American Physical Therapy Association).
- **Cleans clinic names**: 
  - Converts names from `ALL CAPS` to `Title Case`.
  - Automatically strips corporate suffixes (`LLC`, `Inc`, `PLLC`, `PC`, `P.C.`, `L.L.C.`, `Corp`, `Co`).
  - Keeps conjunctions and prepositions (`and`, `of`, `for`) in lowercase.
  - *Example*: `"CENTER OF ORTHOPEDIC CARE AND SPORTS MEDICINE PLLC"` becomes `"Center of Orthopedic Care and Sports Medicine"`.
- **Deduplication**: Automatically drops duplicates within your CSV and checks against `sent_emails.csv` and `suppression.csv`.

---

## 6. Warm-Up Schedule & Safety Rules

To protect your Gmail domain reputation from spam filters, the bot automatically enforces an industry-standard warm-up schedule:

| Campaign Days | Maximum Daily Sends |
| :--- | :--- |
| **Day 1 – 3** | 10 emails/day |
| **Day 4 – 5** | 15 emails/day |
| **Day 6 – 7** | 20 emails/day |
| **Day 8 – 9** | 25 emails/day |
| **Day 10 – 11** | 30 emails/day |
| **Day 12 – 13** | 35 emails/day |
| **Day 14 – 15** | 40 emails/day |
| **Day 16 – 17** | 45 emails/day |
| **Day 18+** | 50 emails/day (Hard Cap) |

The current active day and progress are tracked in `bot_state.json`.

---

## 7. Send Window & Smart Pacing

The bot strictly enforces your sending window:
- **Hours**: **9:00 PM to 4:00 AM Asia/Karachi time (PKT)**.
- **Days**: **Monday through Friday US Eastern time only**.
- **Outside Window**: The bot refuses to send outside this window to ensure emails land in clinic inboxes during US business hours.
- **Smart Pacing**: Sends are distributed randomly across the remaining window time (with a safe delay of 1.5+ minutes between emails).
- **Late Start Protection**: If you start the bot late with only 30 minutes left, it will automatically send fewer emails rather than rushing and triggering spam flags.

---

## 8. Templates & Email Layout

You can customize `template_cold.txt` and `template_called.txt`:
- Under `[SUBJECTS]`, write 2–3 subject lines.
- Under `[BODIES]`, write 2–3 body variations separated by `===`.
- Use `{clinic_name}` and `{sender_name}` placeholders.
- Emojis are automatically removed from subject lines.
- Every email is sent in **multipart format** (plain text + clean responsive HTML).
- A compliant footer is automatically appended to every email:
  ```text
  ---
  Usman Haider
  123 Business Way, Suite 100, New York, NY 10001

  Reply STOP to opt out
  ```

---

## 9. Responses, Suppression & Daily Reports

### Inbox Monitoring (IMAP)
Whenever the bot runs (or when you select Option 4 in the launcher), it connects to Gmail IMAP and checks your inbox:
1. **Opt-Outs**: Anyone replying with "stop", "unsubscribe", "remove me", etc., is automatically added to `suppression.csv`.
2. **Hard Bounces**: Any delivery failure or Mailer-Daemon notices are detected, and the bad address is added to `suppression.csv`.
3. **Auto-Replies / Out of Office**: Tracked and logged without auto-replying.
4. **Direct Replies**: Positive responses or questions from clinics are highlighted in your daily report with a preview snippet.

### Daily Report (`report_YYYY-MM-DD.txt`)
After every run, a report file is generated showing:
- Total emails sent today
- Total failed (if any)
- Remaining unsent clinics in your CSV
- Full list of replies (Clinic name, email, text snippet)
- Full list of newly suppressed bounces and opt-outs

---

## 10. Command Line Usage (Advanced)

If you prefer using the command line:

```bash
# Normal outreach run
python email_bot.py

# Dry-run mode (Preview without sending)
python email_bot.py --dry-run

# Send a single test email to your own address
python email_bot.py --test-to myname@example.com

# Only check responses and generate daily report
python email_bot.py --check-replies

# Bypass time window (for testing outside hours)
python email_bot.py --dry-run --ignore-window
```
