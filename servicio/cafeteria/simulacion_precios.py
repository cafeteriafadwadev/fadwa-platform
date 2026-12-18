"""Simulación de precios (RF-081, SDD-14, CA-14.06).

Estima la contribución de un producto en un local para uno o más escenarios: (precio neto - costo variable neto) x unidades.
Reglas:
* Todo en CLP enteros y `Decimal` (nunca `float`). El costo variable sale del costo indicado o, si no se indica, del costo
  histórico (receta x último costo de compra vigente); el origen queda anotado.
* La elasticidad es explícita. Con elasticidad desconocida NO se predice volumen: se muestra sensibilidad (cuántas unidades
  harían falta para igualar la contribución actual a cada precio). Un escenario sin unidades y sin elasticidad no tiene contribución.
* El benchmark (precio de otros locales) es solo contexto: nunca entra al cálculo ni a la recomendación, y no existe forma de
  igualarlo automáticamente (`igualacion_automatica` es siempre falso).
* La recomendación es un rango con vigencia y SIEMPRE requiere revisión humana. Aprobarla o rechazarla es un paso aparte, de otra
  persona, y NO cambia carta, precios ni recetas: un cambio de precio sigue siendo el flujo de RF-010 (`aplicado` es siempre falso).
* Cada simulación nueva del mismo producto y local sube la versión; todo es de solo inserción.
"""
from __future__ import annotations

import json
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

import psycopg

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida

MAX_ESCENARIOS = 10
MIN_MOTIVO = 10
TOLERANCIA_COSTO = Decimal("0.20")
MOVIMIENTOS_SENSIBILIDAD = (-10, -5, 5, 10)  # % sobre el precio actual


def _entero(valor, nombre: str, *, minimo: int, maximo: int = 100_000_000, nulo: bool = False):
    if valor is None and nulo:
        return None
    if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
        raise TransicionInvalida(f"{nombre} inválido")
    return valor


def _a_entero(x: Decimal, redondeo=ROUND_HALF_UP) -> int:
    return int(x.to_integral_value(rounding=redondeo))


def _elasticidad(valor) -> Decimal | None:
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise TransicionInvalida("elasticidad inválida")
    try:
        e = Decimal(str(valor))
    except InvalidOperation:
        raise TransicionInvalida("elasticidad inválida") from None
    if not e.is_finite() or not Decimal("-10") <= e <= 0:
        raise TransicionInvalida("la elasticidad debe estar entre -10 y 0 (si el precio sube, la demanda no sube)")
    return e.quantize(Decimal("0.001"))


def _normalizar(escenarios) -> list[dict]:
    if not isinstance(escenarios, list) or not 1 <= len(escenarios) <= MAX_ESCENARIOS:
        raise TransicionInvalida(f"indica entre 1 y {MAX_ESCENARIOS} escenarios")
    salida = []
    for i, e in enumerate(escenarios):
        if not isinstance(e, dict) or set(e) - {"nombre", "precio_neto_clp", "unidades"}:
            raise TransicionInvalida("cada escenario solo admite nombre, precio_neto_clp y unidades")
        nombre = str(e.get("nombre") or ("Actual" if i == 0 else f"Escenario {i}")).strip()[:60]
        salida.append({"nombre": nombre, "precio_neto_clp": _entero(e.get("precio_neto_clp"), "precio neto", minimo=1),
                       "unidades": _entero(e.get("unidades"), "unidades", minimo=0, nulo=True)})
    if salida[0]["unidades"] is None:
        raise TransicionInvalida("el primer escenario es el actual y debe traer sus unidades")
    return salida


