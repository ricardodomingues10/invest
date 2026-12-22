"""Lotes FIFO (art. 43.º do CIRS: vendem-se primeiro os títulos mais antigos)."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .util import ZERO, pt_date

EPS = Decimal("0.0000005")


@dataclass
class Lot:
    day: date
    qty: Decimal
    cost: Decimal          # valor de aquisição, sem despesas
    fee: Decimal

    def take(self, q: Decimal) -> "Lot":
        k = q / self.qty
        part = Lot(self.day, q, self.cost * k, self.fee * k)
        self.qty -= q
        self.cost -= part.cost
        self.fee -= part.fee
        return part


@dataclass
class Disposal:
    isin: str
    sold: date
    qty: Decimal
    proceeds: Decimal      # valor de realização, sem despesas
    bought: date | None
    cost: Decimal
    fees: Decimal
    missing: bool = False

    @property
    def gain(self) -> Decimal:
        return self.proceeds - self.cost - self.fees


@dataclass
class Book:
    lots: dict = field(default_factory=lambda: defaultdict(deque))
    disposals: list = field(default_factory=list)
    splits: dict = field(default_factory=lambda: defaultdict(list))   # isin -> [(dia, rácio)]
    warnings: list = field(default_factory=list)

    def qty(self, isin) -> Decimal:
        return sum((l.qty for l in self.lots[isin]), ZERO)

    def split_factor(self, isin, after: date) -> Decimal:
        f = Decimal(1)
        for d, r in self.splits.get(isin, []):
            if d > after:
                f *= r
        return f


def sell(lots: deque, isin: str, day: date, qty: Decimal, proceeds: Decimal, fees: Decimal, result=None) -> list[Disposal]:
    out, left = [], qty
    while left > EPS and lots:
        lot = lots[0]
        q = min(left, lot.qty)
        part = lot.take(q)
        if lot.qty <= EPS:
            lots.popleft()
        k = q / qty
        out.append(Disposal(isin, day, q, proceeds * k, part.day, part.cost, fees * k + part.fee))
        left -= q
    if left > max(EPS, qty * Decimal("0.0001")):
        k = left / qty
        # sem a compra: o custo é estimado pelo «Result» da Trading 212, se existir
        cost = (proceeds - fees - result) * k if result is not None else ZERO
        out.append(Disposal(isin, day, left, proceeds * k, None, cost, fees * k, missing=True))
    return out


def process(txns: list[dict]) -> Book:
    book, pending = Book(), {}
    for t in txns:
        isin, day, kind = t["isin"], date.fromisoformat(t["ts"][:10]), t["kind"]
        if kind == "buy" and t["qty"] > 0:
            book.lots[isin].append(Lot(day, t["qty"], abs(t["total"]) - t["fees"], t["fees"]))
        elif kind == "sell" and t["qty"] > 0:
            ds = sell(book.lots[isin], isin, day, t["qty"], abs(t["total"]) + t["fees"], t["fees"], t["result"])
            book.disposals += ds
            if any(d.missing for d in ds):
                book.warnings.append(f"{t['ticker']}: a venda de {pt_date(day)} não tem compra correspondente. "
                                     "Importa o CSV do período em que compraste.")
        elif kind in ("split_open", "split_close"):
            key = t["ticker"] or isin
            other = pending.get(key)
            if other and other["kind"] != kind:
                op, cl = (t, other) if kind == "split_open" else (other, t)
                del pending[key]
                if cl["qty"]:
                    ratio = op["qty"] / cl["qty"]
                    lots = book.lots[cl["isin"]]
                    for l in lots:
                        l.qty *= ratio
                    if op["isin"] != cl["isin"]:
                        book.lots[op["isin"]].extend(lots)
                        book.lots[cl["isin"]] = deque()
                    book.splits[op["isin"]].append((day, ratio))
            else:
                pending[key] = t
    for t in pending.values():
        book.warnings.append(f"{t['ticker']}: desdobramento de {pt_date(t['ts'])} incompleto, quantidade por confirmar.")
    return book
