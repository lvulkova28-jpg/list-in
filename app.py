"""List-In: paste a listing link, get a stunning PDF brochure.

Run:  python app.py      (then open http://127.0.0.1:5077)
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import threading
import uuid
import webbrowser
from pathlib import Path

from flask import (Flask, abort, g, redirect, render_template, request, send_file,
                   send_from_directory, url_for)
from werkzeug.utils import secure_filename

import accounts as A
from studio import photos as P
from studio import render
from studio.designs import DESIGNS, LANGUAGES, PALETTES, PARAM_ORDER, LABELS, AGENCY_KEY, palette_from_color, logo_color
from studio.messages import client_message
from studio.scrape import fetch_html, parse_listing
from studio.translate import translate_listing

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("LISTIN_DATA", ROOT / "data"))
PROFILE_DIR = DATA / "profile"
JOBS = DATA / "jobs"
for d in (PROFILE_DIR, JOBS):
    d.mkdir(parents=True, exist_ok=True)

PORT = int(os.environ.get("LISTIN_PORT", "5077"))
app = Flask(__name__, template_folder="ui", static_folder="static")
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024
app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 24 * 30

# Online use: when LISTIN_PASSWORD is set, a login page asks for that password
# once (remembered for 30 days). Locally it is not set, so nothing changes on a computer.
PASSWORD = os.environ.get("LISTIN_PASSWORD", "")


app.secret_key = os.environ.get("LISTIN_SECRET") or (PASSWORD + "-list-in-session")
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
if os.environ.get("LISTIN_SERVER") == "1":
    app.config["SESSION_COOKIE_SECURE"] = True

# Behind Render's proxy: trust its https / host headers so links and Stripe return URLs are right
if os.environ.get("LISTIN_SERVER") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


@app.template_filter("datefmt")
def _datefmt(ts):
    return datetime.datetime.fromtimestamp(int(ts or 0)).strftime("%d.%m.%Y") if ts else ""


# Broker accounts (online service): on when DATABASE_URL or LISTIN_ACCOUNTS=1 is set.
A.init(DATA)
MULTI = A.ENABLED
if MULTI and not os.environ.get("LISTIN_SECRET"):
    # Set LISTIN_SECRET on the server so logins survive restarts; otherwise keep one in the data folder.
    _sec = DATA / ".secret"
    if not _sec.exists():
        _sec.write_text(uuid.uuid4().hex + uuid.uuid4().hex)
    app.secret_key = _sec.read_text().strip()
if MULTI:
    from auth_routes import bp as auth_bp
    app.register_blueprint(auth_bp)

OPEN_PATHS = ("/healthz", "/login", "/signup", "/verify", "/forgot", "/reset", "/stripe/webhook", "/terms", "/privacy")


def pdir() -> Path:
    """Folder with the current broker's photo, logo (and profile.json in single-user mode)."""
    if MULTI and getattr(g, "user", None):
        d = DATA / "users" / g.user["id"] / "profile"
        d.mkdir(parents=True, exist_ok=True)
        return d
    return PROFILE_DIR


def jdir() -> Path:
    """Folder with the current broker's brochures."""
    if MULTI and getattr(g, "user", None):
        d = DATA / "users" / g.user["id"] / "jobs"
        d.mkdir(parents=True, exist_ok=True)
        return d
    return JOBS


@app.before_request
def _gate():
    from flask import session
    path = request.path
    if path.startswith("/static/") or path in OPEN_PATHS:
        if MULTI:
            g.user = A.get_user(session.get("uid"))
        return None
    if MULTI:
        g.user = A.get_user(session.get("uid"))
        if not g.user:
            return redirect(url_for("auth.login_page", next=path))
        if not g.user["verified"]:
            return redirect(url_for("auth.verify"))
        return None
    if not PASSWORD or session.get("ok"):
        return None
    return redirect(url_for("login", next=path))


def login():
    import hmac
    from flask import session
    err = ""
    if request.method == "POST":
        if hmac.compare_digest((request.form.get("password") or "").strip(), PASSWORD):
            session["ok"] = True
            session.permanent = True
            nxt = request.args.get("next") or "/"
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
        err = "Грешна парола. Опитайте пак."
    return render_template("login.html", err=err)


if not MULTI:
    app.add_url_rule("/login", "login", login, methods=["GET", "POST"])


DEFAULT_PROFILE = {
    "name": "", "title": "", "agency": "", "badge": "", "phone": "", "email": "",
    "website": "", "address": "", "cta": "", "photo": "", "logo": "",
    "name_latin": "", "title_latin": "", "address_latin": "", "badge_latin": "",
    "defaults": {"design": "maison", "palette": "luxe_brown", "orientation": "portrait",
                 "lang": "bg", "watermarks": "remove"},
}


