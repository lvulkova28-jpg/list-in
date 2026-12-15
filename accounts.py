"""Broker accounts for the online List-In service.

Turned on when DATABASE_URL (Postgres) or LISTIN_ACCOUNTS=1 (local SQLite) is set.
Without either, List-In stays the single-user app it always was.

What lives here:
  - the database (users, their uploaded photo/logo, brochure counter)
  - the company-email rule (no gmail, abv.bg, yahoo ... and the domain must take mail)
  - sending the 6-digit e-mail codes (Resend API or SMTP)
  - the free-brochure allowance and subscription status
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import smtplib
import sqlite3
import threading
import time
import uuid
from email.message import EmailMessage
from pathlib import Path

log = logging.getLogger("list-in.accounts")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
ENABLED = bool(DATABASE_URL) or os.environ.get("LISTIN_ACCOUNTS") == "1"
FREE_BROCHURES = int(os.environ.get("LISTIN_FREE_BROCHURES", "3"))
# "user" (her choice 2026-12-15): every broker gets their own 3 free; "domain": the company shares them
FREE_SCOPE = os.environ.get("LISTIN_FREE_SCOPE", "user")
PRICE_TEXT = os.environ.get("LISTIN_PRICE_TEXT", "9,90 €")
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("LISTIN_ADMIN_EMAILS", "").split(",") if e.strip()}

# ------------------------------------------------------------------ company e-mail rule
# Free / personal mailbox providers. Anyone can open many of these, so they can't register.
FREE_MAIL = {
    # international
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "yahoo.de", "yahoo.fr", "yahoo.es", "ymail.com",
    "rocketmail.com", "outlook.com", "outlook.bg", "hotmail.com", "hotmail.co.uk", "hotmail.de", "hotmail.fr",
    "hotmail.es", "hotmail.it", "live.com", "live.co.uk", "live.de", "msn.com", "icloud.com", "me.com", "mac.com",
    "aol.com", "aim.com", "gmx.com", "gmx.net", "gmx.de", "gmx.at", "web.de", "t-online.de", "freenet.de",
    "proton.me", "protonmail.com", "protonmail.ch", "pm.me", "tutanota.com", "tutanota.de", "tuta.io", "tuta.com",
    "zoho.com", "zohomail.eu", "zohomail.com", "mail.com", "email.com", "usa.com", "post.com", "inbox.com",
    "yandex.com", "yandex.ru", "ya.ru", "mail.ru", "bk.ru", "list.ru", "inbox.ru", "rambler.ru", "ukr.net",
    "libero.it", "virgilio.it", "orange.fr", "wanadoo.fr", "laposte.net", "free.fr", "sfr.fr", "seznam.cz",
    "centrum.cz", "wp.pl", "o2.pl", "onet.pl", "interia.pl", "abv.hu", "freemail.hu", "citromail.hu",
    "fastmail.com", "hey.com", "skiff.com", "duck.com", "qq.com", "163.com", "126.com",
    # Bulgaria
    "abv.bg", "mail.bg", "dir.bg", "gbg.bg", "data.bg", "yahoo.bg", "bol.bg", "techno-link.com", "netbg.com",
    "mbox.contact.bg", "nat.bg", "spnet.net", "vivacom.bg", "bulsat.com", "evrocom.net",
}
# Throw-away inbox services (the main ones; the MX check below catches many others)
DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.net", "sharklasers.com", "10minutemail.com",
    "10minutemail.net", "temp-mail.org", "tempmail.com", "tempmail.net", "tempmailo.com", "yopmail.com",
    "yopmail.fr", "trashmail.com", "trashmail.de", "getnada.com", "nada.email", "dispostable.com",
    "maildrop.cc", "mintemail.com", "throwawaymail.com", "fakeinbox.com", "mohmal.com", "emailondeck.com",
    "spamgourmet.com", "mailnesia.com", "burnermail.io", "mytemp.email", "tmail.ws", "tmpmail.org",
    "1secmail.com", "1secmail.net", "emltmp.com", "linshiyouxiang.net", "moakt.com", "inboxkitten.com",
}

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-']+@([A-Za-z0-9\-]+\.)+[A-Za-z]{2,}$")


def norm_email(email: str) -> str:
    return (email or "").strip().lower()


def domain_of(email: str) -> str:
    return norm_email(email).rsplit("@", 1)[-1]


def _accepts_mail(domain: str) -> bool | None:
    """True/False if we could tell, None if DNS didn't answer (then we don't block)."""
    try:
        import dns.resolver
    except ImportError:
        return None
    r = dns.resolver.Resolver()
    r.lifetime = 4.0
    for rtype in ("MX", "A"):
        try:
            if r.resolve(domain, rtype):
                return True
        except (dns.resolver.NXDOMAIN,):
            return False
        except (dns.resolver.NoAnswer, dns.resolver.NoNameservers):
            continue
        except Exception:
            return None
    return False


def check_company_email(email: str) -> str:
    """Return '' if the address is fine, else a message in Bulgarian for the sign-up page."""
    email = norm_email(email)
    if not EMAIL_RE.match(email):
        return "Моля, въведете валиден имейл адрес."
    dom = domain_of(email)
    if dom in FREE_MAIL or any(dom.endswith("." + d) for d in FREE_MAIL):
        return ("Регистрацията е само с фирмен имейл (например ime@vashata-agencia.bg). "
                "Безплатни пощи като Gmail, ABV, Yahoo, Mail.bg или Outlook не се приемат.")
    if dom in DISPOSABLE:
        return "Временни имейл адреси не се приемат. Моля, използвайте фирмения си имейл."
    if _accepts_mail(dom) is False:
        return f"Домейнът {dom} не приема поща. Проверете дали имейлът е изписан правилно."
    return ""


# ------------------------------------------------------------------ database
class DB:
    """Tiny wrapper so the same SQL runs on SQLite (local) and Postgres (online)."""

    def __init__(self, url: str, sqlite_path: Path):
        self.pg = url.startswith(("postgres://", "postgresql://"))
        self.url = url
        self.sqlite_path = sqlite_path
        self._local = threading.local()

    def conn(self):
        c = getattr(self._local, "c", None)
        if c is not None:
            if self.pg and c.closed:
                c = None
            else:
                return c
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row
            c = psycopg.connect(self.url, autocommit=True, row_factory=dict_row)
        else:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(str(self.sqlite_path), check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
        self._local.c = c
        return c

    def q(self, sql: str, args=(), one=False):
        if self.pg:
            sql = sql.replace("?", "%s")
        for attempt in (1, 2):
            try:
                c = self.conn()
                cur = c.execute(sql, args)
                rows = cur.fetchall() if cur.description else []
                if not self.pg:
                    c.commit()
                rows = [dict(r) for r in rows]
                return (rows[0] if rows else None) if one else rows
            except Exception as e:
                # a dropped Postgres connection: reconnect once
                if self.pg and attempt == 1 and "closed" in str(e).lower():
                    self._local.c = None
                    continue
                raise

    def init(self):
        blob = "BYTEA" if self.pg else "BLOB"
        self.q("""CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, domain TEXT NOT NULL, pw_hash TEXT NOT NULL,
            verified INTEGER NOT NULL DEFAULT 0, code TEXT, code_purpose TEXT, code_expires REAL,
            code_tries INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
            stripe_customer TEXT, stripe_sub TEXT, sub_status TEXT, sub_until REAL,
            profile TEXT, last_login REAL)""")
        self.q(f"""CREATE TABLE IF NOT EXISTS files(
            user_id TEXT NOT NULL, name TEXT NOT NULL, data {blob} NOT NULL, PRIMARY KEY(user_id, name))""")
        self.q("""CREATE TABLE IF NOT EXISTS brochures(
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, domain TEXT NOT NULL, created REAL NOT NULL, title TEXT)""")
        self.q("CREATE INDEX IF NOT EXISTS brochures_domain ON brochures(domain)")
        self.q("CREATE INDEX IF NOT EXISTS brochures_user ON brochures(user_id)")


db: DB | None = None


def init(data_dir: Path):
    global db
    if not ENABLED:
        return
    db = DB(DATABASE_URL, data_dir / "list-in.sqlite3")
    db.init()


# ------------------------------------------------------------------ users
def get_user(uid: str):
    return db.q("SELECT * FROM users WHERE id=?", (uid,), one=True) if uid else None


def user_by_email(email: str):
    return db.q("SELECT * FROM users WHERE email=?", (norm_email(email),), one=True)


def create_user(email: str, pw_hash: str) -> dict:
    uid = uuid.uuid4().hex[:16]
    db.q("INSERT INTO users(id,email,domain,pw_hash,created) VALUES(?,?,?,?,?)",
         (uid, norm_email(email), domain_of(email), pw_hash, time.time()))
    return get_user(uid)


def update_user(uid: str, **fields):
    if not fields:
        return
    cols = ",".join(f"{k}=?" for k in fields)
    db.q(f"UPDATE users SET {cols} WHERE id=?", (*fields.values(), uid))


# Owner login: a username (not an e-mail) + password hash, both only in the server settings,
# never in the code. Make the hash with:  python -c "from werkzeug.security import generate_password_hash as h; print(h('...'))"
ADMIN_USER = os.environ.get("LISTIN_ADMIN_USER", "").strip().lower()
ADMIN_PASSWORD_HASH = os.environ.get("LISTIN_ADMIN_PASSWORD_HASH", "").strip()
ADMIN_ID = "owner"


def owner_login(username: str, password: str):
    """The owner's account if username + password match the server settings, else None."""
    from werkzeug.security import check_password_hash
    if not (ADMIN_USER and ADMIN_PASSWORD_HASH) or (username or "").strip().lower() != ADMIN_USER:
        return None
    if not check_password_hash(ADMIN_PASSWORD_HASH, password or ""):
        return None
    u = get_user(ADMIN_ID)
    if not u:
        db.q("INSERT INTO users(id,email,domain,pw_hash,verified,created) VALUES(?,?,?,?,1,?)",
             (ADMIN_ID, ADMIN_USER + "@owner.list-in", "owner.list-in", "-", time.time()))
        u = get_user(ADMIN_ID)
    return u


