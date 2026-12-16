"""Pedidos públicos (RF-050, RF-004): el borde envía, el núcleo real recibe.

El pedido crea una cuenta y su comanda con las mismas tablas que usa la caja, de modo que
cocina y caja lo ven sin camino paralelo. El precio sale de la revisión publicada que vio el
cliente, no de la carta operativa más nueva (RF-010). Pago en el local: aquí no se cobra.
"""
from __future__ import annotations

import re
import secrets

from ..cafeteria.operacion import Nucleo, TransicionInvalida, _id
from ..core.permisos import Actor, NoEncontrado

AUTOR = "servicio:landing"
MAX_LINEAS = 30
MAX_CANTIDAD = 20
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_MESA = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_CAMPOS = {"items", "name", "mesaId"}


def normalizar(cuerpo: dict) -> tuple[list[dict], str, str | None]:
    """Valida y normaliza. Mismo contenido lógico → mismo cuerpo (base de la idempotencia).

    `mesaId` es opcional (mostrador). Si viene, debe ser el id de mesa de la sucursal pública
    (SDD-17 / RF-050: QR valida sucursal+mesa). Mesa ajena → rechazo.
    """
    if not isinstance(cuerpo, dict) or set(cuerpo) - _CAMPOS:
        raise TransicionInvalida("el pedido solo admite items, name y mesaId")
    items = cuerpo.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_LINEAS:
        raise TransicionInvalida("el pedido debe traer entre 1 y 30 productos")
    agregado: dict[str, int] = {}
    for item in items:
        if not isinstance(item, dict):
            raise TransicionInvalida("producto o cantidad inválidos")
        producto, cantidad = item.get("id"), item.get("quantity")
        if not isinstance(producto, str) or not producto or isinstance(cantidad, bool) \
                or not isinstance(cantidad, int) or not 1 <= cantidad <= MAX_CANTIDAD:
            raise TransicionInvalida("producto o cantidad inválidos")
        agregado[producto] = agregado.get(producto, 0) + cantidad
    if any(c > MAX_CANTIDAD for c in agregado.values()):
        raise TransicionInvalida("cantidad inválida")
    nombre = _CONTROL.sub("", str(cuerpo.get("name") or "")).strip()[:40]
    mesa = cuerpo.get("mesaId")
    if mesa is None or mesa == "":
        mesa_id = None
    elif not isinstance(mesa, str) or not _MESA.match(mesa):
        raise TransicionInvalida("mesa inválida")
    else:
        mesa_id = mesa
    return [{"id": k, "quantity": v} for k, v in sorted(agregado.items())], nombre, mesa_id


def estado_publico(estados: list[str]) -> str:
    vivos = [e for e in estados if e not in ("cancelada", "baja")]
    if not vivos:
        return "cancelado"
    if all(e == "entregada" for e in vivos):
        return "entregado"
    if all(e in ("preparada", "entregada") for e in vivos):
        return "listo"
    return "en_preparacion"


