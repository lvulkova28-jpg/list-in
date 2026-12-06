"""Short client message to send with the brochure (from the luximmo-offer skill)."""

TEMPLATES = {
    "bg": ("Здравейте,\nКакто си говорихме, изпращам Ви офертата за {what}.\n{line}\n"
           "Подробностите и снимките са в приложения файл. Ако Ви е интересно, мога да уговоря оглед в удобно за Вас време.\n"
           "Поздрави,\n{sign}"),
    "ru": ("Здравствуйте,\nКак мы и договаривались, отправляю Вам предложение: {what}.\n{line}\n"
           "Подробности и фотографии — в приложенном файле. Если Вас заинтересует, я с удовольствием организую просмотр в удобное для Вас время.\n"
           "С уважением,\n{sign}"),
    "en": ("Hello,\nAs discussed, please find attached the offer for {what}.\n{line}\n"
           "All details and photos are in the attached file. If you are interested, I would be happy to arrange a viewing at a time that suits you.\n"
           "Kind regards,\n{sign}"),
    "de": ("Guten Tag,\nwie besprochen sende ich Ihnen das Angebot für {what}.\n{line}\n"
           "Alle Details und Fotos finden Sie in der angehängten Datei. Bei Interesse vereinbare ich gerne eine Besichtigung zu einem für Sie passenden Termin.\n"
           "Mit freundlichen Grüßen\n{sign}"),
    "es": ("Hola,\ncomo hablamos, le envío la oferta de {what}.\n{line}\n"
           "Encontrará todos los detalles y fotos en el archivo adjunto. Si le interesa, con gusto organizo una visita en el horario que mejor le convenga.\n"
           "Saludos cordiales,\n{sign}"),
}
SAVE = {"bg": "спестявате", "ru": "экономия", "en": "you save", "de": "Sie sparen", "es": "ahorra"}


def client_message(job: dict, prof: dict, d: dict) -> str:
    lang = job.get("lang", "bg")
    what = ", ".join(x for x in [d.get("title"), d.get("location")] if x)
    parts = []
    area = (d.get("params") or {}).get("area")
    if area:
        parts.append(area)
    price = d.get("price_text", "")
    if d.get("price_note"):
        price += f" ({d['price_note']})"
    if price:
        parts.append(price)
    line = "• " + ", ".join(parts) if parts else ""
    if d.get("discount_pct"):
        line += f" (−{d['discount_pct']}%, {SAVE[lang]} {d.get('saving_text')})"
    sign = ", ".join(x for x in [prof.get("name"), prof.get("agency")] if x)
    if prof.get("phone"):
        sign += "\n" + prof["phone"]
    return TEMPLATES[lang].format(what=what, line=line, sign=sign).replace("\n\n", "\n")
