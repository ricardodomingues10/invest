"""Lotes FIFO (art. 43.º do CIRS: vendem-se primeiro os títulos mais antigos)."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, timedelta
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
    notes: list = field(default_factory=list)      # deduções feitas, para o utilizador poder confirmar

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


LAG = 75        # dias entre a data que dá direito ao dividendo e o pagamento
RATIOS = [Decimal(n) for n in range(2, 51)] + [Decimal(3) / 2, Decimal(5) / 2]
RATIOS += [1 / r for r in RATIOS]


def _near(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= max(Decimal("0.0000015"), abs(b) * Decimal("0.000002"))


def _first_clash(events, evidence, splits):
    """Percorre compras, vendas, desdobramentos e evidência; devolve o primeiro desacordo (ou None)."""
    items = [(d, 0, "split", r) for d, r in splits] + [(d, 1 if k == "event" else 2, k, v) for d, k, v in events + evidence]
    level, history = ZERO, [("0000-00-00", ZERO)]
    for day, _, kind, v in sorted(items, key=lambda x: (x[0], x[1])):
        if kind == "split":
            level *= v
        elif kind == "event":
            if v < 0 and -v > level and not _near(-v, level):
                return day, "oversell"
            level = max(level + v, ZERO)
        elif kind == "snapshot":
            if not any(_near(level, q) for q in v):
                return day, kind
            continue
        else:
            limit = (date.fromisoformat(day) - timedelta(days=LAG)).isoformat()
            older = [q for d, q in history if d <= limit][-1:]
            if not any(_near(q, h) for q in v for h in older + [q for d, q in history if d > limit]):
                return day, kind
            continue
        history.append((day, level))
    return None


def infer_splits(events, evidence, known=()) -> tuple[list, tuple | None]:
    """Procura o desdobramento que torna as quantidades coerentes com o que a corretora afirma.

    `events`: [(dia, "event", ±quantidade)]. Só aceita um rácio simples que resolva o desacordo sem
    criar outro antes dele; caso contrário não inventa nada e devolve o desacordo.
    """
    splits = list(known)
    clash = _first_clash(events, evidence, splits)
    for _ in range(3):
        if not clash:
            break
        days = sorted({d for d, *_ in events + evidence if d <= clash[0]}, reverse=True)
        best = None
        for day in days:
            for r in RATIOS:
                after = _first_clash(events, evidence, splits + [(day, r)])
                if after is None or after[0] > clash[0]:
                    score = after[0] if after else "9999"
                    if best is None or score > best[0]:
                        best = (score, day, r, after)
            if best and best[0] == "9999":
                break
        if not best:
            break
        splits.append((best[1], best[2]))
        clash = best[3]
    return splits[len(known):], clash


def reconcile(txns: list[dict], evidence: dict, book: "Book") -> dict[str, list]:
    """Desdobramentos deduzidos por título e trocas de títulos registadas como venda a preço zero."""
    by, found = {}, {}
    for t in txns:
        if t["kind"] in ("buy", "sell", "split_open", "split_close"):
            by.setdefault(t["isin"], []).append(t)
    for isin, rows in by.items():
        known, wait = [], None                      # desdobramentos que o CSV traz explícitos
        for t in rows:
            if t["kind"].startswith("split"):
                if wait and wait["kind"] != t["kind"]:
                    op, cl = (t, wait) if t["kind"] == "split_open" else (wait, t)
                    if cl["qty"]:
                        known.append((t["ts"][:10], abs(op["qty"]) / abs(cl["qty"])))
                    wait = None
                else:
                    wait = t
        rows = [t for t in rows if not t["kind"].startswith("split")]
        if not rows:
            continue
        ev = [(d, k, q) for d, k, q in evidence.get(isin, [])]
        events = lambda skip=(): [(t["ts"][:10], "event", t["qty"] if t["kind"] == "buy" else -t["qty"]) for t in rows if id(t) not in skip]
        if not _first_clash(events(), ev, known):
            continue
        zero = [t for t in rows if t["kind"] == "sell" and not t["total"] and not t["price"]]
        if zero and not infer_splits(events({id(t) for t in zero}), ev, known)[1]:
            for t in zero:
                t["kind"] = "exchange"
                book.notes.append(f"{t['ticker']}: a venda a 0 € de {pt_date(t['ts'])} foi uma troca de títulos. "
                                  "Os lotes originais continuam, com a data e o custo de compra.")
            rows = [t for t in rows if t["kind"] != "exchange"]
        splits, clash = infer_splits(events(), ev, known)
        for day, r in splits:
            ratio = f"{r.normalize():f} por 1" if r >= 1 else f"1 por {(1 / r).quantize(Decimal('0.1')).normalize():f}"
            book.notes.append(f"{rows[0]['ticker']}: desdobramento de {ratio}, até {pt_date(day)}, deduzido das quantidades nos extratos.")
        if splits:
            found[isin] = splits
        if clash and any(t["kind"] == "buy" for t in rows):
            book.warnings.append(f"{rows[0]['ticker']}: a quantidade calculada não coincide com a do extrato em {pt_date(clash[0])}.")
    return found


def process(txns: list[dict], evidence: dict | None = None) -> Book:
    book, pending = Book(), {}
    inferred = reconcile(txns, evidence, book) if evidence is not None else {}
    queue = sorted((day, isin, r) for isin, v in inferred.items() for day, r in v)

    def apply(until: str):
        while queue and queue[0][0] <= until:
            day, isin, r = queue.pop(0)
            for l in book.lots[isin]:
                l.qty *= r
            book.splits[isin].append((date.fromisoformat(day), r))
    for t in txns:
        apply(t["ts"][:10])
        isin, day, kind = t["isin"], date.fromisoformat(t["ts"][:10]), t["kind"]
        if kind == "buy" and t["qty"] > 0:
            book.lots[isin].append(Lot(day, t["qty"], abs(t["total"]) - t["fees"], t["fees"]))
        elif kind == "sell" and t["qty"] > 0:
            ds = sell(book.lots[isin], isin, day, t["qty"], abs(t["total"]) + t["fees"], t["fees"], t["result"])
            book.disposals += ds
            if any(d.missing for d in ds):
                bought = any(x["isin"] == isin and x["kind"] == "buy" for x in txns)
                book.warnings.append(f"{t['ticker']}: a venda de {pt_date(day)} não tem compra correspondente. " + (
                    "Importa os documentos do período em que compraste." if bought or t["result"] is None or abs(t["total"]) > 5 else
                    "Parece uma ação recebida sem compra (por exemplo, numa cisão): a data e o custo têm de ser preenchidos por ti."))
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
    apply("9999")
    for t in pending.values():
        book.warnings.append(f"{t['ticker']}: desdobramento de {pt_date(t['ts'])} incompleto, quantidade por confirmar.")
    return book
