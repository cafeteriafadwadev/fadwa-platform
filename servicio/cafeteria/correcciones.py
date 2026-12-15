"""Correcciones de supervisor (RF-071, D-02, CP-05.07, ADR-0016).

Solo un supervisor autorizado (rol `supervisor`, por sucursal o para toda la empresa) puede:
* rebajar el importe que la cafetería reconoce de una factura en la conciliación interna, y
* corregir la cantidad ya recibida conforme en una recepción.
Cada corrección guarda valor anterior y nuevo, motivo, usuario y fecha, y nada se edita: la de cantidad deja un
movimiento compensatorio vinculado en el kardex. El documento tributario no cambia (se gestiona con el
proveedor, RF-033) y lo que se debe al proveedor sigue saliendo de él. Un importe desconocido no se corrige.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from ..core.permisos import Actor, Denegado, NoEncontrado
from . import lotes
from .abastecimiento import CONFORME_RL, Abastecimiento, _dec
from .operacion import TransicionInvalida

MIN_MOTIVO = 10


def _motivo(motivo: str | None) -> str:
    motivo = (motivo or "").strip()
    if len(motivo) < MIN_MOTIVO:
        raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
    return motivo


class Correcciones(Abastecimiento):
    # ------------------------------------------------------------------ cantidad recibida
    def corregir_recepcion(self, actor: Actor, empresa_id: str, recepcion_id: str, linea: int, nueva, motivo: str, *,
                           clave: str | None = None) -> dict:
        """Cambia lo recibido conforme de una línea (en unidades de compra) con un movimiento compensatorio."""
        nueva = _dec(nueva, "cantidad")
        with self.c.transaction():
            fila = self.c.execute(
                f"SELECT r.sucursal_id, rl.insumo_id, {CONFORME_RL}, rl.lote_id, rl.ubicacion_id, l.factor_conversion, "
                "l.costo_unitario_clp FROM recepcion_lineas rl JOIN recepciones r ON r.empresa_id = rl.empresa_id AND r.id = rl.recepcion_id "
                "LEFT JOIN lotes l ON l.empresa_id = rl.empresa_id AND l.id = rl.lote_id "
                "WHERE rl.empresa_id = %s AND rl.recepcion_id = %s AND rl.linea = %s FOR UPDATE OF rl",
                (empresa_id, recepcion_id, linea)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, insumo_id, actual, lote_id, ubicacion, factor, costo = fila
            actor.exigir("corregir_recepcion", empresa_id, sucursal_id)
            motivo = _motivo(motivo)
            ubicacion = ubicacion or lotes.ubicacion_principal(self.c, empresa_id, sucursal_id)

            def operacion():
                lotes.bloquear(self.c, empresa_id, sucursal_id, insumo_id)
                (anterior,) = self.c.execute(
                    f"SELECT {CONFORME_RL} FROM recepcion_lineas rl WHERE rl.empresa_id = %s AND rl.recepcion_id = %s AND rl.linea = %s",
                    (empresa_id, recepcion_id, linea)).fetchone()
                if nueva == anterior:
                    raise TransicionInvalida("esa ya es la cantidad registrada")
                if lote_id is None:
                    raise TransicionInvalida("esa línea no dejó nada recibido conforme: registra lo que llegó como una recepción nueva")
                correccion_id = lotes.nuevo_id("COR")
                self.c.execute(
                    "INSERT INTO correcciones_recepcion (empresa_id, id, sucursal_id, recepcion_id, linea, insumo_id, anterior, nueva, "
                    "motivo, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, correccion_id, sucursal_id, recepcion_id, linea, insumo_id, anterior, nueva, motivo, actor.usuario_id))
                delta = (nueva - anterior) * factor
                if delta > 0:
                    self._compensar(empresa_id, sucursal_id, insumo_id, ubicacion, delta, lote_id, costo, correccion_id, actor)
                    lotes.regularizar(self.c, empresa_id, sucursal_id, insumo_id, ubicacion, actor.usuario_id)
                else:
                    self._quitar(empresa_id, sucursal_id, insumo_id, ubicacion, -delta, lote_id, costo, correccion_id, actor)
                    lotes._avisar_si_falta(self.c, empresa_id, sucursal_id, insumo_id, -delta, ubicacion)
                self._auditar(actor, empresa_id, sucursal_id, "corregir_recepcion", "recepcion", recepcion_id, motivo,
                              datos={"linea": linea, "insumo": insumo_id, "anterior": str(anterior), "nueva": str(nueva),
                                     "movimiento": str(delta), "correccion": correccion_id})
                return {"correccion_id": correccion_id, "recepcion_id": recepcion_id, "linea": linea, "insumo_id": insumo_id,
                        "anterior": str(anterior), "nueva": str(nueva), "movimiento": str(delta), "ubicacion_id": ubicacion}

            return self._ejecutar(empresa_id, clave, "corregir_recepcion",
                                  {"recepcion": recepcion_id, "linea": linea, "nueva": str(nueva), "motivo": motivo}, operacion)

    def _compensar(self, empresa_id, sucursal_id, insumo_id, ubicacion, cantidad, lote_id, costo, correccion_id, actor):
        self.c.execute(
            "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, causa, lote_id, sin_lote, "
            "correccion_id, costo_unitario_clp, actor) VALUES (%s, %s, %s, %s, %s, 'correccion', %s, %s, %s, %s, %s)",
            (empresa_id, sucursal_id, insumo_id, ubicacion, cantidad, lote_id, lote_id is None, correccion_id, costo, actor.usuario_id))

    def _quitar(self, empresa_id, sucursal_id, insumo_id, ubicacion, cantidad, lote_id, costo, correccion_id, actor):
        """Saca del mismo lote donde esté (primero donde se recibió). Si ya se usó, lo que falta queda sin lote en la
        ubicación de la recepción, como una venta sin saldo: nada se bloquea (RF-073 retirado) y el conteo lo aclara."""
        partes = self.c.execute(
            "SELECT ubicacion_id, sum(cantidad) FROM movimientos_kardex WHERE empresa_id = %s AND lote_id = %s "
            "GROUP BY ubicacion_id HAVING sum(cantidad) > 0 ORDER BY (ubicacion_id = %s) DESC, ubicacion_id",
            (empresa_id, lote_id, ubicacion)).fetchall()
        falta = cantidad
        for donde, saldo in partes:
            if falta <= 0:
                break
            toma = min(saldo, falta)
            self._compensar(empresa_id, sucursal_id, insumo_id, donde, -toma, lote_id, costo, correccion_id, actor)
            falta -= toma
        if falta > 0:
            self._compensar(empresa_id, sucursal_id, insumo_id, ubicacion, -falta, None, costo, correccion_id, actor)

    # ------------------------------------------------------------------ importe reconocido
    def _sucursales_factura(self, empresa_id: str, orden_id: str | None, proveedor_id: str) -> list[str]:
        """Dónde «pertenece» una factura: la sucursal de su orden o, sin orden, las que recibieron de ese proveedor."""
        if orden_id:
            return [s for (s,) in self.c.execute("SELECT sucursal_id FROM ordenes_compra WHERE empresa_id = %s AND id = %s",
                                                 (empresa_id, orden_id)).fetchall()]
        return [s for (s,) in self.c.execute("SELECT DISTINCT sucursal_id FROM recepciones WHERE empresa_id = %s AND proveedor_id = %s",
                                             (empresa_id, proveedor_id)).fetchall()]

    def _exigir_en_alguna(self, actor: Actor, accion: str, empresa_id: str, sucursales: list[str]) -> str | None:
        error = None
        for s in [*sucursales, None]:
            try:
                actor.exigir(accion, empresa_id, s)
                return s
            except (Denegado, NoEncontrado) as e:
                error = error or e
        raise error

    def corregir_importe(self, actor: Actor, empresa_id: str, factura_id: str, nuevo_clp, motivo: str, *,
                         clave: str | None = None) -> dict:
        """Rebaja el importe reconocido de la factura. Nunca lo sube; un total desconocido no se corrige."""
        try:
            nuevo = int(_dec(nuevo_clp, "importe"))
        except (TypeError, ValueError, ArithmeticError):
            raise TransicionInvalida("el importe debe ser un número de pesos") from None
        if Decimal(str(nuevo_clp)) != nuevo:
            raise TransicionInvalida("el importe va en pesos, sin decimales")
        with self.c.transaction():
            fila = self.c.execute("SELECT proveedor_id, orden_id, monto_total_clp, folio FROM facturas_compra "
                                  "WHERE empresa_id = %s AND id = %s FOR UPDATE", (empresa_id, factura_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            proveedor_id, orden_id, total, folio = fila
            sucursal_id = self._exigir_en_alguna(actor, "corregir_importe", empresa_id,
                                                 self._sucursales_factura(empresa_id, orden_id, proveedor_id))
            motivo = _motivo(motivo)

            def operacion():
                if total is None:
                    raise TransicionInvalida("la factura no tiene total: no se puede rebajar un importe desconocido")
                anterior = self._reconocido(empresa_id, factura_id, total)
                if nuevo >= anterior:
                    raise TransicionInvalida(f"solo se puede rebajar: hoy se reconocen ${anterior:,}".replace(",", "."))
                correccion_id = lotes.nuevo_id("CIM")
                self.c.execute("INSERT INTO correcciones_importe (empresa_id, id, factura_id, anterior_clp, nuevo_clp, motivo, actor) "
                               "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                               (empresa_id, correccion_id, factura_id, anterior, nuevo, motivo, actor.usuario_id))
                prov = self.c.execute("SELECT razon_social FROM proveedores WHERE empresa_id = %s AND id = %s",
                                      (empresa_id, proveedor_id)).fetchone()[0]
                monto = lambda v: f"${v:,}".replace(",", ".")  # noqa: E731
                # Gerencia (2026-12-13): el reclamo al proveedor se hace a mano; el sistema avisa la diferencia a contabilidad.
                lotes.notificar(self.c, empresa_id, sucursal_id, ("finanzas", "administracion"), "rebaja",
                                f"Factura rebajada: {prov} {folio}",
                                f"Se reconocen {monto(nuevo)} de {monto(total)} (diferencia {monto(total - nuevo)}). "
                                f"Motivo: {motivo}. Hay que pedir la nota de crédito al proveedor.")
                self._auditar(actor, empresa_id, sucursal_id, "corregir_importe", "factura", factura_id, motivo,
                              datos={"folio": folio, "documento": total, "anterior": anterior, "nuevo": nuevo,
                                     "correccion": correccion_id})
                return {"correccion_id": correccion_id, "factura_id": factura_id, "documento_clp": total, "anterior_clp": anterior,
                        "nuevo_clp": nuevo, "diferencia_clp": total - nuevo}

            return self._ejecutar(empresa_id, clave, "corregir_importe",
                                  {"factura": factura_id, "nuevo": nuevo, "motivo": motivo}, operacion)

    def _reconocido(self, empresa_id: str, factura_id: str, total: int) -> int:
        fila = self.c.execute("SELECT nuevo_clp FROM correcciones_importe WHERE empresa_id = %s AND factura_id = %s "
                              "ORDER BY creado_en DESC, id DESC LIMIT 1", (empresa_id, factura_id)).fetchone()
        return total if fila is None else fila[0]

    # ------------------------------------------------------------------ consultas
    def por_corregir(self, actor: Actor, empresa_id: str, sucursal_id: str, *, dias: int = 30) -> dict:
        """Lo recibido y las facturas recientes del local, con lo ya corregido, para elegir qué corregir."""
        actor.exigir("ver_correcciones", empresa_id, sucursal_id)
        desde = lotes.hoy() - timedelta(days=max(1, min(int(dias), 180)))
        recepciones = self.c.execute(
            f"SELECT r.id, r.fecha_recepcion, p.razon_social, r.guia_o_documento, rl.linea, rl.insumo_id, i.nombre, i.unidad, "
            f"rl.cantidad_conforme, {CONFORME_RL}, COALESCE(l.factor_conversion, 1), rl.lote_id IS NOT NULL "
            "FROM recepciones r JOIN recepcion_lineas rl ON rl.empresa_id = r.empresa_id AND rl.recepcion_id = r.id "
            "JOIN proveedores p ON p.empresa_id = r.empresa_id AND p.id = r.proveedor_id "
            "JOIN insumos i ON i.empresa_id = rl.empresa_id AND i.id = rl.insumo_id "
            "LEFT JOIN lotes l ON l.empresa_id = rl.empresa_id AND l.id = rl.lote_id "
            "WHERE r.empresa_id = %s AND r.sucursal_id = %s AND r.fecha_recepcion >= %s "
            "ORDER BY r.fecha_recepcion DESC, r.creado_en DESC, rl.linea LIMIT 300",
            (empresa_id, sucursal_id, desde)).fetchall()
        facturas = self.c.execute(
            "SELECT f.id, f.folio, f.tipo_dte, f.fecha_emision, p.razon_social, f.monto_total_clp, "
            "(SELECT c.nuevo_clp FROM correcciones_importe c WHERE c.empresa_id = f.empresa_id AND c.factura_id = f.id "
            " ORDER BY c.creado_en DESC, c.id DESC LIMIT 1) "
            "FROM facturas_compra f JOIN proveedores p ON p.empresa_id = f.empresa_id AND p.id = f.proveedor_id "
            "WHERE f.empresa_id = %s AND f.creado_en >= %s AND ("
            " f.orden_id IN (SELECT o.id FROM ordenes_compra o WHERE o.empresa_id = f.empresa_id AND o.sucursal_id = %s) OR "
            " (f.orden_id IS NULL AND f.proveedor_id IN (SELECT r.proveedor_id FROM recepciones r WHERE r.empresa_id = f.empresa_id "
            "  AND r.sucursal_id = %s))) ORDER BY f.creado_en DESC LIMIT 100",
            (empresa_id, datetime.combine(desde, time(), lotes.ZONA), sucursal_id, sucursal_id)).fetchall()
        return {
            "recepciones": [{"recepcion_id": rid, "fecha": fecha, "proveedor": prov, "documento": guia, "linea": n,
                             "insumo_id": ins, "nombre": nom, "unidad": uni, "original": orig, "actual": act,
                             "contenido_envase": factor, "corregible": con_lote}
                            for rid, fecha, prov, guia, n, ins, nom, uni, orig, act, factor, con_lote in recepciones],
            "facturas": [{"factura_id": fid, "folio": folio, "tipo_dte": tipo, "fecha_emision": fecha, "proveedor": prov,
                          "documento_clp": total, "reconocido_clp": total if nuevo is None or total is None else nuevo,
                          "diferencia_clp": None if total is None or nuevo is None else total - nuevo, "corregida": nuevo is not None}
                         for fid, folio, tipo, fecha, prov, total, nuevo in facturas],
        }

    def historial(self, actor: Actor, empresa_id: str, sucursal_id: str, desde: date, hasta: date) -> list[dict]:
        """Todas las correcciones del período, con valor anterior y nuevo, motivo, usuario y fecha (auditable)."""
        actor.exigir("ver_correcciones", empresa_id, sucursal_id)
        if hasta < desde or (hasta - desde).days > 366:
            raise TransicionInvalida("elige un período de hasta un año")
        inicio, fin = datetime.combine(desde, time(), lotes.ZONA), datetime.combine(hasta + timedelta(days=1), time(), lotes.ZONA)
        filas = self.c.execute(
            "SELECT 'cantidad', c.id, c.creado_en, COALESCE(u.nombre, c.actor), c.motivo, i.nombre, i.unidad, c.anterior, c.nueva, "
            " (SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = c.empresa_id AND k.correccion_id = c.id), "
            " c.recepcion_id, p.razon_social, NULL::text, NULL::bigint "
            "FROM correcciones_recepcion c JOIN insumos i ON i.empresa_id = c.empresa_id AND i.id = c.insumo_id "
            "LEFT JOIN usuarios u ON u.id = c.actor "
            "JOIN recepciones r ON r.empresa_id = c.empresa_id AND r.id = c.recepcion_id "
            "JOIN proveedores p ON p.empresa_id = r.empresa_id AND p.id = r.proveedor_id "
            "WHERE c.empresa_id = %(e)s AND c.sucursal_id = %(s)s AND c.creado_en >= %(i)s AND c.creado_en < %(f)s "
            "UNION ALL "
            "SELECT 'importe', c.id, c.creado_en, COALESCE(u.nombre, c.actor), c.motivo, NULL, NULL, c.anterior_clp, c.nuevo_clp, NULL, "
            " c.factura_id, p.razon_social, f.folio, f.monto_total_clp "
            "FROM correcciones_importe c JOIN facturas_compra f ON f.empresa_id = c.empresa_id AND f.id = c.factura_id "
            "LEFT JOIN usuarios u ON u.id = c.actor "
            "JOIN proveedores p ON p.empresa_id = f.empresa_id AND p.id = f.proveedor_id "
            "WHERE c.empresa_id = %(e)s AND c.creado_en >= %(i)s AND c.creado_en < %(f)s AND ("
            " f.orden_id IN (SELECT o.id FROM ordenes_compra o WHERE o.empresa_id = f.empresa_id AND o.sucursal_id = %(s)s) OR "
            " (f.orden_id IS NULL AND f.proveedor_id IN (SELECT r.proveedor_id FROM recepciones r WHERE r.empresa_id = f.empresa_id "
            "  AND r.sucursal_id = %(s)s))) "
            "ORDER BY 3 DESC LIMIT 5000",
            {"e": empresa_id, "s": sucursal_id, "i": inicio, "f": fin}).fetchall()
        return [{"tipo": tipo, "correccion_id": cid, "creado_en": cuando, "usuario": quien, "motivo": motivo, "nombre": nombre,
                 "unidad": unidad, "anterior": anterior, "nueva": nueva, "movimiento": mov, "referencia": ref, "proveedor": prov,
                 "folio": folio, "documento_clp": documento}
                for tipo, cid, cuando, quien, motivo, nombre, unidad, anterior, nueva, mov, ref, prov, folio, documento in filas]
