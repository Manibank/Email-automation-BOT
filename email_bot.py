"""
B2B Medical Clinic Email Outreach Bot
-------------------------------------
Handles automated, compliant, warm-up scheduled outreach to US medical clinics.
Configured via plain files (config.txt, .env, templates, CSVs).
"""

import os
import sys
import re
import csv
import json
import time
import email
import random
import smtplib
import imaplib
import logging
import argparse
import unicodedata
from datetime import datetime, timedelta, date, tzinfo
from zoneinfo import ZoneInfo
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, make_msgid, formatdate
from email.header import decode_header

# ---------------------------------------------------------------------------
# Constants & Defaults
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.txt")
ENV_FILE = os.path.join(BASE_DIR, ".env")
TEMPLATE_CALLED_FILE = os.path.join(BASE_DIR, "template_called.txt")
TEMPLATE_COLD_FILE = os.path.join(BASE_DIR, "template_cold.txt")
SEND_LIST_FILE = os.path.join(BASE_DIR, "clinics_email_outreach.csv")
STATE_FILE = os.path.join(BASE_DIR, "bot_state.json")
SENT_FILE = os.path.join(BASE_DIR, "sent_emails.csv")
SUPPRESSION_FILE = os.path.join(BASE_DIR, "suppression.csv")
SIGNATURE_FILE = os.path.join(BASE_DIR, "signature.txt")
LOG_FILE = os.path.join(BASE_DIR, "bot.log")

GMAIL_SMTP_HOST = "smtp.gmail.com"
GMAIL_SMTP_PORT = 465
GMAIL_IMAP_HOST = "imap.gmail.com"
GMAIL_IMAP_PORT = 993

HARD_DAILY_CAP = 50
MIN_SPACING_SECONDS = 90  # Minimum 1.5 minutes between emails to avoid spam filters

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("EmailBot")


# ---------------------------------------------------------------------------
# Configuration & Environment
# ---------------------------------------------------------------------------
def load_env():
    """Loads GMAIL_ADDRESS and GMAIL_APP_PASSWORD from .env file."""
    env = {}
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip("'\"")
    return env


def load_config():
    """Loads configuration from config.txt and enforces safety boundaries."""
    config = {
        "sender_name": "Usman Haider",
        "business_address": "",
        "daily_cap": 50,
        "all_contacts_were_called": False,
    }
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    key = k.strip()
                    val = v.strip().strip("'\"")
                    if key == "sender_name":
                        config["sender_name"] = val
                    elif key == "business_address":
                        config["business_address"] = val
                    elif key == "daily_cap":
                        try:
                            config["daily_cap"] = int(val)
                        except ValueError:
                            config["daily_cap"] = HARD_DAILY_CAP
                    elif key == "all_contacts_were_called":
                        config["all_contacts_were_called"] = val.lower() in ("yes", "true", "1")

    # Hard cap 50/day cannot be configured higher
    config["daily_cap"] = min(config["daily_cap"], HARD_DAILY_CAP)
    return config


# ---------------------------------------------------------------------------
# Template Handling
# ---------------------------------------------------------------------------
def strip_emojis(text):
    """Strips emojis and pictographs from text (especially subjects)."""
    if not text:
        return ""
    clean_chars = []
    for ch in text:
        code = ord(ch)
        if (
            0x1F300 <= code <= 0x1FAFF
            or 0x2600 <= code <= 0x27BF
            or 0xFE00 <= code <= 0xFE0F
            or 0x1F1E6 <= code <= 0x1F1FF
            or (code > 127 and unicodedata.category(ch) in ("So", "Cs"))
        ):
            continue
        clean_chars.append(ch)
    # Collapse multiple spaces left after emoji removal
    return re.sub(r" +", " ", "".join(clean_chars)).strip()


