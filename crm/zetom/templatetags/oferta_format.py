"""Template filters for the offer sheet."""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()


# claude — one definition of the amount format on the sheet: "1.250,00"
# (dot between thousands, comma before the grosze), as in the customer's
# sample offer. document_form.js money() mirrors it for the live preview.
@register.filter
def pl_amount(value):
    """1250 -> "1.250,00"; None / "" / not a number -> "" (the template
    puts its own dash on an empty result)."""
    if value is None or value == "":
        return ""
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return ""
    text = f"{amount:,.2f}"  # 1,234,567.50
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


# claude — the way back: what people type into an amount field. The same rule
# as parse() in document_form.js: with a comma the dots are thousands; without
# one "1.250" is a thousand too, "340.5" is not.
def parse_amount(text):
    """1.250,50 zł -> 1250.50; what is not an amount comes back as typed."""
    if not isinstance(text, str):
        return text
    value = re.sub(r"\s|zł", "", text)
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", value):
        value = value.replace(".", "")
    return value if re.fullmatch(r"\d+(\.\d+)?", value) else text.strip()
