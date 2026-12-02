"""Platform: rutas del contrato público y administración mínima.

`Platform.handle` es puro (método, ruta, cabeceras, cuerpo -> respuesta) para
probarlo sin sockets. Estado en memoria: se pierde al reiniciar. Sin base,
sin pagos reales, sin DTE real. La administración exige ADMIN_TOKEN; sin él
queda deshabilitada.
"""
from __future__ import annotations

import hmac
import json
import os
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from backend.catalog.revision import Catalog, InvalidRevision
from backend.inventory.ledger import Ledger
from backend.orders.service import TENANT, KeyReused, OrderRejected, OrderService
from backend.payments.account import AccountStore, IncompatibleTransition, KeyConflict, VersionConflict
from backend.procurement.invoice import InvoiceRejected, rut_dv
from backend.procurement.reception import NotFound, ProcurementService, ReceptionBlocked

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 64 * 1024
JSON_H = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}


def default_rut() -> str:
    return f"76000001-{rut_dv(76000001)}"  # sintético; el real se define con PLATFORM_RUT


class Platform:
    def __init__(self, admin_token: str | None = None, rut: str | None = None, origins: str | None = None):
        self.admin_token = admin_token if admin_token is not None else os.environ.get("ADMIN_TOKEN", "")
        self.origins = {o.strip() for o in (origins if origins is not None else os.environ.get("PUBLIC_ORIGIN", "")).split(",") if o.strip()}
        self.catalog, self.accounts, self.ledger = Catalog(), AccountStore(), Ledger()
        self.orders = OrderService(self.catalog, self.accounts)
        self.procurement = ProcurementService(self.ledger, {TENANT: rut or os.environ.get("PLATFORM_RUT") or default_rut()})

    def load_seed(self, path: Path | None = None) -> int:
        seed = path or ROOT / "database" / "seeds" / "catalogo_sintetico.json"
        return self.catalog.publish(json.loads(seed.read_text(encoding="utf-8")))

    # --- helpers ---
    def _resp(self, status: int, data, headers: dict | None = None, origin: str = ""):
        h = dict(JSON_H, **(headers or {}))
        h["X-Content-Type-Options"] = "nosniff"
        if origin and origin in self.origins:
            h["Access-Control-Allow-Origin"] = origin
            h["Vary"] = "Origin"
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        return status, h, body

    def _is_admin(self, headers: dict) -> bool:
        tok = headers.get("x-admin-token", "")
        return bool(self.admin_token) and hmac.compare_digest(tok.encode(), self.admin_token.encode())

    def handle(self, method: str, path: str, headers: dict, body: bytes = b""):
        headers = {k.lower(): v for k, v in headers.items()}
        origin = headers.get("origin", "")
        path = path.split("?", 1)[0]
        if len(body) > MAX_BODY:
            return self._resp(413, {"error": "cuerpo demasiado grande"}, origin=origin)
        if method == "OPTIONS":
            return self._resp(204, b"", {"Access-Control-Allow-Headers": "Content-Type, Idempotency-Key", "Access-Control-Allow-Methods": "GET, POST"}, origin)
        try:
            if path in ("/health", "/readiness"):
                return self._resp(200, {"status": "ok", "service": "fadwa-platform", "catalog_revision": self.catalog.revision, "storage": "memory"})
            if path == "/" or path == "/admin":
                return 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}, (ROOT / "frontend" / "admin.html").read_bytes()
            if path.startswith("/api/v1/public/"):
                return self._public(method, path, headers, body, origin)
            if path.startswith("/api/v1/admin/"):
                if not self._is_admin(headers):
                    return self._resp(403, {"error": "acceso negado"}, origin=origin)
                return self._admin(method, path, body)
            return self._resp(404, {"error": "no existe"}, origin=origin)
        except (OrderRejected, InvoiceRejected, ReceptionBlocked, InvalidRevision) as e:
            return self._resp(422, {"error": str(e)}, origin=origin)
        except (KeyReused, KeyConflict, VersionConflict, IncompatibleTransition) as e:
            return self._resp(409, {"error": str(e)}, origin=origin)
        except (NotFound, KeyError):
            return self._resp(404, {"error": "no existe"}, origin=origin)
        except (ValueError, InvalidOperation):
            return self._resp(400, {"error": "solicitud invalida"}, origin=origin)

    def _json(self, body: bytes):
        try:
            return json.loads(body.decode() or "null")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("JSON invalido") from None

    def _public(self, method, path, headers, body, origin):
        r = lambda s, d: self._resp(s, d, origin=origin)
        if method == "GET":
            routes = {"/api/v1/public/catalog": self.catalog.public_catalog,
                      "/api/v1/public/categories": self.catalog.categories,
                      "/api/v1/public/availability": self.catalog.availability,
                      "/api/v1/public/promotions": lambda: {"revision": self.catalog.revision, "promotions": []},
                      "/api/v1/public/events": lambda: {"revision": self.catalog.revision, "events": []}}
            if path in routes:
                return r(200, routes[path]())
            m = re.fullmatch(r"/api/v1/public/orders/([A-Za-z0-9_-]{8,64})", path)
            if m:
                view = self.orders.track(m.group(1))
                return r(200, view) if view else r(404, {"error": "token desconocido"})
        if method == "POST" and path == "/api/v1/public/orders":
            order, created = self.orders.create(headers.get("idempotency-key", ""), self._json(body))
            return r(202 if created else 200, order)
        return r(404, {"error": "no existe"})

    def _admin(self, method, path, body):
        r = lambda s, d: self._resp(s, d)
        if method == "GET" and path == "/api/v1/admin/pedidos":
            return r(200, {"pedidos": self.orders.admin_list()})
        if method == "GET" and path == "/api/v1/admin/inventario":
            return r(200, {"inventario": self.ledger.balances(TENANT)})
        m = re.fullmatch(r"/api/v1/admin/pedidos/([\w-]+)/pago", path)
        if method == "POST" and m:
            b = self._json(body)
            acc = self.accounts.get(TENANT, m.group(1))
            ver = b.get("version", acc.version)
            acc = self.accounts.apply(TENANT, acc.id, ver, ("pago", b["monto"]), b["clave"])
            return r(200, {"saldo_clp": acc.balance, "estado": acc.state, "version": acc.version})
        if method == "POST" and path == "/api/v1/admin/mapeos":
            b = self._json(body)
            self.procurement.register_mapping(TENANT, b["proveedor_rut"], b["sku_proveedor"], b["insumo"], b["uom"])
            return r(200, {"ok": True})
        if method == "POST" and path == "/api/v1/admin/facturas":
            res = self.procurement.import_invoice(TENANT, body.decode())
            return r(200, {"id": res.invoice_id, "duplicada": res.duplicate, "lineas_sin_mapeo": list(res.pending_mapping), "stock_cambiado": res.stock_changed})
        m = re.fullmatch(r"/api/v1/admin/facturas/([\w-]+)/recepcion", path)
        if method == "POST" and m:
            b = self._json(body)
            qty = {int(k): Decimal(str(v)) for k, v in b["lineas"].items()}
            applied = self.procurement.confirm_reception(TENANT, m.group(1), qty, b["responsable"], b["clave"])
            return r(200, {"aplicada": applied, "pendiente": {str(k): str(v) for k, v in self.procurement.pending_qty(TENANT, m.group(1)).items()}})
        return r(404, {"error": "no existe"})
