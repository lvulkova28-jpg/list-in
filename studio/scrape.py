"""Fetch a property listing page and pull out the facts a brochure needs.

Works in three layers:
1. Structured data (JSON-LD, OpenGraph) that most portals publish.
2. Site-specific helpers for the big Bulgarian portals (imot.bg for now).
3. Generic "Label: value" scanning of the visible text as a fallback.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .cleantext import clean_paragraphs, clean_line, split_features, CUT as CUT_RE

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Known portals: domain -> display name (used when the agency name is unknown)
SITE_NAMES = {
    "imot.bg": "imot.bg", "homes.bg": "homes.bg", "alo.bg": "alo.bg", "olx.bg": "OLX",
    "address.bg": "Address", "yavlena.com": "Явлена", "luximmo.bg": "Luximmo",
    "bulgarianproperties.bg": "Bulgarian Properties", "imoti.net": "imoti.net",
    "superimoti.bg": "SuperImoti", "arcoreal.bg": "Arco Real", "unique-estates.bg": "Unique Estates",
}


# ---------------------------------------------------------------- fetching
def fetch_html(url: str, timeout: int = 25) -> str:
    """Download the page. Falls back to a headless browser for JS-heavy sites."""
    html = ""
    try:
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "bg,en;q=0.8"},
                         timeout=timeout)
        r.raise_for_status()
        if not r.encoding or r.encoding.lower() in ("iso-8859-1", "ascii"):
            r.encoding = r.apparent_encoding
        html = r.text
    except Exception:
        html = ""
    if len(BeautifulSoup(html, "html.parser").get_text(" ", strip=True)) < 800:
        try:
            from .render import browser_html
            html = browser_html(url) or html
        except Exception:
            pass
    if not html:
        raise RuntimeError("Could not open the listing page. Check the link and your internet connection.")
    return html


# ---------------------------------------------------------------- helpers
NUM = r"\d{1,3}(?:[  .,]\d{3})+|\d+"


def _num(s: str | None) -> float | None:
    if not s:
        return None
    s = s.replace(" ", " ")
    m = re.search(NUM + r"(?:[.,]\d+)?", s)
    if not m:
        return None
    t = m.group(0)
    t = re.sub(r"[  ]", "", t)
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", t):
        t = re.sub(r"[.,]", "", t)
    t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def fmt_money(v: float | None, cur: str = "EUR") -> str:
    if v is None:
        return ""
    s = f"{v:,.0f}".replace(",", " ")
    sym = {"EUR": "€", "BGN": "лв.", "USD": "$"}.get(cur, cur)
    return f"{s} {sym}" if cur == "BGN" else f"{sym} {s}"


def _ld_objects(soup):
    out = []
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(sc.string or "")
        except Exception:
            continue
        stack = d if isinstance(d, list) else [d]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                out.append(o)
                for k in ("@graph", "itemOffered", "offers", "mainEntity"):
                    v = o.get(k)
                    if isinstance(v, list):
                        stack.extend(v)
                    elif isinstance(v, dict):
                        stack.append(v)
    return out


IMG_RE = re.compile(r"""(?:https?:)?//[^\s"'<>()]+?\.(?:jpe?g|webp|png)(?:\?[^\s"'<>()]*)?""", re.I)
SKIP_IMG = re.compile(r"logo|icon|sprite|avatar|banner|flag|placeholder|blank|pixel|thumb_|/thumbs?/|"
                      r"/small/|/med/|marker|map|qr|badge|button|\.svg", re.I)


def _abs(u: str, base: str) -> str:
    if u.startswith("//"):
        return "https:" + u
    return urljoin(base, u)


def _photo_key(u: str) -> str:
    """Key used to merge size variants of the same photo (big/small/big1...)."""
    name = urlparse(u).path.rsplit("/", 1)[-1]
    name = re.sub(r"\.(jpe?g|webp|png)$", "", name, flags=re.I)
    name = re.sub(r"[_-](\d{2,4}x\d{2,4}|small|medium|large|big|thumb|orig)$", "", name, flags=re.I)
    return name.lower()


def _size_score(u: str) -> int:
    s = 0
    for good, pts in (("big1", 5), ("big", 4), ("large", 4), ("orig", 5), ("full", 4), ("1920", 4), ("1600", 3), ("1200", 3)):
        if good in u.lower():
            s += pts
    for bad in ("small", "thumb", "med", "200x", "300x", "150x"):
        if bad in u.lower():
            s -= 5
    return s


