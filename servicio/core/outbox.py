"""Bandeja de salida común (RF-004): entrega de eventos a consumidores, una vez por consumidor.

Las tablas `outbox_eventos` y `outbox_consumos` están en la migración 0101 (núcleo común).
"""
from __future__ import annotations


def procesar_outbox(conexion, consumidor: str, manejar, limite: int = 100) -> int:
    """Entrega eventos pendientes a `manejar(evento)` una sola vez por consumidor.

    `manejar` y el registro de consumo corren en la misma transacción: si falla,
    el evento sigue pendiente para el siguiente intento.
    """
    procesados = 0
    filas = conexion.execute(
        "SELECT id, empresa_id, tipo, agregado_id, correlacion, carga FROM outbox_eventos e "
        "WHERE NOT EXISTS (SELECT 1 FROM outbox_consumos k WHERE k.consumidor = %s AND k.evento_id = e.id) ORDER BY id LIMIT %s",
        (consumidor, limite),
    ).fetchall()
    for fila in filas:
        evento = dict(zip(("id", "empresa_id", "tipo", "agregado_id", "correlacion", "carga"), fila))
        with conexion.transaction():
            nuevo = conexion.execute(
                "INSERT INTO outbox_consumos (consumidor, evento_id) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING evento_id",
                (consumidor, evento["id"]),
            ).fetchone()
            if nuevo is None:
                continue
            manejar(evento)
            conexion.execute("UPDATE outbox_eventos SET estado = 'publicado', publicado_en = now(), intentos = intentos + 1 "
                             "WHERE id = %s", (evento["id"],))
            procesados += 1
    return procesados
