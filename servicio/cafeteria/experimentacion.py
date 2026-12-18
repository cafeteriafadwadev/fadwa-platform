"""Experimentación comercial (RF-083, SDD-14, CA-14.08).

Un experimento se planifica ANTES de ejecutarse: hipótesis, KPI primario, período, base comparable, grupo comparable, reglas de
exclusión, mínimo de evidencia y presupuesto. El plan se versiona (solo inserción) y no se puede iniciar sin esos campos. Mientras
corre se registran exposición y decisión; cancelar conserva toda la historia. Al cerrar, las métricas salen de las ventas
liquidadas del POS (solo lectura) y se reconcilian contra su detalle y el kardex.

Reglas de lectura:
* Una comparación entre dos períodos NO prueba causalidad: el resultado lo dice siempre (`causalidad = no_atribuible`).
* Queda `inconcluso` si el período no terminó, si la base o el período no alcanzan el mínimo de evidencia, si el KPI de margen no
  puede calcularse (costo desconocido) o si se declaró una promoción simultánea.
* Estacionalidad (otra mezcla de días de la semana), quiebres de stock y falta de conciliación no invalidan el resultado, pero
  quedan escritos como limitaciones.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from decimal import Decimal

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida, _id

KPIS = ("ventas_netas_clp", "unidades", "cuentas", "margen_clp")
CAMPOS_PLAN = ("hipotesis", "kpi_primario", "periodo_desde", "periodo_hasta", "base_desde", "base_hasta", "grupo_comparable",
               "exclusiones", "minimo_dias_evidencia", "presupuesto_clp")
MIN_TEXTO = 10
UMBRAL_ESTACIONALIDAD = Decimal("0.10")
LECTURA = "Diferencia observada entre dos períodos. No demuestra causalidad: otros factores pudieron cambiar."


def _fecha(valor, nombre: str) -> date:
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    try:
        return date.fromisoformat(str(valor))
    except ValueError:
        raise TransicionInvalida(f"{nombre} debe ser una fecha AAAA-MM-DD") from None


def validar_plan(datos: dict) -> dict:
    """Devuelve el plan normalizado o falla listando TODO lo que falta o está mal (no se ejecuta un plan incompleto)."""
    if not isinstance(datos, dict):
        raise TransicionInvalida("el plan debe ser un objeto")
    faltan = [c for c in CAMPOS_PLAN if datos.get(c) in (None, "", [])]
    if faltan:
        raise TransicionInvalida("el plan está incompleto, faltan: " + ", ".join(faltan))
    plan = {}
    hipotesis = str(datos["hipotesis"]).strip()
    grupo = str(datos["grupo_comparable"]).strip()
    if len(hipotesis) < MIN_TEXTO or len(grupo) < 5:
        raise TransicionInvalida(f"la hipótesis (mín. {MIN_TEXTO} letras) y el grupo comparable (mín. 5) deben ser claros")
    if datos["kpi_primario"] not in KPIS:
        raise TransicionInvalida("el KPI primario debe ser " + ", ".join(KPIS))
    exclusiones = datos["exclusiones"]
    if not isinstance(exclusiones, list) or not all(isinstance(e, str) and e.strip() for e in exclusiones):
        raise TransicionInvalida("las reglas de exclusión deben ser una lista de textos")
    for campo in ("minimo_dias_evidencia", "presupuesto_clp"):
        v = datos[campo]
        if isinstance(v, bool) or not isinstance(v, int) or v < (1 if campo == "minimo_dias_evidencia" else 0) or v > 10_000_000_000:
            raise TransicionInvalida(f"{campo} inválido")
    pd, ph, bd, bh = (_fecha(datos[c], c) for c in ("periodo_desde", "periodo_hasta", "base_desde", "base_hasta"))
    if pd > ph or bd > bh:
        raise TransicionInvalida("el período y la base deben tener inicio anterior o igual al fin")
    if bh >= pd:
        raise TransicionInvalida("la base comparable debe terminar antes de que empiece el período")
    if (ph - pd).days + 1 < datos["minimo_dias_evidencia"] or (bh - bd).days + 1 < datos["minimo_dias_evidencia"]:
        raise TransicionInvalida("el período y la base deben durar al menos el mínimo de días de evidencia")
    plan.update(hipotesis=hipotesis, kpi_primario=datos["kpi_primario"], periodo_desde=pd, periodo_hasta=ph, base_desde=bd,
                base_hasta=bh, grupo_comparable=grupo, exclusiones=[e.strip() for e in exclusiones],
                minimo_dias_evidencia=datos["minimo_dias_evidencia"], presupuesto_clp=datos["presupuesto_clp"])
    return plan


def _json(plan: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in plan.items()}


def _dias(desde: date, hasta: date) -> list[date]:
    return [desde + timedelta(days=i) for i in range((hasta - desde).days + 1)]


def _composicion(desde: date, hasta: date) -> list[Decimal]:
    dias = _dias(desde, hasta)
    return [Decimal(sum(1 for d in dias if d.weekday() == w)) / Decimal(len(dias)) for w in range(7)]


class Experimentacion(Nucleo):
    # ------------------------------------------------------------------ lectura del POS (solo lectura)
    def _medir(self, empresa_id: str, sucursal_id: str, desde: date, hasta: date) -> dict:
        dia = "(c.liquidada_en AT TIME ZONE 'America/Santiago')::date"
        cuentas, ventas, dias_con_ventas = self.c.execute(
            f"SELECT count(*), COALESCE(sum(c.total_clp), 0), count(DISTINCT {dia}) FROM cuentas c "
            f"WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.estado = 'liquidada' AND {dia} BETWEEN %s AND %s",
            (empresa_id, sucursal_id, desde, hasta)).fetchone()
        unidades, detalle = self.c.execute(
            f"SELECT COALESCE(sum(l.cantidad), 0), COALESCE(sum(l.cantidad * l.precio_unitario_clp), 0) FROM lineas_cuenta l "
            f"JOIN cuentas c ON c.empresa_id = l.empresa_id AND c.id = l.cuenta_id "
            f"WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.estado = 'liquidada' AND {dia} BETWEEN %s AND %s",
            (empresa_id, sucursal_id, desde, hasta)).fetchone()
        movimientos, sin_costo, quiebres, costo = self.c.execute(
            f"SELECT count(*), count(*) FILTER (WHERE k.costo_unitario_clp IS NULL), count(*) FILTER (WHERE k.sin_lote), "
            f"COALESCE(sum(-k.cantidad * k.costo_unitario_clp), 0) FROM movimientos_kardex k "
            f"JOIN salidas_inventario s ON s.empresa_id = k.empresa_id AND s.id = k.salida_id "
            f"JOIN unidades_consumo u ON u.empresa_id = s.empresa_id AND u.id = s.unidad_id "
            f"JOIN cuentas c ON c.empresa_id = u.empresa_id AND c.id = u.cuenta_id "
            f"WHERE k.empresa_id = %s AND k.sucursal_id = %s AND k.causa = 'venta' AND c.estado = 'liquidada' AND {dia} BETWEEN %s AND %s",
            (empresa_id, sucursal_id, desde, hasta)).fetchone()
        margen = int(ventas - Decimal(costo)) if movimientos and not sin_costo else None
        return {"cuentas": int(cuentas), "ventas_netas_clp": int(ventas), "unidades": int(unidades), "dias_con_ventas": int(dias_con_ventas),
                "dias_calendario": (hasta - desde).days + 1, "costo_clp": int(costo) if margen is not None else None,
                "margen_clp": margen, "quiebres": int(quiebres), "movimientos_costo": int(movimientos),
                "detalle_clp": int(detalle), "diferencia_detalle_clp": int(ventas) - int(detalle)}

    # ------------------------------------------------------------------ comandos
    def _experimento(self, empresa_id: str, experimento_id: str, *, bloquear: bool = True) -> tuple[str, str, int]:
        fila = self.c.execute("SELECT sucursal_id, estado, version_vigente FROM experimentos WHERE empresa_id = %s AND id = %s"
                              + (" FOR UPDATE" if bloquear else ""), (empresa_id, experimento_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila

    def _registrar_evento(self, empresa_id: str, experimento_id: str, tipo: str, datos: dict, actor: Actor) -> None:
        self.c.execute("INSERT INTO experimento_eventos (empresa_id, experimento_id, tipo, datos, actor) VALUES (%s, %s, %s, %s, %s)",
                       (empresa_id, experimento_id, tipo, json.dumps(datos, ensure_ascii=False, default=str), actor.usuario_id))

    def _guardar_plan(self, actor: Actor, empresa_id: str, experimento_id: str, version: int, plan: dict) -> None:
        self.c.execute(
            "INSERT INTO experimento_planes (empresa_id, experimento_id, version, hipotesis, kpi_primario, periodo_desde, periodo_hasta, "
            "base_desde, base_hasta, grupo_comparable, exclusiones, minimo_dias_evidencia, presupuesto_clp, actor) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, experimento_id, version, plan["hipotesis"], plan["kpi_primario"], plan["periodo_desde"], plan["periodo_hasta"],
             plan["base_desde"], plan["base_hasta"], plan["grupo_comparable"], json.dumps(plan["exclusiones"], ensure_ascii=False),
             plan["minimo_dias_evidencia"], plan["presupuesto_clp"], actor.usuario_id))
        self._registrar_evento(empresa_id, experimento_id, "plan", {"version": version, **_json(plan)}, actor)

    def planear(self, actor: Actor, empresa_id: str, sucursal_id: str, datos: dict, *, experimento_id: str | None = None,
                clave: str | None = None) -> dict:
        """Crea un experimento con su plan v1, o (con `experimento_id`) agrega una versión nueva mientras siga en `plan`."""
        actor.exigir("planear_experimento", empresa_id, sucursal_id)
        plan = validar_plan(datos)

        def operacion() -> dict:
            if experimento_id is None:
                nuevo = _id("EXP")
                self.c.execute("INSERT INTO experimentos (empresa_id, id, sucursal_id, creado_por) VALUES (%s, %s, %s, %s)",
                               (empresa_id, nuevo, sucursal_id, actor.usuario_id))
                version, destino = 1, nuevo
            else:
                suc, estado, vigente = self._experimento(empresa_id, experimento_id)
                if suc != sucursal_id:
                    raise NoEncontrado("recurso no encontrado")
                if estado != "plan":
                    raise TransicionInvalida(f"el plan ya no se puede cambiar: el experimento está {estado}")
                version, destino = vigente + 1, experimento_id
                self.c.execute("UPDATE experimentos SET version_vigente = %s, actualizado_en = clock_timestamp() "
                               "WHERE empresa_id = %s AND id = %s", (version, empresa_id, destino))
            self._guardar_plan(actor, empresa_id, destino, version, plan)
            self._auditar(actor, empresa_id, sucursal_id, "planear_experimento", "experimento", destino,
                          datos={"version": version, "kpi": plan["kpi_primario"], "presupuesto_clp": plan["presupuesto_clp"]})
            return {"experimento_id": destino, "version": version, "estado": "plan"}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "planear_experimento", {"sucursal": sucursal_id, "id": experimento_id,
                                                                            "plan": _json(plan)}, operacion)

    def _transicion(self, actor: Actor, empresa_id: str, experimento_id: str, permiso: str, desde: tuple, hacia: str | None) -> tuple[str, int]:
        sucursal_id, estado, version = self._experimento(empresa_id, experimento_id)
        actor.exigir(permiso, empresa_id, sucursal_id)
        if estado not in desde:
            raise TransicionInvalida(f"no se puede desde el estado {estado}")
        if hacia:
            self.c.execute("UPDATE experimentos SET estado = %s, actualizado_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                           (hacia, empresa_id, experimento_id))
        return sucursal_id, version

    def iniciar(self, actor: Actor, empresa_id: str, experimento_id: str) -> dict:
        with self.c.transaction():
            sucursal_id, version = self._transicion(actor, empresa_id, experimento_id, "planear_experimento", ("plan",), "en_ejecucion")
            self._registrar_evento(empresa_id, experimento_id, "inicio", {"plan_version": version}, actor)
            self._auditar(actor, empresa_id, sucursal_id, "iniciar_experimento", "experimento", experimento_id, datos={"plan_version": version})
        return {"experimento_id": experimento_id, "estado": "en_ejecucion", "plan_version": version}

    def registrar_exposicion(self, actor: Actor, empresa_id: str, experimento_id: str, fecha, descripcion: str, expuestos: int,
                             *, promocion_simultanea: bool = False) -> dict:
        descripcion = (descripcion or "").strip()
        if len(descripcion) < 5 or isinstance(expuestos, bool) or not isinstance(expuestos, int) or expuestos < 0:
            raise TransicionInvalida("describe la exposición y cuántos clientes o días se expusieron")
        dia = _fecha(fecha, "fecha")
        with self.c.transaction():
            sucursal_id, version = self._transicion(actor, empresa_id, experimento_id, "registrar_resultado_experimento", ("en_ejecucion",), None)
            self._registrar_evento(empresa_id, experimento_id, "exposicion", {"fecha": dia.isoformat(), "descripcion": descripcion, "expuestos": expuestos,
                                                                    "promocion_simultanea": bool(promocion_simultanea)}, actor)
        return {"experimento_id": experimento_id, "registrado": True}

    def registrar_decision(self, actor: Actor, empresa_id: str, experimento_id: str, decision: str, motivo: str) -> dict:
        decision, motivo = (decision or "").strip(), (motivo or "").strip()
        if len(decision) < 5 or len(motivo) < MIN_TEXTO:
            raise TransicionInvalida("escribe la decisión y su motivo")
        with self.c.transaction():
            sucursal_id, _ = self._transicion(actor, empresa_id, experimento_id, "registrar_resultado_experimento",
                                              ("en_ejecucion", "concluido", "inconcluso"), None)
            self._registrar_evento(empresa_id, experimento_id, "decision", {"decision": decision, "motivo": motivo}, actor)
            self._auditar(actor, empresa_id, sucursal_id, "decidir_experimento", "experimento", experimento_id, motivo, datos={"decision": decision})
        return {"experimento_id": experimento_id, "registrado": True}

    def cancelar(self, actor: Actor, empresa_id: str, experimento_id: str, motivo: str) -> dict:
        motivo = (motivo or "").strip()
        if len(motivo) < MIN_TEXTO:
            raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_TEXTO} letras")
        with self.c.transaction():
            sucursal_id, _ = self._transicion(actor, empresa_id, experimento_id, "planear_experimento", ("plan", "en_ejecucion"), "cancelado")
            self._registrar_evento(empresa_id, experimento_id, "cancelacion", {"motivo": motivo}, actor)
            self._auditar(actor, empresa_id, sucursal_id, "cancelar_experimento", "experimento", experimento_id, motivo)
        return {"experimento_id": experimento_id, "estado": "cancelado", "historia_conservada": True}

    def cerrar(self, actor: Actor, empresa_id: str, experimento_id: str, *, hoy: date | None = None) -> dict:
        """Calcula el resultado con las ventas liquidadas del POS (solo lectura). Un experimento con base incompleta queda inconcluso."""
        hoy = hoy or lotes.hoy()
        with self.c.transaction():
            sucursal_id, estado, version = self._experimento(empresa_id, experimento_id)
            actor.exigir("registrar_resultado_experimento", empresa_id, sucursal_id)
            if estado != "en_ejecucion":
                raise TransicionInvalida(f"solo se cierra un experimento en ejecución (está {estado})")
            p = self.c.execute("SELECT kpi_primario, periodo_desde, periodo_hasta, base_desde, base_hasta, minimo_dias_evidencia "
                               "FROM experimento_planes WHERE empresa_id = %s AND experimento_id = %s AND version = %s",
                               (empresa_id, experimento_id, version)).fetchone()
            kpi, pd, ph, bd, bh, minimo = p
            base, periodo = self._medir(empresa_id, sucursal_id, bd, bh), self._medir(empresa_id, sucursal_id, pd, ph)
            promociones = self.c.execute("SELECT count(*) FROM experimento_eventos WHERE empresa_id = %s AND experimento_id = %s "
                                         "AND tipo = 'exposicion' AND (datos->>'promocion_simultanea')::boolean", (empresa_id, experimento_id)).fetchone()[0]
            inconcluso, limitaciones = [], []
            if hoy <= ph:
                inconcluso.append("el período del experimento aún no termina")
            if base["dias_con_ventas"] < minimo:
                inconcluso.append(f"la base tiene {base['dias_con_ventas']} días con ventas y el plan exige {minimo}")
            if periodo["dias_con_ventas"] < minimo:
                inconcluso.append(f"el período tiene {periodo['dias_con_ventas']} días con ventas y el plan exige {minimo}")
            if kpi == "margen_clp" and (base["margen_clp"] is None or periodo["margen_clp"] is None):
                inconcluso.append("el margen no se puede calcular: hay ventas sin costo conocido")
            if promociones:
                inconcluso.append("se declaró una promoción simultánea: no se puede separar su efecto")
            cb, cp = _composicion(bd, bh), _composicion(pd, ph)
            if max(abs(a - b) for a, b in zip(cb, cp)) > UMBRAL_ESTACIONALIDAD:
                limitaciones.append("estacionalidad: la mezcla de días de la semana de la base y del período es distinta")
            if base["dias_calendario"] != periodo["dias_calendario"]:
                limitaciones.append("la base y el período no duran lo mismo: se comparan promedios por día calendario")
            if base["quiebres"] or periodo["quiebres"]:
                limitaciones.append(f"quiebres de stock: {base['quiebres']} en la base y {periodo['quiebres']} en el período (ventas sin lote)")
            for nombre, m in (("base", base), ("período", periodo)):
                if m["diferencia_detalle_clp"]:
                    limitaciones.append(f"las ventas de {nombre} no concilian con su detalle por ${m['diferencia_detalle_clp']}")
            if kpi != "margen_clp" and (base["margen_clp"] is None or periodo["margen_clp"] is None):
                limitaciones.append("margen no disponible: hay ventas sin costo conocido")
            vb, vp = base[kpi], periodo[kpi]
            por_dia = {"base": (Decimal(vb) / base["dias_calendario"]).quantize(Decimal("0.01")) if vb is not None else None,
                       "periodo": (Decimal(vp) / periodo["dias_calendario"]).quantize(Decimal("0.01")) if vp is not None else None}
            diferencia = {"kpi": kpi, "base": vb, "periodo": vp,
                          "por_dia_base": str(por_dia["base"]) if por_dia["base"] is not None else None,
                          "por_dia_periodo": str(por_dia["periodo"]) if por_dia["periodo"] is not None else None}
            if por_dia["base"] and por_dia["periodo"] is not None:
                diferencia["variacion_por_dia_pct"] = str(((por_dia["periodo"] - por_dia["base"]) / por_dia["base"] * 100).quantize(Decimal("0.1")))
            metricas = {"base": base, "periodo": periodo, "comparacion": diferencia, "causalidad": "no_atribuible", "lectura": LECTURA}
            reconciliacion = {"fuente": "ventas liquidadas del POS (solo lectura)",
                              "ventas_base_clp": base["ventas_netas_clp"], "detalle_base_clp": base["detalle_clp"],
                              "ventas_periodo_clp": periodo["ventas_netas_clp"], "detalle_periodo_clp": periodo["detalle_clp"],
                              "concilia": not base["diferencia_detalle_clp"] and not periodo["diferencia_detalle_clp"]}
            resultado = "inconcluso" if inconcluso else "concluido"
            if inconcluso:
                limitaciones = [f"INCONCLUSO: {m}" for m in inconcluso] + limitaciones
            self.c.execute("INSERT INTO experimento_resultados (empresa_id, experimento_id, plan_version, estado, metricas, limitaciones, "
                           "reconciliacion, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                           (empresa_id, experimento_id, version, resultado, json.dumps(metricas, ensure_ascii=False, default=str),
                            json.dumps(limitaciones, ensure_ascii=False), json.dumps(reconciliacion, ensure_ascii=False, default=str), actor.usuario_id))
            self.c.execute("UPDATE experimentos SET estado = %s, actualizado_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                           (resultado, empresa_id, experimento_id))
            self._auditar(actor, empresa_id, sucursal_id, "cerrar_experimento", "experimento", experimento_id,
                          datos={"estado": resultado, "plan_version": version, "limitaciones": len(limitaciones)})
        return {"experimento_id": experimento_id, "estado": resultado, "plan_version": version,
                "metricas": json.loads(json.dumps(metricas, default=str)), "limitaciones": limitaciones, "reconciliacion": reconciliacion}

    # ------------------------------------------------------------------ lectura
    def ver(self, actor: Actor, empresa_id: str, experimento_id: str) -> dict:
        sucursal_id, estado, version = self._experimento(empresa_id, experimento_id, bloquear=False)
        actor.exigir("ver_experimentos", empresa_id, sucursal_id)
        planes = self.c.execute("SELECT version, hipotesis, kpi_primario, periodo_desde, periodo_hasta, base_desde, base_hasta, grupo_comparable, "
                                "exclusiones, minimo_dias_evidencia, presupuesto_clp, actor, creado_en FROM experimento_planes "
                                "WHERE empresa_id = %s AND experimento_id = %s ORDER BY version", (empresa_id, experimento_id)).fetchall()
        campos = ("version", "hipotesis", "kpi_primario", "periodo_desde", "periodo_hasta", "base_desde", "base_hasta", "grupo_comparable",
                  "exclusiones", "minimo_dias_evidencia", "presupuesto_clp", "actor", "creado_en")
        eventos = self.c.execute("SELECT tipo, datos, actor, creado_en FROM experimento_eventos WHERE empresa_id = %s AND experimento_id = %s ORDER BY id",
                                 (empresa_id, experimento_id)).fetchall()
        res = self.c.execute("SELECT plan_version, estado, metricas, limitaciones, reconciliacion, actor, creado_en FROM experimento_resultados "
                             "WHERE empresa_id = %s AND experimento_id = %s", (empresa_id, experimento_id)).fetchone()
        return {"experimento_id": experimento_id, "sucursal_id": sucursal_id, "estado": estado, "version_vigente": version,
                "planes": [json.loads(json.dumps(dict(zip(campos, p)), default=str)) for p in planes],
                "eventos": [{"tipo": t, "datos": d, "actor": a, "creado_en": e.isoformat()} for t, d, a, e in eventos],
                "resultado": None if res is None else {"plan_version": res[0], "estado": res[1], "metricas": res[2], "limitaciones": res[3],
                                                       "reconciliacion": res[4], "actor": res[5], "creado_en": res[6].isoformat()}}

    def listar(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver_experimentos", empresa_id, sucursal_id)
        filas = self.c.execute("SELECT id, estado, version_vigente, creado_por, creado_en FROM experimentos WHERE empresa_id = %s AND sucursal_id = %s "
                               "ORDER BY creado_en DESC, id DESC LIMIT 200", (empresa_id, sucursal_id)).fetchall()
        return [{"experimento_id": i, "estado": e, "version_vigente": v, "creado_por": p, "creado_en": c.isoformat()} for i, e, v, p, c in filas]