def collect_photos(soup, html: str, base: str, preferred: list[str]) -> list[str]:
    cands: list[str] = list(preferred)
    for img in soup.find_all(["img", "source", "a"]):
        for attr in ("data-src", "data-lazy", "data-original", "data-large", "data-full", "href", "src", "srcset", "data-srcset"):
            v = img.get(attr)
            if not v:
                continue
            for part in v.split(","):
                u = part.strip().split(" ")[0]
                if IMG_RE.fullmatch(u) or IMG_RE.match(u):
                    cands.append(u)
    cands += IMG_RE.findall(html)
    best: dict[str, str] = {}
    order: list[str] = []
    for u in cands:
        u = _abs(u.replace("\\/", "/"), base)
        if SKIP_IMG.search(u):
            continue
        k = _photo_key(u)
        if k not in best:
            best[k] = u
            order.append(k)
        elif _size_score(u) > _size_score(best[k]):
            best[k] = u
    return [best[k] for k in order]


LABELS = {
    "area": r"(?:Площ|Квадратура|РЗП|Застроена площ|Обща площ|Living area|Area|Size)",
    "floor": r"(?:Етаж|Floor)",
    "construction": r"(?:Строителство|Конструкция|Вид строителство|Construction)",
    "rooms": r"(?:Брой стаи|Стаи|Спални|Bedrooms|Rooms)",
    "baths": r"(?:Бани|Санитарни възли|Bathrooms)",
    "year": r"(?:Година на строителство|Година|Year built)",
    "heating": r"(?:Отопление|Heating)",
    "stage": r"(?:Етап на строителство|Степен на завършеност|Акт|Статус)",
    "furnishing": r"(?:Обзавеждане|Furnished|Furnishing)",
    "exposure": r"(?:Изложение|Exposure)",
}

TYPE_WORDS = [
    ("едностаен", "1-стаен"), ("двустаен", "2-стаен"), ("тристаен", "3-стаен"), ("четиристаен", "4-стаен"),
    ("многостаен", "многостаен"), ("мезонет", "мезонет"), ("ателие", "ателие"), ("къща", "къща"),
    ("вила", "вила"), ("парцел", "парцел"), ("офис", "офис"), ("магазин", "магазин"),
    ("1-стаен", "1-стаен"), ("2-стаен", "2-стаен"), ("3-стаен", "3-стаен"), ("4-стаен", "4-стаен"),
]


def _label_scan(lines: list[str]) -> dict:
    found = {}
    for i, line in enumerate(lines):
        for key, pat in LABELS.items():
            if key in found:
                continue
            m = re.match(rf"^\s*{pat}\s*(?::\s*(.*)|$)", line, re.I)
            if not m:
                continue
            val = (m.group(1) or "").strip(" :")
            j = i + 1
            # value may continue on next short lines (e.g. "102 m" "2")
            while (not val or len(val) < 3 or val.endswith(",")) and j < len(lines) and j <= i + 4:
                nxt = lines[j].strip()
                if re.match(r"^[A-ZА-Я][^:]{1,30}:$", nxt):
                    break
                val = (val + " " + nxt).strip()
                j += 1
            if j < len(lines) and re.match(r"^\d{4}\s*г", lines[j].strip()):
                val += " " + lines[j].strip()
            if val and len(val) < 120:
                found[key] = val
    return found


# ---------------------------------------------------------------- site helpers
def _imot_bg(soup, data):
    p = soup.find(class_="adParams")
    if p:
        lines = [t for t in p.get_text("\n", strip=True).split("\n")]
        data["params"].update({k: v for k, v in _label_scan(lines).items() if k not in data["params"]})
    d = soup.select_one(".moreInfo .text")
    if d:
        data["description_raw"] = d.get_text("\n", strip=True)
    feats = soup.select(".carExtri .items div")
    if feats:
        data["features"] = [f.get_text(" ", strip=True) for f in feats if f.get_text(strip=True)]
    ag = soup.find(string=re.compile(r"^\s*Агенция:\s*$"))
    if ag:
        box = ag.parent.parent
        txt = [t for t in box.get_text("\n", strip=True).split("\n") if t.strip() and "Агенция" not in t]
        if txt:
            data["source_agency"] = txt[0]
    t = soup.find("h1")
    if t:
        data["title"] = t.get_text(" ", strip=True)
    loc = soup.find(class_="location")
    if loc:
        data["location"] = loc.get_text(" ", strip=True).replace("Виж карта", "").strip()


SITE_HELPERS = {"imot.bg": _imot_bg}


# ---------------------------------------------------------------- main
CUR = r"€|EUR|евро|лв\.?|BGN"


