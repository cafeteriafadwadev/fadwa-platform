"""Operabilidad de integraciones (RF-063, SDD-19, CA-19.08).

`procesar_con_alertas` entrega eventos de la bandeja de salida a un consumidor como `procesar_outbox`, pero un fallo no detiene a
los demás eventos: se registra (ámbito, operación, intentos y solo la CLASE del error), se reintenta en la siguiente pasada y, al
llegar al umbral, el evento pasa a `en_revision` y se avisa a administración y gerencia. Nada de la carga del evento ni del mensaje
del error llega al registro, al aviso ni al log (recuperación sin fuga de datos). `reintentar` (persona autorizada) devuelve un
evento en revisión a la cola; un reintento que funciona deja el fallo `recuperado`.
"""
from __future__ import annotations

import json
import logging
import uuid

from .permisos import Actor, NoEncontrado

UMBRAL_POR_DEFECTO = 3
ROLES_AVISO = ("administracion", "gerencia")
log = logging.getLogger("servicio.operabilidad")


def _sucursal(carga) -> str | None:
    valor = carga.get("sucursal_id") if isinstance(carga, dict) else None
    return valor if isinstance(valor, str) and valor and len(valor) <= 80 else None


def _registrar_fallo(conexion, evento: dict, consumidor: str, error: Exception, umbral: int) -> dict:
    sucursal_id = _sucursal(evento["carga"])
    fila = conexion.execute(
        "INSERT INTO fallos_integracion (empresa_id, sucursal_id, consumidor, evento_id, operacion, referencia, correlacion, error_clase) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (consumidor, evento_id) DO UPDATE SET intentos = fallos_integracion.intentos + 1, ultimo_en = clock_timestamp(), "
        "error_clase = EXCLUDED.error_clase, "
        "estado = CASE WHEN fallos_integracion.estado = 'recuperado' THEN 'abierto' ELSE fallos_integracion.estado END, "
        "recuperado_en = NULL RETURNING id, intentos",
        (evento["empresa_id"], sucursal_id, consumidor, evento["id"], evento["tipo"], evento["agregado_id"], evento["correlacion"],
         type(error).__name__)).fetchone()
    fallo_id, intentos = fila
    en_revision = intentos >= umbral
    if en_revision:
        conexion.execute("UPDATE fallos_integracion SET estado = 'en_revision' WHERE id = %s", (fallo_id,))
        conexion.execute("UPDATE outbox_eventos SET estado = 'en_revision', intentos = %s WHERE id = %s", (intentos, evento["id"]))
        ambito = evento["empresa_id"] + (f" / {sucursal_id}" if sucursal_id else "")
        titulo = f"Falló la integración «{consumidor}»: {evento['tipo']}"
        texto = (f"Ámbito: {ambito}. Operación: {evento['tipo']} ({evento['agregado_id']}). Consumidor: {consumidor}. "
                 f"Intentos: {intentos}. El evento queda en revisión; un administrador puede reintentarlo. "
                 f"Código de seguimiento: {evento['correlacion']}.")
        for rol in ROLES_AVISO:
            conexion.execute(
                "INSERT INTO notificaciones (empresa_id, id, canal, destinatario_rol, sucursal_id, referencia, titulo, texto, enlace) "
                "VALUES (%s, %s, 'app', %s, %s, %s, %s, %s, '/operabilidad') ON CONFLICT (empresa_id, canal, referencia) DO NOTHING",
                (evento["empresa_id"], f"NOT-{fallo_id}-{intentos}-{rol}", rol, sucursal_id,
                 f"fallo:{consumidor}:{evento['id']}:{rol}:{uuid.uuid4().hex}", titulo, texto))
    # Sin mensaje del error ni carga: solo ámbito, operación y la clase del error.
    log.warning("fallo_integracion", extra={"evento": "fallo_integracion", "empresa": evento["empresa_id"], "sucursal": sucursal_id,
                                            "consumidor": consumidor, "operacion": evento["tipo"], "intentos": intentos,
                                            "error_clase": type(error).__name__, "en_revision": en_revision})
    return {"fallo_id": fallo_id, "intentos": intentos, "en_revision": en_revision}


