"""Asientos de caja que nacen de los pagos (Incremento 3, RF-040, SDD-02).

Funciones de bajo nivel que corren dentro de la transacción del pago o de la reversa
(servicio/cafeteria/operacion.py). Un cobro confirmado entra al turno abierto de la
caja de su sucursal; si la caja está cerrada queda sin turno y lo absorbe el turno
que se abra después (mismo criterio que la caja del hotel en Herencia). El monto que
entra es lo aplicado a la cuenta: el vuelto del efectivo no queda en la caja.

El turno abierto se lee con FOR SHARE: un cierre concurrente espera a que el cobro
confirme y lo incluye en su cuadratura; si el cierre llegó antes, el cobro ya no ve
el turno y queda para el siguiente. Los índices únicos impiden asentar dos veces el
mismo pago o la misma reversa.
"""
from __future__ import annotations

import json
import uuid

CAJA_POR_DEFECTO = "principal"


def _id() -> str:
    return f"MOV-{uuid.uuid4().hex[:16]}"


def _auditar(c, empresa_id: str, sucursal_id: str, actor: str, accion: str, movimiento_id: str, motivo: str, datos: dict) -> None:
    """Cada movimiento de caja deja su rastro: quién, cuándo (creado_en) y en qué sucursal (RF-061)."""
    c.execute(
        "INSERT INTO auditoria_operaciones (empresa_id, sucursal_id, actor, accion, entidad, entidad_id, motivo, datos) "
        "VALUES (%s, %s, %s, %s, 'caja_movimiento', %s, %s, %s)",
        (empresa_id, sucursal_id, actor, accion, movimiento_id, motivo, json.dumps(datos, ensure_ascii=False)),
    )


def turno_abierto_id(c, empresa_id: str, sucursal_id: str, caja: str = CAJA_POR_DEFECTO) -> str | None:
    fila = c.execute(
        "SELECT id FROM caja_turnos WHERE empresa_id = %s AND sucursal_id = %s AND caja = %s AND estado = 'abierto' FOR SHARE",
        (empresa_id, sucursal_id, caja),
    ).fetchone()
    return fila[0] if fila else None


def asentar_cobro(c, empresa_id: str, sucursal_id: str, pago_id: str, medio: str, monto_clp: int, actor: str) -> str | None:
    """Movimiento `cobro` (+) por lo aplicado de un pago confirmado. Devuelve el turno o None."""
    if monto_clp <= 0:
        return None
    turno_id = turno_abierto_id(c, empresa_id, sucursal_id)
    fila = c.execute(
        "INSERT INTO caja_movimientos (empresa_id, id, sucursal_id, caja, turno_id, tipo, medio, monto_clp, pago_id, actor) "
        "VALUES (%s, %s, %s, %s, %s, 'cobro', %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
        (empresa_id, _id(), sucursal_id, CAJA_POR_DEFECTO, turno_id, medio, monto_clp, pago_id, actor),
    ).fetchone()
    if fila is not None:
        _auditar(c, empresa_id, sucursal_id, actor, "caja_cobro", fila[0], "",
                 {"turno_id": turno_id, "pago_id": pago_id, "medio": medio, "monto_clp": monto_clp})
    return turno_id


def asentar_reversa(c, empresa_id: str, sucursal_id: str, pago_id: str, reversa_id: str, monto_clp: int,
                    motivo: str, actor: str) -> str | None:
    """Movimiento `reversa_cobro` (-) en el turno abierto al momento de revertir (la devolución sale de esa caja)."""
    if monto_clp <= 0:
        return None
    medio = c.execute("SELECT medio FROM pagos WHERE empresa_id = %s AND id = %s", (empresa_id, pago_id)).fetchone()[0]
    turno_id = turno_abierto_id(c, empresa_id, sucursal_id)
    fila = c.execute(
        "INSERT INTO caja_movimientos (empresa_id, id, sucursal_id, caja, turno_id, tipo, medio, monto_clp, pago_id, reversa_id, "
        "motivo, actor) VALUES (%s, %s, %s, %s, %s, 'reversa_cobro', %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id",
        (empresa_id, _id(), sucursal_id, CAJA_POR_DEFECTO, turno_id, medio, -monto_clp, pago_id, reversa_id, motivo, actor),
    ).fetchone()
    if fila is not None:
        _auditar(c, empresa_id, sucursal_id, actor, "caja_reversa_cobro", fila[0], motivo,
                 {"turno_id": turno_id, "pago_id": pago_id, "reversa_id": reversa_id, "medio": medio, "monto_clp": monto_clp})
    return turno_id
