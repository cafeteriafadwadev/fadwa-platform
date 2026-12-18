"""Importación de factura y recepción propuesta/confirmada (RF-070, RF-032).

Reglas, de SDD-07 CA-07.01:
- Importar la factura no mueve stock ni duplica la obligación.
- La entrada la dispara la confirmación física de Bodega, no la factura.
- Reimportar mismo (RUT emisor, tipo, folio) devuelve lo ya existente.
- Línea sin mapeo de SKU proveedor a insumo/UOM queda pendiente y no se recibe.
- RUT receptor ajeno a la empresa se rechaza.
- Una nota de crédito no altera stock por sí sola.
- Una empresa no ve ni toca documentos de otra.
Todo en memoria: simulación, no integración con proveedor ni SII.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from backend.inventory.ledger import Ledger, StockEntry
from backend.procurement.invoice import Invoice, InvoiceRejected, normalize_rut, parse


class NotFound(LookupError):
    """No existe o pertenece a otra empresa: ambos casos responden igual."""


class ReceptionBlocked(ValueError):
    """La recepción pedida viola una regla."""


@dataclass
class StoredInvoice:
    id: str
    tenant: str
    invoice: Invoice
    received: dict[int, Decimal] = field(default_factory=dict)
    confirmations: dict[str, dict[int, Decimal]] = field(default_factory=dict)


@dataclass(frozen=True)
class ImportResult:
    invoice_id: str
    duplicate: bool
    pending_mapping: tuple[int, ...]
    stock_changed: bool = False


class ProcurementService:
    def __init__(self, ledger: Ledger, tenants: dict[str, str]):
        """tenants: empresa -> RUT receptor esperado."""
        self.ledger = ledger
        self.tenants = {t: normalize_rut(r) for t, r in tenants.items()}
        self._invoices: dict[str, StoredInvoice] = {}
        self._by_key: dict[tuple, str] = {}
        self._mapping: dict[tuple[str, str, str], tuple[str, str]] = {}

    def register_mapping(self, tenant: str, supplier_rut: str, supplier_sku: str, input_id: str, uom: str):
        self._mapping[(tenant, normalize_rut(supplier_rut), supplier_sku)] = (input_id, uom)

    def _mapped(self, tenant: str, inv: Invoice, sku: str):
        return self._mapping.get((tenant, inv.issuer_rut, sku))

    def import_invoice(self, tenant: str, xml_text: str) -> ImportResult:
        if tenant not in self.tenants:
            raise NotFound(tenant)
        inv = parse(xml_text)
        if inv.receiver_rut != self.tenants[tenant]:
            raise InvoiceRejected("RUT receptor ajeno a la empresa")
        key = (tenant, *inv.natural_key)
        if key in self._by_key:
            stored = self._invoices[self._by_key[key]]
            return ImportResult(stored.id, True, self.pending_mapping(tenant, stored.id))
        stored = StoredInvoice(id=f"inv-{len(self._invoices) + 1}", tenant=tenant, invoice=inv)
        self._invoices[stored.id] = stored
        self._by_key[key] = stored.id
        return ImportResult(stored.id, False, self.pending_mapping(tenant, stored.id))

    def _get(self, tenant: str, invoice_id: str) -> StoredInvoice:
        stored = self._invoices.get(invoice_id)
        if stored is None or stored.tenant != tenant:
            raise NotFound(invoice_id)
        return stored

    def pending_mapping(self, tenant: str, invoice_id: str) -> tuple[int, ...]:
        s = self._get(tenant, invoice_id)
        return tuple(ln.number for ln in s.invoice.lines if self._mapped(tenant, s.invoice, ln.supplier_sku) is None)

    def pending_qty(self, tenant: str, invoice_id: str) -> dict[int, Decimal]:
        s = self._get(tenant, invoice_id)
        return {ln.number: ln.qty - s.received.get(ln.number, Decimal(0)) for ln in s.invoice.lines}

    def confirm_reception(self, tenant: str, invoice_id: str, received: dict[int, Decimal], by: str, key: str) -> bool:
        """Confirmación física de Bodega. Repetir la misma clave no duplica. True si aplicó."""
        s = self._get(tenant, invoice_id)
        if s.invoice.doc_type == 61:
            raise ReceptionBlocked("Una nota de credito no genera recepcion ni stock")
        if not by:
            raise ReceptionBlocked("Falta responsable de Bodega")
        if key in s.confirmations:
            return False
        lines = {ln.number: ln for ln in s.invoice.lines}
        plan = []
        for number, qty in received.items():
            qty = Decimal(qty)
            if number not in lines or qty <= 0:
                raise ReceptionBlocked(f"Linea invalida {number}")
            mapped = self._mapped(tenant, s.invoice, lines[number].supplier_sku)
            if mapped is None:
                raise ReceptionBlocked(f"Linea {number} sin mapeo a insumo/UOM")
            if qty > lines[number].qty - s.received.get(number, Decimal(0)):
                raise ReceptionBlocked(f"Linea {number} excede lo pendiente")
            plan.append((number, qty, mapped))
        for number, qty, (input_id, uom) in plan:
            s.received[number] = s.received.get(number, Decimal(0)) + qty
            self.ledger.add(
                StockEntry(tenant, input_id, uom, qty, "recepcion", f"{s.id}/{number}/{by}"),
                f"{key}/{number}",
            )
        s.confirmations[key] = {n: q for n, q, _ in plan}
        return True
