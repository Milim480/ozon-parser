import re


def clean_price(value):
    digits = "".join(ch for ch in value if ch.isdigit())
    return int(digits) if digits else None


def rubles(text):
    """Read one displayed ruble amount, including kopecks, without joining two prices."""
    match = re.fullmatch(r"([0-9]+|[0-9]{1,3}(?: [0-9]{3})+)([.,][0-9]{1,2})? ?₽", " ".join(text.split()))
    if not match:
        return None
    whole = match[1].replace(" ", "")
    return float(whole + "." + match[2][1:]) if match[2] else int(whole)
