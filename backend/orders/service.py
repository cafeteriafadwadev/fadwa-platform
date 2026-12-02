"""Pedidos públicos con clave de idempotencia (contrato POST /api/v1/public/orders).

El precio lo pone el servidor desde el catálogo publicado; el cliente solo envía
SKU y cantidad. Misma clave y mismo cuerpo devuelven el mismo pedido; misma clave
con otro cuerpo es conflicto (409). El token de seguimiento es opaco y no revela
datos internos.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading

from backend.catalog.revision import Catalog
from backend.payments.account import AccountStore

TENANT = "fadwa"
MAX_LINES, MAX_QTY = 30, 50


class OrderRejected(ValueError):
    pass


class KeyReused(RuntimeError):
    pass


class OrderService:
    def __init__(self, catalog: Catalog, accounts: AccountStore) -> None:
        self.catalog, self.accounts = catalog, accounts
        self._lock = threading.Lock()
        self._by_key: dict[str, tuple[str, str]] = {}  # clave -> (hash, token)
        self._orders: dict[str, dict] = {}

    def create(self, key: str, body: dict) -> tuple[dict, bool]:
        """Devuelve (pedido, creado). creado=False si es repetición exacta."""
        if not key or len(key) > 128:
            raise OrderRejected("Idempotency-Key requerida")
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        with self._lock:
            if key in self._by_key:
                old_hash, token = self._by_key[key]
                if old_hash != digest:
                    raise KeyReused("Clave reutilizada con otro cuerpo")
                return self.public_view(token), False
            lines, total = self._price(body)
            token = secrets.token_urlsafe(16)
            self.accounts.open(TENANT, token, total)
            self._orders[token] = {"lines": lines, "total": total}
            self._by_key[key] = (digest, token)
            return self.public_view(token), True

    def _price(self, body: dict) -> tuple[list[dict], int]:
        items = body.get("items") if isinstance(body, dict) else None
        if not isinstance(items, list) or not items or len(items) > MAX_LINES:
            raise OrderRejected("Pedido sin lineas validas")
        lines, total = [], 0
        for it in items:
            if not isinstance(it, dict) or set(it) != {"sku", "qty"}:
                raise OrderRejected("Linea fuera de esquema")
            qty = it["qty"]
            if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
                raise OrderRejected("Cantidad invalida")
            p = self.catalog.product(it["sku"]) if isinstance(it["sku"], str) else None
            if p is None or not p["available"]:
                raise OrderRejected("Producto no disponible")
            lines.append({"sku": p["sku"], "name": p["name"], "qty": qty, "unit_clp": p["price_clp"]})
            total += qty * p["price_clp"]
        return lines, total

    def public_view(self, token: str) -> dict:
        acc = self.accounts.get(TENANT, token)
        return {"token": token, "status": "RECIBIDO" if acc.state == "ABIERTA" else acc.state, "total_clp": acc.total}

    def track(self, token: str) -> dict | None:
        return self.public_view(token) if token in self._orders else None

    def admin_list(self) -> list[dict]:
        out = []
        for token, o in self._orders.items():
            acc = self.accounts.get(TENANT, token)
            out.append({"token": token, "lines": o["lines"], "total_clp": o["total"],
                        "balance_clp": acc.balance, "state": acc.state, "version": acc.version})
        return out
