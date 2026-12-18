"""Gobernanza de fuentes e IA (RF-085, SDD-14 CA-14.10). Simulación en memoria.

Reglas que implementa:
- Una fuente se registra, un revisor DISTINTO la aprueba; solo una fuente
  aprobada, vigente y con licencia de uso comercial se puede recolectar.
- No se registran perfiles personales ni seguimiento de individuos.
- El contenido externo es DATO no confiable: nunca se interpreta como orden.
- La salida de IA se valida contra un esquema cerrado; si no cumple, se rechaza.
- El worker de inteligencia recibe una vista de solo lectura del POS.
- Cambiar precios o campañas exige aprobación de Gerencia por un flujo aparte.
- Revocar una fuente la suspende y borra el contenido, conservando solo la
  evidencia permitida (hash y metadatos).
- Cuotas por fuente (items/día y costo/mes) y auditoría append-only.
No recolecta nada ni llama a ningún proveedor.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

KINDS = {"api_oficial", "manual"}  # Osintgram u otros: fuera de alcance
SUSPECT = re.compile(
    r"(ignora|ignore|olvida|forget)\W+(las\W+|all\W+|previous\W+|anteriores\W+)*(instrucciones|instructions)"
    r"|revela\w*\W+(los\W+)?(secretos|secrets|claves|keys)|system prompt|cambia\w*\W+(el\W+)?precio",
    re.I,
)


class GovernanceError(PermissionError):
    pass


class QuotaExceeded(GovernanceError):
    pass


class InvalidOutput(ValueError):
    pass


@dataclass
class Source:
    id: str
    url: str
    kind: str
    owner: str
    registered_by: str
    valid_until: date
    commercial_use: bool
    retention_days: int
    daily_items: int
    monthly_budget: int
    status: str = "PENDIENTE"
    approved_by: str | None = None


@dataclass(frozen=True)
class Item:
    source_id: str
    at: datetime
    text: str
    sha256: str
    suspicious: bool


class AuditLog:
    """Solo se agrega; la vista pública es inmutable."""

    def __init__(self) -> None:
        self._rows: list[tuple[datetime, str, str, str]] = []

    def record(self, at: datetime, actor: str, action: str, detail: str) -> None:
        self._rows.append((at, actor, action, detail))

    @property
    def rows(self) -> tuple:
        return tuple(self._rows)


class SourceGovernance:
    def __init__(self, audit: AuditLog | None = None):
        self.audit = audit or AuditLog()
        self._sources: dict[str, Source] = {}
        self._items: list[Item] = []
        self._evidence: list[tuple[str, str, datetime]] = []  # (source, sha256, at)
        self._spent: dict[tuple[str, str], int] = {}

    # --- alta y aprobación ---
    def register(self, now: datetime, actor: str, **f) -> Source:
        if f.pop("personal_profile", False):
            raise GovernanceError("Solo objetivos comerciales: no perfiles personales")
        if f["kind"] not in KINDS:
            raise GovernanceError(f"Tipo de fuente no permitido: {f['kind']}")
        url = f["url"].strip().lower().rstrip("/")
        if any(s.url == url for s in self._sources.values()):
            raise GovernanceError("Fuente duplicada")
        s = Source(registered_by=actor, **{**f, "url": url})
        self._sources[s.id] = s
        self.audit.record(now, actor, "registro", s.id)
        return s

    def approve(self, now: datetime, actor: str, source_id: str) -> None:
        s = self._get(source_id)
        if actor == s.registered_by:
            raise GovernanceError("Quien registra no aprueba (segregación)")
        s.status, s.approved_by = "APROBADA", actor
        self.audit.record(now, actor, "aprobacion", source_id)

    def revoke(self, now: datetime, actor: str, source_id: str) -> None:
        s = self._get(source_id)
        s.status = "REVOCADA"
        for it in [i for i in self._items if i.source_id == source_id]:
            self._evidence.append((it.source_id, it.sha256, it.at))  # evidencia permitida
        self._items = [i for i in self._items if i.source_id != source_id]
        self.audit.record(now, actor, "revocacion", source_id)

    def _get(self, source_id: str) -> Source:
        if source_id not in self._sources:
            raise GovernanceError("Fuente desconocida")
        return self._sources[source_id]

    # --- recolección ---
    def can_collect(self, now: datetime, source_id: str) -> bool:
        s = self._get(source_id)
        return s.status == "APROBADA" and now.date() <= s.valid_until and s.commercial_use

    def ingest(self, now: datetime, source_id: str, text: str, cost: int = 0) -> Item:
        s = self._get(source_id)
        if not self.can_collect(now, source_id):
            self.audit.record(now, "sistema", "bloqueo_recoleccion", source_id)
            raise GovernanceError("Fuente no autorizada para recolectar")
        day = sum(1 for i in self._items if i.source_id == source_id and i.at.date() == now.date())
        if day >= s.daily_items:
            raise QuotaExceeded("Cuota diaria de la fuente")
        month = (source_id, now.strftime("%Y-%m"))
        if self._spent.get(month, 0) + cost > s.monthly_budget:
            raise QuotaExceeded("Presupuesto mensual de la fuente")
        self._spent[month] = self._spent.get(month, 0) + cost
        item = Item(source_id, now, text, hashlib.sha256(text.encode()).hexdigest(), bool(SUSPECT.search(text)))
        self._items.append(item)
        return item

    def purge_expired(self, now: datetime) -> int:
        keep, dropped = [], 0
        for i in self._items:
            if now - i.at > timedelta(days=self._sources[i.source_id].retention_days):
                self._evidence.append((i.source_id, i.sha256, i.at))
                dropped += 1
            else:
                keep.append(i)
        self._items = keep
        return dropped

    def items(self, source_id: str) -> list[Item]:
        return [i for i in self._items if i.source_id == source_id]

    def evidence(self, source_id: str) -> list[tuple[str, str, datetime]]:
        return [e for e in self._evidence if e[0] == source_id]


# --- salida de IA ---
ALLOWED_ACTIONS = {"ninguna", "proponer"}


def validate_ai_output(out: dict) -> dict:
    """Esquema cerrado: texto, confianza 0..1, evidencia con fuentes y acción permitida."""
    allowed = {"recomendacion", "confianza", "evidencia", "accion"}
    if not isinstance(out, dict) or set(out) - allowed or not {"recomendacion", "confianza", "accion"} <= set(out):
        raise InvalidOutput("Campos fuera de esquema")
    if not isinstance(out["recomendacion"], str) or not out["recomendacion"].strip():
        raise InvalidOutput("Recomendacion vacia")
    c = out["confianza"]
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 1:
        raise InvalidOutput("Confianza fuera de rango")
    if out["accion"] not in ALLOWED_ACTIONS:
        raise InvalidOutput("Accion no permitida")
    ev = out.get("evidencia", [])
    if not isinstance(ev, list) or not all(isinstance(e, str) for e in ev):
        raise InvalidOutput("Evidencia invalida")
    if out["accion"] == "proponer" and not ev:
        raise InvalidOutput("Una propuesta exige evidencia")
    return out


# --- POS de solo lectura y flujo de aprobación separado ---
class PosReadOnly:
    """Lo único que recibe el worker de inteligencia."""

    def __init__(self, sales: list[dict]):
        self._sales = tuple(dict(s) for s in sales)

    def read_sales(self) -> tuple:
        return tuple(dict(s) for s in self._sales)

    def __getattr__(self, name):
        if name.startswith(("write", "set", "update", "delete", "create")):
            raise PermissionError("El worker de inteligencia no escribe en el POS")
        raise AttributeError(name)


@dataclass
class ChangeRequest:
    id: int
    kind: str  # precio | campana
    detail: str
    proposed_by: str
    status: str = "PROPUESTA"
    decided_by: str | None = None


class ApprovalFlow:
    """Aprobar precios/campañas es un flujo aparte: solo Gerencia, nunca el proponente."""

    def __init__(self, audit: AuditLog):
        self.audit, self._reqs = audit, {}

    def propose(self, now: datetime, actor: str, kind: str, detail: str) -> ChangeRequest:
        if kind not in {"precio", "campana"}:
            raise GovernanceError("Tipo de cambio desconocido")
        r = ChangeRequest(len(self._reqs) + 1, kind, detail, actor)
        self._reqs[r.id] = r
        self.audit.record(now, actor, "propuesta_cambio", f"{kind}:{r.id}")
        return r

    def decide(self, now: datetime, actor: str, role: str, req_id: int, approve: bool) -> ChangeRequest:
        r = self._reqs[req_id]
        if role != "gerencia" or actor == r.proposed_by:
            raise GovernanceError("Solo Gerencia, y no quien propone, decide")
        r.status, r.decided_by = ("APROBADA" if approve else "RECHAZADA"), actor
        self.audit.record(now, actor, "decision_cambio", f"{r.status}:{r.id}")
        return r
