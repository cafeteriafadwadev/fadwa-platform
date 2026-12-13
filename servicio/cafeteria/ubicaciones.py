"""Inventario por ubicación: bodega y cocina, traslados, bajas y reportes (INV, ADR-0015).

Cada ubicación tiene su propio saldo y el consolidado es la suma. Un traslado son dos movimientos enlazados
del mismo lote; no cambia el total ni descuenta consumo (eso lo hace la venta, en la cocina). No se traslada
más de lo disponible, salvo corrección autorizada por Administración. Nada se borra: un traslado mal anotado
se anula con el traslado contrario. Un costo desconocido queda NULL, nunca cero.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .abastecimiento import Abastecimiento, _dec
from .operacion import TransicionInvalida

MINIMO = Decimal("0.000001")
MIN_MOTIVO = 10
# Agrupación de las causas del kardex para los reportes (INV §9).
TIPOS = {
    "ingresos": ("inventario_inicial", "recepcion", "liberacion_cuarentena"),
    "traslados": ("traslado",),
    "consumos": ("venta", "entrega_virtual", "guia_emitida"),
    "mermas": ("merma",),
    "ajustes": ("ajuste", "reclamo", "correccion"),
}


def _cifra(v) -> str:
    return format(Decimal(v).normalize(), "f").replace(".", ",")


class Inventario(Abastecimiento):
    # ------------------------------------------------------------------ consulta
    def _contenidos(self, empresa_id: str, sucursal_id: str) -> dict[str, Decimal]:
        """Cuánto trae un envase de cada insumo: lo configurado para pedirlo o, si no, lo de su última recepción."""
        return dict(self.c.execute(
            "SELECT i.id, COALESCE(r.factor_compra, (SELECT l.factor_conversion FROM lotes l WHERE l.empresa_id = i.empresa_id "
            " AND l.sucursal_id = %s AND l.insumo_id = i.id ORDER BY l.creado_en DESC LIMIT 1), 1) FROM insumos i "
            "LEFT JOIN cafeteria_reposicion r ON r.empresa_id = i.empresa_id AND r.sucursal_id = %s AND r.insumo_id = i.id "
            "WHERE i.empresa_id = %s", (sucursal_id, sucursal_id, empresa_id)).fetchall())

    def inventario(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        """Por producto: saldo en cada ubicación, total, último precio, valor, recepción y vencimiento."""
        actor.exigir("ver", empresa_id, sucursal_id)
        lugares = self.c.execute("SELECT id, nombre, tipo, principal FROM ubicaciones WHERE empresa_id = %s AND sucursal_id = %s AND activa "
                                 "ORDER BY tipo, NOT principal, nombre", (empresa_id, sucursal_id)).fetchall()
        contenidos = self._contenidos(empresa_id, sucursal_id)
        extra = {i: (g, r) for i, g, r in self.c.execute(
            "SELECT i.id, i.se_guarda_en_bodega, (SELECT max(l.fecha_recepcion) FROM lotes l WHERE l.empresa_id = i.empresa_id "
            "AND l.sucursal_id = %s AND l.insumo_id = i.id) FROM insumos i WHERE i.empresa_id = %s", (sucursal_id, empresa_id)).fetchall()}
        minimos = {r["insumo_id"]: r for r in self.reposicion(actor, empresa_id, sucursal_id)}
        productos, totales, sin_precio = [], {u: Decimal(0) for u, *_ in lugares}, 0
        for e in self.existencias(actor, empresa_id, sucursal_id):
            costo = lotes.costo_vigente(self.c, empresa_id, e["insumo_id"])
            for u in e["ubicaciones"]:
                u["valor_clp"] = None if costo is None else u["saldo"] * costo
                totales[u["ubicacion_id"]] += u["valor_clp"] or 0
            sin_precio += costo is None and e["saldo"] != 0
            guarda, recibido = extra[e["insumo_id"]]
            r = minimos.get(e["insumo_id"])
            productos.append({**e, "precio_clp": costo, "valor_clp": None if costo is None else e["saldo"] * costo,
                              "guardado": guarda, "ultima_recepcion": recibido, "contenido_envase": contenidos[e["insumo_id"]],
                              "minimo": r and r["minimo"], "minimo_operativa": r and r["minimo_operativa"]})
        return {"ubicaciones": [{"ubicacion_id": i, "nombre": n, "tipo": t, "principal": p} for i, n, t, p in lugares],
                "productos": productos,
                "valor": {"por_ubicacion": totales, "total_clp": sum(totales.values(), Decimal(0)), "sin_precio": sin_precio}}

    def movimientos(self, actor: Actor, empresa_id: str, sucursal_id: str, desde: date, hasta: date, *, ubicacion_id: str | None = None,
                    insumo_id: str | None = None, tipo: str | None = None, limite: int = 5000) -> list[dict]:
        """Historial con el saldo de la ubicación después de cada movimiento: permite reconstruir cualquier saldo."""
        actor.exigir("ver", empresa_id, sucursal_id)
        if tipo and tipo not in TIPOS:
            raise TransicionInvalida("tipo de movimiento desconocido")
        if hasta < desde:
            raise TransicionInvalida("la fecha final es anterior a la inicial")
        filas = self.c.execute(
            "WITH m AS (SELECT k.*, sum(k.cantidad) OVER (PARTITION BY k.insumo_id, k.ubicacion_id ORDER BY k.id) AS saldo "
            "  FROM movimientos_kardex k WHERE k.empresa_id = %(e)s AND k.sucursal_id = %(s)s) "
            "SELECT m.id, m.creado_en, m.causa, m.insumo_id, i.nombre, i.unidad, m.ubicacion_id, ub.nombre, m.cantidad, m.saldo, "
            " m.costo_unitario_clp, u.nombre, m.lote_id, m.traslado_id, uo.nombre, ud.nombre, "
            " COALESCE(t.nota, b.motivo, a.motivo, CASE WHEN m.causa = 'merma' THEN s.referencia END, "
            "   CASE WHEN m.causa = 'recepcion' THEN concat_ws(' · ', p.razon_social, r.guia_o_documento) END), "
            " t.excepcional, t.anula_a, EXISTS (SELECT 1 FROM traslados_inventario x WHERE x.empresa_id = t.empresa_id AND x.anula_a = t.id) "
            "FROM m JOIN insumos i ON i.empresa_id = m.empresa_id AND i.id = m.insumo_id "
            "JOIN ubicaciones ub ON ub.empresa_id = m.empresa_id AND ub.sucursal_id = m.sucursal_id AND ub.id = m.ubicacion_id "
            "LEFT JOIN usuarios u ON u.id = m.actor "
            "LEFT JOIN traslados_inventario t ON t.empresa_id = m.empresa_id AND t.id = m.traslado_id "
            "LEFT JOIN ubicaciones uo ON uo.empresa_id = t.empresa_id AND uo.sucursal_id = t.sucursal_id AND uo.id = t.origen_id "
            "LEFT JOIN ubicaciones ud ON ud.empresa_id = t.empresa_id AND ud.sucursal_id = t.sucursal_id AND ud.id = t.destino_id "
            "LEFT JOIN bajas_inventario b ON b.empresa_id = m.empresa_id AND b.id = m.baja_id "
            "LEFT JOIN ajustes_inventario a ON a.empresa_id = m.empresa_id AND a.id = m.ajuste_id "
            "LEFT JOIN salidas_inventario s ON s.empresa_id = m.empresa_id AND s.id = m.salida_id "
            "LEFT JOIN recepciones r ON r.empresa_id = m.empresa_id AND r.id = m.recepcion_id "
            "LEFT JOIN proveedores p ON p.empresa_id = r.empresa_id AND p.id = r.proveedor_id "
            "WHERE m.causa <> 'regularizacion' AND m.creado_en >= %(desde)s AND m.creado_en < %(hasta)s "
            "AND (%(u)s::text IS NULL OR m.ubicacion_id = %(u)s) AND (%(i)s::text IS NULL OR m.insumo_id = %(i)s) "
            "AND (%(causas)s::text[] IS NULL OR m.causa = ANY(%(causas)s)) ORDER BY m.id DESC LIMIT %(limite)s",
            {"e": empresa_id, "s": sucursal_id, "u": ubicacion_id or None, "i": insumo_id or None, "limite": limite,
             "causas": list(TIPOS[tipo]) if tipo else None, "desde": datetime.combine(desde, time.min, lotes.ZONA),
             "hasta": datetime.combine(hasta + timedelta(days=1), time.min, lotes.ZONA)}).fetchall()
        campos = ("id", "creado_en", "causa", "insumo_id", "nombre", "unidad", "ubicacion_id", "ubicacion", "cantidad", "saldo",
                  "costo_unitario_clp", "usuario", "lote_id", "traslado_id", "origen", "destino", "motivo", "excepcional", "anula_a",
                  "anulado")
        return [dict(zip(campos, f)) for f in filas]

    # ------------------------------------------------------------------ traslados (INV §4)
    def _insumo(self, empresa_id: str, insumo_id: str) -> tuple[str, str]:
        fila = self.c.execute("SELECT nombre, unidad FROM insumos WHERE empresa_id = %s AND id = %s", (empresa_id, insumo_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila

    def _mover(self, empresa_id, sucursal_id, insumo_id, traslado_id, lote_id, costo, cantidad, origen, destino, actor) -> None:
        for lugar, q in ((origen, -cantidad), (destino, cantidad)):
            self.c.execute(
                "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, causa, traslado_id, lote_id, "
                "sin_lote, costo_unitario_clp, actor) VALUES (%s, %s, %s, %s, %s, 'traslado', %s, %s, %s, %s, %s)",
                (empresa_id, sucursal_id, insumo_id, lugar, q, traslado_id, lote_id, lote_id is None, costo, actor.usuario_id))

    def trasladar(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str, cantidad, *, origen_id: str | None = None,
                  destino_id: str | None = None, en_envases: bool = False, nota: str | None = None, excepcional: bool = False,
                  clave: str | None = None) -> dict:
        """Mueve de una ubicación a otra (por defecto, de la bodega a la cocina), lo primero en vencer primero."""
        actor.exigir("trasladar_inventario", empresa_id, sucursal_id)
        pedido = _dec(cantidad, "cantidad", MINIMO)
        nota = (nota or "").strip() or None
        with self.c.transaction():
            origen = lotes.ubicacion_valida(self.c, empresa_id, sucursal_id, origen_id, "almacen")
            destino = lotes.ubicacion_valida(self.c, empresa_id, sucursal_id, destino_id, "operativa")
            if origen == destino:
                raise TransicionInvalida("el origen y el destino son el mismo")
            tipos = dict(self.c.execute("SELECT id, tipo FROM ubicaciones WHERE empresa_id = %s AND sucursal_id = %s",
                                        (empresa_id, sucursal_id)).fetchall())
            if excepcional or (tipos[origen], tipos[destino]) != ("almacen", "operativa"):
                actor.exigir("corregir_traslado", empresa_id, sucursal_id)  # lo demás es una corrección
            if excepcional and len(nota or "") < MIN_MOTIVO:
                raise TransicionInvalida(f"la corrección exige un motivo de al menos {MIN_MOTIVO} letras")
            nombre, unidad = self._insumo(empresa_id, insumo_id)

            def operacion():
                lotes.bloquear(self.c, empresa_id, sucursal_id, insumo_id)
                total = pedido * self._contenidos(empresa_id, sucursal_id)[insumo_id] if en_envases else pedido
                hay = max(lotes.disponible_en(self.c, empresa_id, sucursal_id, insumo_id, origen), Decimal(0))
                if total > hay and not excepcional:
                    raise TransicionInvalida(f"no hay tanto {nombre}: quedan {_cifra(hay)} {unidad} disponibles para trasladar")
                traslado_id = lotes.nuevo_id("TRA")
                self.c.execute(
                    "INSERT INTO traslados_inventario (empresa_id, id, sucursal_id, insumo_id, origen_id, destino_id, cantidad, excepcional, "
                    "nota, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, traslado_id, sucursal_id, insumo_id, origen, destino, total, excepcional, nota, actor.usuario_id))
                falta = total
                for lote_id, costo, saldo in lotes.con_saldo(self.c, empresa_id, sucursal_id, insumo_id, origen):
                    if falta <= 0:
                        break
                    toma = min(saldo, falta)
                    self._mover(empresa_id, sucursal_id, insumo_id, traslado_id, lote_id, costo, toma, origen, destino, actor)
                    falta -= toma
                if falta > 0:
                    self._mover(empresa_id, sucursal_id, insumo_id, traslado_id, None, lotes.costo_vigente(self.c, empresa_id, insumo_id),
                                falta, origen, destino, actor)
                lotes.regularizar(self.c, empresa_id, sucursal_id, insumo_id, destino, actor.usuario_id)
                self._auditar(actor, empresa_id, sucursal_id, "trasladar_inventario", "traslado", traslado_id, nota or "",
                              datos={"insumo": insumo_id, "cantidad": str(total), "origen": origen, "destino": destino,
                                     "excepcional": excepcional, "disponible": str(hay)})
                return {"traslado_id": traslado_id, "cantidad": str(total),
                        "queda_en_origen": str(lotes.disponible_en(self.c, empresa_id, sucursal_id, insumo_id, origen)),
                        "hay_en_destino": str(lotes.disponible_en(self.c, empresa_id, sucursal_id, insumo_id, destino))}

            return self._ejecutar(empresa_id, clave, "trasladar_inventario",
                                  {"sucursal": sucursal_id, "insumo": insumo_id, "cantidad": str(pedido), "envases": en_envases,
                                   "origen": origen, "destino": destino, "nota": nota, "excepcional": excepcional}, operacion)

    def anular_traslado(self, actor: Actor, empresa_id: str, traslado_id: str, motivo: str) -> dict:
        """Devuelve lo trasladado con el movimiento contrario; ambos quedan en el historial."""
        motivo = (motivo or "").strip()
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, insumo_id, origen_id, destino_id, cantidad, anula_a FROM traslados_inventario "
                                  "WHERE empresa_id = %s AND id = %s", (empresa_id, traslado_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, insumo_id, origen, destino, cantidad, anula_a = fila
            actor.exigir("corregir_traslado", empresa_id, sucursal_id)
            if len(motivo) < MIN_MOTIVO:
                raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
            lotes.bloquear(self.c, empresa_id, sucursal_id, insumo_id)
            if anula_a or self.c.execute("SELECT 1 FROM traslados_inventario WHERE empresa_id = %s AND anula_a = %s",
                                         (empresa_id, traslado_id)).fetchone():
                raise TransicionInvalida("ese traslado ya fue anulado")
            partes = self.c.execute("SELECT lote_id, costo_unitario_clp, cantidad FROM movimientos_kardex WHERE empresa_id = %s "
                                    "AND traslado_id = %s AND cantidad > 0", (empresa_id, traslado_id)).fetchall()
            for lote_id, _, q in partes:
                if lote_id is None:
                    continue
                (saldo,) = self.c.execute("SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND lote_id = %s "
                                          "AND ubicacion_id = %s", (empresa_id, lote_id, destino)).fetchone()
                if saldo < q:
                    raise TransicionInvalida("parte de lo trasladado ya se usó: corrígelo con un conteo")
            nuevo = lotes.nuevo_id("TRA")
            if not self.c.execute(
                    "INSERT INTO traslados_inventario (empresa_id, id, sucursal_id, insumo_id, origen_id, destino_id, cantidad, nota, anula_a, "
                    "actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT ON CONSTRAINT traslado_anulado_una_vez DO NOTHING "
                    "RETURNING id", (empresa_id, nuevo, sucursal_id, insumo_id, destino, origen, cantidad, motivo, traslado_id,
                                     actor.usuario_id)).fetchone():
                raise TransicionInvalida("ese traslado ya fue anulado")
            for lote_id, costo, q in partes:
                self._mover(empresa_id, sucursal_id, insumo_id, nuevo, lote_id, costo, q, destino, origen, actor)
            self._auditar(actor, empresa_id, sucursal_id, "anular_traslado", "traslado", traslado_id, motivo, datos={"anulado_con": nuevo})
        return {"traslado_id": nuevo, "anula_a": traslado_id}

    # ------------------------------------------------------------------ bajas (INV §5)
    def dar_de_baja(self, actor: Actor, empresa_id: str, sucursal_id: str, ubicacion_id: str, insumo_id: str, cantidad, tipo: str,
                    motivo: str, *, clave: str | None = None) -> dict:
        """Insumo vencido o dañado que se descarta: sale de la ubicación donde estaba, como merma y no como venta."""
        actor.exigir("dar_de_baja", empresa_id, sucursal_id)
        total = _dec(cantidad, "cantidad", MINIMO)
        motivo = (motivo or "").strip()
        if tipo not in ("vencido", "danado"):
            raise TransicionInvalida("tipo: vencido o dañado")
        if not motivo:
            raise TransicionInvalida("escribe qué pasó")
        with self.c.transaction():
            donde = lotes.ubicacion_valida(self.c, empresa_id, sucursal_id, ubicacion_id or "-")
            nombre, unidad = self._insumo(empresa_id, insumo_id)

            def operacion():
                lotes.bloquear(self.c, empresa_id, sucursal_id, insumo_id)
                if tipo == "vencido":
                    hay = sum((s for _, _, s in lotes.con_saldo(self.c, empresa_id, sucursal_id, insumo_id, donde, aptos=False)), Decimal(0))
                else:
                    hay = max(lotes.disponible_en(self.c, empresa_id, sucursal_id, insumo_id, donde), Decimal(0))
                if total > hay:
                    raise TransicionInvalida(f"no hay tanto {nombre} {'vencido' if tipo == 'vencido' else 'disponible'}: "
                                             f"quedan {_cifra(hay)} {unidad}. Si falta, regístralo como conteo")
                baja_id = lotes.nuevo_id("BAJ")
                self.c.execute("INSERT INTO bajas_inventario (empresa_id, id, sucursal_id, ubicacion_id, insumo_id, cantidad, tipo, motivo, actor) "
                               "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                               (empresa_id, baja_id, sucursal_id, donde, insumo_id, total, tipo, motivo, actor.usuario_id))
                lotes.consumir(self.c, empresa_id, sucursal_id, insumo_id, total, "merma", actor.usuario_id, baja_id=baja_id,
                               ubicacion_id=donde, aptos=tipo != "vencido")
                self._auditar(actor, empresa_id, sucursal_id, "dar_de_baja_insumo", "baja", baja_id, motivo,
                              datos={"insumo": insumo_id, "cantidad": str(total), "ubicacion": donde, "tipo": tipo})
                self._evento(empresa_id, "BajaInsumoRegistrada", baja_id, sucursal_id, {"insumo": insumo_id, "ubicacion": donde})
                return {"baja_id": baja_id, "cantidad": str(total)}

            return self._ejecutar(empresa_id, clave, "dar_de_baja_insumo",
                                  {"sucursal": sucursal_id, "ubicacion": donde, "insumo": insumo_id, "cantidad": str(total), "tipo": tipo,
                                   "motivo": motivo}, operacion)

    # ------------------------------------------------------------------ configuración e informe mensual
    def configurar_guardado(self, actor: Actor, empresa_id: str, insumo_id: str, guardado: bool) -> dict:
        """Dónde entra cada insumo al recibirlo si no se indica otra cosa (frutas, verduras y masas van a la cocina)."""
        actor.exigir("configurar_reposicion", empresa_id, None)
        with self.c.transaction():
            if not self.c.execute("UPDATE insumos SET se_guarda_en_bodega = %s WHERE empresa_id = %s AND id = %s RETURNING 1",
                                  (guardado, empresa_id, insumo_id)).fetchone():
                raise NoEncontrado("recurso no encontrado")
            self._auditar(actor, empresa_id, None, "configurar_bodega", "insumo", insumo_id, datos={"guardado": guardado})
        return {"insumo_id": insumo_id, "guardado": guardado}

    def diferencias(self, actor: Actor, empresa_id: str, sucursal_id: str, anio: int, mes: int) -> dict:
        """Informe mensual de diferencias físicas (INV §7)."""
        filas = [f for f in self.informe_ajustes(actor, empresa_id, sucursal_id, anio, mes) if f["diferencia"] != 0]
        valores = [f["valor_clp"] for f in filas if f["decision"] != "rechazado" and f["valor_clp"] is not None]
        return {"filas": filas, "total_clp": sum(valores, Decimal(0)),
                "sin_precio": sum(1 for f in filas if f["decision"] != "rechazado" and f["valor_clp"] is None),
                "pendientes": sum(1 for f in filas if f["decision"] is None)}
