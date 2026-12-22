"""Conversões partilhadas. Todo o dinheiro é Decimal até sair em JSON."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

ZERO = Decimal(0)
CENT = Decimal("0.01")
ISIN_RE = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b")


def valid_isin(isin: str) -> bool:
    """Valida o dígito de controlo (Luhn), para não confundir IDs com ISINs."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin or ""):
        return False
    digits = "".join(str(int(c, 36)) for c in isin)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def dec(value, default: Decimal | None = ZERO) -> Decimal | None:
    """Lê '1,234.56', '1.234,56', '€-0.33', '(12.00)', '-' e vazio."""
    if value is None:
        return default
    if isinstance(value, Decimal):
        return value
    s = str(value).strip().replace("\u2212", "-").replace("\u00a0", " ")
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^0-9,.\-]", "", s)
    if not re.search(r"\d", s):
        return default
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif s.count(",") == 1 and not re.search(r"^-?[1-9]\d{0,2},\d{3}$", s):
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return default
    return -d if neg else d


_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
    "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
    "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
    "%d %b %Y", "%d %B %Y",
)


def parse_dt(value) -> datetime | None:
    s = re.sub(r"\s+", " ", str(value or "")).strip().replace("T", " ").removesuffix("Z").removesuffix(" UTC")
    m = re.search(r"([+-])(\d\d):?(\d\d)$", s) if re.match(r"\d{4}-\d\d-\d\d \d\d:", s) else None
    if m:                                        # «2023-01-31 18:00:00+00:00»: guarda-se sempre em UTC
        base = parse_dt(s[:m.start()])
        delta = timedelta(hours=int(m[2]), minutes=int(m[3]))
        return base and (base - delta if m[1] == "+" else base + delta)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def cents(d: Decimal) -> float:
    return float(d.quantize(CENT))


def years_between(a: date, b: date) -> int:
    """Anos completos entre duas datas (aniversário, não 365 dias)."""
    return b.year - a.year - ((b.month, b.day) < (a.month, a.day))


def add_years(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 de fevereiro
        return d.replace(year=d.year + n, day=28)


def eur(v) -> str:
    s = f"{float(v):,.2f}".replace(",", " ").replace(".", ",")
    return s + " €"


def pt_date(iso) -> str:
    y, m, d = str(iso)[:10].split("-")
    return f"{d}/{m}/{y}"