class SimulacionPrecios(Nucleo):
    # ------------------------------------------------------------------ costo histórico
    def _costo_historico(self, empresa_id: str, producto_id: str, version: int) -> int | None:
        """Costo variable de la receta con el último costo de compra de cada insumo. Un insumo sin costo conocido: desconocido."""
        total = Decimal(0)
        lineas = self.c.execute("SELECT insumo_id, cantidad FROM receta_lineas WHERE empresa_id = %s AND producto_id = %s AND version = %s",
                                (empresa_id, producto_id, version)).fetchall()
        if not lineas:
            return None
        for insumo_id, cantidad in lineas:
            costo = lotes.costo_vigente(self.c, empresa_id, insumo_id)
            if costo is None:
                return None
            total += Decimal(cantidad) * Decimal(costo)
        return _a_entero(total)

    # ------------------------------------------------------------------ cálculo
    @staticmethod
    def _calcular(escenarios: list[dict], costo: int, elasticidad: Decimal | None, benchmark: int | None) -> tuple[list[dict], list[dict]]:
        base = escenarios[0]
        p0, u0 = base["precio_neto_clp"], base["unidades"]
        contribucion_base = (p0 - costo) * u0
        calculados = []
        for i, e in enumerate(escenarios):
            p, u, origen = e["precio_neto_clp"], e["unidades"], "supuesto"
            if u is None and elasticidad is not None:
                u = max(0, _a_entero(Decimal(u0) * (1 + elasticidad * Decimal(p - p0) / Decimal(p0))))
                origen = "elasticidad"
            elif u is None:
                origen = "sin_supuesto"
            alertas = []
            if costo > p:
                alertas.append("costo_mayor_precio")
            elif costo == p:
                alertas.append("sin_margen")
            contribucion = (p - costo) * u if u is not None else None
            equilibrio = None
            if u is None and p > costo:
                equilibrio = _a_entero(Decimal(contribucion_base) / Decimal(p - costo), ROUND_CEILING)
            calculados.append({
                "nombre": e["nombre"], "es_base": i == 0, "precio_neto_clp": p, "unidades": u, "unidades_origen": origen,
                "margen_unitario_clp": p - costo, "ingreso_neto_clp": p * u if u is not None else None,
                "contribucion_clp": contribucion,
                "diferencia_vs_actual_clp": None if contribucion is None else contribucion - contribucion_base,
                "unidades_para_igualar_actual": equilibrio,
                "vs_benchmark_clp": None if benchmark is None else p - benchmark,  # solo contexto
                "alertas": alertas})
        sensibilidad = []
        for movimiento in MOVIMIENTOS_SENSIBILIDAD:
            p = _a_entero(Decimal(p0) * (100 + movimiento) / 100)
            fila = {"movimiento_precio_pct": movimiento, "precio_neto_clp": p, "unidades_para_igualar_actual": None,
                    "variacion_volumen_necesaria_pct": None, "alertas": [] if p > costo else ["costo_mayor_o_igual_al_precio"]}
            if p > costo and u0 > 0:
                necesarias = _a_entero(Decimal(contribucion_base) / Decimal(p - costo), ROUND_CEILING)
                fila["unidades_para_igualar_actual"] = necesarias
                fila["variacion_volumen_necesaria_pct"] = str(((Decimal(necesarias) / Decimal(u0) - 1) * 100).quantize(Decimal("0.1")))
            sensibilidad.append(fila)
        return calculados, sensibilidad

    # ------------------------------------------------------------------ comandos
    def simular(self, actor: Actor, empresa_id: str, sucursal_id: str, producto_id: str, escenarios, *, costo_variable_neto_clp=None,
                elasticidad=None, benchmark_neto_clp=None, vigencia_dias: int = 14, clave: str | None = None) -> dict:
        actor.exigir("simular_precios", empresa_id, sucursal_id)
        escenarios = _normalizar(escenarios)
        costo_manual = _entero(costo_variable_neto_clp, "costo variable neto", minimo=0, nulo=True)
        e = _elasticidad(elasticidad)
        benchmark = _entero(benchmark_neto_clp, "benchmark", minimo=1, nulo=True)
        vigencia_dias = _entero(vigencia_dias, "vigencia", minimo=1, maximo=90)

        def operacion() -> dict:
            fila = self.c.execute(
                "SELECT cs.version, pv.precio_clp FROM carta_sucursal cs JOIN producto_versiones pv ON pv.empresa_id = cs.empresa_id "
                "AND pv.producto_id = cs.producto_id AND pv.version = cs.version WHERE cs.empresa_id = %s AND cs.sucursal_id = %s "
                "AND cs.producto_id = %s", (empresa_id, sucursal_id, producto_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            producto_version, precio_actual = fila
            historico = self._costo_historico(empresa_id, producto_id, producto_version)
            if costo_manual is None and historico is None:
                raise TransicionInvalida("falta el costo: indica el costo variable neto o registra costos de compra de los insumos de la receta")
            costo, origen = (costo_manual, "manual") if costo_manual is not None else (historico, "historico")
            calculados, sensibilidad = self._calcular(escenarios, costo, e, benchmark)
            alertas = []
            if origen == "manual" and historico is not None and historico > 0 and \
                    abs(Decimal(costo - historico)) / Decimal(historico) > TOLERANCIA_COSTO:
                alertas.append("costo_manual_difiere_del_historico")
            if origen == "manual" and historico is None:
                alertas.append("costo_historico_desconocido")
            if e is None:
                alertas.append("elasticidad_desconocida: se muestra sensibilidad, no una predicción de volumen")
            if any("costo_mayor_precio" in c["alertas"] for c in calculados):
                alertas.append("hay escenarios con costo mayor al precio")
            candidatos = [c for c in calculados if not c["es_base"] and c["contribucion_clp"] is not None
                          and c["diferencia_vs_actual_clp"] > 0 and not c["alertas"]]
            vigente_hasta = (lotes.hoy() + timedelta(days=vigencia_dias)).isoformat()
            if candidatos:
                recomendacion = {"rango": {"precio_neto_min_clp": min(c["precio_neto_clp"] for c in candidatos),
                                           "precio_neto_max_clp": max(c["precio_neto_clp"] for c in candidatos)},
                                 "escenarios": [c["nombre"] for c in candidatos], "vigente_hasta": vigente_hasta,
                                 "confianza": "media: elasticidad explícita" if e is not None else "baja: volumen supuesto por quien simula"}
            else:
                recomendacion = {"rango": None, "motivo": "ningún escenario con margen supera la contribución actual",
                                 "vigente_hasta": vigente_hasta}
            recomendacion.update({"requiere_revision_humana": True, "aplicado": False, "igualacion_automatica": False,
                                  "benchmark_solo_contexto": True})
            supuestos = {"escenarios_pedidos": escenarios, "costo_variable_neto_clp": costo, "costo_origen": origen,
                         "costo_historico_clp": historico, "elasticidad": None if e is None else str(e),
                         "benchmark_neto_clp": benchmark, "precio_actual_bruto_clp": precio_actual, "moneda": "CLP"}
            self.c.execute("SELECT 1 FROM productos_venta WHERE empresa_id = %s AND id = %s FOR UPDATE", (empresa_id, producto_id))
            (version,) = self.c.execute("SELECT COALESCE(max(version), 0) + 1 FROM simulaciones_precio WHERE empresa_id = %s "
                                        "AND sucursal_id = %s AND producto_id = %s", (empresa_id, sucursal_id, producto_id)).fetchone()
            simulacion_id = lotes.nuevo_id("SIM")
            self.c.execute(
                "INSERT INTO simulaciones_precio (empresa_id, id, sucursal_id, producto_id, version, producto_version, precio_actual_clp, "
                "costo_variable_neto_clp, costo_origen, costo_historico_clp, elasticidad, benchmark_neto_clp, vigencia_dias, supuestos, "
                "escenarios, sensibilidad, recomendacion, alertas, creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, %s, %s, %s)",
                (empresa_id, simulacion_id, sucursal_id, producto_id, version, producto_version, precio_actual, costo, origen, historico,
                 e, benchmark, vigencia_dias, json.dumps(supuestos), json.dumps(calculados), json.dumps(sensibilidad),
                 json.dumps(recomendacion), json.dumps(alertas, ensure_ascii=False), actor.usuario_id))
            self._auditar(actor, empresa_id, sucursal_id, "simular_precio", "producto", producto_id,
                          datos={"simulacion": simulacion_id, "version": version, "escenarios": len(calculados), "costo_origen": origen,
                                 "con_rango": recomendacion["rango"] is not None})
            return {"simulacion_id": simulacion_id, "producto_id": producto_id, "sucursal_id": sucursal_id, "version": version,
                    "supuestos": supuestos, "escenarios": calculados, "sensibilidad": sensibilidad, "recomendacion": recomendacion,
                    "alertas": alertas, "estado": "pendiente_de_revision", "precios_modificados": 0}

        cuerpo = {"sucursal": sucursal_id, "producto": producto_id, "escenarios": escenarios, "costo": costo_manual,
                  "elasticidad": None if e is None else str(e), "benchmark": benchmark, "vigencia": vigencia_dias}
        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "simular_precio", cuerpo, operacion)

    def decidir(self, actor: Actor, empresa_id: str, simulacion_id: str, decision: str, motivo: str | None) -> dict:
        """Aprueba o rechaza la recomendación. No cambia precios: un cambio de precio es el flujo de RF-010."""
        if decision not in ("aprobada", "rechazada"):
            raise TransicionInvalida("la decisión debe ser aprobada o rechazada")
        motivo = (motivo or "").strip()
        if len(motivo) < MIN_MOTIVO:
            raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, producto_id, creado_por, recomendacion FROM simulaciones_precio "
                                  "WHERE empresa_id = %s AND id = %s FOR SHARE", (empresa_id, simulacion_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, producto_id, creador, recomendacion = fila
            actor.exigir("aprobar_simulacion", empresa_id, sucursal_id)
            if actor.usuario_id == creador:
                raise TransicionInvalida("quien simula no decide su propia simulación: la revisa otra persona")
            if decision == "aprobada":
                if recomendacion.get("rango") is None:
                    raise TransicionInvalida("no hay un rango recomendado que aprobar")
                if lotes.hoy().isoformat() > recomendacion["vigente_hasta"]:
                    raise TransicionInvalida("la recomendación venció: simula de nuevo")
            try:
                with self.c.transaction():
                    self.c.execute("INSERT INTO simulacion_precio_decisiones (empresa_id, simulacion_id, decision, motivo, actor) "
                                   "VALUES (%s, %s, %s, %s, %s)", (empresa_id, simulacion_id, decision, motivo, actor.usuario_id))
            except psycopg.errors.UniqueViolation:
                raise TransicionInvalida("esa simulación ya tiene una decisión") from None
            self._auditar(actor, empresa_id, sucursal_id, f"simulacion_precio_{decision}", "producto", producto_id, motivo,
                          datos={"simulacion": simulacion_id})
        return {"simulacion_id": simulacion_id, "decision": decision, "aplicado": False, "precios_modificados": 0,
                "nota": "La decisión no cambia la carta. Para cambiar un precio usa el flujo de precios (RF-010)."}

    # ------------------------------------------------------------------ consultas
    def ver(self, actor: Actor, empresa_id: str, simulacion_id: str) -> dict:
        fila = self.c.execute(
            "SELECT s.sucursal_id, s.producto_id, s.version, s.supuestos, s.escenarios, s.sensibilidad, s.recomendacion, s.alertas, "
            "s.creado_por, s.creado_en, d.decision, d.motivo, d.actor, d.creado_en FROM simulaciones_precio s "
            "LEFT JOIN simulacion_precio_decisiones d ON d.empresa_id = s.empresa_id AND d.simulacion_id = s.id "
            "WHERE s.empresa_id = %s AND s.id = %s", (empresa_id, simulacion_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        actor.exigir("simular_precios", empresa_id, fila[0])
        return {"simulacion_id": simulacion_id, "sucursal_id": fila[0], "producto_id": fila[1], "version": fila[2], "supuestos": fila[3],
                "escenarios": fila[4], "sensibilidad": fila[5], "recomendacion": fila[6], "alertas": fila[7], "creado_por": fila[8],
                "creado_en": fila[9].isoformat(),
                "decision": None if fila[10] is None else {"decision": fila[10], "motivo": fila[11], "actor": fila[12],
                                                           "fecha": fila[13].isoformat()}}

    def listar(self, actor: Actor, empresa_id: str, sucursal_id: str, producto_id: str) -> list[dict]:
        actor.exigir("simular_precios", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT s.id, s.version, s.creado_por, s.creado_en, s.recomendacion, d.decision FROM simulaciones_precio s "
            "LEFT JOIN simulacion_precio_decisiones d ON d.empresa_id = s.empresa_id AND d.simulacion_id = s.id "
            "WHERE s.empresa_id = %s AND s.sucursal_id = %s AND s.producto_id = %s ORDER BY s.version DESC LIMIT 100",
            (empresa_id, sucursal_id, producto_id)).fetchall()
        return [{"simulacion_id": f[0], "version": f[1], "creado_por": f[2], "creado_en": f[3].isoformat(), "rango": f[4].get("rango"),
                 "vigente_hasta": f[4].get("vigente_hasta"), "decision": f[5]} for f in filas]
