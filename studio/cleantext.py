"""Remove the listing agency's contact details from scraped text.

The brochure carries only the user's own contacts, so phones, e-mails, web
addresses, reference numbers, the source agency's name and "call us" lines
are stripped from the description and features.
"""
from __future__ import annotations

import re

PHONE = re.compile(r"(?:(?:\+|00)\s?359|\b0)[\s\-/.]?(?:\d[\s\-/.]?){7,10}\d\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+\.(?:bg|com|eu|net|org)\b\S*", re.I)
REF = re.compile(r"(?:реф(?:ерентен)?\.?\s*(?:№|номер|no\.?)?|ref(?:erence)?\.?\s*(?:no\.?|#|№)?|код на (?:имота|офертата)|оферта\s*№|ID)\s*[:#]?\s*[\w\-/]+", re.I)

DROP_LINE = re.compile(
    r"за контакт|обадете се|свържете се|позвънете|за повече информация|за оглед|"
    r"за огледи|комисион|контакти?\s*:|тел\.?\s*:|телефон|e-?mail|имейл|viber|whatsapp|"
    r"нашата агенция|агенция\s+[„\"«A-ZА-Я]|брокер[ъа]?\s*:|consultant|call us|contact us|"
    r"commission|our agency|офертата е валидна|изпратете запитване",
    re.I)


# Website buttons and the contact box that agency pages put after the description.
# Everything from the first of these on is not part of the description.
CUT = re.compile(
    r"Виж повече|Отпечатай (?:офертата|обявата)|Интересувате се от (?:този|имота)|Изпрати запитване|"
    r"Профил на брокера|Покажи всички\s*\(|Обадете ни се|Свържете се с (?:нас|брокер|консултант)|"
    r"Запази огледа|Сподели (?:обявата|офертата)|Добави в любими|Request (?:info|a viewing)|Show more|Print",
    re.I)
HEADING_START = re.compile(r"^\s*(Описание на имота|Описание|Description)\s*:?\s*", re.I)
APOS = "'’`´"


def _norm(w: str) -> str:
    return re.sub(rf"[{APOS}]", "", w.lower())


def _agency_words(names: list[str] | None) -> set:
    ws = set()
    for n in names or []:
        for w in re.findall(rf"[\w{APOS}&]+", n or ""):
            if len(w) >= 3:
                ws.add(_norm(w))
    return ws


def strip_agency(t: str, names: list[str] | None) -> str:
    """Remove the agency name, also when its words come in another order
    ('BULGARIA SOTHEBY'S INTERNATIONAL REALTY' for "Sotheby's International Realty Bulgaria").
    Two or more agency words in a row are removed; a lone common word ('Bulgaria Mall') stays."""
    for n in names or []:
        n = (n or "").strip()
        if len(n) >= 3:
            t = re.sub(re.escape(n), "", t, flags=re.I)
            t = re.sub(re.escape(n).replace("\\'", f"[{APOS}]").replace("’", f"[{APOS}]"), "", t, flags=re.I)
    ws = _agency_words(names)
    if not ws:
        return t
    tok = re.compile(rf"[\w{APOS}&]+")
    spans, run = [], []
    for m in tok.finditer(t):
        gap = t[run[-1].end():m.start()] if run else ""
        if _norm(m.group(0)) in ws and (not run or re.fullmatch(r"[\s,\-–]*", gap)):
            run.append(m)
        else:
            if len(run) >= 2:
                spans.append((run[0].start(), run[-1].end()))
            run = [m] if _norm(m.group(0)) in ws else []
    if len(run) >= 2:
        spans.append((run[0].start(), run[-1].end()))
    for a, b in reversed(spans):
        t = t[:a] + t[b:]
    return t


def clean_line(text: str, names: list[str] | None = None) -> str:
    if not text:
        return ""
    t = strip_agency(text, names)
    t = EMAIL.sub("", t)
    t = URL.sub("", t)
    t = PHONE.sub("", t)
    t = REF.sub("", t)
    t = re.sub(r"\s{2,}", " ", t)
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    t = re.sub(r"(^[\s,.;:\-–|]+|[\s,;:\-–|]+$)", "", t)
    return t.strip()


def clean_paragraphs(text: str, names: list[str] | None = None, max_chars: int = 2200) -> list[str]:
    """Return clean paragraphs. Short shouty lines (e.g. 'АКТ 14!') are kept as-is."""
    if not text:
        return []
    m = CUT.search(text)
    if m:
        text = text[:m.start()]
    text = HEADING_START.sub("", text)
    raw_lines = [l.strip() for l in re.split(r"\n+", text)]
    paras: list[str] = []
    buf: list[str] = []
    for line in raw_lines + [""]:
        if not line or (buf and len(" ".join(buf)) > 260):
            if buf:
                paras.append(" ".join(buf))
                buf = []
            if not line:
                continue
        if DROP_LINE.search(line):
            continue
        if line.isupper() and len(line) < 45 and not re.search(r"\d", line):
            # section heading such as "ХАРАКТЕРИСТИКИ НА ИМОТА": start a new paragraph
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        line = re.sub(r";\s*$", ".", line)
        if PHONE.search(line) and len(PHONE.sub("", line).strip()) < 25:
            continue
        c = clean_line(line, names)
        if len(c) < 3:
            continue
        # "<Agency> представя на Вашето внимание ..." -> "Представяме на Вашето внимание ..."
        c = re.sub(r"^представя(ме)?\b", "Представяме", c)
        c = re.sub(r"^presents\b", "We present", c)
        buf.append(c)
    # merge tiny fragments, keep total length sane
    out: list[str] = []
    total = 0
    for p in paras:
        if total + len(p) > max_chars:
            cut = p[: max(0, max_chars - total)]
            cut = cut.rsplit(". ", 1)[0] + "." if ". " in cut else ""
            if cut:
                out.append(cut)
            break
        out.append(p)
        total += len(p)
    return out


def split_features(text: str) -> tuple[str, list[str]]:
    """Agency pages often end the description with a run of short amenity lines
    ('Асансьор', 'Охрана', ...). Move runs of 4+ such lines out into features."""
    if not text:
        return text, []
    lines = [l.strip() for l in text.split("\n")]
    keep, feats, run = [], [], []

    def flush():
        if len(run) >= 4:
            feats.extend(run)
        else:
            keep.extend(run)
        run.clear()

    for l in lines:
        if l and len(l) <= 35 and not re.search(r"[.;:!?]$", l) and not l.isupper() and not re.search(r"\d{3}", l):
            run.append(l)
        else:
            flush()
            keep.append(l)
    flush()
    seen, out = set(), []
    for f in feats:
        k = f.lower()
        if k not in seen:
            seen.add(k)
            out.append(f)
    return "\n".join(keep), out