def is_admin(user) -> bool:
    return bool(user) and (user["id"] == ADMIN_ID or user["email"] in ADMIN_EMAILS)


def all_users():
    rows = db.q("""SELECT u.id,u.email,u.domain,u.verified,u.created,u.sub_status,u.sub_until,u.last_login,
                   (SELECT COUNT(*) FROM brochures b WHERE b.user_id=u.id) AS made
                   FROM users u ORDER BY u.created DESC""")
    return rows


# ------------------------------------------------------------------ e-mail codes
def new_code(uid: str, purpose: str) -> str:
    code = f"{secrets.randbelow(1_000_000):06d}"
    update_user(uid, code=code, code_purpose=purpose, code_expires=time.time() + 30 * 60, code_tries=0)
    return code


def check_code(user: dict, purpose: str, code: str) -> str:
    """'' if right, else an error message. Five wrong tries and the code is spent."""
    code = re.sub(r"\D", "", code or "")
    if not user.get("code") or user.get("code_purpose") != purpose or (user.get("code_expires") or 0) < time.time():
        return "Кодът е изтекъл. Поискайте нов."
    if user.get("code_tries", 0) >= 5:
        return "Твърде много опити. Поискайте нов код."
    if not secrets.compare_digest(code, user["code"]):
        update_user(user["id"], code_tries=(user.get("code_tries") or 0) + 1)
        return "Грешен код. Опитайте пак."
    update_user(user["id"], code=None, code_purpose=None, code_expires=None, code_tries=0)
    return ""