def load_template(filepath):
    """
    Parses a template file with [SUBJECTS] and [BODIES] sections.
    Body variants are separated by '==='.
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Template file not found: {filepath}")

    subjects = []
    bodies = []
    current_section = None
    body_buffer = []

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if stripped == "[SUBJECTS]":
                current_section = "subjects"
                continue
            elif stripped == "[BODIES]":
                current_section = "bodies"
                continue

            if current_section == "subjects":
                if stripped and not stripped.startswith("#"):
                    clean_subject = strip_emojis(stripped)
                    if clean_subject:
                        subjects.append(clean_subject)
            elif current_section == "bodies":
                if stripped == "===":
                    if body_buffer:
                        bodies.append("".join(body_buffer).strip())
                        body_buffer = []
                else:
                    body_buffer.append(line)

    if body_buffer:
        bodies.append("".join(body_buffer).strip())

    if not subjects:
        raise ValueError(f"No subjects found in {filepath}")
    if not bodies:
        raise ValueError(f"No body variants found in {filepath}")

    return subjects, bodies


# ---------------------------------------------------------------------------
# Data Cleaning & Normalization
# ---------------------------------------------------------------------------
def clean_clinic_name(raw_name):
    """
    Converts clinic names from ALL CAPS to Title Case,
    strips trailing LLC / Inc / PLLC / PC (and variations),
    and keeps 'and'/'of' lowercase.
    """
    if not raw_name:
        return "Clinic"

    name = raw_name.strip()

    # Repeatedly strip trailing corporate designations
    # e.g., LLC, INC, PLLC, PC, P.C., L.L.C., CORP, CO, LTD
    pattern = re.compile(
        r"[,.\s]+\b(LLC|INC|PLLC|PC|P\.C\.|L\.L\.C\.|CORP|CORPORATION|CO|LTD)\.?\s*$",
        re.IGNORECASE,
    )
    while True:
        cleaned = pattern.sub("", name).strip()
        if cleaned == name:
            break
        name = cleaned

    if not name:
        return "Clinic"

    # Convert to Title Case
    # Words to keep lowercase unless at start: 'and', 'of', 'for', 'the', 'in', 'at', 'on', 'to'
    lowercase_words = {"and", "of", "for", "the", "in", "at", "on", "to"}
    words = name.split()
    title_words = []
    for i, w in enumerate(words):
        wl = w.lower()
        if i > 0 and wl in lowercase_words:
            title_words.append(wl)
        else:
            # Capitalize first character, rest lowercase
            title_words.append(w.capitalize())

    return " ".join(title_words)


def is_valid_email(email_str):
    """Validates email format and drops non-clinic addresses (apta.org)."""
    if not email_str:
        return False
    # Standard email format regex
    pattern = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"
    if not re.match(pattern, email_str):
        return False
    # Skip non-clinic addresses (skip apta.org)
    domain = email_str.split("@")[-1].lower()
    if "apta.org" in domain:
        return False
    return True


# ---------------------------------------------------------------------------
# Persistent History & Suppression
# ---------------------------------------------------------------------------
def load_sent_emails():
    """Loads all previously sent email addresses to guarantee no double-sends."""
    sent = set()
    if os.path.exists(SENT_FILE):
        with open(SENT_FILE, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            for row in reader:
                if row and len(row) > 0 and "@" in row[0]:
                    sent.add(row[0].strip().lower())
    return sent


def record_sent_email(recipient_email, clinic_name, subject):
    """Appends sent email immediately to sent_emails.csv with timestamp."""
    file_exists = os.path.exists(SENT_FILE)
    with open(SENT_FILE, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["EMAIL", "CLINIC_NAME", "SUBJECT", "TIMESTAMP"])
        writer.writerow([
            recipient_email.strip().lower(),
            clinic_name,
            subject,
            datetime.now().isoformat(),
        ])
        f.flush()


def load_suppression_list():
    """Loads suppressed emails (opt-outs and hard bounces)."""
    suppressed = set()
    if os.path.exists(SUPPRESSION_FILE):
        with open(SUPPRESSION_FILE, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            for row in reader:
                if row and len(row) > 0 and "@" in row[0]:
                    suppressed.add(row[0].strip().lower())
    return suppressed


def add_to_suppression(email_addr, reason):
    """Adds an email to suppression.csv."""
    clean_email = email_addr.strip().lower()
    if not clean_email or "@" not in clean_email:
        return
    existing = load_suppression_list()
    if clean_email in existing:
        return

    file_exists = os.path.exists(SUPPRESSION_FILE)
    with open(SUPPRESSION_FILE, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["EMAIL", "REASON", "DATE_ADDED"])
        writer.writerow([clean_email, reason, date.today().isoformat()])
        f.flush()
    logger.info(f"Added to suppression list: {clean_email} (Reason: {reason})")


# ---------------------------------------------------------------------------
# State & Warm-up Schedule
# ---------------------------------------------------------------------------
def calculate_warmup_cap(campaign_day):
    """
    Warm-up schedule:
    - Days 1-3: send 10
    - Then +5 every 2 days until 50 cap:
      Day 4-5: 15
      Day 6-7: 20
      Day 8-9: 25
      Day 10-11: 30
      Day 12-13: 35
      Day 14-15: 40
      Day 16-17: 45
      Day 18+: 50
    """
    if campaign_day <= 0:
        return 10
    if campaign_day <= 3:
        return 10
    # For day >= 4:
    increments = (campaign_day - 2) // 2
    cap = 10 + (5 * increments)
    return min(cap, HARD_DAILY_CAP)


def load_bot_state():
    """Loads state file tracking warmup day and daily sends."""
    today_str = date.today().isoformat()
    default_state = {
        "campaign_day": 1,
        "last_send_date": today_str,
        "sent_today": 0,
        "total_sent_all_time": 0,
    }

    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                state = json.load(f)
                # Check date turnover
                if state.get("last_send_date") != today_str:
                    # If emails were sent on previous active day, increment campaign day
                    if state.get("sent_today", 0) > 0:
                        state["campaign_day"] = state.get("campaign_day", 1) + 1
                    state["last_send_date"] = today_str
                    state["sent_today"] = 0
                return state
        except Exception as e:
            logger.warning(f"Failed to read state file, resetting: {e}")

    save_bot_state(default_state)
    return default_state


def save_bot_state(state):
    """Persists state to bot_state.json safely."""
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


# ---------------------------------------------------------------------------
# Timezone Handling (Cross-platform with zero-dependency fallback)
# ---------------------------------------------------------------------------
class _AsiaKarachiFallback(tzinfo):
    def utcoffset(self, dt):
        return timedelta(hours=5)
    def dst(self, dt):
        return timedelta(0)
    def tzname(self, dt):
        return "PKT"

class _USEasternFallback(tzinfo):
    def utcoffset(self, dt):
        return timedelta(hours=-5) + self.dst(dt)
    def dst(self, dt):
        if dt is None:
            return timedelta(0)
        year = dt.year
        # US Daylight Saving Time: 2nd Sunday in March to 1st Sunday in November
        d_march = datetime(year, 3, 8)
        dst_start = (d_march + timedelta(days=(6 - d_march.weekday()))).replace(hour=2)
        d_nov = datetime(year, 11, 1)
        dst_end = (d_nov + timedelta(days=(6 - d_nov.weekday()))).replace(hour=2)
        naive = dt.replace(tzinfo=None)
        if dst_start <= naive < dst_end:
            return timedelta(hours=1)
        return timedelta(0)
    def tzname(self, dt):
        return "EDT" if self.dst(dt) else "EST"

def get_timezones():
    """Returns (tz_pkt, tz_et) with fallback for Windows environments."""
    try:
        from zoneinfo import ZoneInfo
        t1 = ZoneInfo("Asia/Karachi")
        t2 = ZoneInfo("America/New_York")
        return t1, t2
    except Exception:
        return _AsiaKarachiFallback(), _USEasternFallback()


# ---------------------------------------------------------------------------
# Send Window & Timing Logic
# ---------------------------------------------------------------------------
def evaluate_send_window(override=False):
    """
    Send window:
    - 9:00 PM to 4:00 AM Asia/Karachi (21:00 to 04:00 next day PKT)
    - Monday to Friday US Eastern time only (America/New_York)
    Returns: (is_inside, remaining_seconds, explanation)
    """
    tz_pkt, tz_et = get_timezones()

    now_pkt = datetime.now(tz_pkt)
    now_et = datetime.now(tz_et)

    # US Eastern weekday check: Monday (0) to Friday (4)
    et_weekday = now_et.weekday()
    et_weekday_name = now_et.strftime("%A")
    pkt_time_str = now_pkt.strftime("%Y-%m-%d %I:%M:%S %p %Z")
    et_time_str = now_et.strftime("%Y-%m-%d %I:%M:%S %p %Z")

    is_us_business_day = et_weekday < 5

    # PKT window: 21:00 to 04:00
    pkt_hour = now_pkt.hour
    is_pkt_window = pkt_hour >= 21 or pkt_hour < 4

    # Calculate window end time in PKT
    if pkt_hour >= 21:
        # Window ends tomorrow at 04:00 AM PKT
        window_end_pkt = (now_pkt + timedelta(days=1)).replace(
            hour=4, minute=0, second=0, microsecond=0
        )
    elif pkt_hour < 4:
        # Window ends today at 04:00 AM PKT
        window_end_pkt = now_pkt.replace(
            hour=4, minute=0, second=0, microsecond=0
        )
    else:
        # Currently before 21:00 PKT
        window_start_pkt = now_pkt.replace(
            hour=21, minute=0, second=0, microsecond=0
        )
        remaining_until_open = (window_start_pkt - now_pkt).total_seconds()
        explanation = (
            f"Outside window. Current PKT: {pkt_time_str}. Current ET: {et_time_str} ({et_weekday_name}). "
            f"Window opens at 9:00 PM PKT (~{remaining_until_open / 3600:.1f}h from now)."
        )
        return override, 0, explanation

    if not is_us_business_day:
        explanation = (
            f"Outside window: It is {et_weekday_name} in US Eastern time. "
            f"Outreach is restricted to Monday-Friday US Eastern time."
        )
        return override, 0, explanation

    remaining_seconds = max(0, (window_end_pkt - now_pkt).total_seconds())
    explanation = (
        f"Inside window! Current PKT: {pkt_time_str}. Current ET: {et_time_str} ({et_weekday_name}). "
        f"Window closes at 4:00 AM PKT (~{remaining_seconds / 3600:.1f}h remaining)."
    )
    return True, remaining_seconds, explanation


# ---------------------------------------------------------------------------
# Data Ingestion & Cleaning
# ---------------------------------------------------------------------------
def load_and_clean_contacts(csv_filepath):
    """
    Reads clinics_email_outreach.csv:
    Ignores all columns except EMAIL, CLINIC NAME, STATE.
    Never uses OWNER NAME.
    Cleans email and clinic name, skips apta.org and duplicates.
    """
    if not os.path.exists(csv_filepath):
        logger.error(f"Send list not found: {csv_filepath}")
        return []

    sent_emails = load_sent_emails()
    suppressed_emails = load_suppression_list()

    cleaned_contacts = []
    seen_in_batch = set()

    with open(csv_filepath, "r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        # Normalize header keys
        headers = {k.strip().upper(): k for k in (reader.fieldnames or [])}

        email_key = headers.get("EMAIL")
        clinic_key = headers.get("CLINIC NAME") or headers.get("CLINIC") or headers.get("NAME")
        state_key = headers.get("STATE")

        if not email_key or not clinic_key:
            logger.error(f"CSV missing required columns (EMAIL, CLINIC NAME). Headers found: {reader.fieldnames}")
            return []

        for row in reader:
            raw_email = (row.get(email_key) or "").strip().lower()
            raw_clinic = (row.get(clinic_key) or "").strip()
            raw_state = (row.get(state_key) or "").strip().upper() if state_key else ""

            # 1. Email format and apta.org check
            if not is_valid_email(raw_email):
                continue

            # 2. Duplicate checks (batch, sent history, suppression)
            if raw_email in seen_in_batch:
                continue
            if raw_email in sent_emails:
                continue
            if raw_email in suppressed_emails:
                continue

            # 3. Clean clinic name
            cleaned_clinic = clean_clinic_name(raw_clinic)

            seen_in_batch.add(raw_email)
            cleaned_contacts.append({
                "email": raw_email,
                "clinic_name": cleaned_clinic,
                "state": raw_state,
            })

    return cleaned_contacts


# ---------------------------------------------------------------------------
# Message Builder (Multipart HTML + Plain text)
# ---------------------------------------------------------------------------
def load_signature():
    """Loads custom signature from signature.txt if present."""
    if os.path.exists(SIGNATURE_FILE):
        with open(SIGNATURE_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    return ""


def build_email_message(sender_name, sender_email, recipient_email, clinic_name, subject, body_template, business_address):
    """
    Builds a compliant multipart MIME message (plain text + clean HTML).
    Greeting is always 'Hello,'.
    Does NOT include TO: or CLINIC: in the email body (logged to bot.log instead).
    Includes signature, business address, and opt-out notice in footers.
    """
    # Replace placeholders
    rendered_subject = subject.replace("{clinic_name}", clinic_name).replace("{sender_name}", sender_name)
    rendered_subject = strip_emojis(rendered_subject)

    rendered_body = body_template.replace("{clinic_name}", clinic_name).replace("{sender_name}", sender_name)

    # Footers (Plain text & HTML)
    clean_address = business_address.strip() if business_address else ""
    sig = load_signature()

    if sig:
        plain_footer = f"\n\n{sig}\n\n{clean_address}\n\nReply STOP to opt out"
    else:
        plain_footer = f"\n\n---\n{sender_name}\n\n{clean_address}\n\nReply STOP to opt out"

    plain_content = rendered_body + plain_footer

    # Convert paragraphs to simple HTML
    paragraphs = rendered_body.split("\n\n")
    html_paragraphs = "".join(f"<p style='margin: 0 0 14px 0; line-height: 1.5; color: #222;'>{p.replace(chr(10), '<br>')}</p>" for p in paragraphs)

    # HTML Signature & Compliance formatting
    if sig:
        sig_html = sig.replace("\n", "<br>")
        sig_html = re.sub(r"\[([^\]]+)\]\(mailto:([^\)]+)\)", r'<a href="mailto:\2" style="color: #0b66c2; text-decoration: none;">\1</a>', sig_html)
        sig_html = re.sub(r"(?<!href=\")([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)", r'<a href="mailto:\1" style="color: #0b66c2; text-decoration: none;">\1</a>', sig_html)
        sig_html = re.sub(r"(?<!href=\")(?<!//)(www\.[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)", r'<a href="https://\1" target="_blank" style="color: #0b66c2; text-decoration: none;">\1</a>', sig_html)
        footer_block = f"""<div style="margin-top: 25px; padding-top: 15px; border-top: 1px solid #e0e0e0; font-size: 13px; line-height: 1.5; color: #333;">
  {sig_html}
