"""Documento de venta por pago (RF-042, SDD-02, CP-02.04). SIMULADO hasta VT-01.

Un pago confirmado puede tener un documento de venta (uno solo por pago):
* tarjeta -> `voucher` con la referencia del pago;
* efectivo -> `dte_simulado` con un folio sintético (no es un DTE del SII; el circuito autorizado queda pendiente de VT-01);
* transferencia -> `sin_tratamiento`: no se emite hasta contrastarla con la matriz tributaria (CP-02.04).
Un pago mixto reparte la venta en varios pagos y cada uno tiene su tratamiento. Un intento repetido devuelve el mismo documento.
Una emisión con resultado incierto queda `pendiente_conciliacion` sin folio y se concilia una sola vez, sin repetir la emisión.
Todo documento nace marcado `simulado` y NO válido tributariamente (lo exige la base); el modo `real` se rechaza sin evidencia de VT-01
(`EMISION_DTE_REAL_APROBADA=1`) y, aun con ella, no existe emisor real conectado. El documento no altera saldo, pagos ni kardex.
"""
from __future__ import annotations

import uuid

from ..core.permisos import Actor, NoEncontrado
from .operacion import Nucleo, TransicionInvalida

TRATAMIENTO = {"tarjeta": "voucher", "efectivo": "dte_simulado", "transferencia": "sin_tratamiento"}
RESULTADOS_EMISOR = ("emitido", "incierto")
CAMPOS = ("documento_id", "cuenta_id", "pago_id", "medio", "tipo", "estado", "monto_clp", "referencia", "folio_simulado",
          "simulado", "valido_tributariamente")


def _fila(f) -> dict:
    return dict(zip(CAMPOS, f))


