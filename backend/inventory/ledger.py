"""Libro de movimientos de inventario en memoria.

Solo modela entradas con idempotencia y aislamiento por empresa. No es el
kardex definitivo (SDD-08/RF-024) ni toca una base: sirve de fixture para RF-070.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class StockEntry:
    tenant: str
    input_id: str
    uom: str
    qty: Decimal
    source: str
    ref: str


class Ledger:
    def __init__(self) -> None:
        self._entries: list[StockEntry] = []
        self._keys: set[tuple[str, str]] = set()

    def add(self, entry: StockEntry, key: str) -> bool:
        """Registra la entrada una sola vez por (empresa, clave). True si es nueva."""
        k = (entry.tenant, key)
        if k in self._keys:
            return False
        self._keys.add(k)
        self._entries.append(entry)
        return True

    def balance(self, tenant: str, input_id: str) -> Decimal:
        return sum(
            (e.qty for e in self._entries if e.tenant == tenant and e.input_id == input_id),
            Decimal(0),
        )

    def entries(self, tenant: str) -> list[StockEntry]:
        return [e for e in self._entries if e.tenant == tenant]

    def balances(self, tenant: str) -> dict[str, str]:
        out: dict[str, Decimal] = {}
        for e in self._entries:
            if e.tenant == tenant:
                out[e.input_id] = out.get(e.input_id, Decimal(0)) + e.qty
        return {k: str(v) for k, v in sorted(out.items())}
