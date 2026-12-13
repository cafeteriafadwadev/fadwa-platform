"""Incremento 3 · cuentas por pagar y pagos a proveedores (RF-034, ADR-0013).

Se debe por una factura: total − notas de crédito − pagos aplicados y no anulados. Lo pagado que no se
aplica a una factura es un anticipo a favor. Todo es de solo inserción: un pago mal anotado se anula con
motivo. Un total desconocido deja la deuda desconocida (nunca cero). Aquí solo se registran pagos ya
hechos: no se transfiere dinero ni se mueve la caja.
"""
from __future__ import annotations

from datetime import date

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .caja import MIN_JUSTIFICACION, DatoInvalido, _iso, _monto, _pesos, _texto
from .operacion import Nucleo, TransicionInvalida

MEDIOS = ("transferencia", "cheque", "efectivo", "tarjeta")

_VIGENTE = ("NOT EXISTS (SELECT 1 FROM pagos_proveedor_anulaciones x WHERE x.empresa_id = a.empresa_id AND x.pago_id = a.pago_id)")
_PAGADO = ("(SELECT COALESCE(sum(a.monto_clp), 0) FROM pagos_proveedor_aplicaciones a WHERE a.empresa_id = f.empresa_id "
           f"AND a.factura_id = f.id AND {_VIGENTE})")
_ACREDITADO = ("(SELECT COALESCE(sum(n.monto_total_clp), 0) FROM notas_credito_compra n WHERE n.empresa_id = f.empresa_id "
               "AND n.factura_id = f.id)")