class PedidosPublicos(Nucleo):
    def recibir(self, empresa_id: str, sucursal_id: str, cuerpo: dict, clave: str) -> dict:
        items, nombre, mesa_id = normalizar(cuerpo)
        actor = Actor(usuario_id=AUTOR, membresias=())

        def operacion():
            revision = self.c.execute(
                "SELECT COALESCE(max(revision), 0) FROM catalogo_revisiones WHERE empresa_id = %s AND sucursal_id = %s",
                (empresa_id, sucursal_id),
            ).fetchone()[0]
            if not revision:
                raise TransicionInvalida("no hay carta publicada")
            if mesa_id is not None:
                existe = self.c.execute(
                    "SELECT 1 FROM mesas WHERE empresa_id = %s AND sucursal_id = %s AND id = %s",
                    (empresa_id, sucursal_id, mesa_id),
                ).fetchone()
                if existe is None:
                    raise TransicionInvalida("mesa no pertenece a esta sucursal")
            lineas = []
            for item in items:
                fila = self.c.execute(
                    "SELECT v.version, v.precio_clp, v.estacion, COALESCE(c.disponible, false) "
                    "FROM catalogo_revision_items i "
                    "JOIN producto_versiones v ON v.empresa_id = i.empresa_id AND v.producto_id = i.producto_id AND v.version = i.version "
                    "LEFT JOIN carta_sucursal c ON c.empresa_id = i.empresa_id AND c.sucursal_id = i.sucursal_id AND c.producto_id = i.producto_id "
                    "WHERE i.empresa_id = %s AND i.sucursal_id = %s AND i.revision = %s AND i.producto_id = %s",
                    (empresa_id, sucursal_id, revision, item["id"]),
                ).fetchone()
                if fila is None or not fila[3]:
                    raise TransicionInvalida(f"producto no disponible: {item['id']}")
                lineas.append((item, *fila[:3]))

            cuenta_id = _id("CTA")
            etiqueta = ("Pedido web " + nombre).strip() or "Pedido web"
            if mesa_id:
                etiqueta = f"{etiqueta} · mesa {mesa_id}"[:80]
            self.c.execute(
                "INSERT INTO cuentas (empresa_id, sucursal_id, id, modalidad, mesa_id, responsable, abierta_por) "
                "VALUES (%s, %s, %s, 'ordinaria', %s, %s, %s)",
                (empresa_id, sucursal_id, cuenta_id, mesa_id, etiqueta, AUTOR),
            )
            total, por_estacion = 0, {}
            for item, version, precio, estacion in lineas:
                linea_id = _id("LIN")
                self.c.execute(
                    "INSERT INTO lineas_cuenta (empresa_id, id, sucursal_id, cuenta_id, producto_id, producto_version, "
                    "precio_unitario_clp, cantidad, creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, linea_id, sucursal_id, cuenta_id, item["id"], version, precio, item["quantity"], AUTOR),
                )
                for _ in range(item["quantity"]):
                    unidad_id = _id("UC")
                    self.c.execute(
                        "INSERT INTO unidades_consumo (empresa_id, sucursal_id, id, cuenta_id, linea_id, estacion, estado) "
                        "VALUES (%s, %s, %s, %s, %s, %s, 'enviada')",
                        (empresa_id, sucursal_id, unidad_id, cuenta_id, linea_id, estacion),
                    )
                    por_estacion.setdefault(estacion, []).append(unidad_id)
                total += precio * item["quantity"]
            self._tocar_cuenta(empresa_id, cuenta_id, total_delta=total)
            comandas = {}
            for estacion, unidades in sorted(por_estacion.items()):
                comanda_id = _id("COM")
                self.c.execute(
                    "INSERT INTO comandas (empresa_id, id, sucursal_id, cuenta_id, estacion, creado_por) "
                    "VALUES (%s, %s, %s, %s, %s, %s)", (empresa_id, comanda_id, sucursal_id, cuenta_id, estacion, AUTOR),
                )
                for unidad_id in unidades:
                    self.c.execute(
                        "INSERT INTO comanda_eventos (empresa_id, comanda_id, revision, unidad_id, evento, actor) "
                        "VALUES (%s, %s, 1, %s, 'enviada', %s)", (empresa_id, comanda_id, unidad_id, AUTOR),
                    )
                self._evento(empresa_id, "ComandaEnviada", comanda_id, cuenta_id,
                             {"comanda_id": comanda_id, "estacion": estacion, "unidades": unidades, "revision": 1})
                comandas[estacion] = {"comanda_id": comanda_id, "unidades": unidades}
            token = secrets.token_urlsafe(24)
            self.c.execute(
                "INSERT INTO pedidos_publicos (empresa_id, token, sucursal_id, cuenta_id, catalogo_revision) "
                "VALUES (%s, %s, %s, %s, %s)", (empresa_id, token, sucursal_id, cuenta_id, revision),
            )
            self._auditar(actor, empresa_id, sucursal_id, "recibir_pedido_publico", "cuenta", cuenta_id,
                          datos={"items": items, "total": total, "catalogo_revision": revision,
                                 "mesa_id": mesa_id, "comandas": comandas})
            self._evento(empresa_id, "PedidoPublicoRecibido", cuenta_id, cuenta_id,
                         {"cuenta_id": cuenta_id, "sucursal_id": sucursal_id, "total": total, "mesa_id": mesa_id})
            respuesta = {"orderToken": token, "status": "recibido", "total": total, "currency": "CLP",
                         "catalogRevision": revision}
            if mesa_id:
                respuesta["mesaId"] = mesa_id
            return respuesta

        with self.c.transaction():
            return self._ejecutar(empresa_id, "pub:" + clave, "recibir_pedido_publico",
                                  {"sucursal": sucursal_id, "items": items, "name": nombre, "mesa": mesa_id},
                                  operacion)

    def ver(self, empresa_id: str, token: str) -> dict:
        fila = self.c.execute(
            "SELECT cuenta_id, catalogo_revision, creado_en FROM pedidos_publicos WHERE empresa_id = %s AND token = %s",
            (empresa_id, token),
        ).fetchone()
        if fila is None:
            raise NoEncontrado("pedido no encontrado")
        cuenta_id, revision, creado_en = fila
        estados = [e for (e,) in self.c.execute(
            "SELECT estado FROM unidades_consumo WHERE empresa_id = %s AND cuenta_id = %s", (empresa_id, cuenta_id)).fetchall()]
        items = [{"id": p, "title": t, "quantity": int(q)} for p, t, q in self.c.execute(
            "SELECT l.producto_id, p.nombre, l.cantidad FROM lineas_cuenta l "
            "JOIN productos_venta p ON p.empresa_id = l.empresa_id AND p.id = l.producto_id "
            "WHERE l.empresa_id = %s AND l.cuenta_id = %s ORDER BY l.producto_id", (empresa_id, cuenta_id)).fetchall()]
        return {"status": estado_publico(estados), "items": items, "catalogRevision": revision,
                "createdAt": creado_en.isoformat()}
