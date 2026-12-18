"""Inteligencia comercial interna y estadísticas de ventas (RF-075, RF-053, SDD-12 CA-12.01, D-14).

Construye métricas exclusivamente desde el núcleo real (ventas liquidadas, devoluciones/bajas, salidas de inventario,
kardex y carta) sin alterar datos operativos:
* SDD-12 (CA-12.01): calcula unidades netas, ventas netas, margen de contribución de referencia (usando el precio y
  el costo congelados en cada transacción histórica: un cambio posterior de precio o costo no altera períodos pasados),
  rotación, merma, disponibilidad y demanda por producto, sucursal, período, canal y hora. Separa explícitamente
  venta, consumo, devoluciones y cobranza diferida (nunca contabiliza cobranza diferida como venta nueva). Expone
  denominador, origen, cobertura y datos faltantes; el ranking incluye productos disponibles sin ventas y distingue
  baja rotación de quiebre de stock.
* D-14 (RF-053 / RF-080): estadísticas de ventas por día, semana, mes, hora y tipo (estación), en unidades y dinero,
  con ranking, SIN descuentos ni devoluciones (caja, contabilidad e inventario sí los registran).
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from ..core.permisos import Actor, NoEncontrado
from .operacion import Nucleo, TransicionInvalida

ZONA_CHILE = ZoneInfo("America/Santiago")
AGRUPACIONES_D14 = ("dia", "semana", "mes", "hora", "tipo")
CANALES_VALIDOS = ("pos", "qr_publico", "virtual", "credito")


def _rango_fechas(desde: date | None, hasta: date | None) -> tuple[datetime, datetime, str, str]:
    hoy = datetime.now(ZONA_CHILE).date()
    d_ini = desde or (hoy - timedelta(days=29))
    d_fin = hasta or hoy
    if d_fin < d_ini:
        raise TransicionInvalida("la fecha 'hasta' no puede ser anterior a 'desde'")
    if (d_fin - d_ini).days > 366:
        raise TransicionInvalida("el período consultado no puede superar 366 días")
    ini_dt = datetime.combine(d_ini, time.min, tzinfo=ZONA_CHILE)
    fin_dt = datetime.combine(d_fin + timedelta(days=1), time.min, tzinfo=ZONA_CHILE)
    return ini_dt, fin_dt, d_ini.isoformat(), d_fin.isoformat()


def _q2(valor: Decimal) -> str:
    return str(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class InteligenciaInterna(Nucleo):
    """Consultas reproducibles de inteligencia comercial interna (SDD-12) y estadísticas D-14."""

    def _verificar_sucursal(self, empresa_id: str, sucursal_id: str) -> None:
        if self.c.execute(
            "SELECT 1 FROM sucursales WHERE empresa_id = %s AND id = %s", (empresa_id, sucursal_id)
        ).fetchone() is None:
            raise NoEncontrado("recurso no encontrado")

    def _canal_expr(self) -> str:
        return (
            "CASE "
            "WHEN EXISTS (SELECT 1 FROM pedidos_publicos pp WHERE pp.empresa_id = cu.empresa_id AND pp.cuenta_id = cu.id) THEN 'qr_publico' "
            "WHEN cu.modalidad = 'virtual' THEN 'virtual' "
            "WHEN cu.modalidad = 'credito' THEN 'credito' "
            "ELSE 'pos' END"
        )

    def _stock_por_insumo(self, empresa_id: str, sucursal_id: str) -> dict[str, Decimal]:
        return {
            ins: Decimal(saldo)
            for ins, saldo in self.c.execute(
                "SELECT insumo_id, COALESCE(sum(cantidad), 0) FROM movimientos_kardex "
                "WHERE empresa_id = %s AND sucursal_id = %s GROUP BY insumo_id",
                (empresa_id, sucursal_id),
            ).fetchall()
        }

    def _productos_sucursal(self, empresa_id: str, sucursal_id: str) -> dict[str, dict]:
        filas = self.c.execute(
            "SELECT c.producto_id, p.nombre, c.version, c.disponible, p.activo, v.estacion, v.precio_clp "
            "FROM carta_sucursal c "
            "JOIN productos_venta p ON p.empresa_id = c.empresa_id AND p.id = c.producto_id "
            "JOIN producto_versiones v ON v.empresa_id = c.empresa_id AND v.producto_id = c.producto_id AND v.version = c.version "
            "WHERE c.empresa_id = %s AND c.sucursal_id = %s ORDER BY c.producto_id",
            (empresa_id, sucursal_id),
        ).fetchall()
        recetas: dict[tuple[str, int], list[tuple[str, Decimal]]] = {}
        for pid, ver, ins, cant in self.c.execute(
            "SELECT r.producto_id, r.version, r.insumo_id, r.cantidad "
            "FROM receta_lineas r "
            "JOIN carta_sucursal c ON c.empresa_id = r.empresa_id AND c.producto_id = r.producto_id AND c.version = r.version "
            "WHERE r.empresa_id = %s AND c.sucursal_id = %s",
            (empresa_id, sucursal_id),
        ).fetchall():
            recetas.setdefault((pid, ver), []).append((ins, Decimal(cant)))
        stock = self._stock_por_insumo(empresa_id, sucursal_id)
        out: dict[str, dict] = {}
        for pid, nombre, ver, disponible, activo, estacion, precio_actual in filas:
            rec = recetas.get((pid, ver), [])
            insumos_quiebre = [ins for ins, cant in rec if stock.get(ins, Decimal(0)) < cant]
            out[pid] = {
                "producto_id": pid,
                "nombre": nombre,
                "estacion": estacion,
                "precio_vigente_clp": precio_actual,
                "disponible_carta": bool(disponible and activo),
                "tiene_receta": bool(rec),
                "quiebre_stock": bool(disponible and activo and insumos_quiebre),
                "insumos_sin_stock": insumos_quiebre,
            }
        return out

    def reporte_comercial(
        self,
        actor: Actor,
        empresa_id: str,
        sucursal_id: str,
        *,
        desde: date | None = None,
        hasta: date | None = None,
        canal: str | None = None,
        hora: int | None = None,
        estacion: str | None = None,
    ) -> dict:
        """Reporte integral SDD-12 (CA-12.01) por sucursal y período, con trazabilidad y cobertura."""
        actor.exigir("ver_inteligencia_interna", empresa_id, sucursal_id)
        self._verificar_sucursal(empresa_id, sucursal_id)
        if canal is not None and canal not in CANALES_VALIDOS:
            raise TransicionInvalida("canal inválido")
        if hora is not None and (isinstance(hora, bool) or not isinstance(hora, int) or not (0 <= hora <= 23)):
            raise TransicionInvalida("la hora debe ser un entero entre 0 y 23")
        if estacion is not None and estacion not in ("barra", "cocina", "vitrina"):
            raise TransicionInvalida("estación inválida")

        ini_dt, fin_dt, desde_iso, hasta_iso = _rango_fechas(desde, hasta)
        dias_periodo = max(1, (date.fromisoformat(hasta_iso) - date.fromisoformat(desde_iso)).days + 1)
        catalogo = self._productos_sucursal(empresa_id, sucursal_id)

        # Unidades vendidas en cuentas liquidadas o entregadas (excluyendo cuentas anuladas y crédito diferido de venta ordinaria).
        # Cada unidad conserva su precio congelado en `lineas_cuenta.precio_unitario_clp` y su costo congelado en `movimientos_kardex`.
        canal_sql = self._canal_expr()
        filas_u = self.c.execute(
            f"SELECT u.id, l.producto_id, p.nombre, l.producto_version, l.precio_unitario_clp, u.estacion, u.estado, "
            f"cu.modalidad, {canal_sql} AS canal, COALESCE(cu.liquidada_en, l.creado_en) AS fecha_evento "
            f"FROM unidades_consumo u "
            f"JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            f"JOIN cuentas cu ON cu.empresa_id = u.empresa_id AND cu.id = u.cuenta_id "
            f"JOIN productos_venta p ON p.empresa_id = l.empresa_id AND p.id = l.producto_id "
            f"WHERE u.empresa_id = %s AND u.sucursal_id = %s "
            f"AND cu.estado <> 'anulada' "
            f"AND (cu.estado = 'liquidada' OR (cu.modalidad = 'virtual' AND u.estado = 'entregada')) "
            f"AND u.estado <> 'cancelada' "
            f"AND COALESCE(cu.liquidada_en, l.creado_en) >= %s AND COALESCE(cu.liquidada_en, l.creado_en) < %s",
            (empresa_id, sucursal_id, ini_dt, fin_dt),
        ).fetchall()

        # Costo histórico real congelado por unidad de consumo vía salidas_inventario -> movimientos_kardex.
        costos_unidad: dict[str, tuple[Decimal, bool]] = {}
        for uid, costo_total, n_nulos, n_movs in self.c.execute(
            "SELECT s.unidad_id, COALESCE(sum(-mk.cantidad * mk.costo_unitario_clp), 0), "
            "count(*) FILTER (WHERE mk.costo_unitario_clp IS NULL), count(*) "
            "FROM salidas_inventario s "
            "JOIN movimientos_kardex mk ON mk.empresa_id = s.empresa_id AND mk.salida_id = s.id "
            "WHERE s.empresa_id = %s AND s.sucursal_id = %s "
            "GROUP BY s.unidad_id",
            (empresa_id, sucursal_id),
        ).fetchall():
            costos_unidad[uid] = (Decimal(costo_total), n_movs > 0 and n_nulos == 0)

        # Cobranza diferida (pagos confirmados de cuentas de crédito en el período): NUNCA se mezcla con venta nueva.
        cobranza_row = self.c.execute(
            "SELECT COALESCE(sum(p.aplicado_clp), 0), count(*) FROM pagos p "
            "JOIN cuentas cu ON cu.empresa_id = p.empresa_id AND cu.id = p.cuenta_id "
            "WHERE p.empresa_id = %s AND p.sucursal_id = %s AND cu.modalidad = 'credito' "
            "AND p.estado = 'confirmado' AND COALESCE(p.confirmado_en, p.creado_en) >= %s "
            "AND COALESCE(p.confirmado_en, p.creado_en) < %s",
            (empresa_id, sucursal_id, ini_dt, fin_dt),
        ).fetchone()
        cobranza_diferida_clp, cobranza_pagos = int(cobranza_row[0]), int(cobranza_row[1])

        # Consumo de inventario (salidas) y merma del período.
        consumo_rows = self.c.execute(
            "SELECT causa, COALESCE(sum(-cantidad), 0), COALESCE(sum(-cantidad * costo_unitario_clp), 0), "
            "count(*) FILTER (WHERE costo_unitario_clp IS NULL), count(*) "
            "FROM movimientos_kardex "
            "WHERE empresa_id = %s AND sucursal_id = %s AND cantidad < 0 "
            "AND creado_en >= %s AND creado_en < %s GROUP BY causa",
            (empresa_id, sucursal_id, ini_dt, fin_dt),
        ).fetchall()
        consumo_por_causa = {}
        merma_unidades = Decimal(0)
        merma_clp: Decimal | None = Decimal(0)
        merma_sin_costo = False
        for causa, cant, monto, n_nulos, n_tot in consumo_rows:
            consumo_por_causa[causa] = {
                "unidades_insumo": str(Decimal(cant).normalize()),
                "costo_clp": None if n_nulos > 0 else int(Decimal(monto).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
                "movimientos": int(n_tot),
                "movimientos_sin_costo": int(n_nulos),
            }
            if causa == "merma":
                merma_unidades += Decimal(cant)
                if n_nulos > 0:
                    merma_sin_costo = True
                elif merma_clp is not None:
                    merma_clp += Decimal(monto)
        if merma_sin_costo:
            merma_clp = None

        por_prod: dict[str, dict] = {}
        for pid, meta in catalogo.items():
            por_prod[pid] = {
                "producto_id": pid,
                "nombre": meta["nombre"],
                "estacion": meta["estacion"],
                "unidades_brutas": 0,
                "unidades_devueltas": 0,
                "unidades_netas": 0,
                "ventas_brutas_clp": 0,
                "devoluciones_clp": 0,
                "ventas_netas_clp": 0,
                "costo_historico_clp": Decimal(0),
                "unidades_con_costo": 0,
                "unidades_sin_costo": 0,
                "disponible_carta": meta["disponible_carta"],
                "quiebre_stock": meta["quiebre_stock"],
                "insumos_sin_stock": meta["insumos_sin_stock"],
            }

        unidades_filtradas_totales = 0
        unidades_con_costo_totales = 0
        datos_faltantes: set[str] = set()

        for uid, pid, nombre, _ver, precio, est, estado_u, modalidad, ch, fecha_ev in filas_u:
            # Excluir cuentas de crédito del ingreso de venta ordinaria; se reportan en bloque de cobranza/crédito.
            if modalidad == "credito" and canal != "credito":
                continue
            if canal is not None and ch != canal:
                continue
            if estacion is not None and est != estacion:
                continue
            hora_local = fecha_ev.astimezone(ZONA_CHILE).hour
            if hora is not None and hora_local != hora:
                continue

            entry = por_prod.setdefault(pid, {
                "producto_id": pid, "nombre": nombre, "estacion": est,
                "unidades_brutas": 0, "unidades_devueltas": 0, "unidades_netas": 0,
                "ventas_brutas_clp": 0, "devoluciones_clp": 0, "ventas_netas_clp": 0,
                "costo_historico_clp": Decimal(0), "unidades_con_costo": 0, "unidades_sin_costo": 0,
                "disponible_carta": False, "quiebre_stock": False, "insumos_sin_stock": [],
            })
            entry["unidades_brutas"] += 1
            entry["ventas_brutas_clp"] += int(precio)
            if estado_u == "baja":
                entry["unidades_devueltas"] += 1
                entry["devoluciones_clp"] += int(precio)
            else:
                entry["unidades_netas"] += 1
                entry["ventas_netas_clp"] += int(precio)
                unidades_filtradas_totales += 1
                costo_info = costos_unidad.get(uid)
                if costo_info is not None and costo_info[1]:
                    entry["costo_historico_clp"] += costo_info[0]
                    entry["unidades_con_costo"] += 1
                    unidades_con_costo_totales += 1
                else:
                    entry["unidades_sin_costo"] += 1
                    datos_faltantes.add("costo_historico_desconocido_en_algunas_unidades")

        if estacion is not None:
            por_prod = {k: v for k, v in por_prod.items() if v["estacion"] == estacion}

        ranking: list[dict] = []
        for entry in por_prod.values():
            if entry["quiebre_stock"]:
                estado_disp = "quiebre_stock"
            elif not entry["disponible_carta"]:
                estado_disp = "no_disponible"
            elif entry["unidades_netas"] == 0:
                estado_disp = "disponible_sin_ventas"
            else:
                estado_disp = "disponible"

            if entry["unidades_netas"] > 0 and entry["unidades_sin_costo"] == 0:
                costo_int = int(entry["costo_historico_clp"].quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                margen_clp: int | None = entry["ventas_netas_clp"] - costo_int
                margen_pct: str | None = (
                    _q2(Decimal(margen_clp) * Decimal(100) / Decimal(entry["ventas_netas_clp"]))
                    if entry["ventas_netas_clp"] > 0 else None
                )
            else:
                costo_int = None
                margen_clp = None
                margen_pct = None

            rotacion_diaria = _q2(Decimal(entry["unidades_netas"]) / Decimal(dias_periodo))
            ranking.append({
                "producto_id": entry["producto_id"],
                "nombre": entry["nombre"],
                "estacion": entry["estacion"],
                "unidades_brutas": entry["unidades_brutas"],
                "unidades_devueltas": entry["unidades_devueltas"],
                "unidades_netas": entry["unidades_netas"],
                "ventas_brutas_clp": entry["ventas_brutas_clp"],
                "devoluciones_clp": entry["devoluciones_clp"],
                "ventas_netas_clp": entry["ventas_netas_clp"],
                "costo_historico_clp": costo_int,
                "margen_contribucion_ref_clp": margen_clp,
                "margen_contribucion_pct": margen_pct,
                "rotacion_diaria": rotacion_diaria,
                "disponibilidad": estado_disp,
                "insumos_sin_stock": entry["insumos_sin_stock"],
            })

        ranking.sort(key=lambda x: (-x["unidades_netas"], -x["ventas_netas_clp"], x["producto_id"]))
        for idx, item in enumerate(ranking, start=1):
            item["posicion"] = idx

        cobertura_costo_pct = (
            _q2(Decimal(unidades_con_costo_totales) * Decimal(100) / Decimal(unidades_filtradas_totales))
            if unidades_filtradas_totales > 0 else "100.00"
        )
        if merma_sin_costo:
            datos_faltantes.add("costo_merma_desconocido")

        totales = {
            "unidades_brutas": sum(r["unidades_brutas"] for r in ranking),
            "unidades_devueltas": sum(r["unidades_devueltas"] for r in ranking),
            "unidades_netas": sum(r["unidades_netas"] for r in ranking),
            "ventas_brutas_clp": sum(r["ventas_brutas_clp"] for r in ranking),
            "devoluciones_clp": sum(r["devoluciones_clp"] for r in ranking),
            "ventas_netas_clp": sum(r["ventas_netas_clp"] for r in ranking),
            "margen_contribucion_ref_clp": (
                sum(r["margen_contribucion_ref_clp"] for r in ranking if r["margen_contribucion_ref_clp"] is not None)
                if all(r["margen_contribucion_ref_clp"] is not None for r in ranking if r["unidades_netas"] > 0)
                else None
            ),
            "cobranza_diferida_clp": cobranza_diferida_clp,
            "cobranza_diferida_pagos": cobranza_pagos,
            "merma_unidades": str(merma_unidades.normalize() if merma_unidades else Decimal(0)),
            "merma_clp": None if merma_clp is None else int(merma_clp.quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
        }

        return {
            "sucursal_id": sucursal_id,
            "periodo": {"desde": desde_iso, "hasta": hasta_iso, "dias": dias_periodo, "zona": "America/Santiago"},
            "filtros": {"canal": canal, "hora": hora, "estacion": estacion},
            "separacion": {
                "ventas_liquidadas_clp": totales["ventas_netas_clp"],
                "devoluciones_clp": totales["devoluciones_clp"],
                "cobranza_diferida_clp": cobranza_diferida_clp,
                "cobranza_excluida_de_ventas": True,
                "consumo_inventario": consumo_por_causa,
            },
            "totales": totales,
            "ranking": ranking,
            "metadatos": {
                "denominador": f"{dias_periodo} días en período; {len(ranking)} productos en catálogo/período",
                "origen": "cuentas+lineas_cuenta+unidades_consumo+salidas_inventario+movimientos_kardex",
                "cobertura_costo_pct": cobertura_costo_pct,
                "datos_faltantes": sorted(datos_faltantes),
            },
        }

    def estadisticas_d14(
        self,
        actor: Actor,
        empresa_id: str,
        sucursal_id: str,
        *,
        agrupar_por: str = "dia",
        desde: date | None = None,
        hasta: date | None = None,
    ) -> dict:
        """Estadísticas de ventas D-14 (RF-053 / RF-080): por día, semana, mes, hora y tipo, en unidades y dinero,
        con ranking. Regla aprobada: SIN descuentos ni devoluciones."""
        actor.exigir("ver_inteligencia_interna", empresa_id, sucursal_id)
        self._verificar_sucursal(empresa_id, sucursal_id)
        if agrupar_por not in AGRUPACIONES_D14:
            raise TransicionInvalida(f"agrupar_por debe ser uno de {AGRUPACIONES_D14}")
        ini_dt, fin_dt, desde_iso, hasta_iso = _rango_fechas(desde, hasta)

        filas = self.c.execute(
            "SELECT l.producto_id, p.nombre, u.estacion, l.precio_unitario_clp, COALESCE(cu.liquidada_en, l.creado_en) "
            "FROM unidades_consumo u "
            "JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "JOIN cuentas cu ON cu.empresa_id = u.empresa_id AND cu.id = u.cuenta_id "
            "JOIN productos_venta p ON p.empresa_id = l.empresa_id AND p.id = l.producto_id "
            "WHERE u.empresa_id = %s AND u.sucursal_id = %s "
            "AND cu.estado = 'liquidada' AND cu.modalidad <> 'credito' "
            "AND u.estado <> 'cancelada' "
            "AND COALESCE(cu.liquidada_en, l.creado_en) >= %s AND COALESCE(cu.liquidada_en, l.creado_en) < %s",
            (empresa_id, sucursal_id, ini_dt, fin_dt),
        ).fetchall()

        buckets: dict[str, dict] = {}
        por_producto: dict[str, dict] = {}
        for pid, nombre, est, precio, fecha_ev in filas:
            local = fecha_ev.astimezone(ZONA_CHILE)
            if agrupar_por == "dia":
                clave = local.date().isoformat()
            elif agrupar_por == "semana":
                iso = local.isocalendar()
                clave = f"{iso.year}-W{iso.week:02d}"
            elif agrupar_por == "mes":
                clave = local.strftime("%Y-%m")
            elif agrupar_por == "hora":
                clave = f"{local.hour:02d}:00"
            else:
                clave = est
            b = buckets.setdefault(clave, {"clave": clave, "unidades": 0, "ventas_clp": 0})
            b["unidades"] += 1
            b["ventas_clp"] += int(precio)

            pr = por_producto.setdefault(pid, {"producto_id": pid, "nombre": nombre, "tipo": est, "unidades": 0, "ventas_clp": 0})
            pr["unidades"] += 1
            pr["ventas_clp"] += int(precio)

        series = sorted(buckets.values(), key=lambda x: x["clave"])
        ranking = sorted(por_producto.values(), key=lambda x: (-x["unidades"], -x["ventas_clp"], x["producto_id"]))
        for idx, item in enumerate(ranking, start=1):
            item["posicion"] = idx

        return {
            "sucursal_id": sucursal_id,
            "periodo": {"desde": desde_iso, "hasta": hasta_iso, "zona": "America/Santiago"},
            "agrupar_por": agrupar_por,
            "regla_d14": "sin_descuentos_ni_devoluciones",
            "totales": {
                "unidades": sum(s["unidades"] for s in series),
                "ventas_clp": sum(s["ventas_clp"] for s in series),
            },
            "series": series,
            "ranking": ranking,
        }

    def exportar_csv(
        self,
        actor: Actor,
        empresa_id: str,
        sucursal_id: str,
        *,
        desde: date | None = None,
        hasta: date | None = None,
        canal: str | None = None,
    ) -> str:
        """Exporta el ranking comercial con cobertura y metadatos en CSV, auditando la exportación."""
        actor.exigir("exportar_inteligencia_interna", empresa_id, sucursal_id)
        rep = self.reporte_comercial(actor, empresa_id, sucursal_id, desde=desde, hasta=hasta, canal=canal)
        with self.c.transaction():
            self._auditar(
                actor, empresa_id, sucursal_id, "exportar_inteligencia_interna", "sucursal", sucursal_id,
                datos={"desde": rep["periodo"]["desde"], "hasta": rep["periodo"]["hasta"], "canal": canal,
                       "cobertura_costo_pct": rep["metadatos"]["cobertura_costo_pct"]},
            )
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["# origen", rep["metadatos"]["origen"]])
        w.writerow(["# periodo", f"{rep['periodo']['desde']}..{rep['periodo']['hasta']}"])
        w.writerow(["# denominador", rep["metadatos"]["denominador"]])
        w.writerow(["# cobertura_costo_pct", rep["metadatos"]["cobertura_costo_pct"]])
        w.writerow(["# datos_faltantes", ";".join(rep["metadatos"]["datos_faltantes"]) or "ninguno"])
        w.writerow([
            "posicion", "producto_id", "nombre", "estacion", "unidades_brutas", "unidades_devueltas",
            "unidades_netas", "ventas_netas_clp", "costo_historico_clp", "margen_contribucion_ref_clp",
            "rotacion_diaria", "disponibilidad",
        ])
        for r in rep["ranking"]:
            w.writerow([
                r["posicion"], r["producto_id"], r["nombre"], r["estacion"], r["unidades_brutas"],
                r["unidades_devueltas"], r["unidades_netas"], r["ventas_netas_clp"],
                "" if r["costo_historico_clp"] is None else r["costo_historico_clp"],
                "" if r["margen_contribucion_ref_clp"] is None else r["margen_contribucion_ref_clp"],
                r["rotacion_diaria"], r["disponibilidad"],
            ])
        return buf.getvalue()
