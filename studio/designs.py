"""Brochure designs, colour palettes and label translations."""

DESIGNS = {
    "skyline": {"name": "Skyline", "desc": "Bold modern, big framed hero photo"},
    "maison": {"name": "Maison", "desc": "Elegant serif, calm and luxurious (Luximmo offer style)"},
    "studio": {"name": "Studio", "desc": "Fresh colour blocks and photo collage"},
    "noir": {"name": "Noir", "desc": "Black and white editorial, big headlines, photo mosaic (portrait)"},
}

# palettes that were removed: old jobs fall back to the nearest one
PALETTE_ALIASES = {"scheme3": "forest_sand", "navy_orange": "scheme1", "teal_coral": "scheme2",
                   "charcoal_gold": "mono_blue", "burgundy_blush": "bordeaux_cream"}
AGENCY_KEY = "agency"


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(c * 255))) for c in rgb)


def palette_from_color(hex_color: str) -> dict:
    """Build a full palette from one brand colour (e.g. taken from the agency logo)."""
    import colorsys
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    grey = sat < 0.12
    if light < 0.42:  # dark brand colour: it leads, a lighter tone of it is the accent
        primary = (r, g, b)
        accent = colorsys.hls_to_rgb(hue, 0.55, 0.0 if grey else min(max(sat, 0.4), 0.5))
    else:             # bright brand colour: it is the accent, a deep tone of it leads
        primary = colorsys.hls_to_rgb(hue, 0.2, 0.0 if grey else 0.3)
        accent = (r, g, b)
    soft = colorsys.hls_to_rgb(hue, 0.93, 0.0 if grey else 0.35)
    mid = colorsys.hls_to_rgb(hue, 0.6, 0.0 if grey else 0.25)
    ink = colorsys.hls_to_rgb(hue, 0.13, 0.0 if grey else 0.25)
    ar, ag, ab = accent
    lum = 0.2126 * ar + 0.7152 * ag + 0.0722 * ab
    pal = {"name": "My agency colour", "primary": _hex(primary), "accent": _hex(accent), "soft": _hex(soft),
           "mid": _hex(mid), "paper": "#FFFFFF", "ink": _hex(ink), "brand": "#" + h.upper()}
    if lum > 0.55:
        pal["on_accent"] = _hex(primary)
    return pal