def mail_configured() -> bool:
    return bool(os.environ.get("RESEND_API_KEY") or os.environ.get("SMTP_HOST"))


def send_mail(to: str, subject: str, text: str) -> bool:
    sender = os.environ.get("MAIL_FROM", "List-In <no-reply@list-in.app>")
    try:
        if os.environ.get("RESEND_API_KEY"):
            import requests
            r = requests.post("https://api.resend.com/emails", timeout=15,
                              headers={"Authorization": f"Bearer {os.environ['RESEND_API_KEY']}"},
                              json={"from": sender, "to": [to], "subject": subject, "text": text})
            r.raise_for_status()
            return True
        if os.environ.get("SMTP_HOST"):
            m = EmailMessage()
            m["From"], m["To"], m["Subject"] = sender, to, subject
            m.set_content(text)
            port = int(os.environ.get("SMTP_PORT", "587"))
            with smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=20) as s:
                if port != 25:
                    s.starttls()
                if os.environ.get("SMTP_USER"):
                    s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
                s.send_message(m)
            return True
    except Exception as e:
        log.error("mail to %s failed: %s", to, e)
        return False
    # No mail service set up yet (local testing): the code goes to the server log only.
    log.warning("NO MAIL SERVICE. Mail to %s: %s\n%s", to, subject, text)
    print(f"[list-in] mail to {to}: {subject}\n{text}", flush=True)
    return True