def _find_price(text: str):
    """First believable price: "€ 2 750", "2 750 €", "185 000 EUR". Number and currency
    must sit on the same line, so "2/11" next to "€ 2 750" is not read as 11."""
    cands = []
    for m in re.finditer(rf"(?:^|[^\w/])({CUR})[ \t\u00a0]*({NUM})(?![\d/])", text, re.I | re.M):
        cands.append((m.start(), m.group(2), m.group(1), text[m.end():m.end() + 12]))
    for m in re.finditer(rf"(?<![\d/.,])({NUM})[ \t\u00a0]*({CUR})", text, re.I):
        cands.append((m.start(), m.group(1), m.group(2), text[m.end():m.end() + 12]))
    for _, num, cur, after in sorted(cands):
        v = _num(num)
        if not v or v < 100 or re.match(r"\s*/\s*(кв|м|m)", after, re.I):
            continue
        return v, ("BGN" if cur.lower().startswith(("лв", "bgn")) else "EUR")
    return None, ""


AGENCY_WORDS = re.compile(r"агенция|недвижими имоти|real\s*estate|realty|estates?\b|properties|imoti|имоти", re.I)


def _split_title(title: str, site: str):
    """'Тристаен ... - Агенция за недвижими имоти в София - Sotheby's Realty' ->
    ('Тристаен ...', ['Агенция ...', "Sotheby's Realty"])."""
    parts = [p.strip() for p in re.split(r"\s+[-–|]\s+|\s+::\s+", title or "") if p.strip()]
    if len(parts) < 2:
        return title, []
    keep, drop = [parts[0]], []
    for p in parts[1:]:
        stem = re.sub(r"[^a-z]", "", (site or "").split(".")[0].lower())
        flat = re.sub(r"[^a-z]", "", p.lower())
        if AGENCY_WORDS.search(p) or (stem and len(stem) >= 4 and stem in flat):
            drop.append(p)
        elif not drop:
            keep.append(p)
    return " - ".join(keep), drop


def parse_listing(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    host = urlparse(url).netloc.lower().removeprefix("www.")
    site_key = next((k for k in SITE_NAMES if host == k or host.endswith("." + k)), host)

    data = {
        "url": url, "site": SITE_NAMES.get(site_key, host), "title": "", "location": "",
        "price": None, "currency": "EUR", "price_note": "", "params": {}, "features": [],
        "description_raw": "", "source_agency": "", "photos": [],
    }

    ld_images: list[str] = []
    for o in _ld_objects(soup):
        typ = o.get("@type")
        typ = typ if isinstance(typ, str) else " ".join(typ or [])
        if o.get("price") and data["price"] is None:
            data["price"] = _num(str(o.get("price")))
            data["currency"] = o.get("priceCurrency") or data["currency"]
        if any(t in typ for t in ("Product", "Residence", "Apartment", "House", "RealEstateListing", "SingleFamilyResidence", "Accommodation")):
            data["title"] = data["title"] or o.get("name", "")
            if isinstance(o.get("description"), str) and len(o["description"]) > 120:
                data["description_raw"] = data["description_raw"] or o["description"]
            fs = o.get("floorSize")
            if isinstance(fs, dict) and fs.get("value"):
                data["params"].setdefault("area", f"{fs['value']} м²")
        img = o.get("image")
        if isinstance(img, str):
            ld_images.append(img)
        elif isinstance(img, list):
            ld_images += [i if isinstance(i, str) else i.get("url", "") for i in img if i]
        org = o.get("seller") or o.get("offeredBy") or o.get("broker")
        if isinstance(org, dict) and org.get("name"):
            data["source_agency"] = data["source_agency"] or org["name"]

    def meta(*names):
        for n in names:
            m = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if m and m.get("content"):
                return m["content"].strip()
        return ""

    og_title = meta("og:title") or (soup.title.get_text(strip=True) if soup.title else "")
    og_desc = meta("og:description", "description")
    og_img = meta("og:image")
    if og_img:
        ld_images.insert(0, og_img)
    if not data["source_agency"]:
        data["source_agency"] = meta("og:site_name")

    if site_key in SITE_HELPERS:
        SITE_HELPERS[site_key](soup, data)

    # strip noise before text scanning
    for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "form"]):
        tag.decompose()
    lines = [l.strip() for l in soup.get_text("\n", strip=True).split("\n") if l.strip()]
    for k, v in _label_scan(lines).items():
        data["params"].setdefault(k, v)

    title_src = data["title"] or og_title or ""
    title_src, title_names = _split_title(title_src, host)
    data["title"] = title_src
    data["agency_names"] = title_names

    if data["price"] is None:
        data["price"], cur = _find_price("\n".join([title_src, og_desc] + lines[:400]))
        if cur:
            data["currency"] = cur
    full = " ".join(lines)
    if re.search(r"без\s+ДДС", full, re.I):
        data["price_note"] = "без ДДС"
    elif re.search(r"с\s+(включен\s+)?ДДС", full, re.I):
        data["price_note"] = "с ДДС"
    elif re.search(r"не се начислява ДДС|освободен от ДДС", full, re.I):
        data["price_note"] = "не се начислява ДДС"

    if "area" not in data["params"]:
        m = re.search(rf"({NUM}(?:[.,]\d+)?)\s*(кв\.?\s?м|м2|м²|m2|m²|sq\.?\s?m)", title_src + " " + og_desc + " " + full[:4000], re.I)
        if m:
            data["params"]["area"] = m.group(1) + " м²"
    if "area" in data["params"]:
        a = _num(data["params"]["area"])
        data["params"]["area"] = f"{a:g} м²" if a else data["params"]["area"]

    low = (title_src + " " + og_desc).lower()
    for w, label in TYPE_WORDS:
        if w in low:
            data["type"] = label
            break
    else:
        data["type"] = ""

    if not data["location"]:
        # "град София," on one line, the district on the next (many agency sites)
        for i, l in enumerate(lines[:200]):
            if re.match(r"^(град|гр\.|село|с\.|к\.к\.)\s*\S", l) and len(l) < 40:
                loc = l.strip(" ,")
                nxt = lines[i + 1].strip(" ,") if i + 1 < len(lines) else ""
                if nxt and len(nxt) < 40 and not re.search(r"\d", nxt):
                    loc += ", " + nxt
                data["location"] = loc
                break
    if not data["location"]:
        m = re.search(r"(?:в|,)\s*((?:град|гр\.|село|с\.|к\.к\.)\s*[^,/\-]+(?:,\s*[^,/\-]+)?)", title_src)
        if m:
            data["location"] = m.group(1).strip()

    if not data["description_raw"]:
        # biggest text block on the page
        best = ""
        for el in soup.find_all(["div", "section", "article", "p"]):
            t = el.get_text("\n", strip=True)
            if 200 < len(t) < 6000 and len(t) > len(best) and t.count("\n") < 60 and \
                    re.search(r"[а-яА-Я]{4}|[a-z]{4}", t) and "©" not in t:
                kids = el.find_all(["div", "section"], recursive=False)
                if len(kids) <= 3:
                    best = t
        data["description_raw"] = best or og_desc

    data["photos"] = collect_photos(BeautifulSoup(html, "html.parser"), html, url, ld_images)[:40]
    return finalize(data)


