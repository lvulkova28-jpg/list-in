"""Translate listing text into the brochure language.

Uses Google's free web translation endpoint (no key needed). If it fails,
the original text is kept and the app shows a warning so the broker can
edit the text by hand.
"""
from __future__ import annotations

import re

import requests

ENDPOINT = "https://translate.googleapis.com/translate_a/single"
SEP = "\n"


def _call(text: str, target: str, source: str) -> str:
    r = requests.get(ENDPOINT, params={"client": "gtx", "sl": source, "tl": target, "dt": "t", "q": text},
                     timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    data = r.json()
    return "".join(seg[0] for seg in data[0] if seg and seg[0])


def translate_texts(texts: list[str], target: str, source: str = "auto") -> list[str]:
    """Translate a list of strings, keeping the order and count."""
    if not texts:
        return []
    out: list[str] = []
    chunk: list[str] = []
    size = 0

    def flush():
        nonlocal chunk, size
        if not chunk:
            return
        joined = SEP.join(t.replace("\n", " ") for t in chunk)
        res = _call(joined, target, source).split(SEP)
        if len(res) != len(chunk):  # fall back to one by one
            res = [_call(t, target, source) for t in chunk]
        out.extend(r.strip() for r in res)
        chunk, size = [], 0

    for t in texts:
        if size + len(t) > 3500:
            flush()
        chunk.append(t or "")
        size += len(t or "") + 1
    flush()
    return out


# Common Bulgarian portal terms that machine translation gets wrong.
GLOSSARY = {
    "тухла": {"en": "Brick building", "de": "Massivbau (Ziegel)", "es": "Construcción de ladrillo", "ru": "Кирпичный дом"},
    "панел": {"en": "Panel building", "de": "Plattenbau", "es": "Edificio de paneles", "ru": "Панельный дом"},
    "епк": {"en": "Monolithic concrete (EPK)", "de": "Monolithbeton (EPK)", "es": "Hormigón monolítico (EPK)", "ru": "Монолит (ЕПК)"},
    "асансьор": {"en": "Lift", "de": "Aufzug", "es": "Ascensor", "ru": "Лифт"},
    "възможност за дан. кредит": {"en": "Mortgage possible", "de": "Finanzierung möglich", "es": "Posibilidad de hipoteca", "ru": "Возможна ипотека"},
    "обзаведен": {"en": "Furnished", "de": "Möbliert", "es": "Amueblado", "ru": "С мебелью"},
    "необзаведен": {"en": "Unfurnished", "de": "Unmöbliert", "es": "Sin amueblar", "ru": "Без мебели"},
    "полуобзаведен": {"en": "Partly furnished", "de": "Teilmöbliert", "es": "Semiamueblado", "ru": "Частично с мебелью"},
    "тец": {"en": "Central heating", "de": "Fernwärme", "es": "Calefacción central", "ru": "Центральное отопление"},
    "газ": {"en": "Gas heating", "de": "Gasheizung", "es": "Calefacción de gas", "ru": "Газовое отопление"},
    "гараж": {"en": "Garage", "de": "Garage", "es": "Garaje", "ru": "Гараж"},
    "паркомясто": {"en": "Parking space", "de": "Stellplatz", "es": "Plaza de aparcamiento", "ru": "Парковочное место"},
}


def _glossary(t: str, target: str) -> str | None:
    g = GLOSSARY.get((t or "").strip().lower().rstrip("."))
    return g.get(target) if g else None


def translate_listing(listing: dict, target: str) -> tuple[dict, str]:
    """Return (translated copy, warning). Bulgarian source is assumed but detected."""
    d = dict(listing)
    d["params"] = dict(listing.get("params") or {})
    if target == "bg" and not listing.get("_translated_from"):
        return d, ""
    src = listing.get("_original") or listing
    keys = ["title", "location", "type"]
    pkeys = [k for k, v in (src.get("params") or {}).items() if v]
    texts = [src.get(k, "") or "" for k in keys]
    texts += [src["params"][k] for k in pkeys]
    texts += list(src.get("features") or [])
    texts += list(src.get("description") or [])
    try:
        fixed = {i: _glossary(t, target) for i, t in enumerate(texts)}
        todo = [t for i, t in enumerate(texts) if not fixed[i]]
        done = iter(translate_texts(todo, target) if todo else [])
        tr = [fixed[i] or next(done) for i in range(len(texts))]
    except Exception:
        return d, "Automatic translation is not available right now. The text stays in the original language; you can edit it below."
    i = 0
    for k in keys:
        d[k] = tr[i]; i += 1
    for k in pkeys:
        d["params"][k] = tr[i]; i += 1
    nf = len(src.get("features") or [])
    d["features"] = tr[i:i + nf]; i += nf
    d["description"] = tr[i:]
    for k, v in list(d["params"].items()):
        d["params"][k] = re.sub(r"\bм²|\bм2|кв\.\s?м", "m²", v) if target not in ("bg", "ru") else v
    return d, ""