def procesar_con_alertas(conexion, consumidor: str, manejar, limite: int = 100, umbral: int = UMBRAL_POR_DEFECTO) -> dict:
    """Entrega eventos pendientes una vez por consumidor. Devuelve {procesados, fallidos, en_revision, recuperados}."""
    resumen = {"procesados": 0, "fallidos": 0, "en_revision": 0, "recuperados": 0}
    filas = conexion.execute(
        "SELECT id, empresa_id, tipo, agregado_id, correlacion, carga FROM outbox_eventos e "
        "WHERE e.estado <> 'en_revision' AND NOT EXISTS (SELECT 1 FROM outbox_consumos k WHERE k.consumidor = %s AND k.evento_id = e.id) "
        "ORDER BY id LIMIT %s", (consumidor, limite)).fetchall()
    for fila in filas:
        evento = dict(zip(("id", "empresa_id", "tipo", "agregado_id", "correlacion", "carga"), fila))
        try:
            with conexion.transaction():
                nuevo = conexion.execute("INSERT INTO outbox_consumos (consumidor, evento_id) VALUES (%s, %s) ON CONFLICT DO NOTHING "
                                         "RETURNING evento_id", (consumidor, evento["id"])).fetchone()
                if nuevo is None:
                    continue
                manejar(evento)
                conexion.execute("UPDATE outbox_eventos SET estado = 'publicado', publicado_en = now(), intentos = intentos + 1 "
                                 "WHERE id = %s", (evento["id"],))
        except Exception as error:  # noqa: BLE001 - un consumidor roto no debe detener a los demás eventos
            with conexion.transaction():
                r = _registrar_fallo(conexion, evento, consumidor, error, umbral)
            resumen["fallidos"] += 1
            resumen["en_revision"] += int(r["en_revision"])
            continue
        resumen["procesados"] += 1
        if conexion.execute("UPDATE fallos_integracion SET estado = 'recuperado', recuperado_en = clock_timestamp() "
                            "WHERE consumidor = %s AND evento_id = %s AND estado <> 'recuperado' RETURNING 1",
                            (consumidor, evento["id"])).fetchone():
            resumen["recuperados"] += 1
    return resumen


def listar(conexion, actor: Actor, empresa_id: str, sucursal_id: str | None = None, *, solo_abiertos: bool = True) -> list[dict]:
    actor.exigir("ver_operabilidad", empresa_id, sucursal_id)
    filas = conexion.execute(
        "SELECT id, sucursal_id, consumidor, operacion, referencia, correlacion, intentos, error_clase, estado, ultimo_en, recuperado_en "
        "FROM fallos_integracion WHERE empresa_id = %s AND (%s::text IS NULL OR sucursal_id = %s) "
        "AND (NOT %s OR estado <> 'recuperado') ORDER BY ultimo_en DESC, id DESC LIMIT 200",
        (empresa_id, sucursal_id, sucursal_id, solo_abiertos)).fetchall()
    campos = ("fallo_id", "sucursal_id", "consumidor", "operacion", "referencia", "correlacion", "intentos", "error_clase", "estado")
    return [{**dict(zip(campos, f)), "ultimo_en": f[9].isoformat(), "recuperado_en": f[10].isoformat() if f[10] else None} for f in filas]


def reintentar(conexion, actor: Actor, empresa_id: str, fallo_id: int) -> dict:
    """Devuelve un evento en revisión a la cola para que el consumidor lo vuelva a intentar (queda auditado)."""
    from ..cafeteria.operacion import TransicionInvalida
    with conexion.transaction():
        fila = conexion.execute("SELECT sucursal_id, consumidor, evento_id, estado FROM fallos_integracion "
                                "WHERE empresa_id = %s AND id = %s FOR UPDATE", (empresa_id, fallo_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        sucursal_id, consumidor, evento_id, estado = fila
        actor.exigir("reintentar_integracion", empresa_id, sucursal_id)
        if estado != "en_revision":
            raise TransicionInvalida(f"ese fallo está {estado}: solo se reintenta lo que está en revisión")
        conexion.execute("UPDATE fallos_integracion SET estado = 'abierto', intentos = 0 WHERE id = %s", (fallo_id,))
        conexion.execute("UPDATE outbox_eventos SET estado = 'pendiente' WHERE id = %s", (evento_id,))
        conexion.execute("DELETE FROM outbox_consumos WHERE consumidor = %s AND evento_id = %s", (consumidor, evento_id))
        conexion.execute(
            "INSERT INTO auditoria_operaciones (empresa_id, sucursal_id, actor, accion, entidad, entidad_id, motivo, datos) "
            "VALUES (%s, %s, %s, 'reintentar_integracion', 'fallo_integracion', %s, '', %s)",
            (empresa_id, sucursal_id, actor.usuario_id, str(fallo_id), json.dumps({"consumidor": consumidor, "evento_id": evento_id})))
    return {"fallo_id": fallo_id, "estado": "abierto", "evento_id": evento_id}
