"""Avisos dentro de la aplicación (Incremento 3, RF-078 / D-12 ajustado, ADR-0011).

Un aviso va dirigido a un rol (y a una sucursal, si la tiene). Lo ve cada usuario con una membresía de ese
rol que cubra la sucursal; cada uno lo marca como leído por su cuenta. Nada se borra ni se reescribe.
"""
from __future__ import annotations

from ..core.permisos import Actor, NoEncontrado
from .caja import _iso
from .operacion import Nucleo


def _filtro(actor: Actor, empresa_id: str) -> tuple[str, list]:
    """Condición SQL: avisos de los roles del usuario, en su ámbito de sucursales."""
    partes, valores = [], []
    for m in actor.membresias:
        if m.empresa_id != empresa_id:
            continue
        if m.sucursal_id is None:
            partes.append("n.destinatario_rol = %s")
            valores.append(m.rol)
        else:
            partes.append("(n.destinatario_rol = %s AND (n.sucursal_id IS NULL OR n.sucursal_id = %s))")
            valores += [m.rol, m.sucursal_id]
    return ("(" + " OR ".join(partes) + ")" if partes else "false"), valores


class Avisos(Nucleo):
    def mis_avisos(self, actor: Actor, empresa_id: str, limite: int = 30) -> dict:
        condicion, valores = _filtro(actor, empresa_id)
        filas = self.c.execute(
            "SELECT n.id, n.titulo, n.texto, n.enlace, n.sucursal_id, n.creado_en, l.leido_en FROM notificaciones n "
            "LEFT JOIN notificacion_lecturas l ON l.empresa_id = n.empresa_id AND l.notificacion_id = n.id AND l.usuario_id = %s "
            f"WHERE n.empresa_id = %s AND n.canal = 'app' AND {condicion} ORDER BY n.creado_en DESC LIMIT %s",
            [actor.usuario_id, empresa_id, *valores, limite]).fetchall()
        (sin_leer,) = self.c.execute(
            "SELECT count(*) FROM notificaciones n WHERE n.empresa_id = %s AND n.canal = 'app' AND "
            f"{condicion} AND NOT EXISTS (SELECT 1 FROM notificacion_lecturas l WHERE l.empresa_id = n.empresa_id "
            "AND l.notificacion_id = n.id AND l.usuario_id = %s)", [empresa_id, *valores, actor.usuario_id]).fetchone()
        return {"sin_leer": sin_leer, "avisos": [
            {"aviso_id": i, "titulo": t, "texto": x, "enlace": e, "sucursal_id": s, "creado_en": _iso(c), "leido": l is not None}
            for i, t, x, e, s, c, l in filas]}

    def marcar_leido(self, actor: Actor, empresa_id: str, aviso_id: str) -> dict:
        """Idempotente: marcar dos veces no cambia nada. Un aviso fuera de su ámbito no existe para el usuario."""
        condicion, valores = _filtro(actor, empresa_id)
        with self.c.transaction():
            if not self.c.execute(f"SELECT 1 FROM notificaciones n WHERE n.empresa_id = %s AND n.id = %s AND {condicion}",
                                  [empresa_id, aviso_id, *valores]).fetchone():
                raise NoEncontrado("recurso no encontrado")
            self.c.execute("INSERT INTO notificacion_lecturas (empresa_id, notificacion_id, usuario_id) VALUES (%s, %s, %s) "
                           "ON CONFLICT DO NOTHING", (empresa_id, aviso_id, actor.usuario_id))
        return {"aviso_id": aviso_id, "leido": True}

    # ---------------------------------------------------------------- notificaciones en el teléfono (Web Push)
    def suscribir_push(self, actor: Actor, empresa_id: str, endpoint: str, p256dh: str, auth: str) -> dict:
        """Guarda el teléfono o navegador del usuario. Volver a suscribir el mismo lo reasigna al usuario actual."""
        from .push import endpoint_permitido

        if not any(m.empresa_id == empresa_id for m in actor.membresias):
            raise NoEncontrado("recurso no encontrado")
        if not endpoint_permitido(endpoint):
            raise ValueError("servicio de notificaciones no reconocido")
        with self.c.transaction():
            self.c.execute("DELETE FROM push_suscripciones WHERE endpoint = %s", (endpoint,))
            self.c.execute("INSERT INTO push_suscripciones (empresa_id, usuario_id, endpoint, p256dh, auth) VALUES (%s, %s, %s, %s, %s)",
                           (empresa_id, actor.usuario_id, endpoint, p256dh, auth))
        return {"activo": True}

    def desuscribir_push(self, actor: Actor, empresa_id: str, endpoint: str) -> dict:
        self.c.execute("DELETE FROM push_suscripciones WHERE endpoint = %s AND empresa_id = %s AND usuario_id = %s",
                       (endpoint, empresa_id, actor.usuario_id))
        return {"activo": False}
