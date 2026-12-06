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
REF = re.compile(r"(?:реф(?:ерентен)?\.?\s*(?:№|номер|no\.?)?|ref(?:erence)?\.?\s*(?:no\.?|#)?|код на (?:имота|офертата)|оферта\s*№|ID)\s*[:#]?\s*[\w\-/]+", re.I)

DROP_LINE = re.compile(
    r"за контакт|обадете се|свържете се|позвънете|за повече информация|за оглед|"
    r"за огледи|комисион|контакти?\s*:|тел\.?\s*:|телефон|e-?mail|имейл|viber|whatsapp|"
    r"нашата агенция|агенция\s+[„\"«A-ZА-Я]|брокер[ъа]?\s*:|consultant|call us|contact us|"
    r"commission|our agency|офертата е валидна|изпратете запитване",
    re.I)


def clean_line(text: str, names: list[str] | None = None) -> str:
    if not text:
        return ""
    t = text
    for n in names or []:
        n = (n or "").strip()
        if len(n) >= 3:
            t = re.sub(re.escape(n), "", t, flags=re.I)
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
        if PHONE.search(line) and len(PHONE.sub("", line).strip()) < 25:
            continue
        c = clean_line(line, names)
        if len(c) < 3:
            continue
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