class DocumentosVenta(Nucleo):
    def _documento_de_pago(self, empresa_id: str, pago_id: str, bloquear: bool = False) -> dict | None:
        f = self.c.execute("SELECT id, cuenta_id, pago_id, medio, tipo, estado, monto_clp, referencia, folio_simulado, simulado, "
                           "valido_tributariamente FROM documentos_venta WHERE empresa_id = %s AND pago_id = %s"
                           + (" FOR UPDATE" if bloquear else ""), (empresa_id, pago_id)).fetchone()
        return _fila(f) if f else None

    def emitir(self, actor: Actor, empresa_id: str, pago_id: str, *, modo: str = "simulado", resultado_emisor: str = "emitido",
               protocolo_aprobado: bool = False, clave: str | None = None) -> dict:
        """Emite (simulado) el documento de venta de un pago confirmado. Repetir devuelve el mismo documento."""
        if modo not in ("simulado", "real"):
            raise TransicionInvalida("el modo debe ser simulado o real")
        if resultado_emisor not in RESULTADOS_EMISOR:
            raise TransicionInvalida("el resultado del emisor simulado debe ser emitido o incierto")
        fila = self.c.execute("SELECT sucursal_id FROM pagos WHERE empresa_id = %s AND id = %s", (empresa_id, pago_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        sucursal_id = fila[0]
        actor.exigir("emitir_documento_venta", empresa_id, sucursal_id)
        if modo == "real":
            if not protocolo_aprobado:
                raise TransicionInvalida("sin evidencia de VT-01 (modelo SII por RUT) la emisión tributaria real está bloqueada: solo simulación")
            raise TransicionInvalida("no hay un emisor tributario real conectado: solo simulación")

        def operacion() -> dict:
            pago = self.c.execute(
                "SELECT p.cuenta_id, p.medio, p.monto_clp, p.aplicado_clp, p.estado, p.referencia_externa, r.id IS NOT NULL "
                "FROM pagos p LEFT JOIN reversas_pago r ON r.empresa_id = p.empresa_id AND r.pago_id = p.id "
                "WHERE p.empresa_id = %s AND p.id = %s FOR UPDATE OF p", (empresa_id, pago_id)).fetchone()
            cuenta_id, medio, monto, aplicado, estado, referencia, revertido = pago
            existente = self._documento_de_pago(empresa_id, pago_id, bloquear=True)
            if existente:
                return {**existente, "repetido": True}
            if estado != "confirmado":
                raise TransicionInvalida("solo un pago confirmado tiene documento de venta")
            if revertido:
                raise TransicionInvalida("el pago fue revertido: no se emite documento")
            tipo = TRATAMIENTO[medio]
            if tipo == "sin_tratamiento":
                doc_estado, folio, ref = "sin_tratamiento", None, None
            elif resultado_emisor == "incierto":
                doc_estado, folio, ref = "pendiente_conciliacion", None, (referencia if tipo == "voucher" else None)
            else:
                doc_estado = "emitido"
                folio = f"SIM-{uuid.uuid4().hex[:12].upper()}" if tipo == "dte_simulado" else None
                ref = referencia if tipo == "voucher" else folio
            documento_id = f"DOC-{uuid.uuid4().hex}"
            self.c.execute(
                "INSERT INTO documentos_venta (empresa_id, id, sucursal_id, cuenta_id, pago_id, medio, tipo, estado, monto_clp, referencia, "
                "folio_simulado, creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, documento_id, sucursal_id, cuenta_id, pago_id, medio, tipo, doc_estado, aplicado or monto, ref, folio,
                 actor.usuario_id))
            self.c.execute("INSERT INTO documento_venta_eventos (empresa_id, documento_id, evento, estado, actor) VALUES (%s, %s, 'creado', %s, %s)",
                           (empresa_id, documento_id, doc_estado, actor.usuario_id))
            self._auditar(actor, empresa_id, sucursal_id, "emitir_documento_venta", "pago", pago_id,
                          datos={"documento": documento_id, "tipo": tipo, "estado": doc_estado, "simulado": True})
            return {"documento_id": documento_id, "cuenta_id": cuenta_id, "pago_id": pago_id, "medio": medio, "tipo": tipo, "estado": doc_estado,
                    "monto_clp": aplicado or monto, "referencia": ref, "folio_simulado": folio, "simulado": True,
                    "valido_tributariamente": False, "repetido": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "emitir_documento_venta",
                                  {"pago": pago_id, "modo": modo, "resultado": resultado_emisor}, operacion)

    def conciliar(self, actor: Actor, empresa_id: str, documento_id: str, resultado: str) -> dict:
        """Resuelve una emisión incierta: `emitido` (con folio sintético si es DTE) o `rechazado`. Una sola vez."""
        if resultado not in ("emitido", "rechazado"):
            raise TransicionInvalida("el resultado debe ser emitido o rechazado")
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, estado, tipo, pago_id FROM documentos_venta WHERE empresa_id = %s AND id = %s FOR UPDATE",
                                  (empresa_id, documento_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, estado, tipo, pago_id = fila
            actor.exigir("conciliar_documento_venta", empresa_id, sucursal_id)
            if estado != "pendiente_conciliacion":
                raise TransicionInvalida(f"ese documento está {estado}: solo se concilia lo pendiente de conciliación")
            folio = f"SIM-{uuid.uuid4().hex[:12].upper()}" if (resultado == "emitido" and tipo == "dte_simulado") else None
            self.c.execute("UPDATE documentos_venta SET estado = %s, folio_simulado = COALESCE(%s, folio_simulado), "
                           "referencia = COALESCE(referencia, %s), actualizado_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                           (resultado, folio, folio, empresa_id, documento_id))
            self.c.execute("INSERT INTO documento_venta_eventos (empresa_id, documento_id, evento, estado, actor) VALUES (%s, %s, %s, %s, %s)",
                           (empresa_id, documento_id, "conciliado" if resultado == "emitido" else "rechazado", resultado, actor.usuario_id))
            self._auditar(actor, empresa_id, sucursal_id, "conciliar_documento_venta", "pago", pago_id,
                          datos={"documento": documento_id, "resultado": resultado})
        return {"documento_id": documento_id, "estado": resultado, "folio_simulado": folio}

    def de_cuenta(self, actor: Actor, empresa_id: str, cuenta_id: str) -> dict:
        """Documentos de una venta y qué pagos siguen sin tratamiento (trazabilidad venta -> pago -> documento)."""
        fila = self.c.execute("SELECT sucursal_id, estado, total_clp FROM cuentas WHERE empresa_id = %s AND id = %s", (empresa_id, cuenta_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        sucursal_id, estado_cuenta, total = fila
        actor.exigir("ver_documentos_venta", empresa_id, sucursal_id)
        pagos = self.c.execute(
            "SELECT p.id, p.medio, p.aplicado_clp, d.id, d.tipo, d.estado FROM pagos p "
            "LEFT JOIN documentos_venta d ON d.empresa_id = p.empresa_id AND d.pago_id = p.id "
            "WHERE p.empresa_id = %s AND p.cuenta_id = %s AND p.estado = 'confirmado' ORDER BY p.creado_en, p.id", (empresa_id, cuenta_id)).fetchall()
        detalle = [{"pago_id": p, "medio": m, "aplicado_clp": a, "documento_id": d, "tipo": t, "estado": e} for p, m, a, d, t, e in pagos]
        pendientes = [x["pago_id"] for x in detalle if x["documento_id"] is None]
        sin_trat = [x["pago_id"] for x in detalle if x["estado"] == "sin_tratamiento"]
        inciertos = [x["pago_id"] for x in detalle if x["estado"] == "pendiente_conciliacion"]
        return {"cuenta_id": cuenta_id, "estado_cuenta": estado_cuenta, "total_clp": total, "mixto": len({x["medio"] for x in detalle}) > 1,
                "pagos": detalle, "sin_documento": pendientes, "sin_tratamiento_tributario": sin_trat, "pendientes_de_conciliacion": inciertos,
                "completo": not pendientes and not sin_trat and not inciertos and bool(detalle), "simulado": True}