def logo_color(path) -> str:
    """Main colour of a logo image (PNG/JPG/WebP), ignoring white/transparent background. '' if none."""
    try:
        from PIL import Image
        import colorsys
        from collections import Counter
        im = Image.open(path).convert("RGBA")
        im.thumbnail((96, 96))
        px = [p[:3] for p in im.getdata() if p[3] > 128 and not all(c > 232 for c in p[:3])]
        if not px:
            return ""
        def sat(p):
            return colorsys.rgb_to_hls(*(c / 255 for c in p))[2]
        strong = [p for p in px if sat(p) > 0.25 and 20 < sum(p) / 3 < 235]
        pool = strong if len(strong) > 0.02 * len(px) else px
        q = Counter((p[0] // 16, p[1] // 16, p[2] // 16) for p in pool).most_common(1)[0][0]
        group = [p for p in pool if (p[0] // 16, p[1] // 16, p[2] // 16) == q]
        avg = [sum(c[i] for c in group) / len(group) for i in range(3)]
        return "#%02X%02X%02X" % tuple(round(v) for v in avg)
    except Exception:
        return ""

# primary = dark brand colour, accent = highlight, soft = light tint, paper = page, ink = text
PALETTES = {
    "scheme1": {"name": "Navy & Yellow (scheme 1)", "primary": "#343752", "accent": "#FAD12B", "on_accent": "#343752", "soft": "#E4ECF4", "mid": "#90ACC7", "paper": "#FFFFFF", "ink": "#23253A"},
    "scheme2": {"name": "Teal & Taupe (scheme 2)", "primary": "#075773", "accent": "#A5978A", "soft": "#ECEAE7", "mid": "#79868D", "paper": "#FFFFFF", "ink": "#1F2B31"},
    "bordeaux_cream": {"name": "Bordeaux & Cream", "primary": "#7E272B", "accent": "#BF9E4F", "soft": "#EFE6D8", "mid": "#B07A6E", "paper": "#F7F5EE", "ink": "#2A1416"},
    "navy_red": {"name": "Navy & Red", "primary": "#1E2939", "accent": "#C8202F", "soft": "#E6E9EF", "mid": "#6B7A90", "paper": "#FFFFFF", "ink": "#1A2230"},
    "luxe_brown": {"name": "Luxe Brown", "primary": "#4A3426", "accent": "#B08D57", "soft": "#F1E9DD", "mid": "#C9B08A", "paper": "#FBF8F3", "ink": "#2B2019"},
    "forest_sand": {"name": "Forest & Sand", "primary": "#1F3B2D", "accent": "#C8A97E", "soft": "#ECE6DA", "mid": "#7F9A86", "paper": "#FFFFFF", "ink": "#1D2A22"},
    "mono_blue": {"name": "Black & Steel Blue", "primary": "#121212", "accent": "#56708F", "soft": "#ECEEF1", "mid": "#8E9AAB", "paper": "#FFFFFF", "ink": "#161616"},
}

LABELS = {
    "bg": {
        "for_sale": "Продава", "price": "Цена", "area": "Площ", "floor": "Етаж", "construction": "Строителство",
        "rooms": "Стаи", "baths": "Бани", "year": "Година", "heating": "Отопление", "stage": "Етап",
        "furnishing": "Обзавеждане", "exposure": "Изложение", "type": "Тип", "location": "Локация",
        "per_m2": "на м²", "description": "Описание", "features": "Особености", "gallery": "Галерия",
        "contact": "Свържете се с мен", "your_agent": "Вашият консултант", "photo": "Снимка",
        "cta": "Свържете се с мен, за да организираме оглед в удобно за Вас време или да получите повече информация за имота.",
        "key_facts": "Основни параметри", "offer": "Оферта", "price_from": "Цена", "more": "Повече за имота",
        "call": "Обадете се", "page": "Стр.",
    },
    "en": {
        "for_sale": "For sale", "price": "Price", "area": "Area", "floor": "Floor", "construction": "Construction",
        "rooms": "Rooms", "baths": "Bathrooms", "year": "Year", "heating": "Heating", "stage": "Stage",
        "furnishing": "Furnishing", "exposure": "Exposure", "type": "Type", "location": "Location",
        "per_m2": "per m²", "description": "Description", "features": "Features", "gallery": "Gallery",
        "contact": "Get in touch", "your_agent": "Your agent", "photo": "Photo",
        "cta": "Contact me to arrange a viewing at a time that suits you, or for more information about the property.",
        "key_facts": "Key facts", "offer": "Offer", "price_from": "Price", "more": "About the property",
        "call": "Call", "page": "Page",
    },
}

PARAM_ORDER = ["area", "rooms", "floor", "construction", "stage", "year", "baths", "heating", "furnishing", "exposure"]

LABELS["ru"] = {
    "for_sale": "Продажа", "price": "Цена", "area": "Площадь", "floor": "Этаж", "construction": "Тип здания",
    "rooms": "Комнаты", "baths": "Ванные", "year": "Год", "heating": "Отопление", "stage": "Стадия",
    "furnishing": "Мебель", "exposure": "Ориентация", "type": "Тип", "location": "Расположение",
    "per_m2": "за м²", "description": "Описание", "features": "Особенности", "gallery": "Галерея",
    "contact": "Свяжитесь со мной", "your_agent": "Ваш консультант", "photo": "Фото",
    "cta": "Свяжитесь со мной, чтобы договориться о просмотре в удобное для Вас время или получить больше информации об объекте.",
    "key_facts": "Основные параметры", "offer": "Предложение", "price_from": "Цена", "more": "Подробнее об объекте",
    "call": "Звоните", "page": "Стр.", "exclusive": "Эксклюзивное предложение", "save": "Вы экономите",
}
LABELS["de"] = {
    "for_sale": "Zu verkaufen", "price": "Preis", "area": "Fläche", "floor": "Etage", "construction": "Bauweise",
    "rooms": "Zimmer", "baths": "Bäder", "year": "Baujahr", "heating": "Heizung", "stage": "Baustand",
    "furnishing": "Möblierung", "exposure": "Ausrichtung", "type": "Typ", "location": "Lage",
    "per_m2": "pro m²", "description": "Beschreibung", "features": "Ausstattung", "gallery": "Galerie",
    "contact": "Kontaktieren Sie mich", "your_agent": "Ihre Ansprechperson", "photo": "Foto",
    "cta": "Kontaktieren Sie mich für eine Besichtigung zu einem für Sie passenden Termin oder für weitere Informationen zur Immobilie.",
    "key_facts": "Eckdaten", "offer": "Angebot", "price_from": "Preis", "more": "Mehr zur Immobilie",
    "call": "Rufen Sie an", "page": "Seite", "exclusive": "Exklusives Angebot", "save": "Sie sparen",
}
LABELS["es"] = {
    "for_sale": "En venta", "price": "Precio", "area": "Superficie", "floor": "Planta", "construction": "Construcción",
    "rooms": "Habitaciones", "baths": "Baños", "year": "Año", "heating": "Calefacción", "stage": "Fase",
    "furnishing": "Mobiliario", "exposure": "Orientación", "type": "Tipo", "location": "Ubicación",
    "per_m2": "por m²", "description": "Descripción", "features": "Características", "gallery": "Galería",
    "contact": "Contácteme", "your_agent": "Su agente", "photo": "Foto",
    "cta": "Contácteme para concertar una visita en el horario que mejor le convenga o para recibir más información sobre la propiedad.",
    "key_facts": "Datos clave", "offer": "Oferta", "price_from": "Precio", "more": "Más sobre la propiedad",
    "call": "Llame al", "page": "Pág.", "exclusive": "Oferta exclusiva", "save": "Ahorra",
}
LABELS["bg"].update({"exclusive": "Ексклузивна оферта", "save": "Спестявате"})
LABELS["en"].update({"exclusive": "Exclusive offer", "save": "You save"})

LANGUAGES = {"bg": "Български", "ru": "Русский", "en": "English", "de": "Deutsch", "es": "Español"}

# price notes as scraped (Bulgarian) -> other languages
PRICE_NOTES = {
    "без ДДС": {"en": "excl. VAT", "ru": "без НДС", "de": "zzgl. MwSt.", "es": "IVA no incluido"},
    "с ДДС": {"en": "incl. VAT", "ru": "с НДС", "de": "inkl. MwSt.", "es": "IVA incluido"},
    "не се начислява ДДС": {"en": "no VAT charged", "ru": "НДС не начисляется", "de": "keine MwSt.", "es": "sin IVA"},
}
