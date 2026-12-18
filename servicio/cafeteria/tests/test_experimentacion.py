"""RF-083 · SDD-14 (CA-14.08) · experimentación comercial sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.experimentacion import Experimentacion
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _recibir_leche, _url, a, actor, c, k, proveedor, rut_nuevo, sucursal, url, vender)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def exp(c):  # noqa: F811
    return Experimentacion(c)


@pytest.fixture
def cafe(exp, a, c, sucursal):  # noqa: F811
    """Producto con receta y leche con costo conocido en stock: las ventas descuentan lote y tienen margen."""
    prv = proveedor(a, c, rut_nuevo())
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv,
                          [{"insumo_id": "leche", "recibida": 200, "factor": 1000, "costo_unitario_clp": 1200}])
    producto = f"cafe-{k()[:6]}"
    exp.publicar_producto(actor(c, "u-ger"), EMP, producto, "Café con leche", 2500, estacion="barra",
                          receta={"leche": Decimal(200)}, sucursales=[sucursal])
    return producto


def venta(exp, c, sucursal, producto, dia, cantidad=1):  # noqa: F811
    cuenta, _ = vender(exp, c, sucursal, producto, cantidad)
    c.execute("UPDATE cuentas SET liquidada_en = (%s::timestamp) AT TIME ZONE 'America/Santiago' WHERE empresa_id = %s AND id = %s",
              (f"{dia} 12:00:00", EMP, cuenta))
    return cuenta


def plan(**extra) -> dict:
    hoy = lotes.hoy()
    base = {"hipotesis": "Un combo de desayuno sube las ventas netas del local", "kpi_primario": "ventas_netas_clp",
            "base_desde": hoy - timedelta(days=28), "base_hasta": hoy - timedelta(days=15),
            "periodo_desde": hoy - timedelta(days=14), "periodo_hasta": hoy - timedelta(days=1),
            "grupo_comparable": "mismo local, mismas dos semanas completas", "exclusiones": ["feriados", "días sin caja abierta"],
            "minimo_dias_evidencia": 5, "presupuesto_clp": 50000}
    return {**base, **extra}


def vender_en(exp, c, sucursal, producto, desde, dias, por_dia=1):  # noqa: F811
    for i in range(dias):
        for _ in range(por_dia):
            venta(exp, c, sucursal, producto, desde + timedelta(days=i))


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08")
def test_el_plan_exige_todos_los_campos_se_versiona_y_no_se_edita(exp, c, sucursal):  # noqa: F811
    ger = actor(c, "u-ger")
    for campo in ("hipotesis", "kpi_primario", "periodo_desde", "base_hasta", "grupo_comparable", "exclusiones", "minimo_dias_evidencia",
                  "presupuesto_clp"):
        incompleto = {x: v for x, v in plan().items() if x != campo}
        with pytest.raises(TransicionInvalida, match=campo):
            exp.planear(ger, EMP, sucursal, incompleto)
    hoy = lotes.hoy()
    for malo in ({"kpi_primario": "popularidad"}, {"exclusiones": []}, {"exclusiones": [""]}, {"minimo_dias_evidencia": 0},
                 {"presupuesto_clp": -1}, {"presupuesto_clp": True}, {"hipotesis": "corta"}, {"base_hasta": hoy - timedelta(days=10)},
                 {"periodo_hasta": hoy - timedelta(days=20)}, {"minimo_dias_evidencia": 30}):
        with pytest.raises(TransicionInvalida):
            exp.planear(ger, EMP, sucursal, plan(**malo))
    assert c.execute("SELECT count(*) FROM experimentos WHERE sucursal_id = %s", (sucursal,)).fetchone()[0] == 0
    # Plan v1 y v2: cada versión queda; mientras esté en `plan` se puede reemplazar, después no.
    e = exp.planear(ger, EMP, sucursal, plan())
    assert (e["version"], e["estado"]) == (1, "plan")
    v2 = exp.planear(ger, EMP, sucursal, plan(presupuesto_clp=80000), experimento_id=e["experimento_id"])
    assert v2["version"] == 2
    exp.iniciar(ger, EMP, e["experimento_id"])
    with pytest.raises(TransicionInvalida):
        exp.planear(ger, EMP, sucursal, plan(presupuesto_clp=1), experimento_id=e["experimento_id"])
    with pytest.raises(TransicionInvalida):
        exp.iniciar(ger, EMP, e["experimento_id"])
    ver = exp.ver(ger, EMP, e["experimento_id"])
    assert [p["version"] for p in ver["planes"]] == [1, 2] and ver["planes"][1]["presupuesto_clp"] == 80000 and ver["version_vigente"] == 2
    assert [x["tipo"] for x in ver["eventos"]] == ["plan", "plan", "inicio"]
    for sql in ("UPDATE experimento_planes SET presupuesto_clp = 1", "DELETE FROM experimento_planes",
                "UPDATE experimento_eventos SET tipo = 'plan'", "DELETE FROM experimento_eventos"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(sql)


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08", "RF-060")
def test_permisos_idempotencia_y_aislamiento(exp, c, sucursal):  # noqa: F811
    for uid in ("u-caja", "u-bodega", "u-fin"):
        with pytest.raises(Denegado):
            exp.planear(actor(c, uid), EMP, sucursal, plan())
    clave = k()
    uno = exp.planear(actor(c, "u-admin"), EMP, sucursal, plan(), clave=clave)
    dos = exp.planear(actor(c, "u-admin"), EMP, sucursal, plan(), clave=clave)
    assert uno == dos and c.execute("SELECT count(*) FROM experimentos WHERE sucursal_id = %s", (sucursal,)).fetchone()[0] == 1
    with pytest.raises(Denegado):
        exp.ver(actor(c, "u-caja"), EMP, uno["experimento_id"])
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-prod-otra', %s, 'Otra', 'caja', 'x') ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-prod-otra', %s, %s, 'administracion')", (EMP, otra))
    ajeno = actor(c, "u-prod-otra")
    with pytest.raises(NoEncontrado):
        exp.ver(ajeno, EMP, uno["experimento_id"])
    with pytest.raises(NoEncontrado):
        exp.iniciar(ajeno, EMP, uno["experimento_id"])
    assert exp.listar(ajeno, EMP, otra) == []
    with pytest.raises(NoEncontrado):
        exp.listar(ajeno, EMP, sucursal)


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08")
def test_resultado_concluido_reconcilia_con_el_pos_y_no_atribuye_causalidad(exp, c, sucursal, cafe):  # noqa: F811
    ger = actor(c, "u-ger")
    hoy = lotes.hoy()
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=28), 14)              # base: 14 días × 1 venta de $2.500
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=14), 14, por_dia=2)   # período: 14 días × 2 ventas
    e = exp.planear(ger, EMP, sucursal, plan())["experimento_id"]
    with pytest.raises(TransicionInvalida):  # sin iniciar no se cierra
        exp.cerrar(ger, EMP, e)
    exp.iniciar(ger, EMP, e)
    exp.registrar_exposicion(ger, EMP, e, hoy - timedelta(days=14), "Combo en la barra desde las 8", 120)
    antes = {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("cuentas", "pagos", "movimientos_kardex", "lineas_cuenta")}
    r = exp.cerrar(ger, EMP, e)
    assert r["estado"] == "concluido", r["limitaciones"]
    m = r["metricas"]
    assert (m["base"]["ventas_netas_clp"], m["base"]["cuentas"], m["base"]["unidades"], m["base"]["dias_con_ventas"]) == (35000, 14, 14, 14)
    assert (m["periodo"]["ventas_netas_clp"], m["periodo"]["cuentas"], m["periodo"]["unidades"]) == (70000, 28, 28)
    assert m["comparacion"]["kpi"] == "ventas_netas_clp" and m["comparacion"]["variacion_por_dia_pct"] == "100.0"
    assert m["periodo"]["margen_clp"] is not None and m["periodo"]["margen_clp"] < m["periodo"]["ventas_netas_clp"]  # margen con costo conocido
    # Reconcilia con el POS (cuentas contra su detalle) y NO presenta una comparación simple como causa.
    assert r["reconciliacion"]["concilia"] is True and r["reconciliacion"]["ventas_periodo_clp"] == r["reconciliacion"]["detalle_periodo_clp"] == 70000
    assert m["causalidad"] == "no_atribuible" and "No demuestra causalidad" in m["lectura"]
    # Es solo lectura del POS: no cambió nada de ventas, pagos, líneas ni kardex.
    assert {t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in antes} == antes
    # El resultado, el plan y la bitácora quedan; cerrar dos veces no es posible; el estado refleja el resultado.
    assert exp.ver(ger, EMP, e)["estado"] == "concluido" and exp.ver(ger, EMP, e)["resultado"]["estado"] == "concluido"
    with pytest.raises(TransicionInvalida):
        exp.cerrar(ger, EMP, e)
    exp.registrar_decision(ger, EMP, e, "Mantener el combo un mes más", "La variación por día es alta, pero se vigila la estacionalidad")
    assert [x["tipo"] for x in exp.ver(ger, EMP, e)["eventos"]] == ["plan", "inicio", "exposicion", "decision"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE experimento_resultados SET estado = 'concluido'")


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08")
def test_base_incompleta_o_periodo_abierto_deja_el_experimento_inconcluso(exp, c, sucursal, cafe):  # noqa: F811
    ger = actor(c, "u-ger")
    hoy = lotes.hoy()
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=28), 2)               # base con solo 2 días de ventas (mínimo 5)
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=14), 14)
    e = exp.planear(ger, EMP, sucursal, plan())["experimento_id"]
    exp.iniciar(ger, EMP, e)
    r = exp.cerrar(ger, EMP, e)
    assert r["estado"] == "inconcluso"
    assert any("la base tiene 2 días con ventas" in x for x in r["limitaciones"])
    assert exp.ver(ger, EMP, e)["estado"] == "inconcluso"
    # El período que aún no termina también es inconcluso, aunque la base sea buena.
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=28), 14)
    e2 = exp.planear(ger, EMP, sucursal, plan())["experimento_id"]
    exp.iniciar(ger, EMP, e2)
    r2 = exp.cerrar(ger, EMP, e2, hoy=hoy - timedelta(days=5))
    assert r2["estado"] == "inconcluso" and any("aún no termina" in x for x in r2["limitaciones"])


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08")
def test_promocion_simultanea_quiebres_estacionalidad_y_margen_desconocido(exp, c, sucursal, cafe):  # noqa: F811
    ger = actor(c, "u-ger")
    hoy = lotes.hoy()
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=28), 14)
    vender_en(exp, c, sucursal, cafe, hoy - timedelta(days=14), 14)
    # Una promoción simultánea declarada no se puede separar: inconcluso, y queda dicho.
    e = exp.planear(ger, EMP, sucursal, plan())["experimento_id"]
    exp.iniciar(ger, EMP, e)
    exp.registrar_exposicion(ger, EMP, e, hoy - timedelta(days=7), "2x1 en tortas toda la semana", 300, promocion_simultanea=True)
    r = exp.cerrar(ger, EMP, e)
    assert r["estado"] == "inconcluso" and any("promoción simultánea" in x for x in r["limitaciones"])
    # Estacionalidad y duración distinta: limitaciones que no invalidan por sí solas.
    e2 = exp.planear(ger, EMP, sucursal, plan(base_desde=hoy - timedelta(days=22), base_hasta=hoy - timedelta(days=15)))["experimento_id"]
    exp.iniciar(ger, EMP, e2)
    r2 = exp.cerrar(ger, EMP, e2)
    assert r2["estado"] == "concluido"
    assert any("estacionalidad" in x for x in r2["limitaciones"]) and any("no duran lo mismo" in x for x in r2["limitaciones"])
    # Ventas sin lote (quiebre de stock) y sin costo conocido: queda como limitación y, con KPI de margen, inconcluso.
    sin_stock = f"te-{k()[:6]}"
    c.execute("INSERT INTO insumos VALUES (%s, 'te', 'Té', 'g', NULL) ON CONFLICT DO NOTHING", (EMP,))
    exp.publicar_producto(ger, EMP, sin_stock, "Té", 1800, estacion="barra", receta={"te": Decimal(5)}, sucursales=[sucursal])
    vender_en(exp, c, sucursal, sin_stock, hoy - timedelta(days=14), 6)
    e3 = exp.planear(ger, EMP, sucursal, plan(kpi_primario="margen_clp"))["experimento_id"]
    exp.iniciar(ger, EMP, e3)
    r3 = exp.cerrar(ger, EMP, e3)
    assert any("quiebres de stock" in x for x in r3["limitaciones"])
    assert r3["metricas"]["periodo"]["quiebres"] >= 6 and r3["metricas"]["periodo"]["margen_clp"] is None
    assert r3["estado"] == "inconcluso" and any("margen no se puede calcular" in x for x in r3["limitaciones"])


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08")
def test_cancelar_conserva_la_historia(exp, c, sucursal):  # noqa: F811
    ger = actor(c, "u-ger")
    e = exp.planear(ger, EMP, sucursal, plan())["experimento_id"]
    exp.iniciar(ger, EMP, e)
    exp.registrar_exposicion(ger, EMP, e, lotes.hoy() - timedelta(days=3), "Cartel en la caja", 40)
    with pytest.raises(TransicionInvalida):
        exp.cancelar(ger, EMP, e, "no")
    exp.cancelar(ger, EMP, e, "Se agotó el presupuesto de la campaña")
    ver = exp.ver(ger, EMP, e)
    assert ver["estado"] == "cancelado" and ver["resultado"] is None
    assert [x["tipo"] for x in ver["eventos"]] == ["plan", "inicio", "exposicion", "cancelacion"] and len(ver["planes"]) == 1
    for operacion in (lambda: exp.iniciar(ger, EMP, e), lambda: exp.cerrar(ger, EMP, e), lambda: exp.cancelar(ger, EMP, e, "otra vez, sin efecto"),
                      lambda: exp.registrar_exposicion(ger, EMP, e, lotes.hoy(), "ya cancelado", 1)):
        with pytest.raises(TransicionInvalida):
            operacion()
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE entidad_id = %s", (e,)).fetchone()[0] >= 3


def test_migracion_0131_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev31_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0131_experimentacion.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'experimento%%'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0131_experimentacion"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
