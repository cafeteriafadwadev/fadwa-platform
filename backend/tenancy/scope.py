"""Perímetro, aislamiento y autorización por empresa (RF-001, RF-002, RF-060).

SDD-19 CA-19.01/02/05. Simulación en memoria; no es el adaptador de CORE ni usa
tablas del hotel. Todo acceso se niega por defecto y un id ajeno responde igual
que uno inexistente, para no revelar que existe.
"""
from __future__ import annotations

from dataclasses import dataclass, field

PERMISSIONS = {
    "admin": {"ver", "adjunto", "exportar", "cobrar", "configurar"},
    "caja": {"ver", "cobrar"},
    "bodega": {"ver", "adjunto"},
    "auditor": {"ver", "exportar"},
}


class Denied(PermissionError):
    """Acceso negado. También cubre 'no existe' para no filtrar existencia."""


@dataclass
class Unit:
    id: str
    has_pos: bool


@dataclass
class Company:
    id: str
    name: str
    units: dict[str, Unit] = field(default_factory=dict)


class Directory:
    def __init__(self) -> None:
        self.companies: dict[str, Company] = {}

    def add_company(self, cid: str, name: str) -> Company:
        if cid in self.companies:
            raise ValueError("Sociedad duplicada")
        self.companies[cid] = Company(cid, name)
        return self.companies[cid]

    def add_unit(self, cid: str, uid: str, has_pos: bool) -> Unit:
        c = self.companies[cid]
        if uid in c.units:
            raise ValueError("Unidad duplicada")
        c.units[uid] = Unit(uid, has_pos)
        return c.units[uid]

    def purchasing_route(self, cid: str, uid: str | None = None) -> str:
        """Una sociedad sin POS compra por el módulo Compras."""
        c = self.companies[cid]
        pos = any(u.has_pos for u in c.units.values()) if uid is None else c.units[uid].has_pos
        return "POS" if pos else "COMPRAS"


@dataclass(frozen=True)
class Grant:
    company: str
    branch: str  # id de unidad o "*"
    role: str


@dataclass(frozen=True)
class Actor:
    id: str
    grants: tuple[Grant, ...] = ()


def allowed(actor: Actor, action: str, company: str, branch: str | None = None) -> bool:
    for g in actor.grants:
        if g.company == company and g.branch in ("*", branch) and action in PERMISSIONS.get(g.role, ()):
            if g.branch != "*" and branch is None and action not in ("ver",):
                continue  # una sucursal no da acciones sobre toda la empresa
            return True
    return False


def require(actor: Actor, action: str, company: str, branch: str | None = None) -> None:
    if not allowed(actor, action, company, branch):
        raise Denied("Acceso negado")


@dataclass
class Record:
    id: str
    company: str
    folio: str
    data: dict
    attachments: dict[str, bytes] = field(default_factory=dict)


class ScopedStore:
    """Registros con folio interno por empresa. El mismo folio en dos empresas son registros distintos."""

    def __init__(self) -> None:
        self._by_id: dict[str, Record] = {}
        self._by_folio: dict[tuple[str, str], str] = {}

    def create(self, actor: Actor, company: str, folio: str, data: dict) -> Record:
        require(actor, "configurar", company)
        if (company, folio) in self._by_folio:
            raise ValueError("Folio repetido en la empresa")
        rec = Record(f"rec-{len(self._by_id) + 1}", company, folio, dict(data))
        self._by_id[rec.id] = rec
        self._by_folio[(company, folio)] = rec.id
        return rec

    def get_by_folio(self, actor: Actor, company: str, folio: str) -> Record:
        require(actor, "ver", company)
        return self._by_id[self._by_folio[(company, folio)]]

    def get_by_id(self, actor: Actor, rec_id: str) -> Record:
        rec = self._by_id.get(rec_id)
        if rec is None or not allowed(actor, "ver", rec.company):
            raise Denied("Acceso negado")  # mismo mensaje exista o no
        return rec

    def attach(self, actor: Actor, rec_id: str, name: str, blob: bytes) -> None:
        rec = self.get_by_id(actor, rec_id)
        require(actor, "adjunto", rec.company)
        rec.attachments[name] = blob

    def get_attachment(self, actor: Actor, rec_id: str, name: str) -> bytes:
        rec = self.get_by_id(actor, rec_id)
        require(actor, "adjunto", rec.company)
        return rec.attachments[name]

    def export(self, actor: Actor, company: str) -> list[dict]:
        require(actor, "exportar", company)
        return [{"folio": r.folio, **r.data} for r in self._by_id.values() if r.company == company]
