"""Catálogo con revisiones publicadas (plan de migración, paso 2).

Si una publicación falla, sigue la revisión anterior (TEST_PLAN, CP-01.03). La
proyección pública solo trae nombre, categoría, precio y señal comercial: nunca
costo, receta ni cantidades. Los datos de prueba son sintéticos; no hay precios
de producción.
"""
from __future__ import annotations

import threading

REQUIRED = {"sku", "name", "category", "price_clp", "available"}


class InvalidRevision(ValueError):
    pass


class Catalog:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._revision = 0
        self._products: dict[str, dict] = {}

    def publish(self, products: list[dict]) -> int:
        """Valida todo y reemplaza de una vez; ante error no cambia nada."""
        seen: dict[str, dict] = {}
        for p in products:
            if not isinstance(p, dict) or not REQUIRED <= set(p):
                raise InvalidRevision("Faltan campos")
            if not isinstance(p["sku"], str) or not p["sku"] or p["sku"] in seen:
                raise InvalidRevision("SKU vacio o repetido")
            if not isinstance(p["price_clp"], int) or isinstance(p["price_clp"], bool) or p["price_clp"] <= 0:
                raise InvalidRevision(f"Precio invalido en {p['sku']}")
            if not isinstance(p["available"], bool) or not p["name"] or not p["category"]:
                raise InvalidRevision(f"Datos invalidos en {p['sku']}")
            seen[p["sku"]] = {k: p[k] for k in REQUIRED}
        with self._lock:
            self._products = seen
            self._revision += 1
            return self._revision

    @property
    def revision(self) -> int:
        return self._revision

    def product(self, sku: str) -> dict | None:
        return self._products.get(sku)

    def public_catalog(self) -> dict:
        items = [
            {"sku": p["sku"], "name": p["name"], "category": p["category"], "price_clp": p["price_clp"]}
            for p in self._products.values()
        ]
        return {"revision": self._revision, "items": items}

    def categories(self) -> dict:
        return {"revision": self._revision, "categories": sorted({p["category"] for p in self._products.values()})}

    def availability(self) -> dict:
        return {
            "revision": self._revision,
            "items": [
                {"sku": p["sku"], "status": "disponible" if p["available"] else "agotado"}
                for p in self._products.values()
            ],
        }