# ------------------------------------------------------------------ storage
def load_profile() -> dict:
    p = pdir() / "profile.json"
    prof = json.loads(json.dumps(DEFAULT_PROFILE))
    saved = None
    if MULTI:
        if getattr(g, "user", None):
            saved = A.load_profile_json(g.user["id"])
            if not saved:  # first visit: start with their sign-up e-mail filled in
                prof["email"] = "" if g.user["id"] == A.ADMIN_ID else g.user["email"]
    elif p.exists():
        saved = json.loads(p.read_text("utf-8"))
    if saved:
        prof.update({k: v for k, v in saved.items() if k != "defaults"})
        prof["defaults"].update(saved.get("defaults", {}))
    return prof


def save_profile(prof: dict):
    if MULTI:
        A.save_profile_json(g.user["id"], prof)
        return
    (pdir() / "profile.json").write_text(json.dumps(prof, ensure_ascii=False, indent=2), "utf-8")


def job_dir(jid: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{12}", jid or ""):
        abort(404)
    d = jdir() / jid
    if not d.exists():
        abort(404)
    return d


def load_job(jid: str) -> dict:
    return json.loads((job_dir(jid) / "job.json").read_text("utf-8"))


def save_job(job: dict):
    (jdir() / job["id"] / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), "utf-8")


