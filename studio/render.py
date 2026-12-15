"""Turn a listing + profile into brochure HTML and PDF."""
from __future__ import annotations

import os
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .designs import DESIGNS, PALETTES, LABELS, PARAM_ORDER

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
env = Environment(loader=FileSystemLoader(str(HERE / "brochures")), autoescape=select_autoescape(["html"]))


def _num(s):
    from .scrape import _num as n
    return n(s)


def build_context(job: dict, profile: dict, static_base: str, job_base: str, profile_base: str) -> dict:
    lang = job.get("lang", "bg")
    L = LABELS[lang]
    d = dict(job["listing"])
    from .designs import PALETTE_ALIASES, AGENCY_KEY, palette_from_color
    pkey = PALETTE_ALIASES.get(job.get("palette"), job.get("palette"))
    if pkey == AGENCY_KEY and profile.get("brand_color"):
        P = palette_from_color(profile["brand_color"])
    else:
        P = PALETTES.get(pkey, PALETTES["scheme1"])

    # prices / discount (from the luximmo-offer skill: crossed-out old price, % badge, saving)
    from .scrape import fmt_money
    cur = d.get("currency", "EUR")
    price = _num(str(d.get("price") or "")) if d.get("price") not in (None, "") else None
    d["price_text"] = fmt_money(price, cur) if price else d.get("price_text", "")
    old = _num(str(d.get("old_price") or "")) if d.get("old_price") else None
    if old and price and old > price:
        d["old_price_text"] = fmt_money(old, cur)
        d["discount_pct"] = round((old - price) / old * 100)
        d["saving_text"] = fmt_money(old - price, cur)
    area = _num(d.get("params", {}).get("area", ""))
    d["price_per_m2"] = (fmt_money(round(price / area), cur) + "/м²") if (price and area) else ""
    if lang != "bg":
        from .designs import PRICE_NOTES
        d["price_note"] = PRICE_NOTES.get(d.get("price_note", ""), {}).get(lang, d.get("price_note", ""))

    facts = []
    if d.get("type"):
        facts.append({"key": "rooms", "label": L["type"], "value": d["type"]})
    for k in PARAM_ORDER:
        v = (d.get("params") or {}).get(k)
        if v:
            if k == "rooms" and d.get("type"):
                continue
            facts.append({"key": k, "label": L.get(k, k), "value": v})
    tiles = []
    if d.get("price_text"):
        tiles.append({"label": L["price"], "value": d["price_text"]})
    for k in ("area", "floor", "rooms", "construction"):
        v = (d.get("params") or {}).get(k)
        if v and len(tiles) < 3 and len(v) < 22:
            tiles.append({"label": L[k], "value": v})
    if len(tiles) < 3 and d.get("type"):
        tiles.append({"label": L["type"], "value": d["type"]})

    credit = job.get("credit", d.get("source_credit", ""))
    photos = []
    for ph in job.get("photos", []):
        if ph.get("use", True):
            photos.append({"url": f"{job_base}/{ph['file']}", "credit": credit if job.get("show_credit", True) else ""})
    # hero first
    hero = job.get("hero", 0)
    if 0 < hero < len(photos):
        photos.insert(0, photos.pop(hero))

    prof = dict(profile)
    if lang != "bg":
        prof["cta"] = ""  # the custom line is Bulgarian; use the standard line in this language
    if lang not in ("bg", "ru"):  # Latin-script brochure: use the Latin versions if given
        for k in ("name", "title", "address", "badge"):
            if prof.get(k + "_latin"):
                prof[k] = prof[k + "_latin"]
    prof["photo_url"] = f"{profile_base}/{prof['photo']}" if prof.get("photo") else ""
    prof["logo_url"] = f"{profile_base}/{prof['logo']}" if prof.get("logo") else ""

    kicker = " · ".join(x for x in [(d.get("location") or "").split(",")[-1].strip(), d.get("type") or "", (d.get("params") or {}).get("area", "")] if x).upper()
    import datetime
    today = datetime.date.today().strftime("%m.%Y")
    return {"lang": lang, "L": L, "P": P, "d": d, "facts": facts, "tiles": tiles, "photos": photos, "kicker": kicker, "today": today,
            "prof": prof, "static": static_base}


def render_html(job: dict, profile: dict, static_base: str, job_base: str, profile_base: str) -> str:
    design = job.get("design", "skyline")
    if design not in DESIGNS:
        design = "skyline"
    ctx = build_context(job, profile, static_base, job_base, profile_base)
    suffix = "_l" if job.get("orientation") == "landscape" else ""
    if suffix and not (HERE / "brochures" / f"{design}{suffix}.html").exists():
        suffix = ""  # portrait-only design
    return env.get_template(f"{design}{suffix}.html").render(**ctx)


# ------------------------------------------------------------ browser
# Small servers (e.g. Render free, 512 MB) need Chromium kept lean.
_ARGS = ["--disable-dev-shm-usage", "--disable-gpu", "--no-zygote"] if os.environ.get("LISTIN_SERVER") == "1" else []


def _launch(p):
    exe = os.environ.get("CHROMIUM_PATH")
    if exe:
        return p.chromium.launch(executable_path=exe, args=_ARGS)
    try:
        return p.chromium.launch(args=_ARGS)
    except Exception:
        # Fall back to an installed Chrome / Edge on the computer
        for ch in ("chrome", "msedge"):
            try:
                return p.chromium.launch(channel=ch)
            except Exception:
                continue
        raise


def _wait_fit(page):
    """Wait until the page has trimmed overflowing text to whole sentences."""
    try:
        page.wait_for_function("window.__fitDone === true", timeout=8000)
    except Exception:
        pass


def html_to_pdf(html_path: str, pdf_path: str, landscape: bool = False) -> str:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = _launch(p)
        page = b.new_page()
        page.goto(Path(html_path).resolve().as_uri(), wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        _wait_fit(page)
        page.pdf(path=pdf_path, prefer_css_page_size=True, print_background=True,
                 landscape=landscape, margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        b.close()
    return pdf_path


def html_to_png(html_path: str, png_path: str, width=900) -> str:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = _launch(p)
        page = b.new_page(viewport={"width": width, "height": 1200})
        page.goto(Path(html_path).resolve().as_uri(), wait_until="networkidle")
        _wait_fit(page)
        page.screenshot(path=png_path, full_page=True)
        b.close()
    return png_path


def browser_html(url: str) -> str:
    from playwright.sync_api import sync_playwright
    from .scrape import UA
    with sync_playwright() as p:
        b = _launch(p)
        page = b.new_page(user_agent=UA)
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        html = page.content()
        b.close()
    return html
