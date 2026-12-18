"""Incremento 2 · abastecimiento de cafetería.

Proveedores, órdenes de compra (RF-031), recepción física conforme con lotes,
rechazo y cuarentena (RF-032, RF-023), porciones (RF-022), conteo con ajuste
autorizado por Administración (RF-024), valorización con el último precio
comparable (RF-025), temperaturas (RF-023) y facturas conciliadas contra orden y
recepción (RF-032, RF-070). Una factura nunca mueve stock (D-01).

Mismo patrón que el núcleo: cada comando en su transacción, autorización antes
de la idempotencia, evidencia de solo inserción y eventos en la bandeja de salida.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, Decimal

from .. import documento, importacion_productos as importacion
from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida

_id = lotes.nuevo_id


def _dec(valor, nombre: str, minimo: Decimal = Decimal(0)) -> Decimal:
    try:
        d = Decimal(str(valor))
    except Exception as error:  # noqa: BLE001 - entrada del usuario
        raise TransicionInvalida(f"{nombre}: número inválido") from error
    if not d.is_finite():
        raise TransicionInvalida(f"{nombre}: número inválido")
    if d < minimo:
        raise TransicionInvalida(f"{nombre}: no puede ser menor que {minimo}")
    return d


def clave_item(texto) -> str | None:
    """Clave estable de un ítem del proveedor: espacios simples, minúsculas, sin bordes."""
    if not texto:
        return None
    clave = " ".join(str(texto).split()).lower()[:120]
    return clave or None


def _en_unidad_de_compra(linea: dict) -> dict:
    """Línea de factura llevada a la unidad de compra con que se recibe: `factor` = unidades de compra que
    trae una unidad facturada (p. ej. 1 caja = 12 litros). Conserva cantidad, unidad y precio del documento."""
    factor = _dec(1 if linea.get("factor") is None else linea["factor"], "factor", Decimal("0.000001"))
    if factor <= 0:
        raise TransicionInvalida("factor: debe ser mayor que cero")
    cantidad = _dec(linea["cantidad"], "cantidad", Decimal("0.000001"))
    precio = linea.get("precio_unitario_clp")
    precio = None if precio in (None, "") else _dec(precio, "precio")
    return {**linea, "factor": factor, "cantidad_documento": cantidad, "precio_documento_clp": precio,
            "cantidad": cantidad * factor, "precio_unitario_clp": None if precio is None else (precio / factor).quantize(Decimal("0.000001"))}


def _fecha(valor) -> date | None:
    if valor in (None, ""):
        return None
    return valor if isinstance(valor, date) else date.fromisoformat(str(valor))


# Lo recibido conforme de una línea de recepción `rl`, con las correcciones de supervisor (RF-071, ADR-0016).
# RF-076 (ADR-0021): un encargo reemplazado por una versión nueva ya no está vigente.
def vigente(tipo: str, alias: str) -> str:
    return (f"NOT EXISTS (SELECT 1 FROM encargo_revisiones er WHERE er.empresa_id = {alias}.empresa_id AND er.tipo = '{tipo}' "
            f"AND er.anterior_id = {alias}.id)")


CONFORME_RL = ("(rl.cantidad_conforme + COALESCE((SELECT sum(cr.nueva - cr.anterior) FROM correcciones_recepcion cr "
               "WHERE cr.empresa_id = rl.empresa_id AND cr.recepcion_id = rl.recepcion_id AND cr.linea = rl.linea), 0))")


class Abastecimiento(Nucleo):
    # ------------------------------------------------------------------ proveedores e insumos
    def registrar_proveedor(self, actor: Actor, empresa_id: str, rut: str, razon_social: str) -> dict:
        actor.exigir("gestionar_proveedores", empresa_id, None)
        try:
            rut = documento.normalizar_rut(rut)
        except documento.DocumentoInvalido as error:
            raise TransicionInvalida(str(error)) from error
        with self.c.transaction():
            fila = self.c.execute(
                "INSERT INTO proveedores (empresa_id, id, rut, razon_social) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (empresa_id, rut) DO UPDATE SET razon_social = EXCLUDED.razon_social RETURNING id",
                (empresa_id, _id("PRV"), rut, razon_social.strip()),
            ).fetchone()
            self._auditar(actor, empresa_id, None, "registrar_proveedor", "proveedor", fila[0], datos={"rut": rut})
        return {"proveedor_id": fila[0], "rut": rut}

    def configurar_pedido_proveedor(self, actor: Actor, empresa_id: str, proveedor_id: str, canal: str | None, *,
                                    sitio: str | None = None, whatsapp: str | None = None) -> dict:
        """Cómo se le hace el pedido a un proveedor directo (RF-076, ADR-0022): en su página web (con el perfil que la
        cafetería tiene allí) o por WhatsApp. Sin canal, se borra. No guarda claves ni envía nada."""
        actor.exigir("gestionar_proveedores", empresa_id, None)
        sitio = (sitio or "").strip() or None
        numero = "".join(ch for ch in (whatsapp or "") if ch.isdigit()) or None
        if numero and len(numero) == 9 and numero.startswith("9"):
            numero = "56" + numero  # celular chileno escrito sin el código del país
        if canal not in (None, "web", "whatsapp"):
            raise TransicionInvalida("el canal es «web» o «whatsapp»")
        if canal == "web" and not (sitio and re.fullmatch(r"https://[^\s/]+\.\S+", sitio)):
            raise TransicionInvalida("la página del proveedor debe empezar con https://")
        if canal == "whatsapp" and not (numero and re.fullmatch(r"[1-9][0-9]{7,14}", numero)):
            raise TransicionInvalida("el número de WhatsApp debe llevar el código del país, por ejemplo 56912345678")
        sitio = sitio if canal == "web" else None
        numero = numero if canal == "whatsapp" else None
        with self.c.transaction():
            fila = self.c.execute(
                "UPDATE proveedores SET canal_pedido = %s, sitio_pedido = %s, whatsapp_pedido = %s "
                "WHERE empresa_id = %s AND id = %s RETURNING id", (canal, sitio, numero, empresa_id, proveedor_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            self._auditar(actor, empresa_id, None, "configurar_pedido_proveedor", "proveedor", proveedor_id,
                          datos={"canal": canal, "sitio": sitio, "whatsapp": bool(numero)})
        return {"proveedor_id": proveedor_id, "canal_pedido": canal, "sitio_pedido": sitio, "whatsapp_pedido": numero}

    def configurar_insumo(self, actor: Actor, empresa_id: str, insumo_id: str, *, plazo_interno_dias: int | None) -> dict:
        actor.exigir("configurar_estructura", empresa_id, None)
        with self.c.transaction():
            fila = self.c.execute("UPDATE insumos SET plazo_interno_dias = %s WHERE empresa_id = %s AND id = %s RETURNING id",
                                  (plazo_interno_dias, empresa_id, insumo_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            self._auditar(actor, empresa_id, None, "configurar_insumo", "insumo", insumo_id,
                          datos={"plazo_interno_dias": plazo_interno_dias})
        return {"insumo_id": insumo_id, "plazo_interno_dias": plazo_interno_dias}

    # ------------------------------------------------------------------ órdenes de compra (RF-031)
    def crear_orden(self, actor: Actor, empresa_id: str, sucursal_id: str, proveedor_id: str, lineas: list[dict],
                    *, clave: str | None = None) -> dict:
        actor.exigir("crear_orden", empresa_id, sucursal_id)
        if not lineas:
            raise TransicionInvalida("la orden necesita al menos una línea")
        with self.c.transaction():
            def operacion():
                orden_id = self._insertar_orden(actor, empresa_id, sucursal_id, proveedor_id, lineas)
                return {"orden_id": orden_id, "estado": "borrador"}

            return self._ejecutar(empresa_id, clave, "crear_orden",
                                  {"sucursal": sucursal_id, "proveedor": proveedor_id, "lineas": lineas}, operacion)

    def _insertar_orden(self, actor, empresa_id, sucursal_id, proveedor_id, lineas, solicitud_id=None, *,
                        canal: str | None = None, origen: str = "manual", autorizacion_id: str | None = None,
                        version: int = 1) -> str:
        """Orden en borrador. Canal: «compras» si nace de una solicitud; si no, «directo»."""
        if not self.c.execute("SELECT 1 FROM proveedores WHERE empresa_id = %s AND id = %s", (empresa_id, proveedor_id)).fetchone():
            raise NoEncontrado("recurso no encontrado")
        if canal is None:
            canal = "compras" if solicitud_id else "directo"
        orden_id = _id("OC")
        self.c.execute("INSERT INTO ordenes_compra (empresa_id, id, sucursal_id, proveedor_id, creado_por, solicitud_id, canal, origen, "
                       "autorizacion_id, version) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                       (empresa_id, orden_id, sucursal_id, proveedor_id, actor.usuario_id, solicitud_id, canal, origen,
                        autorizacion_id, version))
        for n, l in enumerate(lineas, start=1):
            ins_row = self.c.execute(
                "SELECT activo FROM insumos WHERE empresa_id = %s AND id = %s",
                (empresa_id, l["insumo_id"]),
            ).fetchone()
            if ins_row is None:
                raise NoEncontrado("recurso no encontrado")
            if not ins_row[0]:
                raise TransicionInvalida(f"insumo archivado o discontinuado: {l['insumo_id']}")
            precio = l.get("precio_unitario_clp")
            sugerida = l.get("cantidad_sugerida")
            self.c.execute(
                "INSERT INTO orden_lineas (empresa_id, orden_id, linea, insumo_id, cantidad, precio_unitario_clp, cantidad_sugerida) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, orden_id, n, l["insumo_id"], _dec(l["cantidad"], "cantidad", Decimal("0.000001")),
                 None if precio in (None, "") else _dec(precio, "precio"), None if sugerida is None else _dec(sugerida, "sugerida")),
            )
        self._auditar(actor, empresa_id, sucursal_id, "crear_orden", "orden", orden_id,
                      datos={"solicitud": solicitud_id, "canal": canal, "origen": origen})
        return orden_id

    # ------------------------------------------------------------------ solicitud de compra (RF-031)
    def solicitar_compra(self, actor: Actor, empresa_id: str, sucursal_id: str, lineas: list[dict], motivo: str = "",
                         *, clave: str | None = None) -> dict:
        """Bodega o cocina piden insumos; Administración convierte la solicitud en orden o la rechaza."""
        actor.exigir("solicitar_compra", empresa_id, sucursal_id)
        if not lineas:
            raise TransicionInvalida("la solicitud necesita al menos una línea")
        insumos = [l.get("insumo_id") for l in lineas]
        if len(set(insumos)) != len(insumos):
            raise TransicionInvalida("un insumo va una sola vez en la solicitud")
        cantidades = [_dec(l.get("cantidad"), "cantidad", Decimal("0.000001")) for l in lineas]
        motivo = (motivo or "").strip()
        with self.c.transaction():
            def operacion():
                solicitud_id = self._insertar_solicitud(actor, empresa_id, sucursal_id, motivo,
                                                        [{"insumo_id": i, "cantidad": q} for i, q in zip(insumos, cantidades)])
                return {"solicitud_id": solicitud_id, "estado": "pendiente"}

            return self._ejecutar(empresa_id, clave, "solicitar_compra",
                                  {"sucursal": sucursal_id, "lineas": lineas, "motivo": motivo}, operacion)

    def _insertar_solicitud(self, actor, empresa_id, sucursal_id, motivo, lineas, origen="manual", *,
                            autorizada: bool = False, autorizacion_id: str | None = None, version: int = 1) -> str:
        """`autorizada`: pedido al encargado de compras que ya aprobó quien lo crea (nace resuelto)."""
        solicitud_id = _id("SOL")
        self.c.execute("INSERT INTO solicitudes_compra (empresa_id, id, sucursal_id, motivo, solicitado_por, origen, estado, "
                       "resuelto_por, resuelto_en, autorizacion_id, version) "
                       "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN clock_timestamp() END, %s, %s)",
                       (empresa_id, solicitud_id, sucursal_id, motivo, actor.usuario_id, origen,
                        "autorizada" if autorizada else "pendiente", actor.usuario_id if autorizada else None, autorizada,
                        autorizacion_id, version))
        for n, l in enumerate(lineas, start=1):
            self.c.execute("INSERT INTO solicitud_lineas (empresa_id, solicitud_id, linea, insumo_id, cantidad, cantidad_sugerida) "
                           "VALUES (%s, %s, %s, %s, %s, %s)",
                           (empresa_id, solicitud_id, n, l["insumo_id"], l["cantidad"], l.get("cantidad_sugerida")))
        self._auditar(actor, empresa_id, sucursal_id, "solicitar_compra", "solicitud", solicitud_id, motivo=motivo,
                      datos={"origen": origen})
        return solicitud_id

    # ------------------------------------------------------------------ reposición sugerida
    def configurar_reposicion(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str, *, minimo, objetivo,
                              canal: str, proveedor_id: str | None = None, factor_compra=1, minimo_operativa=None) -> dict:
        """Mínimo y nivel ideal en la unidad del insumo; `factor_compra` = unidades del insumo que trae una
        unidad de compra (p. ej. 1 caja de leche = 12000 ml). `minimo_operativa`: cuánto debe haber en la cocina
        antes de recomendar traer de bodega. Canal directo exige proveedor habitual."""
        actor.exigir("configurar_reposicion", empresa_id, sucursal_id)
        if canal not in ("directo", "compras"):
            raise TransicionInvalida("canal: directo o compras")
        mn, ob = _dec(minimo, "mínimo"), _dec(objetivo, "nivel ideal", Decimal("0.000001"))
        factor = _dec(factor_compra, "factor", Decimal("0.000001"))
        mo = None if minimo_operativa in (None, "") else _dec(minimo_operativa, "mínimo en cocina")
        if ob < mn:
            raise TransicionInvalida("el nivel ideal no puede ser menor que el mínimo")
        proveedor_id = proveedor_id or None
        if canal == "directo" and not proveedor_id:
            raise TransicionInvalida("un insumo que se pide directo necesita su proveedor habitual")
        with self.c.transaction():
            for tabla, valor in (("insumos", insumo_id), ("proveedores", proveedor_id)):
                if valor and not self.c.execute(f"SELECT 1 FROM {tabla} WHERE empresa_id = %s AND id = %s",
                                                (empresa_id, valor)).fetchone():
                    raise NoEncontrado("recurso no encontrado")
            antes = self.c.execute("SELECT minimo, objetivo, factor_compra, canal, proveedor_id, minimo_operativa FROM cafeteria_reposicion "
                                   "WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = %s FOR UPDATE",
                                   (empresa_id, sucursal_id, insumo_id)).fetchone()
            self.c.execute(
                "INSERT INTO cafeteria_reposicion (empresa_id, sucursal_id, insumo_id, minimo, objetivo, factor_compra, canal, "
                "proveedor_id, actualizado_por, minimo_operativa) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (empresa_id, sucursal_id, insumo_id) DO UPDATE SET minimo = EXCLUDED.minimo, objetivo = EXCLUDED.objetivo, "
                "factor_compra = EXCLUDED.factor_compra, canal = EXCLUDED.canal, proveedor_id = EXCLUDED.proveedor_id, "
                "minimo_operativa = EXCLUDED.minimo_operativa, actualizado_por = EXCLUDED.actualizado_por, actualizado_en = clock_timestamp()",
                (empresa_id, sucursal_id, insumo_id, mn, ob, factor, canal, proveedor_id, actor.usuario_id, mo))
            self._auditar(actor, empresa_id, sucursal_id, "configurar_reposicion", "insumo", insumo_id,
                          datos={"antes": antes, "minimo": mn, "objetivo": ob, "factor": factor, "canal": canal,
                                 "proveedor": proveedor_id, "minimo_operativa": mo})
        return {"insumo_id": insumo_id, "minimo": mn, "objetivo": ob, "factor_compra": factor, "canal": canal,
                "proveedor_id": proveedor_id, "minimo_operativa": mo}

    def reposicion(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT r.insumo_id, i.nombre, i.unidad, r.minimo, r.objetivo, r.factor_compra, r.canal, r.proveedor_id, p.razon_social, r.minimo_operativa "
            "FROM cafeteria_reposicion r JOIN insumos i ON i.empresa_id = r.empresa_id AND i.id = r.insumo_id "
            "LEFT JOIN proveedores p ON p.empresa_id = r.empresa_id AND p.id = r.proveedor_id "
            "WHERE r.empresa_id = %s AND r.sucursal_id = %s ORDER BY i.nombre", (empresa_id, sucursal_id)).fetchall()
        return [dict(zip(("insumo_id", "nombre", "unidad", "minimo", "objetivo", "factor_compra", "canal", "proveedor_id",
                          "proveedor", "minimo_operativa"), f)) for f in filas]

    def _consumo_semanal(self, empresa_id: str, sucursal_id: str) -> dict:
        """Lo que se usa en una semana de ventas, según las últimas cuatro (o desde la primera venta, si hay menos).
        Las mermas no cuentan: no son necesidad de compra."""
        hoy = lotes.hoy()
        desde = datetime.combine(hoy - timedelta(days=27), time.min, lotes.ZONA)
        filtro = ("FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s AND creado_en >= %s "
                  "AND causa IN ('venta', 'entrega_virtual', 'guia_emitida')")
        datos = (empresa_id, sucursal_id, desde)
        (primera,) = self.c.execute(f"SELECT min(creado_en) {filtro}", datos).fetchone()
        if primera is None:
            return {}
        dias = max(7, (hoy - primera.astimezone(lotes.ZONA).date()).days + 1)
        return {i: q * 7 / dias for i, q in
                self.c.execute(f"SELECT insumo_id, -sum(cantidad) {filtro} GROUP BY insumo_id", datos).fetchall()}

    def _en_camino(self, empresa_id: str, sucursal_id: str) -> dict:
        """Lo ya pedido y no recibido, en unidades de compra."""
        return dict(self.c.execute(
            "SELECT x.insumo_id, sum(x.q) FROM ("
            f" SELECT ol.insumo_id, GREATEST(ol.cantidad - COALESCE((SELECT sum({CONFORME_RL} + rl.cantidad_cuarentena) "
            "   FROM recepciones r JOIN recepcion_lineas rl ON rl.empresa_id = r.empresa_id AND rl.recepcion_id = r.id "
            "   WHERE r.empresa_id = o.empresa_id AND r.orden_id = o.id AND rl.orden_linea = ol.linea), 0), 0) AS q "
            " FROM ordenes_compra o JOIN orden_lineas ol ON ol.empresa_id = o.empresa_id AND ol.orden_id = o.id "
            " WHERE o.empresa_id = %s AND o.sucursal_id = %s AND o.estado IN ('borrador', 'aprobada', 'parcial') "
            " UNION ALL SELECT sl.insumo_id, sl.cantidad FROM solicitudes_compra s JOIN solicitud_lineas sl "
            "   ON sl.empresa_id = s.empresa_id AND sl.solicitud_id = s.id "
            " WHERE s.empresa_id = %s AND s.sucursal_id = %s AND s.estado IN ('pendiente', 'autorizada') "
            " AND NOT EXISTS (SELECT 1 FROM pedidos_compras_recibidos pr WHERE pr.empresa_id = s.empresa_id AND pr.solicitud_id = s.id)) x GROUP BY x.insumo_id",
            (empresa_id, sucursal_id, empresa_id, sucursal_id)).fetchall())

    def sugerencia_compra(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Lo que conviene pedir: por cada insumo configurado que está en su mínimo (o llegará a él con lo que se
        usa en una semana), lo que falta para llegar al nivel ideal descontando lo ya pedido y no recibido, en unidades de compra
        (redondeado hacia arriba). El saldo suma bodega y cocina (kardex), sin lo vencido ni lo bloqueado: lo que
        está en la bodega no se vuelve a comprar.
        Solo sugiere: nunca bloquea ventas ni pedidos (RF-073 retirado)."""
        actor.exigir("ver", empresa_id, sucursal_id)
        saldos = {e["insumo_id"]: e for e in self.existencias(actor, empresa_id, sucursal_id)}
        en_camino = self._en_camino(empresa_id, sucursal_id)
        consumo = self._consumo_semanal(empresa_id, sucursal_id)
        sugerencias = []
        for r in self.reposicion(actor, empresa_id, sucursal_id):
            e = saldos.get(r["insumo_id"])
            if e is None:
                continue
            disponible = Decimal(e["saldo"]) - Decimal(e["no_apto"])
            semana = consumo.get(r["insumo_id"], Decimal(0))
            if disponible - semana > r["minimo"]:
                continue
            pedido = Decimal(en_camino.get(r["insumo_id"]) or 0)  # unidades de compra
            falta = max(r["objetivo"], r["minimo"] + semana) - disponible - pedido * r["factor_compra"]
            if falta <= 0:
                continue
            sugerido = (falta / r["factor_compra"]).to_integral_value(rounding=ROUND_CEILING)
            sugerencias.append({**r, "disponible": disponible, "en_camino": pedido, "sugerido": sugerido})
        return sugerencias

    def autorizar_sugerencia(self, actor: Actor, empresa_id: str, sucursal_id: str, lineas: list[dict], *,
                             clave: str | None = None) -> dict:
        """El administrador del local valida o cambia lo sugerido (cantidad 0 = no pedir) y su autorización es la
        aprobación. Lo directo queda en órdenes aprobadas por proveedor; lo demás, en un pedido autorizado que el
        encargado de compras recibe para comprar (no lo aprueba). Contabilidad queda informada de ambos a la vez."""
        actor.exigir("autorizar_reposicion", empresa_id, sucursal_id)
        if not lineas:
            raise TransicionInvalida("no hay nada que autorizar")
        with self.c.transaction():
            def operacion():
                config = {r["insumo_id"]: r for r in self.reposicion(actor, empresa_id, sucursal_id)}
                sugerido = {s["insumo_id"]: s["sugerido"] for s in self.sugerencia_compra(actor, empresa_id, sucursal_id)}
                directas, a_compras, vistos = {}, [], set()
                for l in lineas:
                    insumo = l.get("insumo_id")
                    if insumo in vistos:
                        raise TransicionInvalida("un insumo va una sola vez")
                    vistos.add(insumo)
                    if insumo not in config:
                        raise TransicionInvalida(f"el insumo {insumo} no tiene reposición configurada en este local")
                    cantidad = _dec(l.get("cantidad"), "cantidad")
                    if cantidad == 0:
                        continue
                    linea = {"insumo_id": insumo, "cantidad": cantidad, "cantidad_sugerida": sugerido.get(insumo),
                             "precio_unitario_clp": l.get("precio_unitario_clp")}
                    if config[insumo]["canal"] == "directo":
                        directas.setdefault(config[insumo]["proveedor_id"], []).append(linea)
                    else:
                        a_compras.append(linea)
                if not directas and not a_compras:
                    raise TransicionInvalida("todas las cantidades quedaron en cero")
                # RF-076: los encargos de una misma autorización quedan vinculados (órdenes directas y pedido a compras).
                grupo = _id("AUT")
                ordenes = []
                for proveedor_id, ls in directas.items():
                    orden_id = self._insertar_orden(actor, empresa_id, sucursal_id, proveedor_id, ls, canal="directo",
                                                    origen="sugerida", autorizacion_id=grupo)
                    self.c.execute("UPDATE ordenes_compra SET estado = 'aprobada', aprobado_por = %s WHERE empresa_id = %s AND id = %s",
                                   (actor.usuario_id, empresa_id, orden_id))
                    self._evento(empresa_id, "pedido_directo_autorizado", orden_id, sucursal_id,
                                 {"proveedor": proveedor_id, "sucursal": sucursal_id, "autorizado_por": actor.usuario_id,
                                  "informar_a": ["contabilidad"], "lineas": [{"insumo": x["insumo_id"], "cantidad": x["cantidad"]} for x in ls]})
                    ordenes.append({"orden_id": orden_id, "proveedor_id": proveedor_id, "estado": "aprobada"})
                solicitud_id = None
                if a_compras:
                    solicitud_id = self._insertar_solicitud(actor, empresa_id, sucursal_id, "reposición sugerida", a_compras,
                                                            origen="sugerida", autorizada=True, autorizacion_id=grupo)
                    self._evento(empresa_id, "pedido_compras_autorizado", solicitud_id, sucursal_id,
                                 {"sucursal": sucursal_id, "autorizado_por": actor.usuario_id,
                                  "para": "encargado de compras", "informar_a": ["compras", "contabilidad"],
                                  "lineas": [{"insumo": x["insumo_id"], "cantidad": x["cantidad"]} for x in a_compras]})
                self._auditar(actor, empresa_id, sucursal_id, "autorizar_sugerencia", "sucursal", sucursal_id,
                              datos={"ordenes": [o["orden_id"] for o in ordenes], "solicitud": solicitud_id})
                return {"ordenes": ordenes, "solicitud_id": solicitud_id, "autorizacion_id": grupo}

            return self._ejecutar(empresa_id, clave, "autorizar_sugerencia", {"sucursal": sucursal_id, "lineas": lineas},
                                  operacion)

    def _detalle(self, empresa_id, tabla, columna, ids) -> dict:
        """Líneas «Insumo: cantidad» por documento, para mostrar qué se pidió."""
        if not ids:
            return {}
        filas = self.c.execute(
            f"SELECT x.{columna}, i.nombre, x.cantidad FROM {tabla} x JOIN insumos i ON i.empresa_id = x.empresa_id "
            f"AND i.id = x.insumo_id WHERE x.empresa_id = %s AND x.{columna} = ANY(%s) ORDER BY x.linea",
            (empresa_id, list(ids))).fetchall()
        detalle: dict = {}
        for doc, nombre, cantidad in filas:
            detalle.setdefault(doc, []).append({"insumo": nombre, "cantidad": cantidad})
        return detalle

    def pedidos_para_contabilidad(self, actor: Actor, empresa_id: str) -> list[dict]:
        """Para contabilidad (últimos 100): pedidos directos al proveedor, pedidos autorizados al encargado de
        compras (desde el momento de la autorización) y órdenes nacidas de una solicitud. Monto estimado
        desconocido (None) si falta algún precio: nunca se toma como cero."""
        actor.exigir("ver_compras", empresa_id, None)
        filas = self.c.execute(
            "SELECT * FROM ("
            " SELECT 'orden' AS tipo, o.id, o.sucursal_id, p.razon_social, o.estado, o.canal, o.origen, u.nombre, o.creado_en, o.version, "
            "  (SELECT sum(ol.cantidad * ol.precio_unitario_clp) FROM orden_lineas ol WHERE ol.empresa_id = o.empresa_id "
            "   AND ol.orden_id = o.id HAVING bool_and(ol.precio_unitario_clp IS NOT NULL)) AS monto "
            " FROM ordenes_compra o JOIN proveedores p ON p.empresa_id = o.empresa_id AND p.id = o.proveedor_id "
            " LEFT JOIN usuarios u ON u.id = o.creado_por WHERE o.empresa_id = %s AND (o.canal = 'directo' OR o.solicitud_id IS NOT NULL) "
            f" AND {vigente('orden', 'o')} "
            " UNION ALL "
            " SELECT 'pedido_compras', s.id, s.sucursal_id, NULL, s.estado, 'compras', s.origen, u.nombre, s.creado_en, s.version, NULL "
            " FROM solicitudes_compra s LEFT JOIN usuarios u ON u.id = s.solicitado_por "
            f" WHERE s.empresa_id = %s AND s.estado = 'autorizada' AND {vigente('pedido', 's')}) x ORDER BY creado_en DESC LIMIT 100",
            (empresa_id, empresa_id)).fetchall()
        ordenes = self._detalle(empresa_id, "orden_lineas", "orden_id", [f[1] for f in filas if f[0] == "orden"])
        pedidos = self._detalle(empresa_id, "solicitud_lineas", "solicitud_id", [f[1] for f in filas if f[0] != "orden"])
        return [{"tipo": tp, "id": i, "sucursal_id": s, "proveedor": p, "estado": e, "canal": cn, "origen": og, "pedido_por": u,
                 "creado_en": c, "version": v, "monto_estimado_clp": m, "detalle": (ordenes if tp == "orden" else pedidos).get(i, [])}
                for tp, i, s, p, e, cn, og, u, c, v, m in filas]

    def pedidos_a_compras(self, actor: Actor, empresa_id: str) -> list[dict]:
        """Bandeja del encargado de compras: pedidos autorizados por los locales (últimos 100). Solo lectura."""
        actor.exigir("ver_pedidos_compras", empresa_id, None)
        filas = self.c.execute(
            "SELECT s.id, s.sucursal_id, u.nombre, s.creado_en, s.origen, s.version, "
            "(SELECT jsonb_build_object('motivo', er.motivo, 'cambios', er.cambios) FROM encargo_revisiones er "
            " WHERE er.empresa_id = s.empresa_id AND er.tipo = 'pedido' AND er.nuevo_id = s.id) FROM solicitudes_compra s "
            f"LEFT JOIN usuarios u ON u.id = s.resuelto_por WHERE s.empresa_id = %s AND s.estado = 'autorizada' AND {vigente('pedido', 's')} "
            "AND NOT EXISTS (SELECT 1 FROM pedidos_compras_recibidos pr WHERE pr.empresa_id = s.empresa_id AND pr.solicitud_id = s.id) "
            "ORDER BY s.creado_en DESC LIMIT 100", (empresa_id,)).fetchall()
        detalle = self._detalle(empresa_id, "solicitud_lineas", "solicitud_id", [f[0] for f in filas])
        return [{"pedido_id": i, "sucursal_id": s, "autorizado_por": u, "creado_en": c, "origen": og, "version": v,
                 "revision": rv, "detalle": detalle.get(i, [])} for i, s, u, c, og, v, rv in filas]

    def pedidos_por_recibir(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Para quien recibe en el local: pedidos hechos al encargado de compras que aún no llegan."""
        actor.exigir("registrar_recepcion", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT s.id, s.creado_en FROM solicitudes_compra s WHERE s.empresa_id = %s AND s.sucursal_id = %s "
            f"AND s.estado = 'autorizada' AND {vigente('pedido', 's')} AND NOT EXISTS (SELECT 1 FROM pedidos_compras_recibidos pr WHERE pr.empresa_id = s.empresa_id AND pr.solicitud_id = s.id) "
            "ORDER BY s.creado_en", (empresa_id, sucursal_id)).fetchall()
        lineas = {}
        for sid, insumo, cant, factor in self.c.execute(
                "SELECT l.solicitud_id, l.insumo_id, l.cantidad, r.factor_compra FROM solicitud_lineas l "
                "LEFT JOIN cafeteria_reposicion r ON r.empresa_id = l.empresa_id AND r.sucursal_id = %s AND r.insumo_id = l.insumo_id "
                "WHERE l.empresa_id = %s AND l.solicitud_id = ANY(%s) ORDER BY l.linea",
                (sucursal_id, empresa_id, [f[0] for f in filas])).fetchall():
            lineas.setdefault(sid, []).append({"insumo_id": insumo, "cantidad": cant, "factor": factor})
        return [{"pedido_id": i, "creado_en": c, "lineas": lineas.get(i, [])} for i, c in filas]

    def _solicitud(self, actor, empresa_id, solicitud_id, accion) -> dict:
        fila = self.c.execute("SELECT sucursal_id, estado FROM solicitudes_compra WHERE empresa_id = %s AND id = %s FOR UPDATE",
                              (empresa_id, solicitud_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        actor.exigir(accion, empresa_id, fila[0])
        if fila[1] != "pendiente":
            raise TransicionInvalida(f"la solicitud está {fila[1]}")
        return {"sucursal_id": fila[0]}

    def convertir_solicitud(self, actor: Actor, empresa_id: str, solicitud_id: str, proveedor_id: str,
                            lineas: list[dict] | None = None, *, clave: str | None = None) -> dict:
        """Crea la orden (en borrador, igual que una orden directa) desde la solicitud. `lineas` permite fijar
        precios o corregir cantidades; si no vienen, se usan las cantidades pedidas."""
        with self.c.transaction():
            def operacion():
                sol = self._solicitud(actor, empresa_id, solicitud_id, "crear_orden")
                pedidas = [{"insumo_id": i, "cantidad": c} for i, c in self.c.execute(
                    "SELECT insumo_id, cantidad FROM solicitud_lineas WHERE empresa_id = %s AND solicitud_id = %s ORDER BY linea",
                    (empresa_id, solicitud_id)).fetchall()]
                definitivas = lineas or pedidas
                if not definitivas:
                    raise TransicionInvalida("la orden necesita al menos una línea")
                orden_id = self._insertar_orden(actor, empresa_id, sol["sucursal_id"], proveedor_id, definitivas, solicitud_id)
                self.c.execute("UPDATE solicitudes_compra SET estado = 'convertida', orden_id = %s, resuelto_por = %s, "
                               "resuelto_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                               (orden_id, actor.usuario_id, empresa_id, solicitud_id))
                self._auditar(actor, empresa_id, sol["sucursal_id"], "convertir_solicitud", "solicitud", solicitud_id,
                              datos={"orden": orden_id})
                # Contabilidad queda informada de la orden que nace de una solicitud.
                self._evento(empresa_id, "orden_compra_informada", orden_id, solicitud_id,
                             {"proveedor": proveedor_id, "sucursal": sol["sucursal_id"], "canal": "compras",
                              "convertida_por": actor.usuario_id,
                              "lineas": [{"insumo": x["insumo_id"], "cantidad": x["cantidad"]} for x in definitivas]})
                return {"solicitud_id": solicitud_id, "estado": "convertida", "orden_id": orden_id}

            return self._ejecutar(empresa_id, clave, "convertir_solicitud",
                                  {"solicitud": solicitud_id, "proveedor": proveedor_id, "lineas": lineas}, operacion)

    def rechazar_solicitud(self, actor: Actor, empresa_id: str, solicitud_id: str, motivo: str) -> dict:
        motivo = (motivo or "").strip()
        if not motivo:
            raise TransicionInvalida("el rechazo exige motivo")
        with self.c.transaction():
            sol = self._solicitud(actor, empresa_id, solicitud_id, "crear_orden")
            self.c.execute("UPDATE solicitudes_compra SET estado = 'rechazada', motivo_rechazo = %s, resuelto_por = %s, "
                           "resuelto_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                           (motivo, actor.usuario_id, empresa_id, solicitud_id))
            self._auditar(actor, empresa_id, sol["sucursal_id"], "rechazar_solicitud", "solicitud", solicitud_id, motivo=motivo)
        return {"solicitud_id": solicitud_id, "estado": "rechazada"}

    def solicitudes(self, actor: Actor, empresa_id: str, sucursal_id: str, *, solo_pendientes: bool = True) -> list[dict]:
        """Solicitudes de la sucursal (las últimas 100) con sus líneas y, si se convirtieron, la orden."""
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT s.id, s.estado, s.motivo, s.solicitado_por, u.nombre, s.creado_en, s.orden_id, s.motivo_rechazo, s.origen "
            "FROM solicitudes_compra s LEFT JOIN usuarios u ON u.id = s.solicitado_por "
            "WHERE s.empresa_id = %s AND s.sucursal_id = %s AND (NOT %s OR s.estado = 'pendiente') "
            "ORDER BY s.creado_en DESC LIMIT 100", (empresa_id, sucursal_id, solo_pendientes)).fetchall()
        resultado = []
        for sid, estado, motivo, por, nombre, creado, orden, rechazo, origen in filas:
            lineas = [{"insumo_id": i, "cantidad": c, "cantidad_sugerida": s} for i, c, s in self.c.execute(
                "SELECT insumo_id, cantidad, cantidad_sugerida FROM solicitud_lineas WHERE empresa_id = %s AND solicitud_id = %s "
                "ORDER BY linea", (empresa_id, sid)).fetchall()]
            resultado.append({"solicitud_id": sid, "estado": estado, "motivo": motivo, "solicitado_por": nombre or por,
                              "creado_en": creado, "orden_id": orden, "motivo_rechazo": rechazo, "origen": origen,
                              "lineas": lineas})
        return resultado

    def _orden(self, actor, empresa_id, orden_id, accion, bloquear=True) -> dict:
        fila = self.c.execute("SELECT id, sucursal_id, proveedor_id, estado, creado_por FROM ordenes_compra "
                              "WHERE empresa_id = %s AND id = %s" + (" FOR UPDATE" if bloquear else ""),
                              (empresa_id, orden_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        orden = dict(zip(("id", "sucursal_id", "proveedor_id", "estado", "creado_por"), fila))
        actor.exigir(accion, empresa_id, orden["sucursal_id"])
        return orden

    def aprobar_orden(self, actor: Actor, empresa_id: str, orden_id: str) -> dict:
        with self.c.transaction():
            orden = self._orden(actor, empresa_id, orden_id, "aprobar_orden")
            if orden["estado"] != "borrador":
                raise TransicionInvalida(f"la orden está {orden['estado']}")
            self.c.execute("UPDATE ordenes_compra SET estado = 'aprobada', aprobado_por = %s WHERE empresa_id = %s AND id = %s",
                           (actor.usuario_id, empresa_id, orden_id))
            self._auditar(actor, empresa_id, orden["sucursal_id"], "aprobar_orden", "orden", orden_id)
        return {"orden_id": orden_id, "estado": "aprobada"}

    def cancelar_orden(self, actor: Actor, empresa_id: str, orden_id: str, motivo: str) -> dict:
        if not motivo.strip():
            raise TransicionInvalida("la cancelación exige motivo")
        with self.c.transaction():
            orden = self._orden(actor, empresa_id, orden_id, "crear_orden")
            if orden["estado"] in ("completa", "cancelada"):
                raise TransicionInvalida(f"la orden está {orden['estado']}")
            self.c.execute("UPDATE ordenes_compra SET estado = 'cancelada', motivo_cancelacion = %s WHERE empresa_id = %s AND id = %s",
                           (motivo, empresa_id, orden_id))
            self._auditar(actor, empresa_id, orden["sucursal_id"], "cancelar_orden", "orden", orden_id, motivo=motivo)
        return {"orden_id": orden_id, "estado": "cancelada"}

    def pendientes_orden(self, actor: Actor, empresa_id: str, orden_id: str) -> list[dict]:
        """Por línea: pedido, recibido conforme (en unidades de compra) y pendiente (RF-032)."""
        self._orden(actor, empresa_id, orden_id, "ver", bloquear=False)
        filas = self.c.execute(
            f"SELECT ol.linea, ol.insumo_id, ol.cantidad, COALESCE(sum({CONFORME_RL} + rl.cantidad_cuarentena), 0) "
            "FROM orden_lineas ol LEFT JOIN recepciones r ON r.empresa_id = ol.empresa_id AND r.orden_id = ol.orden_id "
            "LEFT JOIN recepcion_lineas rl ON rl.empresa_id = r.empresa_id AND rl.recepcion_id = r.id AND rl.orden_linea = ol.linea "
            "WHERE ol.empresa_id = %s AND ol.orden_id = %s GROUP BY ol.linea, ol.insumo_id, ol.cantidad ORDER BY ol.linea",
            (empresa_id, orden_id),
        ).fetchall()
        return [{"linea": n, "insumo_id": i, "pedido": p, "recibido": r, "pendiente": max(p - r, Decimal(0))}
                for n, i, p, r in filas]

    # ------------------------------------------------------------------ recepción física (RF-032, RF-023, RF-022)
    def registrar_recepcion(self, actor: Actor, empresa_id: str, sucursal_id: str, proveedor_id: str, lineas: list[dict],
                            *, orden_id: str | None = None, fecha_recepcion=None, guia: str | None = None,
                            pedido_id: str | None = None, clave: str | None = None) -> dict:
        """Sube stock solo por lo recibido conforme. `pedido_id`: pedido al encargado de compras que llegó
        con esta recepción y queda cerrado. Cada línea entra solo a su `ubicacion_id` (INV §3); sin indicarla,
        a la bodega o, si el insumo no se guarda ahí, a la cocina. Cantidades en unidades de compra; `factor` las
        convierte a la unidad del insumo (p. ej. 1 torta = 10 porciones)."""
        actor.exigir("registrar_recepcion", empresa_id, sucursal_id)
        if not lineas:
            raise TransicionInvalida("la recepción necesita al menos una línea")
        fecha = _fecha(fecha_recepcion) or lotes.hoy()
        with self.c.transaction():
            def operacion():
                orden_lineas = {}
                if orden_id:
                    orden = self._orden(actor, empresa_id, orden_id, "registrar_recepcion")
                    if orden["sucursal_id"] != sucursal_id or orden["proveedor_id"] != proveedor_id:
                        raise TransicionInvalida("la orden es de otra sucursal o proveedor")
                    if orden["estado"] not in ("aprobada", "parcial"):
                        raise TransicionInvalida(f"la orden está {orden['estado']}")
                    orden_lineas = {i: (n, p) for n, i, p in self.c.execute(
                        "SELECT linea, insumo_id, precio_unitario_clp FROM orden_lineas WHERE empresa_id = %s AND orden_id = %s",
                        (empresa_id, orden_id)).fetchall()}
                recepcion_id = _id("REC")
                self.c.execute(
                    "INSERT INTO recepciones (empresa_id, id, sucursal_id, proveedor_id, orden_id, fecha_recepcion, "
                    "guia_o_documento, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, recepcion_id, sucursal_id, proveedor_id, orden_id, fecha, guia, actor.usuario_id),
                )
                resultado = []
                for n, l in enumerate(lineas, start=1):
                    insumo_id = l["insumo_id"]
                    plazo = self.c.execute("SELECT plazo_interno_dias, se_guarda_en_bodega FROM insumos WHERE empresa_id = %s AND id = %s",
                                           (empresa_id, insumo_id)).fetchone()
                    if plazo is None:
                        raise NoEncontrado("recurso no encontrado")
                    destino = lotes.ubicacion_valida(self.c, empresa_id, sucursal_id, l.get("ubicacion_id"),
                                                     "almacen" if plazo[1] else "operativa")
                    recibida = _dec(l["recibida"], "recibida")
                    rechazada = _dec(l.get("rechazada", 0), "rechazada")
                    cuarentena = _dec(l.get("cuarentena", 0), "cuarentena")
                    conforme = _dec(l.get("conforme", recibida - rechazada - cuarentena), "conforme")
                    if conforme + rechazada + cuarentena != recibida:
                        raise TransicionInvalida("conforme, rechazada y cuarentena deben sumar lo recibido")
                    if (rechazada > 0 or cuarentena > 0) and not (l.get("motivo") or "").strip():
                        raise TransicionInvalida("el rechazo o la cuarentena exigen motivo")
                    factor = _dec(l.get("factor", 1), "factor", Decimal("0.000001"))
                    costo_compra = l.get("costo_unitario_clp")
                    if costo_compra is None and insumo_id in orden_lineas:
                        costo_compra = orden_lineas[insumo_id][1]  # precio pactado en la orden
                    costo_insumo = None if costo_compra is None else _dec(costo_compra, "costo") / factor
                    datos_lote = dict(fecha_recepcion=fecha, recepcion_id=recepcion_id,
                                      lote_proveedor=l.get("lote_proveedor"), elaboracion=_fecha(l.get("elaboracion")),
                                      vencimiento=_fecha(l.get("vencimiento")), plazo_interno_dias=plazo[0],
                                      factor=factor, costo_unitario=costo_insumo)
                    lote_id = lote_cuarentena = limite = None
                    if conforme > 0:
                        lote_id, limite = lotes.crear_lote(self.c, empresa_id, sucursal_id, insumo_id,
                                                           unidades_compra=conforme, **datos_lote)
                        self.c.execute(
                            "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, lote_id, "
                            "recepcion_id, costo_unitario_clp, actor, ubicacion_id) VALUES (%s, %s, %s, %s, 'recepcion', %s, %s, %s, %s, %s)",
                            (empresa_id, sucursal_id, insumo_id, conforme * factor, lote_id, recepcion_id, costo_insumo,
                             actor.usuario_id, destino),
                        )
                    if cuarentena > 0:
                        lote_cuarentena, limite_c = lotes.crear_lote(self.c, empresa_id, sucursal_id, insumo_id,
                                                                     unidades_compra=cuarentena, **datos_lote)
                        lotes.estado_lote(self.c, empresa_id, lote_cuarentena, "cuarentena", l.get("motivo") or "", actor.usuario_id)
                        limite = limite or limite_c
                    self.c.execute(
                        "INSERT INTO recepcion_lineas (empresa_id, recepcion_id, linea, insumo_id, orden_linea, cantidad_recibida, "
                        "cantidad_conforme, cantidad_rechazada, cantidad_cuarentena, lote_id, lote_cuarentena_id, motivo, ubicacion_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (empresa_id, recepcion_id, n, insumo_id, orden_lineas.get(insumo_id, (None,))[0], recibida, conforme,
                         rechazada, cuarentena, lote_id, lote_cuarentena, l.get("motivo"), destino),
                    )
                    if costo_compra is not None:
                        self.c.execute(
                            "INSERT INTO precios_compra (empresa_id, insumo_id, proveedor_id, costo_unitario_clp, origen, referencia) "
                            "VALUES (%s, %s, %s, %s, 'recepcion', %s)",
                            (empresa_id, insumo_id, proveedor_id, costo_insumo, recepcion_id),
                        )
                    if rechazada > 0:
                        self._diferencia(empresa_id, "rechazo", actor, orden_id=orden_id, insumo_id=insumo_id,
                                         esperado=recibida, observado=conforme + cuarentena)
                    if orden_id and insumo_id not in orden_lineas:
                        self._diferencia(empresa_id, "sin_orden", actor, orden_id=orden_id, insumo_id=insumo_id,
                                         esperado=Decimal(0), observado=recibida)
                    resultado.append({"insumo_id": insumo_id, "lote_id": lote_id, "lote_cuarentena_id": lote_cuarentena,
                                      "conforme": str(conforme), "ubicacion_id": destino, "fecha_limite": limite.isoformat() if limite else None,
                                      "vencido_al_recibir": bool(limite and limite < fecha)})
                if orden_id:
                    pendientes = self.pendientes_orden(actor, empresa_id, orden_id)
                    estado = "completa" if all(p["pendiente"] == 0 for p in pendientes) else "parcial"
                    self.c.execute("UPDATE ordenes_compra SET estado = %s WHERE empresa_id = %s AND id = %s",
                                   (estado, empresa_id, orden_id))
                if pedido_id:
                    if not self.c.execute("SELECT 1 FROM solicitudes_compra s WHERE empresa_id = %s AND id = %s AND sucursal_id = %s "
                                          f"AND estado = 'autorizada' AND {vigente('pedido', 's')} FOR UPDATE",
                                          (empresa_id, pedido_id, sucursal_id)).fetchone():
                        raise NoEncontrado("recurso no encontrado")
                    if not self.c.execute("INSERT INTO pedidos_compras_recibidos (empresa_id, solicitud_id, recepcion_id, actor) "
                                          "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                                          (empresa_id, pedido_id, recepcion_id, actor.usuario_id)).fetchone():
                        raise TransicionInvalida("ese pedido ya se recibió")
                self._auditar(actor, empresa_id, sucursal_id, "registrar_recepcion", "recepcion", recepcion_id)
                self._evento(empresa_id, "recepcion.registrada", recepcion_id, recepcion_id,
                             {"sucursal": sucursal_id, "orden": orden_id})
                return {"recepcion_id": recepcion_id, "lineas": resultado}

            return self._ejecutar(empresa_id, clave, "registrar_recepcion",
                                  {"sucursal": sucursal_id, "proveedor": proveedor_id, "orden": orden_id,
                                   "fecha": fecha.isoformat(), "lineas": lineas,
                                   **({"pedido": pedido_id} if pedido_id else {})}, operacion)

    def resolver_cuarentena(self, actor: Actor, empresa_id: str, lote_id: str, decision: str, motivo: str) -> dict:
        """Administración libera (entra al stock) o bloquea (queda fuera, inmovilizado o para devolver)."""
        if decision not in ("disponible", "bloqueado") or not motivo.strip():
            raise TransicionInvalida("decisión disponible o bloqueado, con motivo")
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT l.sucursal_id, l.insumo_id, l.unidades_compra * l.factor_conversion, l.costo_unitario_clp, l.recepcion_id, "
                "(SELECT rl.ubicacion_id FROM recepcion_lineas rl WHERE rl.empresa_id = l.empresa_id AND rl.lote_cuarentena_id = l.id), "
                f"{lotes.ESTADO_LOTE} FROM lotes l WHERE l.empresa_id = %s AND l.id = %s FOR UPDATE",
                (empresa_id, lote_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, insumo_id, cantidad, costo, recepcion_id, destino, estado = fila
            actor.exigir("liberar_cuarentena", empresa_id, sucursal_id)
            if estado != "cuarentena":
                raise TransicionInvalida(f"el lote está {estado}")
            lotes.estado_lote(self.c, empresa_id, lote_id, decision, motivo, actor.usuario_id)
            if decision == "disponible":
                self.c.execute(
                    "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, lote_id, recepcion_id, "
                    "costo_unitario_clp, actor, ubicacion_id) VALUES (%s, %s, %s, %s, 'liberacion_cuarentena', %s, %s, %s, %s, %s)",
                    (empresa_id, sucursal_id, insumo_id, cantidad, lote_id, recepcion_id, costo, actor.usuario_id,
                     destino or lotes.ubicacion_principal(self.c, empresa_id, sucursal_id)))
            self._auditar(actor, empresa_id, sucursal_id, "resolver_cuarentena", "lote", lote_id, motivo=motivo,
                          datos={"decision": decision})
        return {"lote_id": lote_id, "estado": decision}

    def bloquear_lote(self, actor: Actor, empresa_id: str, lote_id: str, motivo: str) -> dict:
        """Reclamo con permanencia (RF-033): el lote queda fuera del stock vendible sin salida física."""
        if not motivo.strip():
            raise TransicionInvalida("el bloqueo exige motivo")
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id FROM lotes WHERE empresa_id = %s AND id = %s", (empresa_id, lote_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            actor.exigir("liberar_cuarentena", empresa_id, fila[0])
            lotes.estado_lote(self.c, empresa_id, lote_id, "bloqueado", motivo, actor.usuario_id)
            self._auditar(actor, empresa_id, fila[0], "bloquear_lote", "lote", lote_id, motivo=motivo)
        return {"lote_id": lote_id, "estado": "bloqueado"}

    def lotes_insumo(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT l.id, l.lote_proveedor, l.fecha_recepcion, l.fecha_limite, l.unidades_compra, l.factor_conversion, "
            f"l.costo_unitario_clp, {lotes.ESTADO_LOTE}, "
            "(SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id), "
            "(SELECT jsonb_object_agg(x.nombre, x.q) FROM (SELECT ub.nombre, sum(k.cantidad) AS q FROM movimientos_kardex k "
            "  JOIN ubicaciones ub ON ub.empresa_id = k.empresa_id AND ub.sucursal_id = k.sucursal_id AND ub.id = k.ubicacion_id "
            "  WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id GROUP BY ub.nombre HAVING sum(k.cantidad) <> 0) x) "
            "FROM lotes l WHERE l.empresa_id = %s AND l.sucursal_id = %s AND l.insumo_id = %s "
            "ORDER BY l.fecha_limite NULLS LAST, l.fecha_recepcion, l.id",
            (empresa_id, sucursal_id, insumo_id)).fetchall()
        hoy = lotes.hoy()
        return [{"lote_id": i, "lote_proveedor": lp, "fecha_recepcion": fr, "fecha_limite": fl, "unidades_compra": uc,
                 "factor": f, "costo_unitario_clp": c, "estado": "vencido" if fl and fl < hoy and e == "disponible" else e,
                 "saldo": s, "donde": d or {}} for i, lp, fr, fl, uc, f, c, e, s, d in filas]

    # ------------------------------------------------------------------ conteo y ajuste (RF-024)
    def registrar_conteo(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str, cantidad_fisica,
                         causa: str, *, ubicacion_id: str | None = None, clave: str | None = None) -> dict:
        """Cada ubicación se cuenta por separado (INV §7); sin indicarla, la cocina."""
        actor.exigir("registrar_conteo", empresa_id, sucursal_id)
        fisica = _dec(cantidad_fisica, "cantidad física")
        with self.c.transaction():
            donde = lotes.ubicacion_valida(self.c, empresa_id, sucursal_id, ubicacion_id)
            insumo = self.c.execute("SELECT nombre, unidad FROM insumos WHERE empresa_id = %s AND id = %s",
                                    (empresa_id, insumo_id)).fetchone()
            if insumo is None:
                raise NoEncontrado("recurso no encontrado")

            def operacion():
                saldo = self.c.execute("SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex "
                                       "WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = %s AND ubicacion_id = %s",
                                       (empresa_id, sucursal_id, insumo_id, donde)).fetchone()[0]
                conteo_id = _id("CNT")
                self.c.execute(
                    "INSERT INTO conteos_inventario (empresa_id, id, sucursal_id, insumo_id, cantidad_fisica, saldo_sistema, "
                    "causa, registrado_por, ubicacion_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, conteo_id, sucursal_id, insumo_id, fisica, saldo, causa, actor.usuario_id, donde))
                diferencia = fisica - saldo
                if diferencia != 0:  # aviso a Administración por la bandeja de salida
                    self._evento(empresa_id, "conteo.diferencia", conteo_id, conteo_id,
                                 {"sucursal": sucursal_id, "insumo": insumo_id, "ubicacion": donde, "diferencia": str(diferencia)})
                    contado, segun = (format(v.normalize(), "f").replace(".", ",") for v in (fisica, saldo))
                    lotes.notificar(self.c, empresa_id, sucursal_id, ("administracion",), "conteo", f"Diferencia al contar: {insumo[0]}",
                                    f"Se contaron {contado} {insumo[1]} y el sistema decía {segun}. Revísalo en «Por aprobar».")
                self._auditar(actor, empresa_id, sucursal_id, "registrar_conteo", "conteo", conteo_id, motivo=causa)
                return {"conteo_id": conteo_id, "ubicacion_id": donde, "saldo_sistema": str(saldo), "diferencia": str(diferencia)}

            return self._ejecutar(empresa_id, clave, "registrar_conteo",
                                  {"sucursal": sucursal_id, "insumo": insumo_id, "fisica": str(fisica), "causa": causa,
                                   "ubicacion": donde}, operacion)

    def resolver_conteo(self, actor: Actor, empresa_id: str, conteo_id: str, decision: str, motivo: str) -> dict:
        """Solo Administración aprueba y ejecuta el ajuste; queda enlazado al conteo."""
        if decision not in ("aprobado", "rechazado") or not motivo.strip():
            raise TransicionInvalida("decisión aprobado o rechazado, con motivo")
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, insumo_id, cantidad_fisica, saldo_sistema, ubicacion_id FROM conteos_inventario "
                                  "WHERE empresa_id = %s AND id = %s FOR UPDATE", (empresa_id, conteo_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, insumo_id, fisica, saldo_al_contar, donde = fila
            actor.exigir("aprobar_ajuste", empresa_id, sucursal_id)
            if self.c.execute("SELECT 1 FROM ajustes_inventario WHERE empresa_id = %s AND conteo_id = %s",
                              (empresa_id, conteo_id)).fetchone():
                raise TransicionInvalida("el conteo ya fue resuelto")
            diferencia = fisica - saldo_al_contar
            costo = lotes.costo_vigente(self.c, empresa_id, insumo_id)
            ajuste_id = _id("AJU")
            self.c.execute(
                "INSERT INTO ajustes_inventario (empresa_id, id, conteo_id, decision, cantidad, costo_gerencial_clp, motivo, "
                "autorizado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, ajuste_id, conteo_id, decision, diferencia if decision == "aprobado" else 0,
                 None if costo is None or decision != "aprobado" else costo * diferencia, motivo, actor.usuario_id))
            if decision == "aprobado" and diferencia < 0:
                lotes.consumir(self.c, empresa_id, sucursal_id, insumo_id, -diferencia, "ajuste", actor.usuario_id,
                               ajuste_id=ajuste_id, ubicacion_id=donde)
            elif decision == "aprobado" and diferencia > 0:
                lote_id, _ = lotes.crear_lote(self.c, empresa_id, sucursal_id, insumo_id, fecha_recepcion=lotes.hoy(),
                                              lote_proveedor="ajuste de conteo", costo_unitario=costo)
                self.c.execute(
                    "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, lote_id, ajuste_id, "
                    "costo_unitario_clp, actor, ubicacion_id) VALUES (%s, %s, %s, %s, 'ajuste', %s, %s, %s, %s, %s)",
                    (empresa_id, sucursal_id, insumo_id, diferencia, lote_id, ajuste_id, costo, actor.usuario_id, donde))
            self._auditar(actor, empresa_id, sucursal_id, "resolver_conteo", "conteo", conteo_id, motivo=motivo,
                          datos={"decision": decision, "ajuste": ajuste_id})
        return {"ajuste_id": ajuste_id, "decision": decision, "cantidad": str(diferencia if decision == "aprobado" else 0),
                "costo_gerencial_clp": None if costo is None or decision != "aprobado" else str(costo * diferencia)}

    def informe_ajustes(self, actor: Actor, empresa_id: str, sucursal_id: str, anio: int, mes: int) -> list[dict]:
        """Informe mensual: ubicación, causa, cantidad, costo gerencial y autorización, enlazados al conteo.
        `valor_clp` valoriza la diferencia con el último precio de compra; desconocido queda NULL, nunca cero."""
        actor.exigir("ver", empresa_id, sucursal_id)
        if not (1 <= mes <= 12 and 2000 <= anio <= 2999):
            raise TransicionInvalida("mes inválido")
        desde, hasta = (datetime.combine(d, time.min, lotes.ZONA)
                        for d in (date(anio, mes, 1), date(anio + mes // 12, mes % 12 + 1, 1)))
        filas = self.c.execute(
            "SELECT c.id, c.insumo_id, c.causa, c.registrado_por, a.id, a.decision, a.cantidad, a.costo_gerencial_clp, "
            "a.autorizado_por, a.motivo, ub.nombre, i.nombre, i.unidad, c.saldo_sistema, c.cantidad_fisica, c.creado_en "
            "FROM conteos_inventario c JOIN insumos i ON i.empresa_id = c.empresa_id AND i.id = c.insumo_id "
            "JOIN ubicaciones ub ON ub.empresa_id = c.empresa_id AND ub.sucursal_id = c.sucursal_id AND ub.id = c.ubicacion_id "
            "LEFT JOIN ajustes_inventario a ON a.empresa_id = c.empresa_id AND a.conteo_id = c.id "
            "WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.creado_en >= %s AND c.creado_en < %s ORDER BY c.creado_en",
            (empresa_id, sucursal_id, desde, hasta)).fetchall()
        informe = [dict(zip(("conteo_id", "insumo_id", "causa", "contado_por", "ajuste_id", "decision", "cantidad",
                          "costo_gerencial_clp", "autorizado_por", "motivo_autorizacion", "ubicacion", "nombre", "unidad",
                          "sistema", "contado", "creado_en"), f)) for f in filas]
        for i in informe:
            i["diferencia"] = i["contado"] - i["sistema"]
            costo = lotes.costo_vigente(self.c, empresa_id, i["insumo_id"])
            i["valor_clp"] = (i["costo_gerencial_clp"] if i["decision"] == "aprobado"
                              else None if costo is None else costo * i["diferencia"])
        return informe

    # ------------------------------------------------------------------ temperaturas (RF-023)
    def registrar_temperatura(self, actor: Actor, empresa_id: str, sucursal_id: str, equipo: str, temperatura_c,
                              minimo_c, maximo_c, temporada: str, *, alimento: str | None = None,
                              accion_correctiva: str | None = None, clave: str | None = None) -> dict:
        actor.exigir("registrar_temperatura", empresa_id, sucursal_id)
        t, mn, mx = (_dec(v, n, Decimal(-100)) for v, n in ((temperatura_c, "temperatura"), (minimo_c, "mínimo"), (maximo_c, "máximo")))
        if mn > mx:
            raise TransicionInvalida("el mínimo no puede ser mayor que el máximo")
        fuera = t < mn or t > mx
        with self.c.transaction():
            return self._ejecutar(
                empresa_id, clave, "registrar_temperatura",
                {"sucursal": sucursal_id, "equipo": equipo, "t": str(t), "min": str(mn), "max": str(mx), "temporada": temporada,
                 "alimento": alimento, "accion": accion_correctiva},
                lambda: self._temperatura(actor, empresa_id, sucursal_id, equipo, t, mn, mx, fuera, temporada, alimento,
                                          accion_correctiva))

    def _temperatura(self, actor, empresa_id, sucursal_id, equipo, t, mn, mx, fuera, temporada, alimento, accion_correctiva):
        registro_id = _id("TMP")
        self.c.execute(
            "INSERT INTO registros_temperatura (empresa_id, id, sucursal_id, equipo, alimento, temporada, temperatura_c, "
            "minimo_c, maximo_c, fuera_de_rango, accion_correctiva, actor) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, registro_id, sucursal_id, equipo, alimento, temporada, t, mn, mx, fuera, accion_correctiva,
             actor.usuario_id))
        if fuera:  # excepción trazable, con o sin acción correctiva registrada
            self._evento(empresa_id, "temperatura.fuera_de_rango", registro_id, registro_id,
                         {"sucursal": sucursal_id, "equipo": equipo, "temperatura": str(t),
                          "accion_correctiva": accion_correctiva})
        self._auditar(actor, empresa_id, sucursal_id, "registrar_temperatura", "temperatura", registro_id,
                      datos={"equipo": equipo, "temperatura": str(t), "fuera_de_rango": fuera})
        return {"registro_id": registro_id, "fuera_de_rango": fuera,
                "excepcion_abierta": fuera and not (accion_correctiva or "").strip()}

    def corregir_temperatura(self, actor: Actor, empresa_id: str, registro_id: str, temperatura_c, motivo: str, *,
                             minimo_c=None, maximo_c=None, accion_correctiva: str | None = None,
                             clave: str | None = None) -> dict:
        """Corrige una lectura sin tocarla: queda una lectura nueva enlazada, con motivo y responsable."""
        if not (motivo or "").strip():
            raise TransicionInvalida("la corrección exige motivo")
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT sucursal_id, equipo, alimento, temporada, minimo_c, maximo_c FROM registros_temperatura "
                "WHERE empresa_id = %s AND id = %s FOR UPDATE", (empresa_id, registro_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, equipo, alimento, temporada, mn0, mx0 = fila
            actor.exigir("registrar_temperatura", empresa_id, sucursal_id)
            t = _dec(temperatura_c, "temperatura", Decimal(-100))
            mn = mn0 if minimo_c in (None, "") else _dec(minimo_c, "mínimo", Decimal(-100))
            mx = mx0 if maximo_c in (None, "") else _dec(maximo_c, "máximo", Decimal(-100))
            if mn > mx:
                raise TransicionInvalida("el mínimo no puede ser mayor que el máximo")

            def operacion():
                if self.c.execute("SELECT 1 FROM registros_temperatura WHERE empresa_id = %s AND corrige_a = %s",
                                  (empresa_id, registro_id)).fetchone():
                    raise TransicionInvalida("esa lectura ya fue corregida; corrige la corrección más reciente")
                fuera = t < mn or t > mx
                nuevo = _id("TMP")
                self.c.execute(
                    "INSERT INTO registros_temperatura (empresa_id, id, sucursal_id, equipo, alimento, temporada, temperatura_c, "
                    "minimo_c, maximo_c, fuera_de_rango, accion_correctiva, actor, corrige_a, motivo_correccion) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, nuevo, sucursal_id, equipo, alimento, temporada, t, mn, mx, fuera, accion_correctiva,
                     actor.usuario_id, registro_id, motivo.strip()))
                if fuera:
                    self._evento(empresa_id, "temperatura.fuera_de_rango", nuevo, registro_id,
                                 {"sucursal": sucursal_id, "equipo": equipo, "temperatura": str(t),
                                  "accion_correctiva": accion_correctiva})
                self._auditar(actor, empresa_id, sucursal_id, "corregir_temperatura", "temperatura", nuevo,
                              motivo=motivo.strip(), datos={"corrige_a": registro_id, "temperatura": str(t)})
                return {"registro_id": nuevo, "corrige_a": registro_id, "fuera_de_rango": fuera,
                        "excepcion_abierta": fuera and not (accion_correctiva or "").strip()}

            return self._ejecutar(empresa_id, clave, "corregir_temperatura",
                                  {"registro": registro_id, "t": str(t), "min": str(mn), "max": str(mx), "motivo": motivo,
                                   "accion": accion_correctiva}, operacion)

    def historial_temperaturas(self, actor: Actor, empresa_id: str, sucursal_id: str, desde: date, hasta: date) -> list[dict]:
        """Todas las lecturas de la sucursal entre dos fechas de Chile (ambas incluidas), en orden de registro.
        Incluye las corregidas: una fiscalización ve el dato original, la corrección y quién la hizo."""
        actor.exigir("ver", empresa_id, sucursal_id)
        desde, hasta = _fecha(desde), _fecha(hasta)
        if desde is None or hasta is None or desde > hasta:
            raise TransicionInvalida("período inválido")
        if (hasta - desde).days > 366:
            raise TransicionInvalida("el período no puede superar un año")
        inicio = datetime.combine(desde, time.min, lotes.ZONA)
        fin = datetime.combine(hasta + timedelta(days=1), time.min, lotes.ZONA)
        filas = self.c.execute(
            "SELECT r.id, r.creado_en, r.equipo, r.alimento, r.temporada, r.temperatura_c, r.minimo_c, r.maximo_c, "
            "r.fuera_de_rango, r.accion_correctiva, COALESCE(u.nombre, r.actor), r.corrige_a, r.motivo_correccion, "
            "(SELECT x.id FROM registros_temperatura x WHERE x.empresa_id = r.empresa_id AND x.corrige_a = r.id) "
            "FROM registros_temperatura r LEFT JOIN usuarios u ON u.id = r.actor "
            "WHERE r.empresa_id = %s AND r.sucursal_id = %s AND r.creado_en >= %s AND r.creado_en < %s "
            "ORDER BY r.creado_en, r.id", (empresa_id, sucursal_id, inicio, fin)).fetchall()
        resultado = []
        for (i, creado, equipo, alimento, temporada, t, mn, mx, fuera, accion, responsable, corrige_a, motivo_c,
             corregido_por) in filas:
            local = creado.astimezone(lotes.ZONA)
            resultado.append({
                "registro_id": i, "fecha": local.date().isoformat(), "hora": local.strftime("%H:%M"),
                "equipo": equipo, "alimento": alimento, "temporada": temporada, "temperatura_c": t,
                "minimo_c": mn, "maximo_c": mx, "fuera_de_rango": fuera, "accion_correctiva": accion,
                "responsable": responsable, "corrige_a": corrige_a, "motivo_correccion": motivo_c,
                "corregido_por": corregido_por,
                "excepcion_abierta": fuera and not (accion or "").strip() and corregido_por is None})
        return resultado

    # ------------------------------------------------------------------ facturas y conciliación (RF-032, RF-070)
    def _diferencia(self, empresa_id, tipo, actor, *, orden_id=None, factura_id=None, insumo_id=None, esperado=None,
                    observado=None, factura_linea=None, item=None, descripcion=None) -> str:
        dif_id = _id("DIF")
        self.c.execute(
            "INSERT INTO diferencias_abastecimiento (empresa_id, id, orden_id, factura_id, insumo_id, tipo, esperado, observado, "
            "responsable, factura_linea, item, descripcion) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, dif_id, orden_id, factura_id, insumo_id, tipo, esperado, observado, actor.usuario_id,
             factura_linea, item, descripcion))
        return dif_id

    def registrar_factura(self, actor: Actor, empresa_id: str, proveedor_id: str, tipo_dte: int, folio: str,
                          lineas: list[dict], *, orden_id: str | None = None, fecha_emision=None, monto_neto_clp=None,
                          iva_clp=None, monto_total_clp=None, origen: str = "manual", fecha_vencimiento=None,
                          clave: str | None = None) -> dict:
        """Registra la factura y la concilia por línea contra la orden y lo recibido. No toca el stock."""
        actor.exigir("registrar_factura", empresa_id, None)
        with self.c.transaction():
            def operacion():
                existe = self.c.execute("SELECT id FROM facturas_compra WHERE empresa_id = %s AND proveedor_id = %s "
                                        "AND tipo_dte = %s AND folio = %s", (empresa_id, proveedor_id, tipo_dte, folio)).fetchone()
                if existe:
                    return {"factura_id": existe[0], "repetida": True, "diferencias": []}
                factura_id = _id("FAC")
                self.c.execute(
                    "INSERT INTO facturas_compra (empresa_id, id, proveedor_id, tipo_dte, folio, fecha_emision, orden_id, "
                    "monto_neto_clp, iva_clp, monto_total_clp, origen, actor, fecha_vencimiento) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, factura_id, proveedor_id, tipo_dte, folio, _fecha(fecha_emision), orden_id, monto_neto_clp,
                     iva_clp, monto_total_clp, origen, actor.usuario_id, _fecha(fecha_vencimiento)))
                convertidas = [_en_unidad_de_compra(l) for l in lineas]
                for n, l in enumerate(convertidas, start=1):
                    self.c.execute(
                        "INSERT INTO factura_lineas (empresa_id, factura_id, linea, descripcion, insumo_id, cantidad, precio_unitario_clp, "
                        "cantidad_documento, unidad_documento, precio_documento_clp, factor) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (empresa_id, factura_id, n, l.get("descripcion") or l.get("insumo_id") or "sin descripción",
                         l.get("insumo_id"), l["cantidad"], l["precio_unitario_clp"], l["cantidad_documento"],
                         l.get("unidad_documento"), l["precio_documento_clp"], l["factor"]))
                diferencias = self._conciliar(actor, empresa_id, factura_id, proveedor_id, orden_id, convertidas)
                self._auditar(actor, empresa_id, None, "registrar_factura", "factura", factura_id,
                              datos={"folio": folio, "diferencias": len(diferencias)})
                return {"factura_id": factura_id, "repetida": False, "diferencias": diferencias}

            return self._ejecutar(empresa_id, clave, "registrar_factura",
                                  {"proveedor": proveedor_id, "tipo": tipo_dte, "folio": folio, "lineas": lineas,
                                   "orden": orden_id}, operacion)

    def _conciliar(self, actor, empresa_id, factura_id, proveedor_id, orden_id, lineas) -> list[dict]:
        diferencias = []

        def anotar(tipo, insumo_id, esperado, observado, **extra):
            dif_id = self._diferencia(empresa_id, tipo, actor, orden_id=orden_id, factura_id=factura_id, insumo_id=insumo_id,
                                      esperado=esperado, observado=observado, **extra)
            diferencias.append({"diferencia_id": dif_id, "tipo": tipo, "insumo_id": insumo_id,
                                "esperado": None if esperado is None else str(esperado),
                                "observado": None if observado is None else str(observado)})

        pedido = {}
        if orden_id:
            pedido = {i: (c, p) for i, c, p in self.c.execute(
                "SELECT insumo_id, cantidad, precio_unitario_clp FROM orden_lineas WHERE empresa_id = %s AND orden_id = %s",
                (empresa_id, orden_id)).fetchall()}
        for n, l in enumerate(lineas, start=1):
            n = l.get("_linea", n)  # al reconciliar una sola línea se conserva su número en la factura
            insumo_id = l.get("insumo_id")
            cantidad = _dec(l["cantidad"], "cantidad")
            precio = None if l.get("precio_unitario_clp") is None else _dec(l["precio_unitario_clp"], "precio")
            if not insumo_id:  # queda el ítem para asociarlo después a un insumo
                anotar("sin_insumo", None, None, cantidad, factura_linea=n, item=l.get("item"),
                       descripcion=l.get("descripcion"))
                continue
            if precio is not None:  # la factura también informa el último precio comparable (RF-025)
                self.c.execute("INSERT INTO precios_compra (empresa_id, insumo_id, proveedor_id, costo_unitario_clp, origen, "
                               "referencia) VALUES (%s, %s, %s, %s, 'factura', %s)",
                               (empresa_id, insumo_id, proveedor_id, precio, factura_id))
            if orden_id and insumo_id not in pedido:
                anotar("sin_orden", insumo_id, Decimal(0), cantidad)
                continue
            # Recibido conforme (unidades de compra) del proveedor para esa orden o, sin orden, en total.
            recibido = self.c.execute(
                f"SELECT COALESCE(sum({CONFORME_RL}), 0) FROM recepcion_lineas rl JOIN recepciones r "
                "ON r.empresa_id = rl.empresa_id AND r.id = rl.recepcion_id WHERE rl.empresa_id = %s AND rl.insumo_id = %s "
                "AND r.proveedor_id = %s AND (%s::text IS NULL OR r.orden_id = %s)",
                (empresa_id, insumo_id, proveedor_id, orden_id, orden_id)).fetchone()[0]
            # Lo ya facturado antes por ese proveedor (y orden) no vuelve a contar: una entrega puede venir en
            # varias facturas. Una línea asociada después a un insumo cuenta con ese insumo.
            facturado = self.c.execute(
                "SELECT COALESCE(sum(fl.cantidad * COALESCE(d.factor, 1)), 0) FROM factura_lineas fl JOIN facturas_compra f "
                "ON f.empresa_id = fl.empresa_id AND f.id = fl.factura_id "
                "LEFT JOIN diferencias_abastecimiento d ON d.empresa_id = fl.empresa_id AND d.factura_id = fl.factura_id "
                "AND d.factura_linea = fl.linea AND d.tipo = 'sin_insumo' "
                "WHERE fl.empresa_id = %s AND f.proveedor_id = %s AND f.id <> %s AND COALESCE(fl.insumo_id, d.insumo_id) = %s "
                "AND (%s::text IS NULL OR f.orden_id = %s)",
                (empresa_id, proveedor_id, factura_id, insumo_id, orden_id, orden_id)).fetchone()[0]
            por_facturar = recibido - facturado
            if cantidad > por_facturar:
                anotar("faltante", insumo_id, cantidad, por_facturar)  # se factura más de lo recibido conforme
            elif cantidad < por_facturar:
                anotar("excedente", insumo_id, cantidad, por_facturar)
            if orden_id and precio is not None and pedido[insumo_id][1] is not None and precio != pedido[insumo_id][1]:
                anotar("precio", insumo_id, pedido[insumo_id][1], precio)
        return diferencias

    def registrar_factura_xml(self, actor: Actor, empresa_id: str, contenido: bytes, equivalencias: dict[str, str],
                              *, orden_id: str | None = None) -> list[dict]:
        """Lee el XML del SII (reutiliza el lector de Herencia) y registra cada factura.
        `equivalencias`: código o nombre del ítem del proveedor → insumo. Sin equivalencia queda `sin_insumo`."""
        actor.exigir("registrar_factura", empresa_id, None)
        try:
            raiz = importacion._raiz_xml(contenido)
            tipos = {**importacion.TIPOS_DTE, **importacion.TIPOS_NOTA_CREDITO}
            leidos = [importacion.leer_documento_dte(nodo, tipos) for nodo in importacion.documentos_xml(raiz)[:50]]
        except (importacion.FacturaInvalida, importacion.ImportacionInvalida) as error:
            raise TransicionInvalida(str(error)) from error
        resultado = []
        for leido in leidos:
            doc = leido["documento"]
            proveedor = self.registrar_proveedor(actor, empresa_id, doc["emisor_rut"], doc.get("emisor_razon_social") or doc["emisor_rut"])
            if doc["tipo_dte"] in importacion.TIPOS_NOTA_CREDITO:  # nota de crédito: rebaja la factura que refiere (RF-033)
                refs = doc.get("referencias") or []
                ref = next((r for r in refs if r.get("tipo") in ("33", "34") and r.get("folio")),
                           next((r for r in refs if r.get("folio")), {}))
                resultado.append(self.registrar_nota_credito(
                    actor, empresa_id, proveedor["proveedor_id"], str(doc["folio"]), doc.get("monto_total_clp"),
                    folio_factura=ref.get("folio"), motivo=ref.get("razon") or "nota de crédito del proveedor",
                    fecha_emision=doc.get("fecha_emision"), monto_neto_clp=doc.get("monto_neto_clp"),
                    iva_clp=doc.get("iva_clp"), origen="xml"))
                continue
            guardadas = self._equivalencias_vigentes(empresa_id, proveedor["proveedor_id"])
            lineas = []
            for l in leido["lineas"]:
                claves = [k for k in (clave_item(l.get("codigo")), clave_item(l["nombre"])) if k]
                # Una equivalencia pasada en la carga manda sobre la guardada; la guardada trae su factor de unidad.
                elegida = next(((equivalencias[k], Decimal(1)) if equivalencias.get(k) else guardadas[k]
                                for k in claves if equivalencias.get(k) or guardadas.get(k)), (None, Decimal(1)))
                lineas.append({"descripcion": l["nombre"], "item": claves[0] if claves else None, "cantidad": l["cantidad"],
                               "precio_unitario_clp": l.get("precio_unitario_clp"), "insumo_id": elegida[0],
                               "factor": elegida[1], "unidad_documento": l.get("unidad")})
            resultado.append(self.registrar_factura(
                actor, empresa_id, proveedor["proveedor_id"], doc["tipo_dte"], str(doc["folio"]), lineas, orden_id=orden_id,
                fecha_emision=doc.get("fecha_emision"), monto_neto_clp=doc.get("monto_neto_clp"), iva_clp=doc.get("iva_clp"),
                monto_total_clp=doc.get("monto_total_clp"), origen="xml"))
        return resultado

    def _equivalencias_vigentes(self, empresa_id: str, proveedor_id: str) -> dict[str, tuple[str, Decimal]]:
        """Ítem del proveedor → (insumo, factor de unidad), la última registrada por ítem."""
        filas = self.c.execute(
            "SELECT DISTINCT ON (item) item, insumo_id, factor FROM cafeteria_equivalencias_proveedor WHERE empresa_id = %s "
            "AND proveedor_id = %s ORDER BY item, id DESC", (empresa_id, proveedor_id)).fetchall()
        return {item: (insumo, factor) for item, insumo, factor in filas}

    def equivalencias(self, actor: Actor, empresa_id: str, proveedor_id: str) -> list[dict]:
        actor.exigir("registrar_factura", empresa_id, None)
        return [{"item": i, "insumo_id": ins, "factor": f}
                for i, (ins, f) in sorted(self._equivalencias_vigentes(empresa_id, proveedor_id).items())]

    def asociar_item(self, actor: Actor, empresa_id: str, diferencia_id: str, insumo_id: str, factor=1) -> dict:
        """Resuelve una línea de factura sin insumo: guarda la equivalencia del ítem (con su factor de unidad:
        cuántas unidades de compra trae una unidad facturada) para las próximas facturas del proveedor, cierra
        la diferencia y concilia esa línea contra lo recibido."""
        actor.exigir("registrar_factura", empresa_id, None)
        factor = _dec(1 if factor is None else factor, "factor", Decimal("0.000001"))
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT d.factura_id, d.factura_linea, d.item, d.orden_id, f.proveedor_id, fl.cantidad, fl.precio_unitario_clp, "
                "fl.descripcion FROM diferencias_abastecimiento d JOIN facturas_compra f ON f.empresa_id = d.empresa_id "
                "AND f.id = d.factura_id JOIN factura_lineas fl ON fl.empresa_id = d.empresa_id AND fl.factura_id = d.factura_id "
                "AND fl.linea = d.factura_linea WHERE d.empresa_id = %s AND d.id = %s AND d.tipo = 'sin_insumo' "
                "AND d.estado = 'abierta' FOR UPDATE OF d", (empresa_id, diferencia_id)).fetchone()
            if fila is None:
                raise TransicionInvalida("la diferencia no existe, no es de ítem sin insumo o ya fue resuelta")
            factura_id, linea, item, orden_id, proveedor_id, cantidad, precio, descripcion = fila
            if not self.c.execute("SELECT 1 FROM insumos WHERE empresa_id = %s AND id = %s", (empresa_id, insumo_id)).fetchone():
                raise NoEncontrado("recurso no encontrado")
            item = item or clave_item(descripcion)
            self.c.execute("INSERT INTO cafeteria_equivalencias_proveedor (empresa_id, proveedor_id, item, insumo_id, creado_por, factor) "
                           "VALUES (%s, %s, %s, %s, %s, %s)", (empresa_id, proveedor_id, item, insumo_id, actor.usuario_id, factor))
            self.c.execute("UPDATE diferencias_abastecimiento SET estado = 'aprobada', aprobado_por = %s, insumo_id = %s, factor = %s "
                           "WHERE empresa_id = %s AND id = %s", (actor.usuario_id, insumo_id, factor, empresa_id, diferencia_id))
            convertida = _en_unidad_de_compra({"cantidad": cantidad, "precio_unitario_clp": precio, "factor": factor})
            nuevas = self._conciliar(actor, empresa_id, factura_id, proveedor_id, orden_id,
                                     [{"insumo_id": insumo_id, "cantidad": convertida["cantidad"],
                                       "precio_unitario_clp": convertida["precio_unitario_clp"], "_linea": linea}])
            self._auditar(actor, empresa_id, None, "asociar_item", "diferencia", diferencia_id,
                          datos={"item": item, "insumo": insumo_id, "factura": factura_id, "factor": factor})
        return {"diferencia_id": diferencia_id, "item": item, "insumo_id": insumo_id, "factor": factor, "diferencias": nuevas}

    def aprobar_diferencia(self, actor: Actor, empresa_id: str, diferencia_id: str) -> dict:
        actor.exigir("aprobar_diferencia", empresa_id, None)
        with self.c.transaction():
            fila = self.c.execute("UPDATE diferencias_abastecimiento SET estado = 'aprobada', aprobado_por = %s "
                                  "WHERE empresa_id = %s AND id = %s AND estado = 'abierta' RETURNING id",
                                  (actor.usuario_id, empresa_id, diferencia_id)).fetchone()
            if fila is None:
                raise TransicionInvalida("la diferencia no existe o ya fue aprobada")
            self._auditar(actor, empresa_id, None, "aprobar_diferencia", "diferencia", diferencia_id)
        return {"diferencia_id": diferencia_id, "estado": "aprobada"}

    def diferencias_abiertas(self, actor: Actor, empresa_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, None)
        filas = self.c.execute(
            "SELECT d.id, d.tipo, d.orden_id, d.factura_id, d.insumo_id, d.esperado, d.observado, d.responsable, d.creado_en, "
            "d.item, d.descripcion, f.folio, p.razon_social FROM diferencias_abastecimiento d "
            "LEFT JOIN facturas_compra f ON f.empresa_id = d.empresa_id AND f.id = d.factura_id "
            "LEFT JOIN proveedores p ON p.empresa_id = f.empresa_id AND p.id = f.proveedor_id "
            "WHERE d.empresa_id = %s AND d.estado = 'abierta' ORDER BY d.creado_en", (empresa_id,)).fetchall()
        return [dict(zip(("diferencia_id", "tipo", "orden_id", "factura_id", "insumo_id", "esperado", "observado",
                          "responsable", "creado_en", "item", "descripcion", "folio", "proveedor"), f)) for f in filas]

    # ------------------------------------------------------------------ reclamo y nota de crédito (RF-033)
    def _factura(self, empresa_id: str, factura_id: str) -> dict:
        fila = self.c.execute("SELECT id, proveedor_id, folio, monto_total_clp FROM facturas_compra "
                              "WHERE empresa_id = %s AND id = %s FOR UPDATE", (empresa_id, factura_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return dict(zip(("id", "proveedor_id", "folio", "monto_total_clp"), fila))

    def _acreditado(self, empresa_id: str, columna: str, valor: str) -> int:
        return int(self.c.execute(f"SELECT COALESCE(sum(monto_total_clp), 0) FROM notas_credito_compra "
                                  f"WHERE empresa_id = %s AND {columna} = %s", (empresa_id, valor)).fetchone()[0])

    def abrir_reclamo(self, actor: Actor, empresa_id: str, factura_id: str, monto_clp, motivo: str, *,
                      diferencia_id: str | None = None, clave: str | None = None) -> dict:
        """Reclamo al proveedor por una factura: queda abierto hasta que llegue la nota de crédito
        que lo cubre o Administración desista con motivo."""
        actor.exigir("reclamar_proveedor", empresa_id, None)
        motivo = (motivo or "").strip()
        if not motivo:
            raise TransicionInvalida("el reclamo exige motivo")
        monto = _dec(monto_clp, "monto", Decimal(1))
        if monto != monto.to_integral_value():
            raise TransicionInvalida("monto: debe ser un número entero de pesos")
        with self.c.transaction():
            def operacion():
                factura = self._factura(empresa_id, factura_id)
                if diferencia_id is not None:
                    dif = self.c.execute("SELECT factura_id FROM diferencias_abastecimiento WHERE empresa_id = %s AND id = %s",
                                         (empresa_id, diferencia_id)).fetchone()
                    if dif is None:
                        raise NoEncontrado("recurso no encontrado")
                    if dif[0] is not None and dif[0] != factura_id:
                        raise TransicionInvalida("la diferencia es de otra factura")
                    if self.c.execute("SELECT 1 FROM reclamos_compra WHERE empresa_id = %s AND diferencia_id = %s "
                                      "AND estado <> 'desistido'", (empresa_id, diferencia_id)).fetchone():
                        raise TransicionInvalida("esa diferencia ya tiene un reclamo")
                if factura["monto_total_clp"] is not None:
                    saldo = factura["monto_total_clp"] - self._acreditado(empresa_id, "factura_id", factura_id)
                    if monto > saldo:
                        raise TransicionInvalida(f"el reclamo supera el saldo de la factura ({saldo})")
                reclamo_id = _id("REC")
                self.c.execute("INSERT INTO reclamos_compra (empresa_id, id, factura_id, diferencia_id, monto_clp, motivo, "
                               "creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                               (empresa_id, reclamo_id, factura_id, diferencia_id, int(monto), motivo, actor.usuario_id))
                self._auditar(actor, empresa_id, None, "abrir_reclamo", "reclamo", reclamo_id, motivo=motivo,
                              datos={"factura": factura_id, "monto_clp": int(monto), "diferencia": diferencia_id})
                self._evento(empresa_id, "reclamo_proveedor_abierto", reclamo_id, factura_id,
                             {"proveedor": factura["proveedor_id"], "folio": factura["folio"], "monto_clp": int(monto)})
                return {"reclamo_id": reclamo_id, "estado": "abierto", "monto_clp": int(monto)}

            return self._ejecutar(empresa_id, clave, "abrir_reclamo",
                                  {"factura": factura_id, "monto": str(monto), "motivo": motivo, "diferencia": diferencia_id},
                                  operacion)

    def desistir_reclamo(self, actor: Actor, empresa_id: str, reclamo_id: str, motivo: str) -> dict:
        actor.exigir("aprobar_diferencia", empresa_id, None)
        motivo = (motivo or "").strip()
        if not motivo:
            raise TransicionInvalida("desistir de un reclamo exige motivo")
        with self.c.transaction():
            fila = self.c.execute("UPDATE reclamos_compra SET estado = 'desistido', cerrado_por = %s, cerrado_en = clock_timestamp(), "
                                  "motivo_cierre = %s WHERE empresa_id = %s AND id = %s AND estado = 'abierto' RETURNING id",
                                  (actor.usuario_id, motivo, empresa_id, reclamo_id)).fetchone()
            if fila is None:
                raise TransicionInvalida("el reclamo no existe o ya está cerrado")
            self._auditar(actor, empresa_id, None, "desistir_reclamo", "reclamo", reclamo_id, motivo=motivo)
        return {"reclamo_id": reclamo_id, "estado": "desistido"}

    def registrar_nota_credito(self, actor: Actor, empresa_id: str, proveedor_id: str, folio: str, monto_total_clp, *,
                               factura_id: str | None = None, folio_factura: str | None = None,
                               reclamo_id: str | None = None, motivo: str = "", fecha_emision=None, monto_neto_clp=None,
                               iva_clp=None, origen: str = "manual", clave: str | None = None) -> dict:
        """Nota de crédito (DTE 61) del proveedor: rebaja lo que se le debe a la factura que refiere, nunca
        más que su saldo, y cierra el reclamo que cubre. No mueve inventario (D-01)."""
        actor.exigir("registrar_factura", empresa_id, None)
        folio = str(folio or "").strip()
        if not folio:
            raise TransicionInvalida("la nota de crédito necesita folio")
        if monto_total_clp is None:  # un monto desconocido no se toma como cero
            raise TransicionInvalida("la nota de crédito necesita su monto total")
        monto = _dec(monto_total_clp, "monto", Decimal(1))
        if monto != monto.to_integral_value():
            raise TransicionInvalida("monto: debe ser un número entero de pesos")
        motivo = (motivo or "").strip() or "nota de crédito del proveedor"
        with self.c.transaction():
            def operacion():
                existe = self.c.execute("SELECT id, factura_id, reclamo_id FROM notas_credito_compra WHERE empresa_id = %s "
                                        "AND proveedor_id = %s AND folio = %s", (empresa_id, proveedor_id, folio)).fetchone()
                if existe:
                    return {"nota_credito_id": existe[0], "factura_id": existe[1], "reclamo_id": existe[2], "repetida": True}
                fac_id = factura_id
                if fac_id is None and folio_factura:
                    ref = str(folio_factura).strip()
                    ref = str(int(ref)) if ref.isdigit() else ref
                    fila = self.c.execute("SELECT id FROM facturas_compra WHERE empresa_id = %s AND proveedor_id = %s "
                                          "AND folio = %s ORDER BY creado_en DESC LIMIT 1", (empresa_id, proveedor_id, ref)).fetchone()
                    fac_id = fila[0] if fila else None
                if fac_id is None:
                    raise TransicionInvalida("la nota de crédito debe referir una factura registrada de ese proveedor")
                factura = self._factura(empresa_id, fac_id)
                if factura["proveedor_id"] != proveedor_id:
                    raise TransicionInvalida("la factura referida es de otro proveedor")
                acreditado = self._acreditado(empresa_id, "factura_id", fac_id)
                if factura["monto_total_clp"] is not None and acreditado + monto > factura["monto_total_clp"]:
                    raise TransicionInvalida(
                        f"la nota de crédito supera el saldo de la factura ({factura['monto_total_clp'] - acreditado})")
                rec_id = reclamo_id
                if rec_id is None:  # si la factura tiene un único reclamo abierto, la nota lo cubre
                    abiertos = self.c.execute("SELECT id FROM reclamos_compra WHERE empresa_id = %s AND factura_id = %s "
                                              "AND estado = 'abierto'", (empresa_id, fac_id)).fetchall()
                    rec_id = abiertos[0][0] if len(abiertos) == 1 else None
                reclamo = None
                if rec_id is not None:
                    fila = self.c.execute("SELECT factura_id, estado, monto_clp FROM reclamos_compra WHERE empresa_id = %s "
                                          "AND id = %s FOR UPDATE", (empresa_id, rec_id)).fetchone()
                    if fila is None:
                        raise NoEncontrado("recurso no encontrado")
                    if fila[0] != fac_id:
                        raise TransicionInvalida("el reclamo es de otra factura")
                    if fila[1] != "abierto":
                        raise TransicionInvalida(f"el reclamo está {fila[1]}")
                    reclamo = {"id": rec_id, "monto_clp": int(fila[2])}
                nc_id = _id("NC")
                self.c.execute(
                    "INSERT INTO notas_credito_compra (empresa_id, id, proveedor_id, folio, fecha_emision, factura_id, reclamo_id, "
                    "monto_neto_clp, iva_clp, monto_total_clp, motivo, origen, actor) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, nc_id, proveedor_id, folio, _fecha(fecha_emision), fac_id, rec_id, monto_neto_clp, iva_clp,
                     int(monto), motivo, origen, actor.usuario_id))
                estado_reclamo = None
                if reclamo is not None:
                    estado_reclamo = "abierto"
                    if self._acreditado(empresa_id, "reclamo_id", rec_id) >= reclamo["monto_clp"]:
                        estado_reclamo = "acreditado"
                        self.c.execute("UPDATE reclamos_compra SET estado = 'acreditado', cerrado_por = %s, "
                                       "cerrado_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                                       (actor.usuario_id, empresa_id, rec_id))
                self._auditar(actor, empresa_id, None, "registrar_nota_credito", "nota_credito", nc_id, motivo=motivo,
                              datos={"folio": folio, "factura": fac_id, "reclamo": rec_id, "monto_clp": int(monto)})
                self._evento(empresa_id, "nota_credito_proveedor", nc_id, fac_id,
                             {"proveedor": proveedor_id, "folio": folio, "monto_clp": int(monto)})
                return {"nota_credito_id": nc_id, "factura_id": fac_id, "reclamo_id": rec_id, "estado_reclamo": estado_reclamo,
                        "saldo_factura_clp": None if factura["monto_total_clp"] is None
                        else factura["monto_total_clp"] - acreditado - int(monto), "repetida": False}

            return self._ejecutar(empresa_id, clave, "registrar_nota_credito",
                                  {"proveedor": proveedor_id, "folio": folio, "monto": str(monto), "factura": factura_id,
                                   "folio_factura": folio_factura, "reclamo": reclamo_id}, operacion)

    def reclamos(self, actor: Actor, empresa_id: str, *, solo_abiertos: bool = True) -> list[dict]:
        actor.exigir("ver_compras", empresa_id, None)
        filas = self.c.execute(
            "SELECT r.id, r.factura_id, f.folio, p.razon_social, r.diferencia_id, r.monto_clp, r.motivo, r.estado, r.creado_por, "
            "r.creado_en, r.motivo_cierre, COALESCE((SELECT sum(n.monto_total_clp) FROM notas_credito_compra n "
            "WHERE n.empresa_id = r.empresa_id AND n.reclamo_id = r.id), 0) "
            "FROM reclamos_compra r JOIN facturas_compra f ON f.empresa_id = r.empresa_id AND f.id = r.factura_id "
            "JOIN proveedores p ON p.empresa_id = f.empresa_id AND p.id = f.proveedor_id "
            "WHERE r.empresa_id = %s AND (NOT %s OR r.estado = 'abierto') ORDER BY r.creado_en DESC LIMIT 200",
            (empresa_id, solo_abiertos)).fetchall()
        return [dict(zip(("reclamo_id", "factura_id", "folio", "proveedor", "diferencia_id", "monto_clp", "motivo", "estado",
                          "creado_por", "creado_en", "motivo_cierre", "acreditado_clp"), (*f[:11], int(f[11])))) for f in filas]

    def facturas_con_saldo(self, actor: Actor, empresa_id: str, *, proveedor_id: str | None = None) -> list[dict]:
        """Últimas facturas con lo rebajado por notas de crédito y el saldo con el proveedor. Un total
        desconocido deja el saldo desconocido (nunca cero)."""
        actor.exigir("ver_compras", empresa_id, None)
        filas = self.c.execute(
            "SELECT f.id, f.proveedor_id, p.razon_social, f.tipo_dte, f.folio, f.fecha_emision, f.monto_total_clp, "
            "COALESCE((SELECT sum(n.monto_total_clp) FROM notas_credito_compra n WHERE n.empresa_id = f.empresa_id "
            "AND n.factura_id = f.id), 0), "
            "(SELECT count(*) FROM reclamos_compra r WHERE r.empresa_id = f.empresa_id AND r.factura_id = f.id AND r.estado = 'abierto'), "
            "(SELECT c.nuevo_clp FROM correcciones_importe c WHERE c.empresa_id = f.empresa_id AND c.factura_id = f.id "
            "ORDER BY c.creado_en DESC, c.id DESC LIMIT 1) "
            "FROM facturas_compra f JOIN proveedores p ON p.empresa_id = f.empresa_id AND p.id = f.proveedor_id "
            "WHERE f.empresa_id = %s AND (%s::text IS NULL OR f.proveedor_id = %s) ORDER BY f.creado_en DESC LIMIT 100",
            (empresa_id, proveedor_id, proveedor_id)).fetchall()
        return [{"factura_id": i, "proveedor_id": pid, "proveedor": razon, "tipo_dte": tipo, "folio": folio, "fecha_emision": fecha,
                 "monto_total_clp": total, "notas_credito_clp": int(nc),
                 "saldo_clp": None if total is None else total - int(nc), "reclamos_abiertos": int(abiertos),
                 # RF-071: lo que la cafetería reconoce tras la rebaja del supervisor; la deuda sigue el documento.
                 "reconocido_clp": total if reconocido is None else reconocido}
                for i, pid, razon, tipo, folio, fecha, total, nc, abiertos, reconocido in filas]

    # ------------------------------------------------------------------ consultas para la pantalla de bodega
    def proveedores(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute("SELECT id, rut, razon_social, canal_pedido, sitio_pedido, whatsapp_pedido FROM proveedores "
                               "WHERE empresa_id = %s AND activo ORDER BY razon_social", (empresa_id,)).fetchall()
        return [{"proveedor_id": i, "rut": r, "razon_social": n, "canal_pedido": cp, "sitio_pedido": sp, "whatsapp_pedido": w}
                for i, r, n, cp, sp, w in filas]

    def existencias(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Por insumo: saldo físico reconocido, lo consumido sin lote, lo apartado en
        cuarentena y el próximo vencimiento de un lote disponible con saldo."""
        actor.exigir("ver", empresa_id, sucursal_id)
        hoy = lotes.hoy()
        filas = self.c.execute(
            "WITH l AS (SELECT l.insumo_id, l.id, l.fecha_limite, l.unidades_compra, l.factor_conversion, "
            f"  {lotes.ESTADO_LOTE} AS estado, "
            "  (SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id) AS saldo "
            "  FROM lotes l WHERE l.empresa_id = %s AND l.sucursal_id = %s) "
            "SELECT i.id, i.nombre, i.unidad, "
            " (SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = i.empresa_id "
            "   AND k.sucursal_id = %s AND k.insumo_id = i.id), "
            " (SELECT COALESCE(-sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = i.empresa_id "
            "   AND k.sucursal_id = %s AND k.insumo_id = i.id AND k.sin_lote), "
            " (SELECT COALESCE(sum(l.unidades_compra * l.factor_conversion), 0) FROM l WHERE l.insumo_id = i.id AND l.estado = 'cuarentena'), "
            " (SELECT min(l.fecha_limite) FROM l WHERE l.insumo_id = i.id AND l.estado = 'disponible' AND l.saldo > 0 "
            "   AND l.fecha_limite >= %s), "
            " (SELECT COALESCE(sum(l.saldo), 0) FROM l WHERE l.insumo_id = i.id AND l.estado = 'disponible' AND l.saldo > 0 "
            "   AND l.fecha_limite < %s), "
            " (SELECT COALESCE(sum(l.saldo), 0) FROM l WHERE l.insumo_id = i.id AND l.saldo > 0 "
            "   AND (l.estado <> 'disponible' OR l.fecha_limite < %s)) "
            "FROM insumos i WHERE i.empresa_id = %s AND COALESCE(i.activo, true) ORDER BY i.nombre",
            (empresa_id, sucursal_id, sucursal_id, sucursal_id, hoy, hoy, hoy, empresa_id)).fetchall()
        donde = self._por_ubicacion(empresa_id, sucursal_id)
        return [{"insumo_id": i, "nombre": n, "unidad": u, "saldo": s, "sin_lote": sl, "en_cuarentena": q,
                 "proximo_vencimiento": pv, "vencido_con_saldo": v, "no_apto": na, "ubicaciones": donde(i)}
                for i, n, u, s, sl, q, pv, v, na in filas]

    def _por_ubicacion(self, empresa_id: str, sucursal_id: str):
        """Función insumo -> [{ubicacion_id, nombre, tipo, saldo, disponible}], la bodega primero (INV §2)."""
        lugares = self.c.execute("SELECT id, nombre, tipo FROM ubicaciones WHERE empresa_id = %s AND sucursal_id = %s AND activa "
                                 "ORDER BY tipo, NOT principal, nombre", (empresa_id, sucursal_id)).fetchall()
        saldos = {(i, u): q for i, u, q in self.c.execute(
            "SELECT insumo_id, ubicacion_id, sum(cantidad) FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s GROUP BY 1, 2",
            (empresa_id, sucursal_id)).fetchall()}
        no_apto = {(i, u): q for i, u, q in self.c.execute(
            "SELECT x.insumo_id, x.ubicacion_id, sum(x.q) FROM (SELECT l.insumo_id, k.ubicacion_id, sum(k.cantidad) AS q FROM lotes l "
            "JOIN movimientos_kardex k ON k.empresa_id = l.empresa_id AND k.lote_id = l.id WHERE l.empresa_id = %s AND l.sucursal_id = %s "
            f"AND (l.fecha_limite < %s OR {lotes.ESTADO_LOTE} <> 'disponible') GROUP BY l.empresa_id, l.id, l.insumo_id, k.ubicacion_id) x "
            "WHERE x.q > 0 GROUP BY 1, 2", (empresa_id, sucursal_id, lotes.hoy())).fetchall()}
        cero = Decimal(0)
        return lambda insumo: [{"ubicacion_id": u, "nombre": n, "tipo": t, "saldo": saldos.get((insumo, u), cero),
                                "disponible": saldos.get((insumo, u), cero) - no_apto.get((insumo, u), cero)} for u, n, t in lugares]

    def ordenes_abiertas(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Órdenes de la sucursal que aún esperan aprobación o mercadería, con lo pendiente por línea."""
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT o.id, o.estado, o.proveedor_id, p.razon_social, o.creado_en FROM ordenes_compra o "
            "JOIN proveedores p ON p.empresa_id = o.empresa_id AND p.id = o.proveedor_id "
            "WHERE o.empresa_id = %s AND o.sucursal_id = %s AND o.estado IN ('borrador', 'aprobada', 'parcial') "
            "ORDER BY o.creado_en", (empresa_id, sucursal_id)).fetchall()
        return [{"orden_id": i, "estado": e, "proveedor_id": pid, "proveedor": pn, "creada_en": c,
                 "lineas": self.pendientes_orden(actor, empresa_id, i)} for i, e, pid, pn, c in filas]

    def lotes_en_cuarentena(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT l.id, l.insumo_id, l.unidades_compra * l.factor_conversion, l.fecha_recepcion, "
            "(SELECT e.motivo FROM lote_eventos e WHERE e.empresa_id = l.empresa_id AND e.lote_id = l.id ORDER BY e.id DESC LIMIT 1) "
            f"FROM lotes l WHERE l.empresa_id = %s AND l.sucursal_id = %s AND {lotes.ESTADO_LOTE} = 'cuarentena' "
            "ORDER BY l.fecha_recepcion, l.id", (empresa_id, sucursal_id)).fetchall()
        return [{"lote_id": i, "insumo_id": ins, "cantidad": q, "fecha_recepcion": f, "motivo": m} for i, ins, q, f, m in filas]

    def conteos_pendientes(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT c.id, c.insumo_id, c.cantidad_fisica, c.saldo_sistema, c.causa, c.registrado_por, c.creado_en, ub.nombre "
            "FROM conteos_inventario c JOIN ubicaciones ub ON ub.empresa_id = c.empresa_id AND ub.sucursal_id = c.sucursal_id "
            "AND ub.id = c.ubicacion_id WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.cantidad_fisica <> c.saldo_sistema "
            "AND NOT EXISTS (SELECT 1 FROM ajustes_inventario a WHERE a.empresa_id = c.empresa_id AND a.conteo_id = c.id) "
            "ORDER BY c.creado_en", (empresa_id, sucursal_id)).fetchall()
        return [{"conteo_id": i, "insumo_id": ins, "contado": f, "sistema": s, "diferencia": f - s, "causa": ca,
                 "contado_por": u, "creado_en": cr, "ubicacion": ub} for i, ins, f, s, ca, u, cr, ub in filas]
