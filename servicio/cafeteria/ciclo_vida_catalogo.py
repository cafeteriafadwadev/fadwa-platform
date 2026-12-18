"""Ciclo de vida del catálogo y discontinuación (RF-073, SDD-10, CA-10.01).

Evalúa productos de venta e insumos sin compras ni ventas en una ventana configurable (propuesta inicial 90 días,
no política aprobada), expone dependencias (última compra, última venta, stock, recetas vigentes y órdenes abiertas),
propone y aprueba el archivo lógico diferenciando SKU temporal vs discontinuado, conserva todo el histórico y permite
reactivación autorizada. Nunca borra registros ni desactiva automáticamente un producto con ventas recientes o un
insumo referenciado por una receta vigente.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from psycopg.types.json import Jsonb

from ..core.permisos import Actor, NoEncontrado
from .abastecimiento import Abastecimiento
from .operacion import TransicionInvalida, _id

VENTANA_INICIAL_DIAS = 90
TIPOS_ITEM = ("producto", "insumo")
CLASIFICACIONES_ARCHIVO = ("temporal", "discontinuado")


class CicloVidaCatalogo(Abastecimiento):
    """Evaluación de inactividad, archivo lógico auditado y reactivación de productos e insumos."""

    def _ahora(self, referencia: datetime | None) -> datetime:
        if referencia is None:
            return datetime.now(timezone.utc)
        return referencia if referencia.tzinfo else referencia.replace(tzinfo=timezone.utc)

    def _validar_ventana(self, ventana_dias: int) -> int:
        if isinstance(ventana_dias, bool) or not isinstance(ventana_dias, int) or not (1 <= ventana_dias <= 3650):
            raise TransicionInvalida("la ventana debe ser un entero entre 1 y 3650 días")
        return ventana_dias

    def _dependencias_producto(self, empresa_id: str, producto_id: str, corte: datetime) -> dict:
        fila = self.c.execute(
            "SELECT id, nombre, activo, clasificacion FROM productos_venta WHERE empresa_id = %s AND id = %s",
            (empresa_id, producto_id),
        ).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        ultima_venta = self.c.execute(
            "SELECT max(l.creado_en) FROM lineas_cuenta l "
            "JOIN cuentas cu ON cu.empresa_id = l.empresa_id AND cu.id = l.cuenta_id "
            "WHERE l.empresa_id = %s AND l.producto_id = %s AND cu.estado <> 'anulada'",
            (empresa_id, producto_id),
        ).fetchone()[0]
        sucursales_activas = [
            r[0] for r in self.c.execute(
                "SELECT sucursal_id FROM carta_sucursal WHERE empresa_id = %s AND producto_id = %s AND disponible ORDER BY sucursal_id",
                (empresa_id, producto_id),
            ).fetchall()
        ]
        # Insumos que requiere la última versión publicada del producto.
        insumos_receta = [
            {"insumo_id": r[0], "cantidad": str(r[1])} for r in self.c.execute(
                "SELECT r.insumo_id, r.cantidad FROM receta_lineas r "
                "WHERE r.empresa_id = %s AND r.producto_id = %s "
                "AND r.version = (SELECT max(v.version) FROM producto_versiones v WHERE v.empresa_id = r.empresa_id AND v.producto_id = r.producto_id) "
                "ORDER BY r.insumo_id",
                (empresa_id, producto_id),
            ).fetchall()
        ]
        tiene_venta_en_ventana = ultima_venta is not None and ultima_venta >= corte
        return {
            "tipo_item": "producto",
            "item_id": fila[0],
            "nombre": fila[1],
            "activo": bool(fila[2]),
            "clasificacion": fila[3],
            "ultima_venta_en": ultima_venta.isoformat() if ultima_venta else None,
            "ultima_compra_en": None,
            "stock_actual": None,
            "sucursales_en_carta": sucursales_activas,
            "recetas_activas": [],
            "insumos_receta": insumos_receta,
            "ordenes_abiertas": [],
            "tiene_actividad_en_ventana": tiene_venta_en_ventana,
            "bloqueos": (["ventas_en_ventana"] if tiene_venta_en_ventana else []),
            "candidato_inactividad": bool(fila[2]) and not tiene_venta_en_ventana,
            "archivo_automatico": False,
        }

    def _dependencias_insumo(self, empresa_id: str, insumo_id: str, corte: datetime) -> dict:
        fila = self.c.execute(
            "SELECT id, nombre, unidad, activo, clasificacion FROM insumos WHERE empresa_id = %s AND id = %s",
            (empresa_id, insumo_id),
        ).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        ultima_compra = self.c.execute(
            "SELECT max(r.fecha_recepcion) FROM recepciones r "
            "JOIN lotes l ON l.empresa_id = r.empresa_id AND l.recepcion_id = r.id "
            "WHERE r.empresa_id = %s AND l.insumo_id = %s",
            (empresa_id, insumo_id),
        ).fetchone()[0]
        ultima_venta = self.c.execute(
            "SELECT max(k.creado_en) FROM movimientos_kardex k "
            "WHERE k.empresa_id = %s AND k.insumo_id = %s AND k.causa IN ('venta', 'consumo')",
            (empresa_id, insumo_id),
        ).fetchone()[0]
        stock = self.c.execute(
            "SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND insumo_id = %s",
            (empresa_id, insumo_id),
        ).fetchone()[0]
        # Recetas vigentes: productos activos y disponibles en al menos una sucursal cuya versión vigente usa este insumo.
        recetas_activas = [
            {"producto_id": r[0], "nombre": r[1], "sucursal_id": r[2], "version": r[3]}
            for r in self.c.execute(
                "SELECT DISTINCT c.producto_id, p.nombre, c.sucursal_id, c.version "
                "FROM carta_sucursal c "
                "JOIN productos_venta p ON p.empresa_id = c.empresa_id AND p.id = c.producto_id "
                "JOIN receta_lineas rl ON rl.empresa_id = c.empresa_id AND rl.producto_id = c.producto_id AND rl.version = c.version "
                "WHERE c.empresa_id = %s AND rl.insumo_id = %s AND c.disponible AND p.activo "
                "ORDER BY c.producto_id, c.sucursal_id",
                (empresa_id, insumo_id),
            ).fetchall()
        ]
        ordenes_abiertas = [
            {"orden_id": r[0], "sucursal_id": r[1], "estado": r[2], "cantidad": str(r[3])}
            for r in self.c.execute(
                "SELECT o.id, o.sucursal_id, o.estado, ol.cantidad "
                "FROM ordenes_compra o "
                "JOIN orden_lineas ol ON ol.empresa_id = o.empresa_id AND ol.orden_id = o.id "
                "WHERE o.empresa_id = %s AND ol.insumo_id = %s AND o.estado IN ('borrador', 'aprobada', 'parcial') "
                "ORDER BY o.creado_en DESC, o.id",
                (empresa_id, insumo_id),
            ).fetchall()
        ]
        corte_fecha = corte.date()
        tiene_compra_en_ventana = ultima_compra is not None and ultima_compra >= corte_fecha
        tiene_venta_en_ventana = ultima_venta is not None and ultima_venta >= corte
        bloqueos = []
        if tiene_compra_en_ventana:
            bloqueos.append("compras_en_ventana")
        if tiene_venta_en_ventana:
            bloqueos.append("ventas_en_ventana")
        if recetas_activas:
            bloqueos.append("receta_vigente")
        if ordenes_abiertas:
            bloqueos.append("orden_compra_abierta")
        return {
            "tipo_item": "insumo",
            "item_id": fila[0],
            "nombre": fila[1],
            "unidad": fila[2],
            "activo": bool(fila[3]),
            "clasificacion": fila[4],
            "ultima_venta_en": ultima_venta.isoformat() if ultima_venta else None,
            "ultima_compra_en": ultima_compra.isoformat() if ultima_compra else None,
            "stock_actual": str(Decimal(stock).normalize() if stock else Decimal(0)),
            "recetas_activas": recetas_activas,
            "ordenes_abiertas": ordenes_abiertas,
            "tiene_actividad_en_ventana": tiene_compra_en_ventana or tiene_venta_en_ventana,
            "bloqueos": bloqueos,
            "candidato_inactividad": bool(fila[3]) and not (tiene_compra_en_ventana or tiene_venta_en_ventana),
            "archivo_automatico": False,
        }

    def evaluar_candidatos(self, actor: Actor, empresa_id: str, *, ventana_dias: int = VENTANA_INICIAL_DIAS,
                           tipo_item: str | None = None, referencia: datetime | None = None) -> dict:
        """Lista productos e insumos con sus señales de inactividad y dependencias (CA-10.01)."""
        actor.exigir("ver_ciclo_vida_catalogo", empresa_id, None)
        ventana = self._validar_ventana(ventana_dias)
        if tipo_item is not None and tipo_item not in TIPOS_ITEM:
            raise TransicionInvalida("tipo_item debe ser 'producto' o 'insumo'")
        ahora = self._ahora(referencia)
        corte = ahora - timedelta(days=ventana)
        items: list[dict] = []
        if tipo_item in (None, "producto"):
            for (pid,) in self.c.execute(
                "SELECT id FROM productos_venta WHERE empresa_id = %s ORDER BY id", (empresa_id,)
            ).fetchall():
                items.append(self._dependencias_producto(empresa_id, pid, corte))
        if tipo_item in (None, "insumo"):
            for (iid,) in self.c.execute(
                "SELECT id FROM insumos WHERE empresa_id = %s ORDER BY id", (empresa_id,)
            ).fetchall():
                items.append(self._dependencias_insumo(empresa_id, iid, corte))
        return {
            "ventana_dias": ventana,
            "politica_ventana_aprobada": False,
            "corte_desde": corte.isoformat(),
            "items": items,
            "candidatos": [i for i in items if i["candidato_inactividad"]],
        }

    def proponer_archivo(self, actor: Actor, empresa_id: str, tipo_item: str, item_id: str, clasificacion: str,
                         justificacion: str, *, ventana_dias: int = VENTANA_INICIAL_DIAS,
                         alcance_bloqueo: str | None = None, referencia: datetime | None = None,
                         clave: str | None = None) -> dict:
        """Propone archivar lógicamente un producto o insumo con snapshot de dependencias."""
        actor.exigir("proponer_archivo_catalogo", empresa_id, None)
        if tipo_item not in TIPOS_ITEM:
            raise TransicionInvalida("tipo_item debe ser 'producto' o 'insumo'")
        if clasificacion not in CLASIFICACIONES_ARCHIVO:
            raise TransicionInvalida("clasificacion debe ser 'temporal' o 'discontinuado'")
        just = (justificacion or "").strip()
        if len(just) < 5:
            raise TransicionInvalida("la justificación debe tener al menos 5 caracteres")
        ventana = self._validar_ventana(ventana_dias)
        alcance = alcance_bloqueo or ("ventas" if tipo_item == "producto" else "compras")
        if alcance not in ("ventas", "compras", "ambos"):
            raise TransicionInvalida("alcance_bloqueo inválido")
        ahora = self._ahora(referencia)
        corte = ahora - timedelta(days=ventana)

        def operacion():
            dep = (self._dependencias_producto(empresa_id, item_id, corte)
                   if tipo_item == "producto" else self._dependencias_insumo(empresa_id, item_id, corte))
            if not dep["activo"]:
                raise TransicionInvalida(f"el {tipo_item} ya está archivado")
            pid = _id("CVC")
            self.c.execute(
                "INSERT INTO catalogo_ciclo_vida_propuestas "
                "(empresa_id, id, tipo_item, item_id, clasificacion_propuesta, ventana_dias, alcance_bloqueo, "
                "ultima_venta_en, ultima_compra_en, stock_actual, recetas_activas, ordenes_abiertas, estado, "
                "justificacion, propuesto_por, clave) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'propuesta', %s, %s, %s)",
                (empresa_id, pid, tipo_item, item_id, clasificacion, ventana, alcance,
                 dep["ultima_venta_en"], dep["ultima_compra_en"],
                 Decimal(dep["stock_actual"]) if dep["stock_actual"] is not None else None,
                 Jsonb(dep["recetas_activas"]), Jsonb(dep["ordenes_abiertas"]),
                 just, actor.usuario_id, clave),
            )
            self.c.execute(
                "INSERT INTO catalogo_ciclo_vida_eventos "
                "(empresa_id, propuesta_id, tipo_item, item_id, evento, clasificacion, actor, motivo, datos) "
                "VALUES (%s, %s, %s, %s, 'propuesta', %s, %s, %s, %s)",
                (empresa_id, pid, tipo_item, item_id, clasificacion, actor.usuario_id, just,
                 Jsonb({"ventana_dias": ventana, "bloqueos": dep["bloqueos"], "alcance_bloqueo": alcance})),
            )
            self._auditar(actor, empresa_id, None, "proponer_archivo_catalogo", tipo_item, item_id, motivo=just,
                          datos={"propuesta_id": pid, "clasificacion": clasificacion, "bloqueos": dep["bloqueos"]})
            return {
                "propuesta_id": pid,
                "tipo_item": tipo_item,
                "item_id": item_id,
                "clasificacion_propuesta": clasificacion,
                "alcance_bloqueo": alcance,
                "estado": "propuesta",
                "bloqueos": dep["bloqueos"],
                "recetas_activas": dep["recetas_activas"],
                "ordenes_abiertas": dep["ordenes_abiertas"],
                "requiere_aprobacion": True,
            }

        with self.c.transaction():
            return self._ejecutar(
                empresa_id, clave, "proponer_archivo_catalogo",
                {"tipo_item": tipo_item, "item_id": item_id, "clasificacion": clasificacion, "ventana_dias": ventana, "alcance": alcance},
                operacion,
            )

    def decidir_archivo(self, actor: Actor, empresa_id: str, propuesta_id: str, aprobar: bool, motivo: str, *,
                        referencia: datetime | None = None) -> dict:
        """Administración/Gerencia aprueba el archivo lógico (bloqueando dependencias activas) o rechaza la propuesta."""
        actor.exigir("aprobar_archivo_catalogo", empresa_id, None)
        mot = (motivo or "").strip()
        if len(mot) < 5:
            raise TransicionInvalida("el motivo de decisión debe tener al menos 5 caracteres")
        ahora = self._ahora(referencia)
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT tipo_item, item_id, clasificacion_propuesta, ventana_dias, alcance_bloqueo, estado "
                "FROM catalogo_ciclo_vida_propuestas WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, propuesta_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            tipo_item, item_id, clasificacion, ventana, alcance, estado = fila
            if estado != "propuesta":
                raise TransicionInvalida(f"la propuesta ya fue resuelta ({estado})")
            if not aprobar:
                self.c.execute(
                    "UPDATE catalogo_ciclo_vida_propuestas SET estado = 'rechazada', decidido_por = %s, "
                    "decidido_en = clock_timestamp(), motivo_decision = %s WHERE empresa_id = %s AND id = %s",
                    (actor.usuario_id, mot, empresa_id, propuesta_id),
                )
                self.c.execute(
                    "INSERT INTO catalogo_ciclo_vida_eventos "
                    "(empresa_id, propuesta_id, tipo_item, item_id, evento, clasificacion, actor, motivo) "
                    "VALUES (%s, %s, %s, %s, 'rechazada', 'vigente', %s, %s)",
                    (empresa_id, propuesta_id, tipo_item, item_id, actor.usuario_id, mot),
                )
                self._auditar(actor, empresa_id, None, "rechazar_archivo_catalogo", tipo_item, item_id, motivo=mot,
                              datos={"propuesta_id": propuesta_id})
                return {"propuesta_id": propuesta_id, "estado": "rechazada", "tipo_item": tipo_item, "item_id": item_id}

            corte = ahora - timedelta(days=ventana)
            dep = (self._dependencias_producto(empresa_id, item_id, corte)
                   if tipo_item == "producto" else self._dependencias_insumo(empresa_id, item_id, corte))
            if dep["recetas_activas"]:
                raise TransicionInvalida("no se puede archivar un insumo con receta vigente sin resolverla primero")
            if dep["ordenes_abiertas"]:
                raise TransicionInvalida("no se puede archivar un insumo con órdenes de compra abiertas")
            if tipo_item == "producto" and dep["tiene_actividad_en_ventana"]:
                raise TransicionInvalida("el producto tiene ventas dentro de la ventana de inactividad")

            if tipo_item == "producto":
                self.c.execute(
                    "UPDATE productos_venta SET activo = false, clasificacion = %s WHERE empresa_id = %s AND id = %s",
                    (clasificacion, empresa_id, item_id),
                )
                self.c.execute(
                    "UPDATE carta_sucursal SET disponible = false WHERE empresa_id = %s AND producto_id = %s",
                    (empresa_id, item_id),
                )
            else:
                self.c.execute(
                    "UPDATE insumos SET activo = false, clasificacion = %s WHERE empresa_id = %s AND id = %s",
                    (clasificacion, empresa_id, item_id),
                )
            self.c.execute(
                "UPDATE catalogo_ciclo_vida_propuestas SET estado = 'archivado', decidido_por = %s, "
                "decidido_en = clock_timestamp(), motivo_decision = %s WHERE empresa_id = %s AND id = %s",
                (actor.usuario_id, mot, empresa_id, propuesta_id),
            )
            self.c.execute(
                "INSERT INTO catalogo_ciclo_vida_eventos "
                "(empresa_id, propuesta_id, tipo_item, item_id, evento, clasificacion, actor, motivo, datos) "
                "VALUES (%s, %s, %s, %s, 'archivado', %s, %s, %s, %s)",
                (empresa_id, propuesta_id, tipo_item, item_id, clasificacion, actor.usuario_id, mot,
                 Jsonb({"alcance_bloqueo": alcance})),
            )
            self._auditar(actor, empresa_id, None, "archivar_catalogo", tipo_item, item_id, motivo=mot,
                          datos={"propuesta_id": propuesta_id, "clasificacion": clasificacion, "alcance_bloqueo": alcance})
            return {
                "propuesta_id": propuesta_id,
                "estado": "archivado",
                "tipo_item": tipo_item,
                "item_id": item_id,
                "clasificacion": clasificacion,
                "activo": False,
            }

    def reactivar(self, actor: Actor, empresa_id: str, tipo_item: str, item_id: str, motivo: str, *,
                  sucursales: list[str] | None = None, clave: str | None = None) -> dict:
        """Reactiva un producto o insumo previamente archivado lógicamente."""
        actor.exigir("aprobar_archivo_catalogo", empresa_id, None)
        if tipo_item not in TIPOS_ITEM:
            raise TransicionInvalida("tipo_item debe ser 'producto' o 'insumo'")
        mot = (motivo or "").strip()
        if len(mot) < 5:
            raise TransicionInvalida("el motivo de reactivación debe tener al menos 5 caracteres")

        def operacion():
            tabla = "productos_venta" if tipo_item == "producto" else "insumos"
            fila = self.c.execute(
                f"SELECT activo, clasificacion FROM {tabla} WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, item_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            if fila[0]:
                raise TransicionInvalida(f"el {tipo_item} ya está activo")
            self.c.execute(
                f"UPDATE {tabla} SET activo = true, clasificacion = 'vigente' WHERE empresa_id = %s AND id = %s",
                (empresa_id, item_id),
            )
            if tipo_item == "producto":
                if sucursales:
                    self.c.execute(
                        "UPDATE carta_sucursal SET disponible = true "
                        "WHERE empresa_id = %s AND producto_id = %s AND sucursal_id = ANY(%s)",
                        (empresa_id, item_id, list(sucursales)),
                    )
                else:
                    self.c.execute(
                        "UPDATE carta_sucursal SET disponible = true WHERE empresa_id = %s AND producto_id = %s",
                        (empresa_id, item_id),
                    )
            self.c.execute(
                "INSERT INTO catalogo_ciclo_vida_eventos "
                "(empresa_id, propuesta_id, tipo_item, item_id, evento, clasificacion, actor, motivo, datos) "
                "VALUES (%s, NULL, %s, %s, 'reactivado', 'vigente', %s, %s, %s)",
                (empresa_id, tipo_item, item_id, actor.usuario_id, mot,
                 Jsonb({"clasificacion_anterior": fila[1], "sucursales": sucursales})),
            )
            self._auditar(actor, empresa_id, None, "reactivar_catalogo", tipo_item, item_id, motivo=mot,
                          datos={"clasificacion_anterior": fila[1], "sucursales": sucursales})
            return {"tipo_item": tipo_item, "item_id": item_id, "activo": True, "clasificacion": "vigente"}

        with self.c.transaction():
            return self._ejecutar(
                empresa_id, clave, "reactivar_catalogo",
                {"tipo_item": tipo_item, "item_id": item_id, "sucursales": sucursales},
                operacion,
            )

    def historial(self, actor: Actor, empresa_id: str, *, tipo_item: str | None = None, item_id: str | None = None) -> dict:
        """Devuelve propuestas y eventos inmutables del ciclo de vida del catálogo."""
        actor.exigir("ver_ciclo_vida_catalogo", empresa_id, None)
        filtros = ["empresa_id = %s"]
        params: list = [empresa_id]
        if tipo_item:
            filtros.append("tipo_item = %s")
            params.append(tipo_item)
        if item_id:
            filtros.append("item_id = %s")
            params.append(item_id)
        where = " AND ".join(filtros)
        propuestas = [
            {
                "propuesta_id": r[0], "tipo_item": r[1], "item_id": r[2], "clasificacion_propuesta": r[3],
                "ventana_dias": r[4], "alcance_bloqueo": r[5], "estado": r[6], "justificacion": r[7],
                "propuesto_por": r[8], "decidido_por": r[9], "motivo_decision": r[10],
                "creado_en": r[11].isoformat(),
            }
            for r in self.c.execute(
                f"SELECT id, tipo_item, item_id, clasificacion_propuesta, ventana_dias, alcance_bloqueo, estado, "
                f"justificacion, propuesto_por, decidido_por, motivo_decision, creado_en "
                f"FROM catalogo_ciclo_vida_propuestas WHERE {where} ORDER BY creado_en DESC, id DESC",
                params,
            ).fetchall()
        ]
        eventos = [
            {
                "id": r[0], "propuesta_id": r[1], "tipo_item": r[2], "item_id": r[3], "evento": r[4],
                "clasificacion": r[5], "actor": r[6], "motivo": r[7], "datos": r[8], "creado_en": r[9].isoformat(),
            }
            for r in self.c.execute(
                f"SELECT id, propuesta_id, tipo_item, item_id, evento, clasificacion, actor, motivo, datos, creado_en "
                f"FROM catalogo_ciclo_vida_eventos WHERE {where} ORDER BY id DESC",
                params,
            ).fetchall()
        ]
        return {"propuestas": propuestas, "eventos": eventos}