def send_code(user: dict, purpose: str) -> bool:
    code = new_code(user["id"], purpose)
    if purpose == "verify":
        subject = f"List-In: код за потвърждение {code}"
        text = (f"Здравейте,\n\nВашият код за потвърждение в List-In е: {code}\n\n"
                "Кодът важи 30 минути. Ако не сте се регистрирали вие, просто игнорирайте това писмо.\n\nList-In")
    else:
        subject = f"List-In: код за нова парола {code}"
        text = (f"Здравейте,\n\nКодът за смяна на паролата ви в List-In е: {code}\n\n"
                "Кодът важи 30 минути. Ако не сте поискали смяна, игнорирайте това писмо.\n\nList-In")
    return send_mail(user["email"], subject, text)


# ------------------------------------------------------------------ profile + files (kept in the DB)
def load_profile_json(uid: str) -> dict:
    u = get_user(uid)
    return json.loads(u["profile"]) if u and u.get("profile") else {}


def save_profile_json(uid: str, prof: dict):
    update_user(uid, profile=json.dumps(prof, ensure_ascii=False))


def put_file(uid: str, name: str, data: bytes):
    db.q("DELETE FROM files WHERE user_id=? AND name=?", (uid, name))
    db.q("INSERT INTO files(user_id,name,data) VALUES(?,?,?)", (uid, name, data))


def get_file(uid: str, name: str) -> bytes | None:
    r = db.q("SELECT data FROM files WHERE user_id=? AND name=?", (uid, name), one=True)
    return bytes(r["data"]) if r else None


def delete_file(uid: str, name: str):
    db.q("DELETE FROM files WHERE user_id=? AND name=?", (uid, name))


# ------------------------------------------------------------------ allowance + subscription
def is_subscribed(user) -> bool:
    if not user:
        return False
    if is_admin(user):
        return True
    st = user.get("sub_status") or ""
    if st in ("active", "trialing"):
        return True
    # paid until the end of the period even after cancelling
    return bool(user.get("sub_until")) and user["sub_until"] > time.time() and st in ("canceled", "past_due")


def brochures_used(user) -> int:
    if FREE_SCOPE == "user":
        r = db.q("SELECT COUNT(*) AS n FROM brochures WHERE user_id=?", (user["id"],), one=True)
    else:
        r = db.q("SELECT COUNT(*) AS n FROM brochures WHERE domain=?", (user["domain"],), one=True)
    return int(r["n"]) if r else 0


def free_left(user) -> int:
    return max(0, FREE_BROCHURES - brochures_used(user))


def can_create(user) -> bool:
    return is_subscribed(user) or free_left(user) > 0


def count_brochure(user, jid: str, title: str):
    db.q("INSERT INTO brochures(id,user_id,domain,created,title) VALUES(?,?,?,?,?)",
         (jid, user["id"], user["domain"], time.time(), (title or "")[:200]))
