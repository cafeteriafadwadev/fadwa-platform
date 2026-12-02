"""Lectura y validación de un DTE sintético (factura 33/34, nota de crédito 61).

Subconjunto simplificado del formato del SII, solo para fixtures. No valida firma,
CAF ni timbre, y no sustituye el adaptador de DTE real. Un XML con DOCTYPE o
entidades se rechaza: es la defensa contra XML inseguro (XXE, bomba de entidades).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

TIPOS = {33: "FACTURA", 34: "FACTURA_EXENTA", 61: "NOTA_CREDITO"}
IVA_RATE = Decimal("0.19")


class InvoiceRejected(ValueError):
    """El documento no cumple y no entra al sistema."""


def rut_dv(body: int) -> str:
    total, factor = 0, 2
    for digit in reversed(str(body)):
        total += int(digit) * factor
        factor = 2 if factor == 7 else factor + 1
    rest = 11 - total % 11
    return "0" if rest == 11 else "K" if rest == 10 else str(rest)


def normalize_rut(raw: str) -> str:
    clean = re.sub(r"[.\s]", "", raw or "").upper()
    m = re.fullmatch(r"(\d{1,8})-([0-9K])", clean)
    if not m or rut_dv(int(m.group(1))) != m.group(2):
        raise InvoiceRejected(f"RUT invalido: {raw!r}")
    return f"{int(m.group(1))}-{m.group(2)}"


@dataclass(frozen=True)
class Line:
    number: int
    supplier_sku: str
    name: str
    qty: Decimal
    uom: str
    unit_price: int
    amount: int


@dataclass(frozen=True)
class Invoice:
    doc_type: int
    folio: int
    issuer_rut: str
    receiver_rut: str
    currency: str
    net: int
    exempt: int
    vat: int
    total: int
    lines: tuple[Line, ...]

    @property
    def kind(self) -> str:
        return TIPOS[self.doc_type]

    @property
    def natural_key(self) -> tuple[str, int, int]:
        return (self.issuer_rut, self.doc_type, self.folio)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(node: ET.Element, path: str) -> ET.Element:
    cur = node
    for part in path.split("/"):
        nxt = next((c for c in cur if _local(c.tag) == part), None)
        if nxt is None:
            raise InvoiceRejected(f"Falta {path}")
        cur = nxt
    return cur


def _text(node: ET.Element, path: str) -> str:
    value = (_find(node, path).text or "").strip()
    if not value:
        raise InvoiceRejected(f"Vacio {path}")
    return value


def _int(node: ET.Element, path: str, default: int | None = None) -> int:
    try:
        return int(_text(node, path))
    except InvoiceRejected:
        if default is None:
            raise
        return default
    except ValueError:
        raise InvoiceRejected(f"No numerico {path}") from None


def parse(xml_text: str) -> Invoice:
    head = xml_text[:2000].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in xml_text.upper():
        raise InvoiceRejected("XML inseguro: DOCTYPE o entidades")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise InvoiceRejected(f"XML invalido: {exc}") from None
    doc = root if _local(root.tag) == "Documento" else _find(root, "Documento")
    enc = _find(doc, "Encabezado")
    doc_type = _int(enc, "IdDoc/TipoDTE")
    if doc_type not in TIPOS:
        raise InvoiceRejected(f"Tipo no soportado: {doc_type}")
    currency = (_find(enc, "Totales").findtext("Moneda") or "CLP").strip()
    if currency != "CLP":
        raise InvoiceRejected(f"Moneda no soportada: {currency}")
    lines = []
    for det in (c for c in doc if _local(c.tag) == "Detalle"):
        try:
            qty = Decimal(_text(det, "QtyItem"))
        except InvalidOperation:
            raise InvoiceRejected("Cantidad no numerica") from None
        if qty <= 0:
            raise InvoiceRejected("Cantidad no positiva")
        lines.append(
            Line(
                number=_int(det, "NroLinDet"),
                supplier_sku=_text(det, "CdgItem/VlrCodigo"),
                name=_text(det, "NmbItem"),
                qty=qty,
                uom=_text(det, "UnmdItem"),
                unit_price=_int(det, "PrcItem"),
                amount=_int(det, "MontoItem"),
            )
        )
    if not lines:
        raise InvoiceRejected("Sin lineas")
    if len({ln.number for ln in lines}) != len(lines):
        raise InvoiceRejected("Lineas repetidas")
    inv = Invoice(
        doc_type=doc_type,
        folio=_int(enc, "IdDoc/Folio"),
        issuer_rut=normalize_rut(_text(enc, "Emisor/RUTEmisor")),
        receiver_rut=normalize_rut(_text(enc, "Receptor/RUTRecep")),
        currency=currency,
        net=_int(enc, "Totales/MntNeto", 0),
        exempt=_int(enc, "Totales/MntExe", 0),
        vat=_int(enc, "Totales/IVA", 0),
        total=_int(enc, "Totales/MntTotal"),
        lines=tuple(lines),
    )
    _check_totals(inv)
    return inv


def _check_totals(inv: Invoice) -> None:
    if sum(ln.amount for ln in inv.lines) != inv.net + inv.exempt:
        raise InvoiceRejected("Las lineas no suman el neto y exento")
    if inv.net + inv.exempt + inv.vat != inv.total:
        raise InvoiceRejected("El total no cuadra")
    if inv.net and inv.vat != int((inv.net * IVA_RATE).to_integral_value()):
        raise InvoiceRejected("IVA incorrecto")
