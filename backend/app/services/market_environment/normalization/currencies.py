import re

ISO_CURRENCY = re.compile(r"^[A-Z]{3}$")
def normalize_currency(value: str | None) -> str | None:
    if value is None: return None
    token=value.strip().upper()
    if not token: return None
    if not ISO_CURRENCY.match(token): raise ValueError(f"Invalid currency code {value!r}; expected ISO 4217 alpha-3.")
    return token