</div>
<div style="margin-top: 15px; font-size: 11px; color: #777;">
  <div>{clean_address}</div>
  <div style="margin-top: 5px;"><small>Reply STOP to opt out</small></div>
</div>"""
    else:
        footer_block = f"""<div style="margin-top: 30px; padding-top: 15px; border-top: 1px solid #ddd; font-size: 12px; color: #666;">
  <div><strong>{sender_name}</strong></div>
  <div style="margin-top: 5px;">{clean_address}</div>
  <div style="margin-top: 8px;"><small>Reply STOP to opt out</small></div>
</div>"""

    html_content = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; font-size: 14px; line-height: 1.5; color: #222; }}
</style>
</head>
<body>
{html_paragraphs}
{footer_block}
</body>
</html>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = rendered_subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = recipient_email
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender_email.split("@")[-1])

    part1 = MIMEText(plain_content, "plain", "utf-8")
    part2 = MIMEText(html_content, "html", "utf-8")

    msg.attach(part1)
    msg.attach(part2)

    return msg, rendered_subject, plain_content


# ---------------------------------------------------------------------------
# IMAP Response Processing & Auto-Suppression
# ---------------------------------------------------------------------------
def check_responses_via_imap(gmail_user, gmail_pass):
    """
    Connects via IMAP to check INBOX:
    Detects replies, bounces, auto-replies, and opt-outs.
    Automatically adds opt-outs and hard bounces to suppression.csv.
    Returns: dict of detected categories with details.
    """
    results = {
        "replies": [],
        "bounces": [],
        "opt_outs": [],
        "auto_replies": [],
        "status": "success",
        "error": None,
    }

    if not gmail_user or not gmail_pass or "your_" in gmail_pass:
        results["status"] = "skipped"
        results["error"] = "Gmail credentials not configured."
        return results

    # Build clinic lookup map from sent_emails.csv
    clinic_lookup = {}
    if os.path.exists(SENT_FILE):
        with open(SENT_FILE, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                em = (row.get("EMAIL") or "").strip().lower()
                cn = (row.get("CLINIC_NAME") or "").strip()
                if em:
                    clinic_lookup[em] = cn

    mail = None
    try:
        mail = imaplib.IMAP4_SSL(GMAIL_IMAP_HOST, GMAIL_IMAP_PORT)
        mail.login(gmail_user, gmail_pass)
        mail.select("INBOX")

        # Search for messages from the last 7 days
        since_date = (date.today() - timedelta(days=7)).strftime("%d-%b-%Y")
        status, search_data = mail.search(None, f'(SINCE "{since_date}")')

        if status != "OK" or not search_data or not search_data[0]:
            logger.info("IMAP: No recent messages found in INBOX.")
            mail.logout()
            return results

        msg_ids = search_data[0].split()
        logger.info(f"IMAP: Inspecting {len(msg_ids)} recent messages...")

        for mid in msg_ids[-100:]:  # Check up to 100 most recent
            try:
                res, data = mail.fetch(mid, "(RFC822)")
                if res != "OK":
                    continue
                raw_email_bytes = data[0][1]
                msg = email.message_from_bytes(raw_email_bytes)

                # Decode subject
                subject_raw = msg.get("Subject", "")
                decoded_parts = decode_header(subject_raw)
                subject = ""
                for part, enc in decoded_parts:
                    if isinstance(part, bytes):
                        subject += part.decode(enc or "utf-8", errors="replace")
                    else:
                        subject += str(part)

                from_header = msg.get("From", "")
                from_email_match = re.search(r"[\w\.-]+@[\w\.-]+", from_header)
                sender_addr = from_email_match.group(0).lower() if from_email_match else ""

                # Extract body text
                body_text = ""
                if msg.is_multipart():
                    for part in msg.walk():
                        ctype = part.get_content_type()
                        cdispo = str(part.get("Content-Disposition"))
                        if ctype == "text/plain" and "attachment" not in cdispo:
                            body_text = part.get_payload(decode=True).decode("utf-8", errors="replace")
                            break
                else:
                    body_text = msg.get_payload(decode=True).decode("utf-8", errors="replace")

                lower_body = body_text.lower()
                lower_subj = subject.lower()

                # 1. Detect Bounces
                is_bounce = False
                bounce_senders = ["mailer-daemon", "postmaster", "mail delivery subsystem"]
                bounce_subjects = ["delivery failure", "failure notice", "undeliverable", "returned mail", "delivery status notification"]

                if any(bs in sender_addr for bs in bounce_senders) or any(bs in lower_subj for bs in bounce_subjects):
                    is_bounce = True
                    # Extract original recipient from bounce text
                    bounced_email_match = re.search(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b", body_text)
                    bounced_address = bounced_email_match.group(0).lower() if bounced_email_match else sender_addr
                    if bounced_address != gmail_user.lower():
                        add_to_suppression(bounced_address, "Hard Bounce")
                        results["bounces"].append(bounced_address)
                    continue

                # 2. Detect Opt-Outs
                opt_out_keywords = ["stop", "unsubscribe", "remove me", "opt out", "please remove", "take me off", "do not email", "not interested"]
                
                clean_body_for_check = re.sub(r"^[>\s\r\n]+", "", body_text).strip()
                lower_clean_body = clean_body_for_check.lower()
                words = clean_body_for_check.split()
                word_count = len(words)

                # Rule 5: Only treat as opt-out if short (< ~30 words) or starts with opt-out phrase
                starts_with_opt_out = (
                    any(lower_clean_body.startswith(k) for k in opt_out_keywords)
                    or any(lower_subj.startswith(k) for k in opt_out_keywords)
                )

                short_with_keyword = (
                    word_count <= 30
                    and (
                        bool(re.search(r"\bstop\b", lower_clean_body))
                        or any(k in lower_clean_body for k in opt_out_keywords)
                    )
                )

                if starts_with_opt_out or short_with_keyword:
                    snippet = " ".join(clean_body_for_check.split())[:160]
                    add_to_suppression(sender_addr, f"Opt-out: '{snippet}'")
                    results["opt_outs"].append({
                        "email": sender_addr,
                        "snippet": snippet,
                    })
                    continue

                # 3. Detect Auto-Replies
                is_autoreply = False
                auto_submitted = msg.get("Auto-Submitted", "").lower()
                x_autoreply = msg.get("X-Autoreply", "").lower()
                if auto_submitted in ("auto-replied", "auto-generated") or x_autoreply == "yes":
                    is_autoreply = True
                elif lower_subj.startswith(("automatic reply:", "out of office:", "autoreply:", "auto response:")):
                    is_autoreply = True

                if is_autoreply:
                    results["auto_replies"].append(sender_addr)
                    continue

                # 4. Standard Clinic Reply
                # Only record as reply if sender was an outreach target or subject references outreach
                if sender_addr in clinic_lookup or "re:" in lower_subj:
                    clinic_name = clinic_lookup.get(sender_addr, "Unknown Clinic")
                    snippet = " ".join(body_text.strip().split())[:150]
                    results["replies"].append({
                        "clinic": clinic_name,
                        "email": sender_addr,
                        "snippet": snippet,
                    })

            except Exception as e:
                logger.debug(f"Error parsing message ID {mid}: {e}")

        mail.logout()

    except imaplib.IMAP4.error as e:
        logger.error(f"IMAP Authentication / Connection error: {e}")
        results["status"] = "error"
        results["error"] = f"IMAP Error: {e}"
    except Exception as e:
        logger.error(f"Unexpected IMAP error: {e}")
        results["status"] = "error"
        results["error"] = str(e)

    return results


# ---------------------------------------------------------------------------
# Report Generator
# ---------------------------------------------------------------------------
def write_run_report(sent_count, failed_count, remaining_unsent, response_data, abort_reason=None):
    """
    Writes report_YYYY-MM-DD.txt after each run.
    Contains: sent, failed, replies (clinic, email, snippet), bounces, opt-outs, remaining unsent count.
    """
    today_str = date.today().isoformat()
    report_file = os.path.join(BASE_DIR, f"report_{today_str}.txt")
    timestamp = datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")

    lines = [
        "=" * 60,
        f"EMAIL BOT RUN REPORT - {today_str}",
        f"Generated at: {timestamp}",
        "=" * 60,
        "",
        f"SUMMARY:",
        f"  Emails Sent Today:       {sent_count}",
        f"  Emails Failed:           {failed_count}",
        f"  Remaining Unsent Clinics:{remaining_unsent}",
    ]

    if abort_reason:
        lines.extend([
            "",
            "CRITICAL WARNING / STOP REASON:",
            f"  {abort_reason}",
        ])

    lines.extend([
        "",
        "INBOX RESPONSES & ACTIVITY:",
        f"  Direct Replies:          {len(response_data.get('replies', []))}",
        f"  Bounces Detected:        {len(response_data.get('bounces', []))}",
        f"  Opt-Outs Detected:       {len(response_data.get('opt_outs', []))}",
        f"  Auto-Replies / OOO:      {len(response_data.get('auto_replies', []))}",
    ])

    if response_data.get("replies"):
        lines.extend(["", "--- DIRECT REPLIES (ACTION NEEDED) ---"])
        for r in response_data["replies"]:
            lines.append(f"• Clinic: {r['clinic']}")
            lines.append(f"  Email:  {r['email']}")
            lines.append(f"  Snippet: \"{r['snippet']}\"")
            lines.append("")

    if response_data.get("bounces"):
        lines.extend(["", "--- BOUNCES (AUTOMATICALLY SUPPRESSED) ---"])
        for b in response_data["bounces"]:
            lines.append(f"• {b}")

    if response_data.get("opt_outs"):
        lines.extend(["", "--- OPT-OUTS (AUTOMATICALLY SUPPRESSED) ---"])
        for o in response_data["opt_outs"]:
            if isinstance(o, dict):
                lines.append(f"• {o['email']}")
                lines.append(f"  Snippet: \"{o.get('snippet', '')}\"")
                lines.append("")
            else:
                lines.append(f"• {o}")

    lines.extend(["", "=" * 60, ""])

    with open(report_file, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    logger.info(f"Report written to: {report_file}")
    return report_file


# ---------------------------------------------------------------------------
# Test Send Mode (--test-to)
# ---------------------------------------------------------------------------
def run_test_send(test_email):
    """Sends a single test email to the provided address to verify SMTP and formatting."""
    logger.info(f"Initiating single test send to: {test_email}")
    env = load_env()
    config = load_config()

    # Rule 1: Check business address
    if not config.get("business_address") or not config["business_address"].strip():
        err_msg = "Refusal to send: 'business_address' in config.txt is empty! A physical business address is required."
        logger.critical(err_msg)
        print(f"\n[ERROR] {err_msg}\nPlease configure business_address in config.txt.\n")
        return False

    gmail_user = env.get("GMAIL_ADDRESS", "").strip()
    gmail_pass = env.get("GMAIL_APP_PASSWORD", "").strip()

    if not gmail_user or not gmail_pass or "your_" in gmail_pass:
        logger.error("Error: GMAIL_ADDRESS or GMAIL_APP_PASSWORD is not set in .env")
        return False

    template_file = TEMPLATE_CALLED_FILE if config["all_contacts_were_called"] else TEMPLATE_COLD_FILE
    subjects, bodies = load_template(template_file)

    sample_clinic = "Summit Medical Center"
    subject_template = subjects[0]
    body_template = bodies[0]

    msg, final_subject, plain_body = build_email_message(
        sender_name=config["sender_name"],
        sender_email=gmail_user,
        recipient_email=test_email,
        clinic_name=sample_clinic,
        subject=subject_template,
        body_template=body_template,
        business_address=config["business_address"],
    )

    try:
        with smtplib.SMTP_SSL(GMAIL_SMTP_HOST, GMAIL_SMTP_PORT, timeout=20) as server:
            server.login(gmail_user, gmail_pass)
            server.send_message(msg)
        logger.info(f"SUCCESS: Test email sent to {test_email} with subject: '{final_subject}'")
        return True
    except smtplib.SMTPAuthenticationError as e:
        logger.error(f"Gmail SMTP Authentication Failed: {e}. Check your App Password in .env.")
        return False
    except Exception as e:
        logger.error(f"Failed to send test email: {e}")
        return False


# ---------------------------------------------------------------------------
# Core Outreach Engine
# ---------------------------------------------------------------------------
def run_outreach(dry_run=False, ignore_window=False):
    """
    Main outreach orchestration:
    1. Loads config, environment, state.
    2. Validates business address.
    3. Calculates warm-up cap and window constraints.
    4. Cleans contact list.
    5. Connects to Gmail and sends emails with safe pacing.
    6. Saves state after EVERY send.
    7. Checks IMAP for replies/bounces/opt-outs.
    8. Generates daily report.
    """
    # 1. Load configuration, environment & state
    config = load_config()
    env = load_env()
    state = load_bot_state()

    # Rule 6: Show campaign day and today's allowed count at start of every run
    campaign_day = state.get("campaign_day", 1)
    warmup_cap = calculate_warmup_cap(campaign_day)
    effective_daily_cap = min(warmup_cap, config["daily_cap"])
    sent_today = state.get("sent_today", 0)
    remaining_today = max(0, effective_daily_cap - sent_today)

    print("\n" + "=" * 65)
    print("                MEDICAL CLINIC OUTREACH BOT")
    print(f"  • Campaign Warm-up Day:       Day {campaign_day}")
    print(f"  • Today's Allowed Send Count: {effective_daily_cap} emails (Warm-up: {warmup_cap}, Config Cap: {config['daily_cap']})")
    print(f"  • Sent Today So Far:          {sent_today}")
    print(f"  • Remaining Allowed Today:    {remaining_today}")
    if dry_run:
        print("  • Mode:                       DRY RUN (Preview only - no emails sent)")
    print("=" * 65 + "\n")

    logger.info("=" * 60)
    logger.info(f"Campaign Warm-up Day: {campaign_day} | Today's Allowed: {effective_daily_cap} | Sent Today: {sent_today} | Remaining Today: {remaining_today}")
    if dry_run:
        logger.info("MODE: DRY RUN (Simulation only - no emails will be sent)")
    logger.info("=" * 60)

    # Rule 1: Refuse to send if business_address is empty
    business_address = (config.get("business_address") or "").strip()
    if not business_address:
        refusal_msg = (
            "Refusal to send: 'business_address' in config.txt is empty!\n"
            "A physical business address is legally required for CAN-SPAM compliance before sending any outreach.\n"
            "Please open config.txt, add your business address, and run again."
        )
        logger.critical(refusal_msg)
        print(f"\n{'!' * 65}\n[COMPLIANCE CHECK FAILED]\n{refusal_msg}\n{'!' * 65}\n")
        write_run_report(0, 0, "N/A", {}, abort_reason="Refused to send: 'business_address' in config.txt is missing/empty.")
        return

    gmail_user = env.get("GMAIL_ADDRESS", "").strip()
    gmail_pass = env.get("GMAIL_APP_PASSWORD", "").strip()

    # 3. Check send window
    is_in_window, remaining_window_seconds, window_explanation = evaluate_send_window(override=ignore_window or dry_run)
    logger.info(f"Send Window Status: {window_explanation}")

    if not is_in_window and not (dry_run or ignore_window):
        logger.info("Bot is outside the allowed send window. Exiting safely.")
        response_data = check_responses_via_imap(gmail_user, gmail_pass)
        write_run_report(0, 0, "N/A", response_data, abort_reason="Run attempted outside allowed send window.")
        return

    # 4. Load & Clean Recipients
    contacts = load_and_clean_contacts(SEND_LIST_FILE)
    logger.info(f"Loaded {len(contacts)} eligible, cleaned, and uncontacted clinic addresses.")

    if not contacts:
        logger.info("No unsent contacts remaining in the send list.")
        response_data = check_responses_via_imap(gmail_user, gmail_pass)
        write_run_report(0, 0, 0, response_data)
        return

    # 5. Determine batch size for this run
    if remaining_today <= 0:
        logger.info(f"Daily cap of {effective_daily_cap} already achieved for today. No more sends allowed.")
        response_data = check_responses_via_imap(gmail_user, gmail_pass)
        write_run_report(0, 0, len(contacts), response_data)
        return

    target_send_count = min(remaining_today, len(contacts))

    # Pacing and late-start calculation:
    if remaining_window_seconds > 0 and not (ignore_window or dry_run):
        max_possible_sends = int(remaining_window_seconds // MIN_SPACING_SECONDS)
        if max_possible_sends < target_send_count:
            logger.warning(
                f"Started late in the window! Window has {remaining_window_seconds:.0f}s left. "
                f"Reducing send target from {target_send_count} to {max_possible_sends} to prevent rushing."
            )
            target_send_count = max_possible_sends

    if target_send_count <= 0:
        logger.info("Not enough time remaining in window to send safely. Exiting.")
        response_data = check_responses_via_imap(gmail_user, gmail_pass)
        write_run_report(0, 0, len(contacts), response_data)
        return

    batch_to_send = contacts[:target_send_count]

    # Calculate average interval between sends
    if remaining_window_seconds > 0 and target_send_count > 0 and not (dry_run or ignore_window):
        base_interval = remaining_window_seconds / (target_send_count + 1)
        base_interval = max(MIN_SPACING_SECONDS, base_interval)
    else:
        base_interval = 0

    # 6. Load Templates
    template_file = TEMPLATE_CALLED_FILE if config["all_contacts_were_called"] else TEMPLATE_COLD_FILE
    template_name = "template_called.txt" if config["all_contacts_were_called"] else "template_cold.txt"
    logger.info(f"Using template: {template_name} (all_contacts_were_called={config['all_contacts_were_called']})")
    subjects, bodies = load_template(template_file)

    # 7. Execution: Dry Run or Live Sending
    sent_in_this_session = 0
    failed_in_this_session = 0
    abort_reason = None

    if dry_run:
        logger.info("-" * 60)
        logger.info(f"DRY RUN PREVIEW: {len(batch_to_send)} emails planned")
        logger.info("-" * 60)
        samples_to_show = min(3, len(batch_to_send))
        for idx in range(samples_to_show):
            contact = batch_to_send[idx]
            # Rule 2: Log TO and CLINIC to bot.log instead of email body
            logger.info(f"[DRY RUN LOG] Target Recipient -> TO: {contact['email']} | CLINIC: {contact['clinic_name']} (State: {contact['state']})")
            subj_tmpl = random.choice(subjects)
            body_tmpl = random.choice(bodies)
            msg, final_subject, plain_body = build_email_message(
                sender_name=config["sender_name"],
                sender_email=gmail_user or "usman.h@fivebitsolutions.com",
                recipient_email=contact["email"],
                clinic_name=contact["clinic_name"],
                subject=subj_tmpl,
                body_template=body_tmpl,
                business_address=config["business_address"],
            )
            html_body = msg.get_payload(1).get_payload(decode=True).decode("utf-8")
            print(f"\n{'=' * 65}")
            print(f"SAMPLE {idx + 1} OF {samples_to_show} (Recipient: {contact['email']})")
            print(f"{'=' * 65}")
            print(f"SUBJECT: {final_subject}")
            print("\n--- [PLAIN TEXT VERSION] ---")
            print(plain_body)
            print("\n--- [HTML VERSION] ---")
            print(html_body)
            print(f"{'=' * 65}\n")

        remaining_unsent = len(contacts)
        response_data = {"replies": [], "bounces": [], "opt_outs": [], "auto_replies": []}
        write_run_report(0, 0, remaining_unsent, response_data, abort_reason="Dry Run Simulation Only")
        return

    # Live sending requires valid credentials
    if not gmail_user or not gmail_pass or "your_" in gmail_pass:
        logger.error("Cannot send: Valid Gmail credentials not found in .env.")
        write_run_report(0, 0, len(contacts), {}, abort_reason="Gmail credentials missing or incomplete in .env")
        return

    server = None
    try:
        logger.info("Connecting to Gmail SMTP...")
        server = smtplib.SMTP_SSL(GMAIL_SMTP_HOST, GMAIL_SMTP_PORT, timeout=30)
        server.login(gmail_user, gmail_pass)
        logger.info("SMTP Authentication successful.")

        for idx, contact in enumerate(batch_to_send, 1):
            # Check window before every send
            if not ignore_window:
                is_still_in_window, _, _ = evaluate_send_window()
                if not is_still_in_window:
                    logger.warning("Send window closed during execution. Halting further sends safely.")
                    abort_reason = "Send window ended while processing batch."
                    break

            # Rule 2: Log TO and CLINIC to bot.log instead of email body
            logger.info(f"Preparing send -> TO: {contact['email']} | CLINIC: {contact['clinic_name']} (State: {contact['state']})")

            subj_tmpl = random.choice(subjects)
            body_tmpl = random.choice(bodies)

            msg, final_subject, _ = build_email_message(
                sender_name=config["sender_name"],
                sender_email=gmail_user,
                recipient_email=contact["email"],
                clinic_name=contact["clinic_name"],
                subject=subj_tmpl,
                body_template=body_tmpl,
                business_address=config["business_address"],
            )

            try:
                server.send_message(msg)
                sent_in_this_session += 1
                state["sent_today"] = state.get("sent_today", 0) + 1
                state["total_sent_all_time"] = state.get("total_sent_all_time", 0) + 1

                # Save progress after every single send
                record_sent_email(contact["email"], contact["clinic_name"], final_subject)
                save_bot_state(state)

                logger.info(f"[{sent_in_this_session}/{len(batch_to_send)}] Sent to {contact['email']} ({contact['clinic_name']})")

                # Random sleep between sends to spread out organically
                if idx < len(batch_to_send) and base_interval > 0:
                    sleep_time = random.uniform(base_interval * 0.75, base_interval * 1.25)
                    logger.info(f"Waiting {sleep_time:.1f}s before next send...")
                    time.sleep(sleep_time)

            # Rule 4: SMTP Error Handling
            except smtplib.SMTPAuthenticationError as e:
                logger.critical(f"Gmail SMTP Auth Failure (535): {e}. Stopping run safely.")
                abort_reason = f"SMTP Authentication Error (535): {e}"
                break
            except smtplib.SMTPRecipientsRefused as e:
                # Single-recipient rejection: e.g. 550 or invalid mailbox
                failed_in_this_session += 1
                logger.warning(f"Recipient {contact['email']} rejected by server (Hard Bounce): {e}. Adding to suppression.csv and continuing.")
                add_to_suppression(contact["email"], f"Hard Bounce (RecipientsRefused: {e})")
                continue
            except smtplib.SMTPResponseException as e:
                code = e.smtp_code
                error_msg = str(e.smtp_error or "").lower()
                daily_limit_triggers = [
                    "daily sending quota",
                    "rate limit",
                    "quota exceeded",
                    "user rate limit",
                    "account suspended",
                    "sending limit",
                    "blocked",
                ]
                is_daily_limit = any(k in error_msg for k in daily_limit_triggers)

                if code in (421, 452) or is_daily_limit:
                    logger.critical(f"Gmail Rate Limit / Quota Reached (SMTP {code}): {e.smtp_error}. Stopping run safely.")
                    abort_reason = f"Gmail Rate Limit / Quota Reached [{code}]: {e.smtp_error}"
                    break
                elif code == 550:
                    # Single-recipient rejection (550 Mailbox not found)
                    failed_in_this_session += 1
                    logger.warning(f"Recipient {contact['email']} rejected (SMTP 550 Hard Bounce): {e.smtp_error}. Adding to suppression.csv and continuing.")
                    add_to_suppression(contact["email"], f"Hard Bounce (SMTP 550: {e.smtp_error})")
                    continue
                else:
                    failed_in_this_session += 1
                    logger.error(f"Failed sending to {contact['email']} (SMTP {code}): {e}")
                    continue
            except Exception as e:
                failed_in_this_session += 1
                logger.error(f"Failed sending to {contact['email']}: {e}")
                continue

    except smtplib.SMTPAuthenticationError as e:
        logger.critical(f"Failed to authenticate with Gmail: {e}")
        abort_reason = f"Initial SMTP Authentication Error: {e}"
    except Exception as e:
        logger.critical(f"SMTP Connection Error: {e}")
        abort_reason = f"SMTP Connection Error: {e}"
    finally:
        if server:
            try:
                server.quit()
            except Exception:
                pass

    # 8. Check IMAP responses
    logger.info("Checking incoming responses via IMAP...")
    response_data = check_responses_via_imap(gmail_user, gmail_pass)

    # 9. Write Run Report
    remaining_unsent = len(contacts) - sent_in_this_session
    write_run_report(sent_in_this_session, failed_in_this_session, remaining_unsent, response_data, abort_reason=abort_reason)
    logger.info("Session complete.")


# ---------------------------------------------------------------------------
# CLI Argument Parser
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Medical Clinic B2B Email Outreach Bot")
    parser.add_argument("--dry-run", action="store_true", help="Preview emails and schedule without sending")
    parser.add_argument("--test-to", type=str, help="Send a single test email to your address to verify SMTP & layout")
    parser.add_argument("--ignore-window", action="store_true", help="Bypass the time window check for immediate testing")
    parser.add_argument("--check-replies", action="store_true", help="Only check IMAP for responses and generate report")

    args = parser.parse_args()

    if args.test_to:
        run_test_send(args.test_to)
    elif args.check_replies:
        env = load_env()
        data = check_responses_via_imap(env.get("GMAIL_ADDRESS"), env.get("GMAIL_APP_PASSWORD"))
        write_run_report(0, 0, "N/A", data)
    else:
        run_outreach(dry_run=args.dry_run, ignore_window=args.ignore_window)


if __name__ == "__main__":
    main()