def list_jobs(limit=12):
    out = []
    for d in sorted(jdir().glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        try:
            j = json.loads(d.read_text("utf-8"))
            out.append({"id": j["id"], "title": j["listing"].get("title"), "location": j["listing"].get("location"),
                        "price": j["listing"].get("price_text"), "created": j.get("created", ""),
                        "thumb": j["photos"][0]["file"] if j.get("photos") else ""})
        except Exception:
            continue
    return out


def is_cyrillic(texts) -> bool:
    s = " ".join(t for t in texts if t)
    cyr = len(re.findall(r"[а-яА-Я]", s))
    lat = len(re.findall(r"[a-zA-Z]", s))
    return cyr > lat


def apply_language(job: dict, lang: str) -> str:
    """Translate the original listing into lang. Returns a warning or ''."""
    orig = job["original"]
    job["lang"] = lang
    if lang == "bg" and is_cyrillic([orig.get("title", "")] + orig.get("description", [])):
        job["listing"] = json.loads(json.dumps(orig))
        return ""
    tr, warn = translate_listing({**orig, "_original": orig, "_translated_from": "auto"}, lang)
    for k in ("price", "currency", "price_note", "old_price", "source_credit", "site", "url"):
        tr[k] = orig.get(k, tr.get(k))
    tr.pop("_original", None)
    tr.pop("_translated_from", None)
    job["listing"] = tr
    return warn


# ------------------------------------------------------------------ pages
@app.context_processor
def inject():
    prof = load_profile()
    pals = dict(PALETTES)
    if prof.get("brand_color"):
        pals = {AGENCY_KEY: palette_from_color(prof["brand_color"]), **pals}
    acct = None
    if MULTI and getattr(g, "user", None) and g.user["verified"]:
        acct = {"email": g.user["email"], "subscribed": A.is_subscribed(g.user), "free_left": A.free_left(g.user),
                "free_total": A.FREE_BROCHURES, "admin": A.is_admin(g.user), "price": A.PRICE_TEXT}
    return {"DESIGNS": DESIGNS, "PALETTES": pals, "LANGUAGES": LANGUAGES, "profile": prof,
            "MULTI": MULTI, "acct": acct, "FREE_N": A.FREE_BROCHURES}


@app.route("/healthz")
def healthz():
    return "ok"


@app.route("/")
def home():
    prof = load_profile()
    if not prof.get("name"):
        return redirect(url_for("profile_page", first=1))
    return render_template("home.html", jobs=list_jobs(), d=prof["defaults"], error=request.args.get("error"))


@app.route("/create", methods=["POST"])
def create():
    if MULTI and not A.can_create(g.user):
        return redirect(url_for("auth.subscribe"))
    f = request.form
    url = (f.get("url") or "").strip()
    source = (f.get("source") or "").strip()
    prof = load_profile()
    opts = {k: f.get(k) or prof["defaults"][k] for k in ("design", "palette", "orientation", "lang", "watermarks")}
    prof["defaults"].update(opts)
    save_profile(prof)
    if not url and not source:
        return redirect(url_for("home", error="Paste a listing link first."))
    if url and not re.match(r"^https?://", url):
        url = "https://" + url
    try:
        html = source or fetch_html(url)
        listing = parse_listing(html, url or "https://example.com/")
    except Exception as e:  # network or parsing trouble
        return redirect(url_for("home", error=f"Could not read that page ({e}). Try again, or paste the page source under 'Page won't open?'."))
    listing.pop("description_raw", None)

    jid = uuid.uuid4().hex[:12]
    d = jdir() / jid
    (d / "photos").mkdir(parents=True)
    srcs = P.download(listing.get("photos", []), str(d / "photos"), referer=url)
    res = P.process(srcs, str(d / "photos"), remove_watermarks=opts["watermarks"] == "remove")
    job = {
        "id": jid, "created": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"), "url": url,
        "design": opts["design"], "palette": opts["palette"], "orientation": opts["orientation"],
        "lang": "bg", "watermarks": opts["watermarks"], "box": res["box"], "photos": res["photos"],
        "credit": listing.get("source_credit", ""), "show_credit": True, "hero": 0,
        "original": listing, "listing": listing, "warnings": [],
    }
    if not srcs:
        job["warnings"].append("No photos could be downloaded from this page. You can still make the brochure, or try another link.")
    warn = apply_language(job, opts["lang"])
    if warn:
        job["warnings"].append(warn)
    save_job(job)
    if MULTI:
        A.count_brochure(g.user, jid, listing.get("title", ""))
    return redirect(url_for("job_page", jid=jid))


@app.route("/job/<jid>", methods=["GET", "POST"])
def job_page(jid):
    job = load_job(jid)
    if request.method == "POST":
        f = request.form
        L = job["listing"]
        for k in ("title", "location", "type", "price_note", "currency"):
            if k in f:
                L[k] = f.get(k, "").strip()
        for k in ("price", "old_price"):
            v = re.sub(r"[^\d.]", "", f.get(k, "").replace(",", "."))
            L[k] = float(v) if v else None
        L["params"] = {k: f.get("p_" + k, "").strip() for k in PARAM_ORDER if f.get("p_" + k, "").strip()}
        L["description"] = [p.strip() for p in re.split(r"\n\s*\n", f.get("description", "")) if p.strip()]
        L["features"] = [x.strip() for x in f.get("features", "").splitlines() if x.strip()]
        job["credit"] = f.get("credit", "").strip()
        job["show_credit"] = f.get("show_credit") == "on"
        for k in ("design", "palette", "orientation"):
            if f.get(k):
                job[k] = f[k]
        # photos
        changed_modes = False
        for i, ph in enumerate(job["photos"]):
            ph["use"] = f.get(f"use_{i}") == "on"
            mode = f.get(f"mode_{i}", ph.get("mode", "auto"))
            if mode != ph.get("mode", "auto"):
                ph["mode"] = mode
                changed_modes = True
        job["hero"] = int(f.get("hero", 0) or 0)
        if changed_modes:
            d = job_dir(jid) / "photos"
            for ph in job["photos"]:
                m = ph.get("mode", "auto")
                box = job.get("box")
                if m.startswith("crop") or m == "cover":
                    box = box or (0.0, 0.85, 1.0, 1.0)  # no mark found: assume bottom strip
                P.clean_photo(str(d / ph["src"]), str(d / ph["file"]), box, m)
                ph["action"] = P.plan_for(box) if m == "auto" else m
        # language change re-translates from the original listing (keeps price edits)
        new_lang = f.get("lang", job["lang"])
        job["warnings"] = []
        if new_lang != job["lang"]:
            keep = {k: L.get(k) for k in ("price", "old_price", "currency", "price_note")}
            warn = apply_language(job, new_lang)
            job["listing"].update(keep)
            if warn:
                job["warnings"].append(warn)
        save_job(job)
        if f.get("action") == "pdf":
            return redirect(url_for("job_pdf", jid=jid))
        return redirect(url_for("job_page", jid=jid, saved=1))
    prof = load_profile()
    ctx = render.build_context(job, prof, "", "", "")
    msg = client_message(job, ctx["prof"], ctx["d"])
    return render_template("job.html", job=job, L=job["listing"], PARAM_ORDER=PARAM_ORDER,
                           labels=LABELS["en"], msg=msg, saved=request.args.get("saved"))


def _html(job, mode="web"):
    prof = load_profile()
    ensure_profile_files(prof)
    if mode == "web":
        bases = (url_for("static", filename="").rstrip("/"), f"/files/{job['id']}", "/profile-files")
    else:
        bases = ((ROOT / "static").as_uri(), (jdir() / job["id"] / "photos").as_uri(), pdir().as_uri())
    return render.render_html(job, prof, *bases)


@app.route("/job/<jid>/preview")
def job_preview(jid):
    job = load_job(jid)
    html = _html(job, "web")
    zoom = 0.62 if job.get("orientation") == "landscape" else 0.82
    inject = f"<style>@media screen{{html,body{{background:#D9D7D2}}body{{zoom:{zoom};padding:20px 0}}}}</style></head>"
    return html.replace("</head>", inject, 1)


@app.route("/job/<jid>/pdf")
def job_pdf(jid):
    job = load_job(jid)
    d = job_dir(jid)
    html_path = d / "brochure.html"
    html_path.write_text(_html(job, "file"), "utf-8")
    # Rule: the file name never carries the original agency's name or site
    from studio.cleantext import clean_line
    lst = job["listing"]
    title = clean_line(lst.get("title", "") or "brochure",
                       [job.get("original", {}).get("source_agency", ""), job.get("original", {}).get("site", ""), job.get("credit", "")])
    name = re.sub(r"[^\w\-]+", "-", f"List-In {title or 'brochure'} {job['lang']}", flags=re.U).strip("-")[:120]
    pdf_path = d / f"{name}.pdf"
    render.html_to_pdf(str(html_path), str(pdf_path), landscape=job.get("orientation") == "landscape")
    # Open the PDF in the browser (inline) instead of a silent download:
    # on iPhone/iPad Safari an attachment only shows a tiny download icon.
    # From the PDF view the broker can share, save to Files or print.
    return send_file(pdf_path, mimetype="application/pdf", as_attachment=request.args.get("dl") == "1",
                     download_name=pdf_path.name)


@app.route("/job/<jid>/delete", methods=["POST"])
def job_delete(jid):
    shutil.rmtree(job_dir(jid), ignore_errors=True)
    return redirect(url_for("home"))


@app.route("/files/<jid>/<path:fn>")
def job_files(jid, fn):
    return send_from_directory(job_dir(jid) / "photos", fn)


def ensure_profile_files(prof: dict):
    """Online the server disk can be wiped on restart; photo and logo are kept in the database."""
    if not MULTI:
        return
    for k in ("photo", "logo"):
        fn = prof.get(k)
        if fn and not (pdir() / fn).exists():
            data = A.get_file(g.user["id"], fn)
            if data:
                (pdir() / fn).write_bytes(data)


@app.route("/profile-files/<path:fn>")
def profile_files(fn):
    ensure_profile_files(load_profile())
    return send_from_directory(pdir(), fn)


@app.route("/profile", methods=["GET", "POST"])
def profile_page():
    prof = load_profile()
    if request.method == "POST":
        f = request.form
        for k in ("name", "title", "agency", "badge", "phone", "email", "website", "address", "cta",
                  "name_latin", "title_latin", "address_latin", "badge_latin"):
            prof[k] = f.get(k, "").strip()
        for k in ("photo", "logo"):
            up = request.files.get(k)
            if up and up.filename:
                ext = os.path.splitext(secure_filename(up.filename))[1].lower() or ".png"
                if ext not in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
                    continue
                fn = f"{k}-{uuid.uuid4().hex[:6]}{ext}"
                up.save(pdir() / fn)
                if prof.get(k) and (pdir() / prof[k]).exists():
                    (pdir() / prof[k]).unlink()
                if MULTI:
                    if prof.get(k):
                        A.delete_file(g.user["id"], prof[k])
                    A.put_file(g.user["id"], fn, (pdir() / fn).read_bytes())
                prof[k] = fn
                if k == "logo":
                    prof["brand_color"] = logo_color(pdir() / fn) or prof.get("brand_color", "")
            if f.get(f"remove_{k}") == "on" and prof.get(k):
                (pdir() / prof[k]).unlink(missing_ok=True)
                if MULTI:
                    A.delete_file(g.user["id"], prof[k])
                prof[k] = ""
        bc = (f.get("brand_color") or "").strip()
        if f.get("brand_color_set") == "1" and re.fullmatch(r"#[0-9A-Fa-f]{6}", bc):
            prof["brand_color"] = bc.upper()
        if f.get("brand_color_clear") == "on":
            prof["brand_color"] = ""
        save_profile(prof)
        return redirect(url_for("home"))
    return render_template("profile.html", p=prof, first=request.args.get("first"))


def main():
    url = f"http://127.0.0.1:{PORT}"
    if os.environ.get("LISTIN_NO_BROWSER") != "1":
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"\n  List-In is running at {url}\n  Keep this window open while you work. Close it to stop List-In.\n")
    app.run(host=os.environ.get("LISTIN_HOST", "127.0.0.1"), port=PORT, debug=False, threaded=True)


if __name__ == "__main__":
    main()
