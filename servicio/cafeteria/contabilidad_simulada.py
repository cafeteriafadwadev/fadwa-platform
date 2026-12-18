"""Exportación contable SIMULADA a Nubox (RF-044, SDD-16, CA-16.01). VT-04 (Nubox sin definir) impide integrar.

Genera lotes de exportación por sociedad y período a partir de lo que ya existe (ventas liquidadas, pagos a proveedores y
facturas de compra). Reglas:
* Un movimiento de origen no entra en dos lotes originales activos (índice único): exportar dos veces el mismo período no duplica.
  Si no hay movimientos nuevos devuelve el lote ya generado (`repetido`).
* El envío es SIMULADO (sin red ni credenciales): el «proveedor» acepta todo salvo lo que la prueba o el operador de la simulación
  marque como rechazado. Los importes aceptados y rechazados se concilian contra el total del lote. Lo rechazado vuelve a la cola.
* Un lote se revierte con un contra-asiento (lote `reverso` con debe y haber invertidos); el original queda `revertido` y sus
  movimientos pueden exportarse de nuevo. Nada se borra y todo queda auditado.
* El plan de cuentas es de SIMULACIÓN, no el de Nubox. El modo `real` queda bloqueado por configuración.
"""
from __future__ import annotations

import hashlib
import os
from datetime import date, datetime, time, timedelta

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida

CUENTAS = {"caja": "1101-SIM", "iva_credito": "1191-SIM", "proveedores": "2101-SIM", "ventas": "4101-SIM", "compras": "5101-SIM"}
CONTRATO_VERSION = 1
MIN_MOTIVO = 10
TOPE_SIMULADO_CLP = 1_000_000_000


def _rango(periodo: str) -> tuple[date, date]:
    try:
        anio, mes = int(periodo[:4]), int(periodo[5:7])
        if len(periodo) != 7 or periodo[4] != "-" or not 1 <= mes <= 12:
            raise ValueError
        primero = date(anio, mes, 1)
    except (ValueError, TypeError):
        raise TransicionInvalida("el período debe ser AAAA-MM") from None
    siguiente = date(anio + (mes == 12), 1 if mes == 12 else mes + 1, 1)
    return primero, siguiente


def _huella(items: list[tuple]) -> str:
    cuerpo = "\n".join("|".join(str(x) for x in i) for i in sorted(items))
    return hashlib.sha256(cuerpo.encode("utf-8")).hexdigest()


def _modo_real_bloqueado(modo: str) -> None:
    if modo not in ("simulado", "real"):
        raise TransicionInvalida("el modo debe ser simulado o real")
    if modo == "real":
        if os.environ.get("NUBOX_INTEGRACION_APROBADA") != "1":
            raise TransicionInvalida("sin definición de Nubox (VT-04) la exportación contable solo se puede simular")
        raise TransicionInvalida("la integración real con Nubox no está implementada: requiere el contrato de VT-04")


