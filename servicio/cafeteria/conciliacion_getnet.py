"""Conciliación de liquidaciones Getnet (RF-041, SDD-02 CP-02.02 y CP-02.03, SDD-11). SIMULADA hasta VT-03.

No hay llamadas a Getnet ni credenciales: una persona carga un lote sintético (fixture) con las líneas de la liquidación. Cada
línea se concilia contra los pagos con tarjeta ya registrados por su referencia externa:
* `conciliada`: el pago confirmado coincide en monto (o la reversa coincide con la reversa registrada).
* `monto_distinto`, `sin_pago`, `pago_rechazado`, `sin_reversa`: diferencias visibles que solo una decisión humana, con motivo,
  deja resuelta. Quien importó el lote no decide sus diferencias.
* `pago_pendiente`: Getnet confirmó un pago que el sistema tiene pendiente; `confirmar_pago_pendiente` lo aplica UNA vez por la
  ruta normal de pagos (CP-02.02).
* `incierta`: confirmación incierta; queda pendiente y no cambia saldos. Si después llega `aprobada`, se completa sin duplicar.
Importar el mismo contenido dos veces no repite nada (huella del lote). El modo `real` está bloqueado por configuración mientras
no haya muestras y evidencia de VT-03. El subtotal Getnet por turno de caja sale de los movimientos de tarjeta del turno.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from ..core.permisos import Actor, Denegado, NoEncontrado
from . import lotes
from .caja import Caja
from .operacion import TransicionInvalida

MAX_LINEAS = 2000
MIN_MOTIVO = 10
_REFERENCIA = re.compile(r"^[A-Za-z0-9._:/-]{1,80}$")
NECESITAN_DECISION = ("monto_distinto", "sin_pago", "pago_rechazado", "sin_reversa")
DECISIONES = ("aceptar_diferencia", "rechazar")


def _entero(v, nombre: str, *, minimo: int = 0, maximo: int = 2_000_000_000) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not minimo <= v <= maximo:
        raise TransicionInvalida(f"{nombre} inválido")
    return v


def _normalizar(payload) -> tuple[date, list[dict]]:
    if not isinstance(payload, dict) or set(payload) - {"fecha_liquidacion", "lineas"}:
        raise TransicionInvalida("el lote solo admite fecha_liquidacion y lineas")
    try:
        fecha = date.fromisoformat(str(payload.get("fecha_liquidacion")))
    except ValueError:
        raise TransicionInvalida("fecha_liquidacion inválida (AAAA-MM-DD)") from None
    lineas = payload.get("lineas")
    if not isinstance(lineas, list) or not 1 <= len(lineas) <= MAX_LINEAS:
        raise TransicionInvalida(f"el lote debe traer entre 1 y {MAX_LINEAS} líneas")
    vistas, salida = set(), []
    for i, l in enumerate(lineas, 1):
        if not isinstance(l, dict) or set(l) - {"referencia", "tipo", "monto_clp", "comision_clp", "estado"}:
            raise TransicionInvalida(f"línea {i}: campos no admitidos")
        ref, tipo, estado = l.get("referencia"), l.get("tipo", "venta"), l.get("estado", "aprobada")
        if not isinstance(ref, str) or not _REFERENCIA.match(ref):
            raise TransicionInvalida(f"línea {i}: referencia inválida")
        if tipo not in ("venta", "reversa") or estado not in ("aprobada", "incierta"):
            raise TransicionInvalida(f"línea {i}: tipo o estado inválido")
        monto = _entero(l.get("monto_clp"), f"línea {i}: monto", minimo=1)
        comision = _entero(l.get("comision_clp", 0), f"línea {i}: comisión", maximo=monto)
        if (ref, tipo) in vistas:
            raise TransicionInvalida(f"línea {i}: referencia repetida en el lote")
        vistas.add((ref, tipo))
        salida.append({"referencia": ref, "tipo": tipo, "monto_clp": monto, "comision_clp": comision, "estado": estado})
    return fecha, sorted(salida, key=lambda x: (x["referencia"], x["tipo"]))


class ConciliacionGetnet(Caja):
    # ------------------------------------------------------------------ evaluación
    def _evaluar(self, empresa_id: str, sucursal_id: str, referencia: str, tipo: str, monto: int, estado_getnet: str):
        """(resultado, diferencia_clp, pago_id) de una línea Getnet contra lo registrado en el sistema."""
        pago = self.c.execute(
            "SELECT id, monto_clp, estado FROM pagos WHERE empresa_id = %s AND sucursal_id = %s AND medio = 'tarjeta' "
            "AND referencia_externa = %s", (empresa_id, sucursal_id, referencia)).fetchone()
        pago_id = pago[0] if pago else None
        if estado_getnet == "incierta":
            return "incierta", 0, pago_id
        if tipo == "venta":
            if pago is None:
                return "sin_pago", monto, None
            if pago[2] == "pendiente":
                return "pago_pendiente", 0, pago_id
            if pago[2] == "rechazado":
                return "pago_rechazado", monto, pago_id
            return ("conciliada", 0, pago_id) if pago[1] == monto else ("monto_distinto", monto - pago[1], pago_id)
        if pago is None:
            return "sin_pago", monto, None
        reversa = self.c.execute("SELECT monto_clp FROM reversas_pago WHERE empresa_id = %s AND pago_id = %s", (empresa_id, pago_id)).fetchone()
        if reversa is None:
            return "sin_reversa", monto, pago_id
        return ("conciliada", 0, pago_id) if reversa[0] == monto else ("monto_distinto", monto - reversa[0], pago_id)

    def _reevaluar(self, empresa_id: str, sucursal_id: str, referencias: list[tuple[str, str]] | None = None) -> None:
        filtro, params = "", [empresa_id, sucursal_id]
        if referencias is not None:
            if not referencias:
                return
            filtro = " AND (referencia, tipo) IN (" + ",".join(["(%s, %s)"] * len(referencias)) + ")"
            for r in referencias:
                params += list(r)
        else:
            filtro = " AND resultado <> 'conciliada'"
        filas = self.c.execute("SELECT referencia, tipo, monto_clp, estado_getnet FROM getnet_transacciones "
                               f"WHERE empresa_id = %s AND sucursal_id = %s{filtro}", params).fetchall()
        for ref, tipo, monto, estado in filas:
            resultado, dif, pago_id = self._evaluar(empresa_id, sucursal_id, ref, tipo, monto, estado)
            self.c.execute("UPDATE getnet_transacciones SET resultado = %s, diferencia_clp = %s, pago_id = %s, actualizado_en = clock_timestamp() "
                           "WHERE empresa_id = %s AND referencia = %s AND tipo = %s AND (resultado, diferencia_clp, pago_id) IS DISTINCT FROM (%s, %s, %s)",
                           (resultado, dif, pago_id, empresa_id, ref, tipo, resultado, dif, pago_id))

    # ------------------------------------------------------------------ importar
    def importar(self, actor: Actor, empresa_id: str, sucursal_id: str, payload: dict, *, origen: str = "simulado",
                 real_habilitado: bool = False, clave: str | None = None) -> dict:
        actor.exigir("importar_liquidacion_getnet", empresa_id, sucursal_id)
        if origen not in ("simulado", "real"):
            raise TransicionInvalida("el origen debe ser simulado o real")
        if origen == "real" and not real_habilitado:
            raise TransicionInvalida("la integración real con Getnet está bloqueada (VT-03: faltan muestras y evidencia); usa origen simulado")
        fecha, lineas = _normalizar(payload)
        huella = hashlib.sha256(json.dumps({"f": fecha.isoformat(), "l": lineas, "o": origen, "s": sucursal_id},
                                           sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        def operacion() -> dict:
            previo = self.c.execute("SELECT id FROM getnet_lotes WHERE empresa_id = %s AND sucursal_id = %s AND hash_contenido = %s",
                                    (empresa_id, sucursal_id, huella)).fetchone()
            if previo:
                return {**self._resumen_lote(empresa_id, previo[0]), "repetido": True}
            lote_id = lotes.nuevo_id("GNL")
            bruto = sum(l["monto_clp"] if l["tipo"] == "venta" else -l["monto_clp"] for l in lineas)
            comision = sum(l["comision_clp"] for l in lineas)
            self.c.execute(
                "INSERT INTO getnet_lotes (empresa_id, id, sucursal_id, fecha_liquidacion, origen, hash_contenido, lineas, bruto_clp, comision_clp, "
                "neto_clp, importado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, lote_id, sucursal_id, fecha, origen, huella, len(lineas), bruto, comision, bruto - comision, actor.usuario_id))
            tocadas, ignoradas, conflictos = [], 0, []
            for l in lineas:
                fila = self.c.execute("SELECT estado_getnet, monto_clp FROM getnet_transacciones WHERE empresa_id = %s AND referencia = %s AND tipo = %s "
                                      "FOR UPDATE", (empresa_id, l["referencia"], l["tipo"])).fetchone()
                if fila is None:
                    res, dif, pago_id = self._evaluar(empresa_id, sucursal_id, l["referencia"], l["tipo"], l["monto_clp"], l["estado"])
                    self.c.execute(
                        "INSERT INTO getnet_transacciones (empresa_id, sucursal_id, referencia, tipo, monto_clp, comision_clp, estado_getnet, resultado, "
                        "diferencia_clp, pago_id, lote_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (empresa_id, sucursal_id, l["referencia"], l["tipo"], l["monto_clp"], l["comision_clp"], l["estado"], res, dif, pago_id, lote_id))
                    tocadas.append((l["referencia"], l["tipo"]))
                elif fila[0] == "incierta" and l["estado"] == "aprobada":
                    self.c.execute("UPDATE getnet_transacciones SET estado_getnet = 'aprobada', monto_clp = %s, comision_clp = %s, lote_id = %s, "
                                   "actualizado_en = clock_timestamp() WHERE empresa_id = %s AND referencia = %s AND tipo = %s",
                                   (l["monto_clp"], l["comision_clp"], lote_id, empresa_id, l["referencia"], l["tipo"]))
                    tocadas.append((l["referencia"], l["tipo"]))
                else:  # ya aprobada (o incierta repetida): no se repite el efecto
                    ignoradas += 1
                    if fila[0] == "aprobada" and fila[1] != l["monto_clp"]:
                        conflictos.append(l["referencia"])
                    tocadas.append((l["referencia"], l["tipo"]))
            self._reevaluar(empresa_id, sucursal_id, tocadas)
            self._reevaluar(empresa_id, sucursal_id)  # pagos que cambiaron desde la última vez
            self._auditar(actor, empresa_id, sucursal_id, "importar_liquidacion_getnet", "getnet_lote", lote_id,
                          datos={"lineas": len(lineas), "origen": origen, "ignoradas": ignoradas, "conflictos": len(conflictos)})
            return {**self._resumen_lote(empresa_id, lote_id), "repetido": False, "ignoradas": ignoradas, "conflictos_de_monto": sorted(conflictos)}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "importar_getnet", {"huella": huella}, operacion)

    def _resumen_lote(self, empresa_id: str, lote_id: str) -> dict:
        lote = self.c.execute("SELECT sucursal_id, fecha_liquidacion, origen, lineas, bruto_clp, comision_clp, neto_clp FROM getnet_lotes "
                              "WHERE empresa_id = %s AND id = %s", (empresa_id, lote_id)).fetchone()
        por = dict(self.c.execute("SELECT resultado, count(*) FROM getnet_transacciones WHERE empresa_id = %s AND lote_id = %s GROUP BY resultado",
                                  (empresa_id, lote_id)).fetchall())
        return {"lote_id": lote_id, "sucursal_id": lote[0], "fecha_liquidacion": lote[1].isoformat(), "origen": lote[2], "simulado": lote[2] == "simulado",
                "lineas": lote[3], "bruto_clp": int(lote[4]), "comision_clp": int(lote[5]), "neto_clp": int(lote[6]),
                "resultados": {k: int(v) for k, v in por.items()}}

    # ------------------------------------------------------------------ lectura
    def estado(self, actor: Actor, empresa_id: str, sucursal_id: str, *, solo_pendientes: bool = True) -> dict:
        actor.exigir("ver_conciliacion_getnet", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT referencia, tipo, monto_clp, comision_clp, estado_getnet, resultado, diferencia_clp, pago_id, decision, lote_id, actualizado_en "
            "FROM getnet_transacciones WHERE empresa_id = %s AND sucursal_id = %s AND (NOT %s OR (resultado <> 'conciliada' AND decision IS NULL)) "
            "ORDER BY actualizado_en DESC, referencia LIMIT 500", (empresa_id, sucursal_id, solo_pendientes)).fetchall()
        campos = ("referencia", "tipo", "monto_clp", "comision_clp", "estado_getnet", "resultado", "diferencia_clp", "pago_id", "decision", "lote_id")
        items = [{**dict(zip(campos, f)), "actualizado_en": f[10].isoformat()} for f in filas]
        totales = dict(self.c.execute("SELECT resultado, count(*) FROM getnet_transacciones WHERE empresa_id = %s AND sucursal_id = %s GROUP BY resultado",
                                      (empresa_id, sucursal_id)).fetchall())
        return {"sucursal_id": sucursal_id, "simulado": True, "resultados": {k: int(v) for k, v in totales.items()}, "transacciones": items}

    def pagos_sin_liquidar(self, actor: Actor, empresa_id: str, sucursal_id: str, desde: date, hasta: date) -> list[dict]:
        """Pagos con tarjeta confirmados en el período que Getnet no ha liquidado (aprobada) todavía."""
        actor.exigir("ver_conciliacion_getnet", empresa_id, sucursal_id)
        if hasta < desde or (hasta - desde).days > 92:
            raise TransicionInvalida("período inválido (máximo 92 días)")
        filas = self.c.execute(
            "SELECT p.id, p.referencia_externa, p.monto_clp, (p.creado_en AT TIME ZONE 'America/Santiago')::date FROM pagos p "
            "WHERE p.empresa_id = %s AND p.sucursal_id = %s AND p.medio = 'tarjeta' AND p.estado = 'confirmado' "
            "AND (p.creado_en AT TIME ZONE 'America/Santiago')::date BETWEEN %s AND %s "
            "AND NOT EXISTS (SELECT 1 FROM getnet_transacciones g WHERE g.empresa_id = p.empresa_id AND g.referencia = p.referencia_externa "
            "AND g.tipo = 'venta' AND g.estado_getnet = 'aprobada') ORDER BY p.creado_en LIMIT 500", (empresa_id, sucursal_id, desde, hasta)).fetchall()
        return [{"pago_id": a, "referencia": b, "monto_clp": c, "fecha": d.isoformat()} for a, b, c, d in filas]

    def subtotal_turno(self, actor: Actor, empresa_id: str, turno_id: str) -> dict:
        """Subtotal Getnet del turno (CP-02.03): lo que el sistema cobró con tarjeta frente a lo liquidado por Getnet."""
        turno = self._turno(actor, empresa_id, turno_id, "ver_conciliacion_getnet")
        totales = self.totales(empresa_id, turno)
        filas = self.c.execute(
            f"SELECT p.referencia_externa, m.tipo, m.monto_clp, g.resultado, g.decision, g.estado_getnet FROM caja_movimientos m "
            f"JOIN pagos p ON p.empresa_id = m.empresa_id AND p.id = m.pago_id "
            f"LEFT JOIN getnet_transacciones g ON g.empresa_id = p.empresa_id AND g.referencia = p.referencia_externa "
            f"AND g.tipo = CASE WHEN m.tipo = 'cobro' THEN 'venta' ELSE 'reversa' END "
            f"WHERE {self._FILTRO_TURNO} AND m.medio = 'tarjeta' AND m.tipo IN ('cobro', 'reversa_cobro')",
            self._parametros_turno(empresa_id, turno)).fetchall()
        conciliado = pendiente = con_diferencia = 0
        detalle = []
        for ref, tipo, monto, resultado, decision, estado_g in filas:
            monto = int(monto)
            if resultado == "conciliada" or decision == "aceptar_diferencia":
                conciliado += monto
                clase = "conciliado"
            elif resultado in NECESITAN_DECISION and decision is None:
                con_diferencia += monto
                clase = "con_diferencia"
            else:
                pendiente += monto
                clase = "pendiente"
            detalle.append({"referencia": ref, "tipo": tipo, "monto_clp": monto, "estado": clase, "resultado": resultado})
        declarado = (turno.get("cuadratura") or {}).get("tarjeta", {}).get("declarado_clp") if turno["estado"] == "cerrado" else None
        sistema = int(totales["por_medio_clp"]["tarjeta"])
        return {"turno_id": turno_id, "sucursal_id": turno["sucursal_id"], "estado_turno": turno["estado"], "simulado": True,
                "sistema_tarjeta_clp": sistema, "conciliado_getnet_clp": conciliado, "pendiente_getnet_clp": pendiente,
                "con_diferencia_clp": con_diferencia, "declarado_cierre_clp": declarado,
                "diferencia_declarado_clp": None if declarado is None else int(declarado) - sistema, "detalle": detalle}

    # ------------------------------------------------------------------ comandos
    def decidir(self, actor: Actor, empresa_id: str, referencia: str, tipo: str, decision: str, motivo: str) -> dict:
        if decision not in DECISIONES or tipo not in ("venta", "reversa"):
            raise TransicionInvalida("la decisión debe ser aceptar_diferencia o rechazar")
        motivo = (motivo or "").strip()
        if len(motivo) < MIN_MOTIVO:
            raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT t.sucursal_id, t.resultado, t.diferencia_clp, t.decision, l.importado_por FROM getnet_transacciones t "
                "JOIN getnet_lotes l ON l.empresa_id = t.empresa_id AND l.id = t.lote_id "
                "WHERE t.empresa_id = %s AND t.referencia = %s AND t.tipo = %s FOR UPDATE OF t", (empresa_id, referencia, tipo)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, resultado, dif, previa, importador = fila
            actor.exigir("decidir_conciliacion_getnet", empresa_id, sucursal_id)
            if resultado not in NECESITAN_DECISION:
                raise TransicionInvalida(f"esa transacción está {resultado}: no tiene una diferencia que decidir")
            if previa is not None:
                raise TransicionInvalida("esa diferencia ya tiene una decisión")
            if importador == actor.usuario_id:
                raise Denegado("quien importó el lote no decide sus propias diferencias")
            self.c.execute("INSERT INTO getnet_decisiones (empresa_id, referencia, tipo, decision, diferencia_clp, motivo, decidido_por) "
                           "VALUES (%s, %s, %s, %s, %s, %s, %s)", (empresa_id, referencia, tipo, decision, dif, motivo, actor.usuario_id))
            self.c.execute("UPDATE getnet_transacciones SET decision = %s, actualizado_en = clock_timestamp() WHERE empresa_id = %s AND referencia = %s AND tipo = %s",
                           (decision, empresa_id, referencia, tipo))
            self._auditar(actor, empresa_id, sucursal_id, "decidir_conciliacion_getnet", "getnet_transaccion", referencia, motivo,
                          datos={"tipo": tipo, "decision": decision, "diferencia_clp": dif})
        return {"referencia": referencia, "tipo": tipo, "decision": decision, "diferencia_clp": dif}

    def confirmar_pago_pendiente(self, actor: Actor, empresa_id: str, referencia: str) -> dict:
        """Getnet confirmó un pago que estaba pendiente (CP-02.02): se aplica una sola vez por la ruta normal de pagos."""
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT t.sucursal_id, t.resultado, t.estado_getnet, t.monto_clp, p.cuenta_id FROM getnet_transacciones t "
                "LEFT JOIN pagos p ON p.empresa_id = t.empresa_id AND p.id = t.pago_id "
                "WHERE t.empresa_id = %s AND t.referencia = %s AND t.tipo = 'venta' FOR UPDATE OF t", (empresa_id, referencia)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, resultado, estado_g, monto, cuenta_id = fila
            actor.exigir("decidir_conciliacion_getnet", empresa_id, sucursal_id)
            if resultado == "conciliada":
                return {"referencia": referencia, "resultado": "conciliada", "aplicado": False}
            if resultado != "pago_pendiente" or estado_g != "aprobada" or cuenta_id is None:
                raise TransicionInvalida("solo se confirma un pago pendiente que Getnet ya aprobó")
            self.registrar_pago(actor, empresa_id, cuenta_id, "tarjeta", monto, referencia, "confirmado")
            self._reevaluar(empresa_id, sucursal_id, [(referencia, "venta")])
            self._auditar(actor, empresa_id, sucursal_id, "confirmar_pago_pendiente_getnet", "getnet_transaccion", referencia)
        return {"referencia": referencia, "resultado": "conciliada", "aplicado": True}
