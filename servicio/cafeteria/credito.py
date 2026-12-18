"""Facturación mensual y cobranza del crédito empresarial, SIMULADAS (RF-014, RF-043, SDD-04, CP-04.01 a CP-04.04).

La guía y sus salidas ya existen (`Nucleo.registrar_guia_emitida`). Aquí se cierra el ciclo: al terminar el período se eligen las
guías de un cliente empresa que aún no tienen factura activa, se emite UNA factura mensual (simulada) y se registran abonos.
Reglas:
* VT-02 (circuito de guía y factura con Contabilidad) sigue abierta: toda factura es `simulada` (la base lo exige) y lleva un
  folio sintético; el modo `real` se rechaza mientras no exista `EMISION_CREDITO_REAL_APROBADA=1` y, aun así, no hay emisor real.
* Facturar y cobrar solo AGREGAN registros: nunca modifican la guía, las salidas ni el kardex (el movimiento original se conserva).
* Una guía tiene como máximo una factura activa: seleccionarla de nuevo se rechaza y la factura original sigue enlazada (CP-04.04).
* Repetir una emisión con el mismo folio (recuperación de evidencia tras un corte) devuelve la misma factura (CP-04.03).
* Los documentos que se muestran son una representación SIMULADA: no tienen validez tributaria.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, timedelta

import psycopg

from ..core.permisos import Actor, Denegado, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida, _id

_PERIODO = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_FOLIO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$")
MEDIOS = ("transferencia", "cheque", "efectivo", "otro")
MIN_MOTIVO = 10
LEYENDA = "DOCUMENTO SIMULADO: sin validez tributaria (VT-02 pendiente). No es un documento del SII."


def _periodo(valor) -> tuple[str, date, date]:
    m = _PERIODO.match(valor) if isinstance(valor, str) else None
    if not m:
        raise TransicionInvalida("el período debe ser AAAA-MM")
    inicio = date(int(m.group(1)), int(m.group(2)), 1)
    siguiente = date(inicio.year + (inicio.month == 12), inicio.month % 12 + 1, 1)
    return valor, inicio, siguiente


def _entero(valor, nombre: str, minimo: int, maximo: int) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
        raise TransicionInvalida(f"{nombre} inválido")
    return valor


class Credito(Nucleo):
    # ------------------------------------------------------------------ lectura
    def _cliente(self, empresa_id: str, cliente_id: str) -> tuple:
        fila = self.c.execute("SELECT rut, razon_social, tipo, credito_autorizado FROM clientes_credito WHERE empresa_id = %s AND id = %s",
                              (empresa_id, cliente_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila

    def _elegibles(self, empresa_id: str, sucursal_id: str, cliente_id: str, ids: list[str] | None = None,
                   bloquear: bool = False) -> list[tuple]:
        """[(id, folio, monto, creado_en, folio_de_factura_activa, fecha_en_Chile)] de las guías del cliente en la sucursal."""
        filas = self.c.execute(
            "SELECT g.id, g.folio, g.monto_clp, g.creado_en, "
            "(SELECT f.folio FROM factura_mensual_guias l JOIN facturas_mensuales f ON f.empresa_id = l.empresa_id AND f.id = l.factura_id "
            " WHERE l.empresa_id = g.empresa_id AND l.guia_id = g.id AND l.activa), "
            "(g.creado_en AT TIME ZONE 'America/Santiago')::date "
            "FROM guias g WHERE g.empresa_id = %s AND g.sucursal_id = %s AND g.cliente_id = %s "
            "AND (%s::text[] IS NULL OR g.id = ANY(%s)) ORDER BY g.creado_en, g.id" + (" FOR UPDATE OF g" if bloquear else ""),
            (empresa_id, sucursal_id, cliente_id, ids, ids)).fetchall()
        return [tuple(f) for f in filas]

    def guias_elegibles(self, actor: Actor, empresa_id: str, sucursal_id: str, cliente_id: str, periodo: str) -> dict:
        actor.exigir("ver_credito", empresa_id, sucursal_id)
        _, _, siguiente = _periodo(periodo)
        self._cliente(empresa_id, cliente_id)
        lista = [g for g in self._elegibles(empresa_id, sucursal_id, cliente_id) if g[4] is None and g[5] < siguiente]
        return {"cliente_id": cliente_id, "periodo": periodo,
                "guias": [{"guia_id": g[0], "folio": g[1], "monto_clp": g[2]} for g in lista],
                "total_clp": sum(g[2] for g in lista)}

    @staticmethod
    def _estado_cobranza(factura: dict, hoy: date) -> str:
        if factura["estado"] == "anulada":
            return "anulada"
        if factura["saldo_clp"] == 0:
            return "pagada"
        if factura["vence_en"] < hoy:  # `vence_en` es una fecha mientras se calcula
            return "vencida"
        return "parcial" if factura["abonado_clp"] > 0 else "pendiente"

    def _facturas(self, empresa_id: str, sucursal_id: str, cliente_id: str | None = None, factura_id: str | None = None) -> list[dict]:
        filas = self.c.execute(
            "SELECT f.id, f.cliente_id, f.periodo, f.folio, f.monto_clp, f.plazo_dias, f.vence_en, f.estado, f.simulada, "
            "COALESCE((SELECT sum(a.monto_clp) FROM abonos_credito a WHERE a.empresa_id = f.empresa_id AND a.factura_id = f.id), 0), "
            "(SELECT array_agg(l.guia_id ORDER BY l.guia_id) FROM factura_mensual_guias l WHERE l.empresa_id = f.empresa_id "
            " AND l.factura_id = f.id AND l.activa) "
            "FROM facturas_mensuales f WHERE f.empresa_id = %s AND f.sucursal_id = %s AND (%s::text IS NULL OR f.cliente_id = %s) "
            "AND (%s::text IS NULL OR f.id = %s) ORDER BY f.periodo, f.creado_en, f.id",
            (empresa_id, sucursal_id, cliente_id, cliente_id, factura_id, factura_id)).fetchall()
        hoy, resultado = lotes.hoy(), []
        for f in filas:
            d = {"factura_id": f[0], "cliente_id": f[1], "periodo": f[2], "folio": f[3], "monto_clp": f[4], "plazo_dias": f[5],
                 "vence_en": f[6], "estado": f[7], "simulada": f[8], "abonado_clp": int(f[9]), "guias": list(f[10] or [])}
            d["saldo_clp"] = 0 if f[7] == "anulada" else f[4] - d["abonado_clp"]
            d["cobranza"] = self._estado_cobranza(d, hoy)
            d["vence_en"] = f[6].isoformat()
            resultado.append(d)
        return resultado

    def cuenta_corriente(self, actor: Actor, empresa_id: str, sucursal_id: str, cliente_id: str) -> dict:
        """Cargos por guía, lo facturado, lo abonado y el saldo exacto del cliente en la sucursal."""
        actor.exigir("ver_credito", empresa_id, sucursal_id)
        rut, razon, _, _ = self._cliente(empresa_id, cliente_id)
        guias = self._elegibles(empresa_id, sucursal_id, cliente_id)
        facturas = self._facturas(empresa_id, sucursal_id, cliente_id)
        cargos = sum(g[2] for g in guias)
        abonado = sum(f["abonado_clp"] for f in facturas if f["estado"] == "emitida")
        sin_facturar = sum(g[2] for g in guias if g[4] is None)
        return {"cliente_id": cliente_id, "rut": rut, "razon_social": razon, "cargos_por_guias_clp": cargos,
                "facturado_vigente_clp": sum(f["monto_clp"] for f in facturas if f["estado"] == "emitida"),
                "sin_facturar_clp": sin_facturar, "abonado_clp": abonado, "saldo_clp": cargos - abonado,
                "vencidas": [f["factura_id"] for f in facturas if f["cobranza"] == "vencida"], "facturas": facturas}

    # ------------------------------------------------------------------ comandos
    def facturar(self, actor: Actor, empresa_id: str, sucursal_id: str, cliente_id: str, periodo: str, *, guias: list[str] | None = None,
                 plazo_dias: int = 30, folio: str | None = None, modo: str = "simulado", real_habilitado: bool = False,
                 clave: str | None = None) -> dict:
        """Emite la factura mensual SIMULADA del cliente con las guías elegibles (o las indicadas). `folio` recupera evidencia."""
        actor.exigir("facturar_credito", empresa_id, sucursal_id)
        periodo, _, siguiente = _periodo(periodo)
        plazo_dias = _entero(plazo_dias, "plazo", 0, 120)
        if modo not in ("simulado", "real"):
            raise TransicionInvalida("el modo debe ser simulado o real")
        if modo == "real":
            raise TransicionInvalida("la emisión real de la factura mensual no está habilitada: VT-02 sin cerrar; solo se simula"
                                     if not real_habilitado else "no existe emisor real de factura mensual: solo se simula")
        if folio is not None and not (isinstance(folio, str) and _FOLIO.match(folio)):
            raise TransicionInvalida("folio inválido")
        if guias is not None and (not isinstance(guias, list) or not guias or len(set(guias)) != len(guias) or len(guias) > 500
                                  or not all(isinstance(g, str) and g for g in guias)):
            raise TransicionInvalida("la lista de guías es inválida")
        try:
            with self.c.transaction():
                _, _, _, autorizado = self._cliente(empresa_id, cliente_id)
                tipo = self.c.execute("SELECT tipo FROM clientes_credito WHERE empresa_id = %s AND id = %s", (empresa_id, cliente_id)).fetchone()[0]
                if tipo != "empresa" or not autorizado:
                    raise Denegado("la modalidad de crédito no está autorizada para ese cliente")

                def operacion() -> dict:
                    if folio:
                        previa = self._facturas_por_folio(empresa_id, folio)
                        if previa is not None:
                            if (previa["sucursal_id"], previa["cliente_id"], previa["periodo"]) != (sucursal_id, cliente_id, periodo):
                                raise TransicionInvalida("el folio pertenece a otra factura")
                            return {**previa["factura"], "repetida": True}
                    todas = self._elegibles(empresa_id, sucursal_id, cliente_id, guias, bloquear=True)
                    if guias is not None:
                        if len(todas) != len(guias):
                            raise TransicionInvalida("hay guías que no son de ese cliente en esa sucursal")
                        for g in todas:
                            if g[4] is not None:
                                raise TransicionInvalida(f"la guía {g[1]} ya está facturada en {g[4]}: no se factura dos veces")
                            if g[5] >= siguiente:
                                raise TransicionInvalida(f"la guía {g[1]} es de un período posterior")
                        elegidas = todas
                    else:
                        elegidas = [g for g in todas if g[4] is None and g[5] < siguiente]
                    if not elegidas:
                        raise TransicionInvalida("no hay guías por facturar en ese período")
                    monto = sum(g[2] for g in elegidas)
                    factura_id = _id("FMC")
                    folio_final = folio or f"SIM-FM-{periodo.replace('-', '')}-{uuid.uuid4().hex[:8].upper()}"
                    vence = lotes.hoy() + timedelta(days=plazo_dias)
                    self.c.execute(
                        "INSERT INTO facturas_mensuales (empresa_id, id, sucursal_id, cliente_id, periodo, folio, monto_clp, plazo_dias, "
                        "vence_en, creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (empresa_id, factura_id, sucursal_id, cliente_id, periodo, folio_final, monto, plazo_dias, vence, actor.usuario_id))
                    for g in elegidas:
                        self.c.execute("INSERT INTO factura_mensual_guias (empresa_id, factura_id, guia_id) VALUES (%s, %s, %s)",
                                       (empresa_id, factura_id, g[0]))
                    self._evento(empresa_id, "FacturaMensualEmitida", factura_id, factura_id,
                                 {"factura_id": factura_id, "folio": folio_final, "monto_clp": monto, "simulada": True})
                    self._auditar(actor, empresa_id, sucursal_id, "facturar_credito", "factura_mensual", factura_id,
                                  datos={"cliente": cliente_id, "periodo": periodo, "folio": folio_final, "monto": monto,
                                         "guias": [g[0] for g in elegidas], "simulada": True})
                    return {"factura_id": factura_id, "cliente_id": cliente_id, "periodo": periodo, "folio": folio_final, "monto_clp": monto,
                            "vence_en": vence.isoformat(), "guias": [g[0] for g in elegidas], "simulada": True,
                            "valida_tributariamente": False, "repetida": False}

                return self._ejecutar(empresa_id, clave, "facturar_credito",
                                      {"sucursal": sucursal_id, "cliente": cliente_id, "periodo": periodo, "guias": sorted(guias or []),
                                       "plazo": plazo_dias, "folio": folio}, operacion)
        except psycopg.errors.UniqueViolation:
            raise TransicionInvalida("esas guías ya están facturadas o ya existe una factura activa de ese período") from None

    def _facturas_por_folio(self, empresa_id: str, folio: str) -> dict | None:
        fila = self.c.execute("SELECT id, sucursal_id, cliente_id, periodo FROM facturas_mensuales WHERE empresa_id = %s AND folio = %s",
                              (empresa_id, folio)).fetchone()
        if fila is None:
            return None
        (f,) = self._facturas(empresa_id, fila[1], factura_id=fila[0])
        return {"sucursal_id": fila[1], "cliente_id": fila[2], "periodo": fila[3],
                "factura": {"factura_id": f["factura_id"], "cliente_id": f["cliente_id"], "periodo": f["periodo"], "folio": f["folio"],
                            "monto_clp": f["monto_clp"], "vence_en": f["vence_en"], "guias": f["guias"], "simulada": True,
                            "valida_tributariamente": False}}

    def registrar_abono(self, actor: Actor, empresa_id: str, factura_id: str, monto_clp, medio: str, referencia: str, *,
                        clave: str | None = None) -> dict:
        """Aplica un abono a una factura mensual. No toca guías, salidas ni kardex. La referencia externa no se repite."""
        monto_clp = _entero(monto_clp, "monto", 1, 10_000_000_000)
        if medio not in MEDIOS:
            raise TransicionInvalida("medio inválido")
        referencia = (referencia or "").strip() if isinstance(referencia, str) else ""
        if not 3 <= len(referencia) <= 60:
            raise TransicionInvalida("la referencia del abono es obligatoria (3 a 60 caracteres)")
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, monto_clp, estado FROM facturas_mensuales WHERE empresa_id = %s AND id = %s FOR UPDATE",
                                  (empresa_id, factura_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, total, estado = fila
            actor.exigir("cobrar_credito", empresa_id, sucursal_id)

            def operacion() -> dict:
                previo = self.c.execute("SELECT id, factura_id, monto_clp FROM abonos_credito WHERE empresa_id = %s AND referencia = %s",
                                        (empresa_id, referencia)).fetchone()
                if previo is not None:
                    if (previo[1], previo[2]) != (factura_id, monto_clp):
                        raise TransicionInvalida("esa referencia ya se usó en otro abono")
                    return {"abono_id": previo[0], "repetido": True, **self._saldo(empresa_id, factura_id, total)}
                if estado != "emitida":
                    raise TransicionInvalida("la factura está anulada")
                saldo = total - self._abonado(empresa_id, factura_id)
                if monto_clp > saldo:
                    raise TransicionInvalida(f"el abono supera el saldo de la factura (${saldo})")
                abono_id = _id("ABC")
                self.c.execute("INSERT INTO abonos_credito (empresa_id, id, factura_id, monto_clp, medio, referencia, creado_por) "
                               "VALUES (%s, %s, %s, %s, %s, %s, %s)", (empresa_id, abono_id, factura_id, monto_clp, medio, referencia, actor.usuario_id))
                self._auditar(actor, empresa_id, sucursal_id, "abonar_credito", "factura_mensual", factura_id,
                              datos={"abono": abono_id, "monto": monto_clp, "medio": medio})
                return {"abono_id": abono_id, "repetido": False, **self._saldo(empresa_id, factura_id, total)}

            return self._ejecutar(empresa_id, clave, "abonar_credito",
                                  {"factura": factura_id, "monto": monto_clp, "medio": medio, "referencia": referencia}, operacion)

    def _abonado(self, empresa_id: str, factura_id: str) -> int:
        (v,) = self.c.execute("SELECT COALESCE(sum(monto_clp), 0) FROM abonos_credito WHERE empresa_id = %s AND factura_id = %s",
                              (empresa_id, factura_id)).fetchone()
        return int(v)

    def _saldo(self, empresa_id: str, factura_id: str, total: int) -> dict:
        abonado = self._abonado(empresa_id, factura_id)
        return {"factura_id": factura_id, "abonado_clp": abonado, "saldo_clp": total - abonado, "pagada": total - abonado == 0}

    def anular_factura(self, actor: Actor, empresa_id: str, factura_id: str, motivo: str) -> dict:
        """Anula una factura SIN abonos y libera sus guías para volver a facturarlas. La guía y su salida no cambian."""
        motivo = (motivo or "").strip() if isinstance(motivo, str) else ""
        if len(motivo) < MIN_MOTIVO:
            raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, estado FROM facturas_mensuales WHERE empresa_id = %s AND id = %s FOR UPDATE",
                                  (empresa_id, factura_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, estado = fila
            actor.exigir("anular_factura_credito", empresa_id, sucursal_id)
            if estado != "emitida":
                raise TransicionInvalida("la factura ya está anulada")
            if self._abonado(empresa_id, factura_id) > 0:
                raise TransicionInvalida("la factura tiene abonos: la corrección se hace con un procedimiento validado (VT-02)")
            self.c.execute("UPDATE facturas_mensuales SET estado = 'anulada', motivo_anulacion = %s, anulada_por = %s, "
                           "anulada_en = clock_timestamp() WHERE empresa_id = %s AND id = %s", (motivo, actor.usuario_id, empresa_id, factura_id))
            self.c.execute("UPDATE factura_mensual_guias SET activa = false WHERE empresa_id = %s AND factura_id = %s", (empresa_id, factura_id))
            self._auditar(actor, empresa_id, sucursal_id, "anular_factura_credito", "factura_mensual", factura_id, motivo)
        return {"factura_id": factura_id, "estado": "anulada"}

    # ------------------------------------------------------------------ documentos simulados (RF-043)
    def _emisor(self, empresa_id: str) -> dict:
        rut, razon = self.c.execute("SELECT rut, razon_social FROM empresas WHERE id = %s", (empresa_id,)).fetchone()
        return {"rut": rut, "razon_social": razon, "emisor_simulado": True}

    def documento_guia(self, actor: Actor, empresa_id: str, guia_id: str) -> dict:
        fila = self.c.execute("SELECT sucursal_id, cliente_id, folio, monto_clp, creado_en FROM guias WHERE empresa_id = %s AND id = %s",
                              (empresa_id, guia_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        sucursal_id, cliente_id, folio, monto, creada = fila
        actor.exigir("ver_credito", empresa_id, sucursal_id)
        rut, razon, _, _ = self._cliente(empresa_id, cliente_id)
        lineas = self.c.execute(
            "SELECT l.producto_id, l.precio_unitario_clp, count(*) FROM guia_unidades gu JOIN unidades_consumo u ON u.empresa_id = gu.empresa_id "
            "AND u.id = gu.unidad_id JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "WHERE gu.empresa_id = %s AND gu.guia_id = %s GROUP BY l.producto_id, l.precio_unitario_clp ORDER BY l.producto_id",
            (empresa_id, guia_id)).fetchall()
        return {"tipo": "guia_de_despacho", "folio": folio, "emitida_en": creada.isoformat(), "emisor": self._emisor(empresa_id),
                "receptor": {"rut": rut, "razon_social": razon},
                "lineas": [{"producto_id": p, "precio_unitario_clp": pr, "cantidad": int(q), "subtotal_clp": pr * int(q)} for p, pr, q in lineas],
                "total_clp": monto, "simulado": True, "valido_tributariamente": False, "leyenda": LEYENDA}

    def documento_factura(self, actor: Actor, empresa_id: str, factura_id: str) -> dict:
        fila = self.c.execute("SELECT sucursal_id, cliente_id FROM facturas_mensuales WHERE empresa_id = %s AND id = %s",
                              (empresa_id, factura_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        sucursal_id, cliente_id = fila
        actor.exigir("ver_credito", empresa_id, sucursal_id)
        (f,) = self._facturas(empresa_id, sucursal_id, factura_id=factura_id)
        rut, razon, _, _ = self._cliente(empresa_id, cliente_id)
        guias = self.c.execute("SELECT g.id, g.folio, g.monto_clp FROM factura_mensual_guias l JOIN guias g ON g.empresa_id = l.empresa_id "
                               "AND g.id = l.guia_id WHERE l.empresa_id = %s AND l.factura_id = %s ORDER BY g.folio",
                               (empresa_id, factura_id)).fetchall()
        return {"tipo": "factura_mensual", "folio": f["folio"], "periodo": f["periodo"], "estado": f["estado"], "emisor": self._emisor(empresa_id),
                "receptor": {"rut": rut, "razon_social": razon},
                "guias": [{"guia_id": g, "folio": fo, "monto_clp": m} for g, fo, m in guias],
                "total_clp": f["monto_clp"], "abonado_clp": f["abonado_clp"], "saldo_clp": f["saldo_clp"], "vence_en": f["vence_en"],
                "cobranza": f["cobranza"], "simulado": True, "valido_tributariamente": False, "leyenda": LEYENDA}