def finalize(data: dict) -> dict:
    """Clean text of the other agency's contacts and build brochure-ready fields."""
    agency = data.get("source_agency") or ""
    names = [n for n in data.pop("agency_names", []) if not re.match(r"(?i)агенция", n)]
    if not agency and names:
        agency = names[-1]
        data["source_agency"] = agency
    extra = [agency, data.get("site", "")] + names
    raw = data.get("description_raw", "")
    raw = re.split(CUT_RE, raw)[0] if raw else raw
    raw, feats = split_features(raw)
    if not data.get("features"):
        data["features"] = feats
    data["description"] = clean_paragraphs(raw, extra)
    data["features"] = [f for f in (clean_line(x, extra) for x in data.get("features", [])) if f][:12]
    data["title"] = clean_line(data.get("title", ""), extra) or "Имот"
    t = re.sub(r"\s*[-–]\s*\d[\d ]*\s*(кв\.м|м²).*$", "", data["title"])
    t = re.sub(r"\s*(Обява|Обява №|ID)\s*:?\s*\w+$", "", t)
    t = re.sub(r"^(Продава|Продажба на|Продажба|For sale|Sale)\s+", "", t, flags=re.I)
    if data.get("location") and data["location"] in t:
        t = t.replace(data["location"], "").strip(" ,-–")
        t = re.sub(r"\s+(в|град|гр\.)$", "", t)
    if t.isupper() or re.match(r"^\d-СТАЕН", t):
        t = t.capitalize()
    t = re.sub(r"^(\d)-стаен$", r"\1-стаен апартамент", t, flags=re.I)
    data["title"] = t or "Имот"
    data["price_text"] = fmt_money(data.get("price"), data.get("currency", "EUR"))
    area = _num(data["params"].get("area", ""))
    if area and data.get("price"):
        data["price_per_m2"] = fmt_money(round(data["price"] / area), data.get("currency", "EUR")) + "/м²"
    else:
        data["price_per_m2"] = ""
    data["source_credit"] = agency or data.get("site", "")
    return data


def scrape(url: str) -> dict:
    if not re.match(r"^https?://", url or ""):
        url = "https://" + (url or "").strip()
    return parse_listing(fetch_html(url), url)
