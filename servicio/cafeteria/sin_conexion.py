"""Operación de caja sin internet (RF-062, ADR-0018).

Gerencia (2026-12-14): «la idea es que todo pueda hacerse sin internet». La caja guarda en el equipo cada acción con su
clave de idempotencia y la hora en que se hizo, y la envía en orden al volver la conexión. Esa hora llega en la cabecera
`X-Ocurrido-En` (fecha y hora ISO con zona). El servicio:
- la deja en la auditoría de la acción (`sin_conexion`, `ocurrido_en`), junto a la hora real de llegada;
- usa su fecha en Chile como fecha de negocio de lo que depende del día (abrir turno), para que un turno abierto sin internet
  quede en su día aunque llegue al siguiente.
Solo acepta horas de hasta 72 horas atrás y no más de 5 minutos adelante. Fuera de eso responde 422: el equipo tiene la hora
mal o la acción quedó guardada demasiado tiempo, y alguien debe revisarla.
"""
from __future__ import annotations

from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone

from . import lotes

CABECERA = "x-ocurrido-en"
MAXIMO_ATRAS = timedelta(hours=72)
MAXIMO_ADELANTE = timedelta(minutes=5)

OCURRIDO: ContextVar[datetime | None] = ContextVar("ocurrido_sin_conexion", default=None)


class HoraInvalida(ValueError):
    pass


def leer(texto: str, ahora: datetime | None = None) -> datetime:
    try:
        cuando = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
    except ValueError:
        raise HoraInvalida("X-Ocurrido-En: fecha y hora inválidas (use ISO 8601 con zona)") from None
    if cuando.tzinfo is None:
        raise HoraInvalida("X-Ocurrido-En: falta la zona horaria")
    ahora = ahora or datetime.now(timezone.utc)
    if cuando > ahora + MAXIMO_ADELANTE:
        raise HoraInvalida("X-Ocurrido-En: la hora del equipo está adelantada; revísala antes de reenviar")
    if cuando < ahora - MAXIMO_ATRAS:
        raise HoraInvalida("X-Ocurrido-En: la acción guardada sin conexión tiene más de 72 horas; debe revisarla Administración")
    return cuando


def ocurrido() -> datetime | None:
    return OCURRIDO.get()


def fecha_operacion() -> date:
    """Fecha de negocio de la acción: la del momento en que se hizo, si se hizo sin conexión; si no, hoy (Chile)."""
    cuando = OCURRIDO.get()
    return cuando.astimezone(lotes.ZONA).date() if cuando else lotes.hoy()


def anotar(datos: dict | None) -> dict:
    """Agrega a los datos de auditoría la marca de una acción hecha sin conexión."""
    cuando = OCURRIDO.get()
    if cuando is None:
        return datos or {}
    return {**(datos or {}), "sin_conexion": True, "ocurrido_en": cuando.isoformat()}