class CuentasPorPagar(Nucleo):
    # ------------------------------------------------------------------ lectura
    def _pagos(self, empresa_id: str, pago_id: str | None = None) -> list[dict]:
        filas = self.c.execute(
            "SELECT p.id, p.proveedor_id, pr.razon_social, p.fecha, p.medio, p.comprobante, p.monto_clp, p.nota, u.nombre, "
            "p.creado_en, x.motivo, "
            "(SELECT COALESCE(sum(a.monto_clp), 0) FROM pagos_proveedor_aplicaciones a WHERE a.empresa_id = p.empresa_id AND a.pago_id = p.id), "
            "(SELECT json_agg(json_build_object('factura_id', a.factura_id, 'folio', f.folio, 'monto_clp', a.monto_clp) ORDER BY a.id) "
            " FROM pagos_proveedor_aplicaciones a JOIN facturas_compra f ON f.empresa_id = a.empresa_id AND f.id = a.factura_id "
            " WHERE a.empresa_id = p.empresa_id AND a.pago_id = p.id) "
            "FROM pagos_proveedor p JOIN proveedores pr ON pr.empresa_id = p.empresa_id AND pr.id = p.proveedor_id "
            "LEFT JOIN usuarios u ON u.id = p.actor "
            "LEFT JOIN pagos_proveedor_anulaciones x ON x.empresa_id = p.empresa_id AND x.pago_id = p.id "
            "WHERE p.empresa_id = %s AND (%s::text IS NULL OR p.id = %s) ORDER BY p.fecha DESC, p.creado_en DESC",
            (empresa_id, pago_id, pago_id)).fetchall()
        return [{"pago_id": i, "proveedor_id": pid, "proveedor": razon, "fecha": _iso(f), "medio": m, "comprobante": cp,
                 "monto_clp": monto, "nota": nota, "registrado_por": u, "registrado_en": _iso(creado), "anulado": motivo is not None,
                 "motivo_anulacion": motivo, "aplicado_clp": 0 if motivo is not None else int(ap),
                 "anticipo_clp": 0 if motivo is not None else monto - int(ap), "aplicaciones": det or []}
                for i, pid, razon, f, m, cp, monto, nota, u, creado, motivo, ap, det in filas]

    def _facturas(self, empresa_id: str) -> list[dict]:
        hoy = lotes.hoy()
        filas = self.c.execute(
            "SELECT f.id, f.proveedor_id, p.razon_social, f.tipo_dte, f.folio, f.fecha_emision, f.fecha_vencimiento, f.monto_total_clp, "
            f"{_ACREDITADO}, {_PAGADO}, "
            "(SELECT count(*) FROM reclamos_compra r WHERE r.empresa_id = f.empresa_id AND r.factura_id = f.id AND r.estado = 'abierto'), "
            "(SELECT count(*) FROM diferencias_abastecimiento d WHERE d.empresa_id = f.empresa_id AND d.factura_id = f.id AND d.estado = 'abierta'), "
            "(SELECT c.nuevo_clp FROM correcciones_importe c WHERE c.empresa_id = f.empresa_id AND c.factura_id = f.id "
            "ORDER BY c.creado_en DESC, c.id DESC LIMIT 1) "
            "FROM facturas_compra f JOIN proveedores p ON p.empresa_id = f.empresa_id AND p.id = f.proveedor_id "
            "WHERE f.empresa_id = %s ORDER BY f.fecha_vencimiento NULLS LAST, f.fecha_emision NULLS LAST, f.creado_en",
            (empresa_id,)).fetchall()
        salida = []
        for i, pid, razon, tipo, folio, emision, vence, total, nc, pagado, reclamos, diferencias, reconocido in filas:
            saldo = None if total is None else total - int(nc) - int(pagado)
            # RF-071: lo rebajado por supervisión y todavía no cubierto por notas de crédito.
            por_reclamar = 0 if reconocido is None or total is None else max(total - int(nc) - reconocido, 0)
            alertas = ["rebajada"] if por_reclamar else []
            if saldo is None:
                estado = "sin_total"
                alertas.append("sin_total")
            elif saldo < 0:
                estado = "a_favor"  # se pagó y después llegó una nota de crédito
                alertas.append("a_favor")
            elif saldo == 0:
                estado = "pagada"
            else:
                estado = "vencida" if vence and vence < hoy else "parcial" if pagado else "pendiente"
            if saldo is None or saldo > 0:
                if vence is None:
                    alertas.append("sin_vencimiento")
                elif vence < hoy:
                    alertas.append("vencida")
                if reclamos:
                    alertas.append("con_reclamo")
                if diferencias:
                    alertas.append("con_diferencias")
            salida.append({"factura_id": i, "proveedor_id": pid, "proveedor": razon, "tipo_dte": tipo, "folio": folio,
                           "fecha_emision": _iso(emision), "fecha_vencimiento": _iso(vence), "monto_total_clp": total,
                           "notas_credito_clp": int(nc), "pagado_clp": int(pagado), "saldo_clp": saldo, "estado": estado,
                           "alertas": alertas, "reconocido_clp": total if reconocido is None else reconocido,
                           "por_reclamar_clp": por_reclamar})
        return salida

    def resumen(self, actor: Actor, empresa_id: str) -> dict:
        """Lo que se debe, con sus alertas, y los últimos pagos. Las facturas ya pagadas no se listan."""
        actor.exigir("ver_compras", empresa_id, None)
        with self.c.transaction():
            abiertas = [f for f in self._facturas(empresa_id) if f["estado"] != "pagada"]
            pagos = self._pagos(empresa_id)
        deben = [f for f in abiertas if f["saldo_clp"] is not None and f["saldo_clp"] > 0]
        return {
            "facturas": abiertas, "pagos": [p for n, p in enumerate(pagos) if n < 200 or p["anticipo_clp"] > 0],
            "totales": {"por_pagar_clp": sum(f["saldo_clp"] for f in deben),
                        "vencido_clp": sum(f["saldo_clp"] for f in deben if "vencida" in f["alertas"]),
                        "anticipos_clp": sum(p["anticipo_clp"] for p in pagos),
                        "a_favor_clp": -sum(f["saldo_clp"] for f in abiertas if f["estado"] == "a_favor"),
                        "facturas_sin_total": sum(f["estado"] == "sin_total" for f in abiertas)},
        }

    def movimientos(self, actor: Actor, empresa_id: str, desde: date, hasta: date) -> list[dict]:
        """Libro del período para contabilidad: facturas (cargo), notas de crédito y pagos (abono). Los pagos
        anulados y las facturas sin total se ven, marcados, y no suman."""
        actor.exigir("ver_compras", empresa_id, None)
        if desde > hasta:
            raise DatoInvalido("el período termina antes de empezar")
        filas = self.c.execute(
            "SELECT m.fecha, m.creado_en, p.rut, p.razon_social, m.tipo, m.documento, m.vence, m.cargo, m.abono, m.observacion FROM ("
            " SELECT f.proveedor_id, f.fecha_emision AS fecha, f.creado_en, 'Factura' AS tipo, f.folio AS documento, "
            "  f.fecha_vencimiento AS vence, f.monto_total_clp AS cargo, NULL::bigint AS abono, "
            "  CASE WHEN f.monto_total_clp IS NULL THEN 'SIN TOTAL' ELSE '' END AS observacion, 1 AS orden "
            " FROM facturas_compra f WHERE f.empresa_id = %s "
            " UNION ALL SELECT n.proveedor_id, n.fecha_emision, n.creado_en, 'Nota de crédito', n.folio, NULL, NULL, "
            "  n.monto_total_clp, 'Factura ' || f.folio, 2 FROM notas_credito_compra n JOIN facturas_compra f "
            "  ON f.empresa_id = n.empresa_id AND f.id = n.factura_id WHERE n.empresa_id = %s "
            " UNION ALL SELECT g.proveedor_id, g.fecha, g.creado_en, 'Pago ' || g.medio, g.comprobante, NULL, NULL, "
            "  CASE WHEN x.pago_id IS NULL THEN g.monto_clp ELSE 0 END, "
            "  CASE WHEN x.pago_id IS NOT NULL THEN 'ANULADO: ' || x.motivo ELSE COALESCE((SELECT 'Facturas ' || "
            "   string_agg(f.folio || ' ($' || a.monto_clp || ')', ', ' ORDER BY a.id) FROM pagos_proveedor_aplicaciones a "
            "   JOIN facturas_compra f ON f.empresa_id = a.empresa_id AND f.id = a.factura_id "
            "   WHERE a.empresa_id = g.empresa_id AND a.pago_id = g.id), 'Anticipo sin aplicar') END, 3 "
            "  FROM pagos_proveedor g LEFT JOIN pagos_proveedor_anulaciones x ON x.empresa_id = g.empresa_id AND x.pago_id = g.id "
            "  WHERE g.empresa_id = %s"
            ") m JOIN proveedores p ON p.empresa_id = %s AND p.id = m.proveedor_id "
            "ORDER BY p.razon_social, m.orden, m.documento", (empresa_id,) * 4).fetchall()
        # Sin fecha de emisión vale el día en que se registró, en hora de Chile.
        libro = [(f or creado.astimezone(lotes.ZONA).date(), *resto) for f, creado, *resto in filas]
        libro = sorted((f for f in libro if desde <= f[0] <= hasta), key=lambda f: (f[2], f[0]))
        return [dict(zip(("fecha", "rut", "proveedor", "tipo", "documento", "vence", "cargo_clp", "abono_clp", "observacion"), f))
                for f in libro]

    # ------------------------------------------------------------------ escritura
    def _aplicar(self, actor: Actor, empresa_id: str, proveedor_id: str, pago_id: str, aplicaciones: list[tuple[str, int]]) -> None:
        for factura_id, monto in aplicaciones:
            # La factura se bloquea en su propia consulta: los subtotales se leen después, ya con el bloqueo
            # (una nota de crédito simultánea toma el mismo bloqueo).
            if not self.c.execute("SELECT 1 FROM facturas_compra WHERE empresa_id = %s AND id = %s AND proveedor_id = %s FOR UPDATE",
                                  (empresa_id, factura_id, proveedor_id)).fetchone():
                raise NoEncontrado("recurso no encontrado")
            folio, total, nc, pagado = self.c.execute(
                f"SELECT f.folio, f.monto_total_clp, {_ACREDITADO}, {_PAGADO} FROM facturas_compra f "
                "WHERE f.empresa_id = %s AND f.id = %s", (empresa_id, factura_id)).fetchone()
            if total is None:
                raise TransicionInvalida(f"la factura {folio} no tiene total: complétalo antes de pagarla")
            saldo = total - int(nc) - int(pagado)
            if monto > saldo:
                raise TransicionInvalida(f"de la factura {folio} se deben {_pesos(max(saldo, 0))} y se aplican {_pesos(monto)}")
            self.c.execute("INSERT INTO pagos_proveedor_aplicaciones (empresa_id, pago_id, factura_id, monto_clp, actor) "
                           "VALUES (%s, %s, %s, %s, %s)", (empresa_id, pago_id, factura_id, monto, actor.usuario_id))

    @staticmethod
    def _limpias(aplicaciones) -> list[tuple[str, int]]:
        montos: dict[str, int] = {}
        for a in aplicaciones or []:
            fid = a.get("factura_id") if isinstance(a, dict) else None
            if not fid or fid in montos:
                raise DatoInvalido("cada factura va una sola vez en el pago")
            montos[fid] = _monto(a.get("monto_clp"), "el monto aplicado")
        return sorted(montos.items())  # orden fijo: dos pagos cruzados no se traban

    def _bloquear_proveedor(self, empresa_id: str, proveedor_id: str) -> None:
        if not self.c.execute("SELECT 1 FROM proveedores WHERE empresa_id = %s AND id = %s FOR UPDATE",
                              (empresa_id, proveedor_id)).fetchone():
            raise NoEncontrado("recurso no encontrado")

    def registrar_pago(self, actor: Actor, empresa_id: str, proveedor_id: str, *, fecha: date, medio: str, comprobante: str,
                       monto_clp: int, aplicaciones: list[dict] | None = None, nota: str | None = None,
                       clave: str | None = None) -> dict:
        """Pago ya hecho a un proveedor. Lo que no se aplica a facturas queda como anticipo."""
        actor.exigir("pagar_proveedores", empresa_id, None)
        if fecha > lotes.hoy():
            raise DatoInvalido("la fecha del pago no puede ser futura")
        if medio not in MEDIOS:
            raise DatoInvalido("medio de pago desconocido")
        comprobante = _texto(comprobante, "el comprobante", 80, requerido=True, minimo=3)
        nota = _texto(nota, "la nota", 500)
        monto = _monto(monto_clp, "el monto")
        limpias = self._limpias(aplicaciones)
        if sum(m for _, m in limpias) > monto:
            raise DatoInvalido("lo aplicado a las facturas supera el monto del pago")

        def operacion():
            self._bloquear_proveedor(empresa_id, proveedor_id)
            if self.c.execute("SELECT 1 FROM pagos_proveedor a WHERE a.empresa_id = %s AND a.proveedor_id = %s AND a.medio = %s "
                              "AND lower(a.comprobante) = lower(%s) AND NOT EXISTS (SELECT 1 FROM pagos_proveedor_anulaciones x "
                              "WHERE x.empresa_id = a.empresa_id AND x.pago_id = a.id)",
                              (empresa_id, proveedor_id, medio, comprobante)).fetchone():
                raise TransicionInvalida("ese comprobante ya está registrado para este proveedor")
            pago_id = lotes.nuevo_id("PAG")
            self.c.execute("INSERT INTO pagos_proveedor (empresa_id, id, proveedor_id, fecha, medio, comprobante, monto_clp, nota, actor) "
                           "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                           (empresa_id, pago_id, proveedor_id, fecha, medio, comprobante, monto, nota, actor.usuario_id))
            self._aplicar(actor, empresa_id, proveedor_id, pago_id, limpias)
            self._auditar(actor, empresa_id, None, "registrar_pago_proveedor", "pago_proveedor", pago_id, nota or "",
                          datos={"proveedor": proveedor_id, "medio": medio, "comprobante": comprobante, "monto_clp": monto,
                                 "aplicaciones": limpias})
            self._evento(empresa_id, "PagoProveedorRegistrado", pago_id, pago_id,
                         {"proveedor_id": proveedor_id, "fecha": fecha.isoformat(), "medio": medio, "comprobante": comprobante,
                          "monto_clp": monto, "aplicaciones": limpias})
            return self._pagos(empresa_id, pago_id)[0]

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_pago_proveedor",
                                  {"proveedor": proveedor_id, "fecha": fecha.isoformat(), "medio": medio, "comprobante": comprobante,
                                   "monto": monto, "aplicaciones": limpias, "nota": nota}, operacion)

    def _pago_vigente(self, empresa_id: str, pago_id: str) -> dict:
        fila = self.c.execute("SELECT proveedor_id FROM pagos_proveedor WHERE empresa_id = %s AND id = %s",
                              (empresa_id, pago_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        self._bloquear_proveedor(empresa_id, fila[0])
        pago = self._pagos(empresa_id, pago_id)[0]
        if pago["anulado"]:
            raise TransicionInvalida("ese pago está anulado")
        return pago

    def aplicar_anticipo(self, actor: Actor, empresa_id: str, pago_id: str, aplicaciones: list[dict], *,
                         clave: str | None = None) -> dict:
        """Usa lo que quedó a favor de un pago para cubrir facturas del mismo proveedor."""
        actor.exigir("pagar_proveedores", empresa_id, None)
        limpias = self._limpias(aplicaciones)
        if not limpias:
            raise DatoInvalido("indica a qué factura se aplica")
        total = sum(m for _, m in limpias)

        def operacion():
            pago = self._pago_vigente(empresa_id, pago_id)
            if total > pago["anticipo_clp"]:
                raise TransicionInvalida(f"el anticipo disponible es {_pesos(pago['anticipo_clp'])}")
            self._aplicar(actor, empresa_id, pago["proveedor_id"], pago_id, limpias)
            self._auditar(actor, empresa_id, None, "aplicar_anticipo", "pago_proveedor", pago_id, datos={"aplicaciones": limpias})
            return self._pagos(empresa_id, pago_id)[0]

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "aplicar_anticipo", {"pago": pago_id, "aplicaciones": limpias}, operacion)

    def anular_pago(self, actor: Actor, empresa_id: str, pago_id: str, motivo: str) -> dict:
        """Deja sin efecto un pago mal anotado: lo que cubría vuelve a deberse. No devuelve dinero."""
        actor.exigir("pagar_proveedores", empresa_id, None)
        motivo = _texto(motivo, "el motivo", 500, requerido=True, minimo=MIN_JUSTIFICACION)
        with self.c.transaction():
            self._pago_vigente(empresa_id, pago_id)
            self.c.execute("INSERT INTO pagos_proveedor_anulaciones (empresa_id, pago_id, motivo, actor) VALUES (%s, %s, %s, %s)",
                           (empresa_id, pago_id, motivo, actor.usuario_id))
            self._auditar(actor, empresa_id, None, "anular_pago_proveedor", "pago_proveedor", pago_id, motivo)
            self._evento(empresa_id, "PagoProveedorAnulado", pago_id, pago_id, {"motivo": motivo})
            return self._pagos(empresa_id, pago_id)[0]

    def completar_factura(self, actor: Actor, empresa_id: str, factura_id: str, *, fecha_vencimiento: date | None = None,
                          monto_total_clp: int | None = None) -> dict:
        """Fija el vencimiento de una factura o el total que faltaba. Un total ya conocido no cambia."""
        actor.exigir("pagar_proveedores", empresa_id, None)
        if fecha_vencimiento is None and monto_total_clp is None:
            raise DatoInvalido("indica el vencimiento o el total")
        total = None if monto_total_clp is None else _monto(monto_total_clp, "el total")
        with self.c.transaction():
            fila = self.c.execute("SELECT monto_total_clp, fecha_vencimiento FROM facturas_compra WHERE empresa_id = %s AND id = %s FOR UPDATE",
                                  (empresa_id, factura_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            if total is not None:
                if fila[0] is not None:
                    raise TransicionInvalida("la factura ya tiene total")
                (nc,) = self.c.execute("SELECT COALESCE(sum(monto_total_clp), 0) FROM notas_credito_compra WHERE empresa_id = %s "
                                       "AND factura_id = %s", (empresa_id, factura_id)).fetchone()
                if int(nc) > total:
                    raise TransicionInvalida(f"las notas de crédito de esa factura suman {_pesos(int(nc))}")
            self.c.execute("UPDATE facturas_compra SET monto_total_clp = COALESCE(%s, monto_total_clp), "
                           "fecha_vencimiento = COALESCE(%s, fecha_vencimiento) WHERE empresa_id = %s AND id = %s",
                           (total, fecha_vencimiento, empresa_id, factura_id))
            self._auditar(actor, empresa_id, None, "completar_factura", "factura", factura_id,
                          datos={"vencimiento_anterior": _iso(fila[1]), "vencimiento": _iso(fecha_vencimiento), "total_clp": total})
        return {"factura_id": factura_id}
