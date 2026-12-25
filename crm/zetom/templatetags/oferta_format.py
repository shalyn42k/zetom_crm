"""Template filters for the offer sheet."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()


# claude — one definition of the amount format on the sheet: "1.250,00"
# (dot between thousands, comma before the grosze), as in the customer's
# sample offer. document_editor.js money() mirrors it for the live preview.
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