class ContabilidadSimulada(Nucleo):
    # ------------------------------------------------------------------ candidatos
    def _candidatos(self, empresa_id: str, periodo: str) -> list[dict]:
        primero, siguiente = _rango(periodo)
        ini = datetime.combine(primero, time.min, tzinfo=lotes.ZONA)
        fin = datetime.combine(siguiente, time.min, tzinfo=lotes.ZONA)
        libre = ("NOT EXISTS (SELECT 1 FROM exportacion_items x WHERE x.empresa_id = %s AND x.origen = '{o}' "
                 "AND x.origen_id = {i} AND x.sentido = 'original' AND x.activo)")
        filas: list[dict] = []
        for id_, total, cuando in self.c.execute(
                "SELECT c.id, c.total_clp, (c.liquidada_en AT TIME ZONE 'America/Santiago')::date FROM cuentas c "
                "WHERE c.empresa_id = %s AND c.estado = 'liquidada' AND c.total_clp > 0 AND c.liquidada_en >= %s AND c.liquidada_en < %s "
                "AND " + libre.format(o="venta", i="c.id") + " ORDER BY c.liquidada_en, c.id", (empresa_id, ini, fin, empresa_id)).fetchall():
            filas.append({"origen": "venta", "origen_id": id_, "fecha": cuando, "debe": CUENTAS["caja"], "haber": CUENTAS["ventas"],
                          "monto": int(total), "glosa": f"Venta liquidada {id_}"})
        for id_, fecha, monto in self.c.execute(
                "SELECT p.id, p.fecha, p.monto_clp FROM pagos_proveedor p WHERE p.empresa_id = %s AND p.fecha >= %s AND p.fecha < %s "
                "AND " + libre.format(o="pago_proveedor", i="p.id") + " ORDER BY p.fecha, p.id", (empresa_id, primero, siguiente, empresa_id)).fetchall():
            filas.append({"origen": "pago_proveedor", "origen_id": id_, "fecha": fecha, "debe": CUENTAS["proveedores"],
                          "haber": CUENTAS["caja"], "monto": int(monto), "glosa": f"Pago a proveedor {id_}"})
        for id_, fecha, total in self.c.execute(
                "SELECT f.id, f.fecha_emision, f.monto_total_clp FROM facturas_compra f WHERE f.empresa_id = %s AND f.fecha_emision >= %s "
                "AND f.fecha_emision < %s AND f.monto_total_clp > 0 AND " + libre.format(o="factura_compra", i="f.id") +
                " ORDER BY f.fecha_emision, f.id", (empresa_id, primero, siguiente, empresa_id)).fetchall():
            filas.append({"origen": "factura_compra", "origen_id": id_, "fecha": fecha, "debe": CUENTAS["compras"],
                          "haber": CUENTAS["proveedores"], "monto": int(total), "glosa": f"Factura de compra {id_}"})
        return filas

    # ------------------------------------------------------------------ lectura
    def _lote(self, empresa_id: str, lote_id: str) -> dict:
        fila = self.c.execute(
            "SELECT id, periodo, contrato_version, tipo, reversa_de, estado, lineas, total_clp, aceptado_clp, rechazado_clp, huella, "
            "creado_en, enviado_en FROM exportaciones_contables WHERE empresa_id = %s AND id = %s", (empresa_id, lote_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        campos = ("lote_id", "periodo", "contrato_version", "tipo", "reversa_de", "estado", "lineas", "total_clp", "aceptado_clp",
                  "rechazado_clp", "huella", "creado_en", "enviado_en")
        d = dict(zip(campos, fila))
        d["creado_en"] = d["creado_en"].isoformat()
        d["enviado_en"] = d["enviado_en"].isoformat() if d["enviado_en"] else None
        d["simulado"] = True
        d["plan_de_cuentas"] = "simulado (no es el de Nubox)"
        return d

    def manifiesto(self, actor: Actor, empresa_id: str, lote_id: str) -> dict:
        actor.exigir("ver_contabilidad", empresa_id, None)
        d = self._lote(empresa_id, lote_id)
        items = self.c.execute(
            "SELECT linea, origen, origen_id, fecha, cuenta_debe, cuenta_haber, monto_clp, glosa, sentido, estado, motivo "
            "FROM exportacion_items WHERE empresa_id = %s AND lote_id = %s ORDER BY linea", (empresa_id, lote_id)).fetchall()
        d["items"] = [dict(zip(("linea", "origen", "origen_id", "fecha", "cuenta_debe", "cuenta_haber", "monto_clp", "glosa", "sentido",
                                "estado", "motivo"), i)) | {"fecha": i[3].isoformat()} for i in items]
        d["debe_clp"] = d["haber_clp"] = sum(i["monto_clp"] for i in d["items"])
        return d

    def listar(self, actor: Actor, empresa_id: str, periodo: str | None = None) -> list[dict]:
        actor.exigir("ver_contabilidad", empresa_id, None)
        if periodo:
            _rango(periodo)
        ids = self.c.execute("SELECT id FROM exportaciones_contables WHERE empresa_id = %s AND (%s::text IS NULL OR periodo = %s) "
                             "ORDER BY creado_en DESC, id DESC LIMIT 200", (empresa_id, periodo, periodo)).fetchall()
        return [self._lote(empresa_id, i) for (i,) in ids]

    # ------------------------------------------------------------------ comandos
    def exportar(self, actor: Actor, empresa_id: str, periodo: str, *, modo: str = "simulado", clave: str | None = None) -> dict:
        """Genera el lote del período con los movimientos aún no exportados. Repetir no duplica."""
        _rango(periodo)
        actor.exigir("exportar_contabilidad", empresa_id, None)
        _modo_real_bloqueado(modo)

        def operacion() -> dict:
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"exportacion-contable:{empresa_id}:{periodo}",))
            nuevos = self._candidatos(empresa_id, periodo)
            if not nuevos:
                previo = self.c.execute(
                    "SELECT id FROM exportaciones_contables WHERE empresa_id = %s AND periodo = %s AND tipo = 'original' "
                    "AND estado <> 'revertido' ORDER BY creado_en DESC, id DESC LIMIT 1", (empresa_id, periodo)).fetchone()
                if previo is None:
                    raise TransicionInvalida("el período no tiene movimientos por exportar")
                return {**self._lote(empresa_id, previo[0]), "repetido": True, "nuevos": 0}
            lote_id = lotes.nuevo_id("EXC")
            total = sum(n["monto"] for n in nuevos)
            huella = _huella([(n["origen"], n["origen_id"], n["debe"], n["haber"], n["monto"]) for n in nuevos])
            self.c.execute(
                "INSERT INTO exportaciones_contables (empresa_id, id, periodo, contrato_version, tipo, lineas, total_clp, huella, clave, actor) "
                "VALUES (%s, %s, %s, %s, 'original', %s, %s, %s, %s, %s)",
                (empresa_id, lote_id, periodo, CONTRATO_VERSION, len(nuevos), total, huella, clave, actor.usuario_id))
            for n, item in enumerate(nuevos, 1):
                self.c.execute(
                    "INSERT INTO exportacion_items (empresa_id, lote_id, linea, origen, origen_id, fecha, cuenta_debe, cuenta_haber, "
                    "monto_clp, glosa, sentido) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'original')",
                    (empresa_id, lote_id, n, item["origen"], item["origen_id"], item["fecha"], item["debe"], item["haber"],
                     item["monto"], item["glosa"]))
            self._auditar(actor, empresa_id, None, "exportar_contabilidad", "exportacion_contable", lote_id,
                          datos={"periodo": periodo, "lineas": len(nuevos), "total_clp": total, "simulado": True})
            return {**self._lote(empresa_id, lote_id), "repetido": False, "nuevos": len(nuevos)}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "exportar_contabilidad", {"periodo": periodo, "modo": modo}, operacion)

    def enviar(self, actor: Actor, empresa_id: str, lote_id: str, *, rechazar: tuple | list = (), modo: str = "simulado") -> dict:
        """Envío SIMULADO por el canal autorizado y conciliación de aceptados y rechazados."""
        actor.exigir("exportar_contabilidad", empresa_id, None)
        _modo_real_bloqueado(modo)
        rechazar = set(rechazar or ())
        with self.c.transaction():
            fila = self.c.execute("SELECT estado FROM exportaciones_contables WHERE empresa_id = %s AND id = %s FOR UPDATE",
                                  (empresa_id, lote_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            if fila[0] in ("conciliado", "conciliado_con_rechazos"):
                return {**self._lote(empresa_id, lote_id), "repetido": True}
            if fila[0] != "generado":
                raise TransicionInvalida(f"el lote está {fila[0]}: no se puede enviar")
            items = self.c.execute("SELECT linea, origen_id, monto_clp FROM exportacion_items WHERE empresa_id = %s AND lote_id = %s "
                                   "ORDER BY linea FOR UPDATE", (empresa_id, lote_id)).fetchall()
            ids = {i[1] for i in items}
            if rechazar - ids:
                raise TransicionInvalida("se pidió rechazar movimientos que no están en el lote")
            aceptado = rechazado = 0
            for linea, origen_id, monto in items:
                if origen_id in rechazar or monto > TOPE_SIMULADO_CLP:
                    rechazado += monto
                    motivo = "rechazado por la simulación" if origen_id in rechazar else "supera el tope de la simulación"
                    self.c.execute("UPDATE exportacion_items SET estado = 'rechazado', motivo = %s, activo = false "
                                   "WHERE empresa_id = %s AND lote_id = %s AND linea = %s", (motivo, empresa_id, lote_id, linea))
                else:
                    aceptado += monto
                    self.c.execute("UPDATE exportacion_items SET estado = 'aceptado' WHERE empresa_id = %s AND lote_id = %s AND linea = %s",
                                   (empresa_id, lote_id, linea))
            (total,) = self.c.execute("SELECT total_clp FROM exportaciones_contables WHERE empresa_id = %s AND id = %s",
                                      (empresa_id, lote_id)).fetchone()
            if aceptado + rechazado != total:  # la conciliación debe cerrar al peso
                raise TransicionInvalida("la conciliación no cuadra con el total del lote")
            estado = "conciliado_con_rechazos" if rechazado else "conciliado"
            self.c.execute("UPDATE exportaciones_contables SET estado = %s, aceptado_clp = %s, rechazado_clp = %s, enviado_en = clock_timestamp() "
                           "WHERE empresa_id = %s AND id = %s", (estado, aceptado, rechazado, empresa_id, lote_id))
            self._auditar(actor, empresa_id, None, "enviar_exportacion_contable", "exportacion_contable", lote_id,
                          datos={"aceptado_clp": aceptado, "rechazado_clp": rechazado, "simulado": True})
            return {**self._lote(empresa_id, lote_id), "repetido": False}

    def revertir(self, actor: Actor, empresa_id: str, lote_id: str, motivo: str) -> dict:
        """Contra-asiento: crea un lote `reverso` con debe y haber invertidos. Los movimientos podrán exportarse de nuevo."""
        actor.exigir("exportar_contabilidad", empresa_id, None)
        motivo = (motivo or "").strip()
        if len(motivo) < MIN_MOTIVO:
            raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
        with self.c.transaction():
            fila = self.c.execute("SELECT periodo, tipo, estado FROM exportaciones_contables WHERE empresa_id = %s AND id = %s FOR UPDATE",
                                  (empresa_id, lote_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            periodo, tipo, estado = fila
            if tipo != "original":
                raise TransicionInvalida("un reverso no se revierte: genera un lote nuevo")
            if estado == "revertido":
                raise TransicionInvalida("ese lote ya está revertido")
            items = self.c.execute(
                "SELECT origen, origen_id, fecha, cuenta_debe, cuenta_haber, monto_clp, glosa FROM exportacion_items "
                "WHERE empresa_id = %s AND lote_id = %s AND estado <> 'rechazado' ORDER BY linea FOR UPDATE", (empresa_id, lote_id)).fetchall()
            if not items:
                raise TransicionInvalida("el lote no tiene movimientos aceptados o pendientes que revertir")
            reverso_id = lotes.nuevo_id("EXC")
            total = sum(i[5] for i in items)
            huella = _huella([(i[0], i[1], i[4], i[3], i[5]) for i in items])
            self.c.execute(
                "INSERT INTO exportaciones_contables (empresa_id, id, periodo, contrato_version, tipo, reversa_de, lineas, total_clp, huella, actor) "
                "VALUES (%s, %s, %s, %s, 'reverso', %s, %s, %s, %s, %s)",
                (empresa_id, reverso_id, periodo, CONTRATO_VERSION, lote_id, len(items), total, huella, actor.usuario_id))
            for n, (origen, origen_id, fecha, debe, haber, monto, glosa) in enumerate(items, 1):
                self.c.execute(
                    "INSERT INTO exportacion_items (empresa_id, lote_id, linea, origen, origen_id, fecha, cuenta_debe, cuenta_haber, monto_clp, "
                    "glosa, sentido) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'reverso')",
                    (empresa_id, reverso_id, n, origen, origen_id, fecha, haber, debe, monto, f"Reverso de: {glosa}"))
            self.c.execute("UPDATE exportacion_items SET activo = false WHERE empresa_id = %s AND lote_id = %s", (empresa_id, lote_id))
            self.c.execute("UPDATE exportaciones_contables SET estado = 'revertido' WHERE empresa_id = %s AND id = %s", (empresa_id, lote_id))
            self._auditar(actor, empresa_id, None, "revertir_exportacion_contable", "exportacion_contable", lote_id, motivo,
                          datos={"reverso": reverso_id, "total_clp": total})
            return {"lote_original": lote_id, "reverso": self._lote(empresa_id, reverso_id)}
