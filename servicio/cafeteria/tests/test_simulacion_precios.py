"""RF-081 · SDD-14 (CA-14.06) · simulación de precios sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.operacion import Nucleo, TransicionInvalida
from servicio.cafeteria.simulacion_precios import SimulacionPrecios
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

TABLAS_CARTA = ("productos_venta", "producto_versiones", "receta_lineas", "carta_sucursal", "insumos", "precios_compra")


@pytest.fixture
def sim(c):  # noqa: F811
    return SimulacionPrecios(c)


@pytest.fixture
def cafe(c, sucursal):  # noqa: F811
    """Producto «cafe»: precio con IVA $3.570 (neto $3.000) y receta de 3 panes a $400 de costo de referencia: costo histórico $1.200."""
    c.execute("UPDATE insumos SET costo_referencia_clp = 400 WHERE empresa_id = %s AND id = 'pan'", (EMP,))
    producto = f"cafe-{uuid.uuid4().hex[:6]}"
    Nucleo(c).publicar_producto(actor(c, "u-ger"), EMP, producto, "Café", 3570, "barra", {"pan": Decimal(3)}, [sucursal])
    return producto


def huella(c) -> dict:
    return {t: c.execute(f"SELECT md5(COALESCE(string_agg(x::text, '|' ORDER BY x::text), '')) FROM {t} x").fetchone()[0] for t in TABLAS_CARTA}


BASE = [{"nombre": "Actual", "precio_neto_clp": 3000, "unidades": 100},
        {"nombre": "Subir", "precio_neto_clp": 3300, "unidades": 90}]


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_contribucion_de_la_ficha_180000_contra_189000(sim, c, sucursal, cafe):  # noqa: F811
    r = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE)
    actual, subir = r["escenarios"]
    assert (r["supuestos"]["costo_variable_neto_clp"], r["supuestos"]["costo_origen"], r["supuestos"]["costo_historico_clp"]) == (1200, "historico", 1200)
    assert (actual["contribucion_clp"], subir["contribucion_clp"], subir["diferencia_vs_actual_clp"]) == (180000, 189000, 9000)
    assert (actual["ingreso_neto_clp"], subir["margen_unitario_clp"]) == (300000, 2100)
    rec = r["recomendacion"]
    assert rec["rango"] == {"precio_neto_min_clp": 3300, "precio_neto_max_clp": 3300}
    assert rec["requiere_revision_humana"] is True and rec["aplicado"] is False and rec["igualacion_automatica"] is False
    assert rec["vigente_hasta"] == (lotes.hoy() + timedelta(days=14)).isoformat() and r["precios_modificados"] == 0
    # Con costo manual se usa ese costo y queda anotado de dónde salió.
    m = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE, costo_variable_neto_clp=1500)
    assert (m["supuestos"]["costo_origen"], m["escenarios"][0]["contribucion_clp"]) == ("manual", 150000)
    assert any("difiere_del_historico" in a for a in m["alertas"])


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_elasticidad_desconocida_muestra_sensibilidad_y_no_predice(sim, c, sucursal, cafe):  # noqa: F811
    esc = [BASE[0], {"nombre": "Subir", "precio_neto_clp": 3300}]  # sin unidades
    r = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, esc)
    subir = r["escenarios"][1]
    assert subir["contribucion_clp"] is None and subir["unidades"] is None and subir["unidades_origen"] == "sin_supuesto"
    assert subir["unidades_para_igualar_actual"] == 86  # ceil(180000 / 2100)
    assert [s["movimiento_precio_pct"] for s in r["sensibilidad"]] == [-10, -5, 5, 10]
    mas10 = r["sensibilidad"][3]
    assert (mas10["precio_neto_clp"], mas10["unidades_para_igualar_actual"], mas10["variacion_volumen_necesaria_pct"]) == (3300, 86, "-14.0")
    assert any("elasticidad_desconocida" in a for a in r["alertas"])
    assert r["recomendacion"]["rango"] is None and r["recomendacion"]["requiere_revision_humana"] is True
    # Con elasticidad explícita sí se estima, y se dice de dónde sale el volumen.
    e = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, esc, elasticidad=Decimal("-1.5"))
    est = e["escenarios"][1]
    assert (est["unidades"], est["unidades_origen"], est["contribucion_clp"], est["diferencia_vs_actual_clp"]) == (85, "elasticidad", 178500, -1500)
    assert e["recomendacion"]["rango"] is None and not any("elasticidad_desconocida" in a for a in e["alertas"])


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_costo_mayor_al_precio_alerta_y_no_se_recomienda(sim, c, sucursal, cafe):  # noqa: F811
    esc = [BASE[0], {"nombre": "Liquidar", "precio_neto_clp": 1000, "unidades": 400}, {"nombre": "Subir", "precio_neto_clp": 3300, "unidades": 90}]
    r = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, esc)
    liquidar = r["escenarios"][1]
    assert "costo_mayor_precio" in liquidar["alertas"] and liquidar["contribucion_clp"] == -80000
    assert any("costo mayor al precio" in a for a in r["alertas"])
    assert r["recomendacion"]["escenarios"] == ["Subir"]
    igual = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, [BASE[0], {"precio_neto_clp": 1200, "unidades": 10}])
    assert "sin_margen" in igual["escenarios"][1]["alertas"]


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_el_benchmark_es_solo_contexto_y_nunca_iguala_automaticamente(sim, c, sucursal, cafe):  # noqa: F811
    sin = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE)
    con = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE, benchmark_neto_clp=2500)
    assert con["escenarios"][1]["vs_benchmark_clp"] == 800 and sin["escenarios"][1]["vs_benchmark_clp"] is None
    # El benchmark no entra al cálculo ni a la recomendación.
    assert [e["contribucion_clp"] for e in con["escenarios"]] == [e["contribucion_clp"] for e in sin["escenarios"]]
    assert con["recomendacion"]["rango"] == sin["recomendacion"]["rango"] != {"precio_neto_min_clp": 2500, "precio_neto_max_clp": 2500}
    assert con["recomendacion"]["benchmark_solo_contexto"] is True and con["recomendacion"]["igualacion_automatica"] is False
    # Un escenario puesto a mano en el precio del competidor tampoco se aplica: sigue pendiente de revisión.
    igual = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, [BASE[0], {"precio_neto_clp": 2500, "unidades": 200}], benchmark_neto_clp=2500)
    assert igual["recomendacion"]["aplicado"] is False and igual["precios_modificados"] == 0


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_sin_aprobacion_y_con_ella_no_modifica_la_carta(sim, c, sucursal, cafe):  # noqa: F811
    antes = huella(c)
    r = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE)
    assert huella(c) == antes  # simular no toca carta, precios, recetas ni costos
    d = sim.decidir(actor(c, "u-ger"), EMP, r["simulacion_id"], "aprobada", "el volumen supuesto es razonable para el local")
    assert (d["decision"], d["aplicado"], d["precios_modificados"]) == ("aprobada", False, 0)
    assert huella(c) == antes  # aprobar tampoco: el cambio de precio es el flujo de RF-010
    assert c.execute("SELECT precio_clp FROM producto_versiones WHERE producto_id = %s ORDER BY version DESC LIMIT 1", (cafe,)).fetchone()[0] == 3570
    ver = sim.ver(actor(c, "u-admin"), EMP, r["simulacion_id"])
    assert ver["decision"]["decision"] == "aprobada" and ver["decision"]["actor"] == "u-ger" and ver["escenarios"] == r["escenarios"]
    acciones = [x[0] for x in c.execute("SELECT accion FROM auditoria_operaciones WHERE entidad_id = %s ORDER BY id", (cafe,)).fetchall()]
    assert acciones[-2:] == ["simular_precio", "simulacion_precio_aprobada"]


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_versionada_de_solo_insercion_e_idempotente(sim, c, sucursal, cafe):  # noqa: F811
    a = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE)
    b = sim.simular(actor(c, "u-ger"), EMP, sucursal, cafe, BASE)
    assert (a["version"], b["version"]) == (1, 2)
    assert [s["version"] for s in sim.listar(actor(c, "u-admin"), EMP, sucursal, cafe)] == [2, 1]
    clave = k()
    x = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE, clave=clave)
    y = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE, clave=clave)
    assert x == y and x["version"] == 3
    assert c.execute("SELECT count(*) FROM simulaciones_precio WHERE producto_id = %s", (cafe,)).fetchone()[0] == 3
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE simulaciones_precio SET costo_variable_neto_clp = 1 WHERE id = %s", (a["simulacion_id"],))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM simulaciones_precio WHERE id = %s", (a["simulacion_id"],))
    sim.decidir(actor(c, "u-ger"), EMP, a["simulacion_id"], "rechazada", "preferimos no mover el precio este mes")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE simulacion_precio_decisiones SET decision = 'aprobada' WHERE simulacion_id = %s", (a["simulacion_id"],))


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06", "RF-060")
def test_decision_humana_de_otra_persona_con_motivo_una_sola_vez_y_vigente(sim, c, sucursal, cafe, monkeypatch):  # noqa: F811
    r = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, BASE, vigencia_dias=1)
    with pytest.raises(TransicionInvalida, match="otra persona"):
        sim.decidir(actor(c, "u-admin"), EMP, r["simulacion_id"], "aprobada", "yo mismo lo apruebo todo")
    with pytest.raises(TransicionInvalida, match="motivo"):
        sim.decidir(actor(c, "u-ger"), EMP, r["simulacion_id"], "aprobada", "ok")
    with pytest.raises(TransicionInvalida):
        sim.decidir(actor(c, "u-ger"), EMP, r["simulacion_id"], "quizá", "motivo suficientemente largo")
    sin_rango = sim.simular(actor(c, "u-admin"), EMP, sucursal, cafe, [BASE[0], {"precio_neto_clp": 2000, "unidades": 100}])
    with pytest.raises(TransicionInvalida, match="rango"):
        sim.decidir(actor(c, "u-ger"), EMP, sin_rango["simulacion_id"], "aprobada", "no hay nada que aprobar aquí")
    sim.decidir(actor(c, "u-ger"), EMP, sin_rango["simulacion_id"], "rechazada", "ningún escenario mejora la contribución")
    hoy = lotes.hoy()
    monkeypatch.setattr(lotes, "hoy", lambda: hoy + timedelta(days=5))
    with pytest.raises(TransicionInvalida, match="venció"):
        sim.decidir(actor(c, "u-ger"), EMP, r["simulacion_id"], "aprobada", "ya pasó la vigencia de la recomendación")
    monkeypatch.undo()
    sim.decidir(actor(c, "u-ger"), EMP, r["simulacion_id"], "aprobada", "dentro de la vigencia y con volumen razonable")
    with pytest.raises(TransicionInvalida, match="ya tiene"):
        sim.decidir(actor(c, "u-ger"), EMP, r["simulacion_id"], "rechazada", "cambié de opinión sin motivo nuevo")


@pytest.mark.rf("RF-081", "RF-060", "RF-002")
def test_permisos_y_ambito(sim, c, sucursal, cafe):  # noqa: F811
    for uid in ("u-caja", "u-bodega", "u-prod", "u-compras", "u-fin"):
        with pytest.raises(Denegado):
            sim.simular(actor(c, uid), EMP, sucursal, cafe, BASE)
    r = sim.simular(actor(c, "u-ger"), EMP, sucursal, cafe, BASE)
    for uid in ("u-caja", "u-fin", "u-compras"):
        with pytest.raises(Denegado):
            sim.decidir(actor(c, uid), EMP, r["simulacion_id"], "aprobada", "motivo suficientemente largo")
        with pytest.raises(Denegado):
            sim.ver(actor(c, uid), EMP, r["simulacion_id"])
    # Un producto que no está en la carta de ese local, o un local sin membresía, responde como si no existiera.
    with pytest.raises(NoEncontrado):
        sim.simular(actor(c, "u-admin"), EMP, sucursal, "no-existe", BASE)
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    with pytest.raises(NoEncontrado):
        sim.simular(actor(c, "u-admin"), EMP, otra, cafe, BASE)
    with pytest.raises(NoEncontrado):
        sim.ver(actor(c, "u-admin"), EMP, "SIM-inexistente")


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_validaciones_enteros_clp_y_costo_obligatorio(sim, c, sucursal, cafe):  # noqa: F811
    adm = actor(c, "u-admin")
    malos = [
        [], [{"precio_neto_clp": 3000.5, "unidades": 10}], [{"precio_neto_clp": True, "unidades": 10}],
        [{"precio_neto_clp": 0, "unidades": 10}], [{"precio_neto_clp": 3000}],  # el actual necesita unidades
        [{"precio_neto_clp": 3000, "unidades": -1}], [{"precio_neto_clp": 3000, "unidades": 1.5}],
        [{"precio_neto_clp": 3000, "unidades": 1, "igualar": True}], [{"precio_neto_clp": 3000, "unidades": 1}] * 11, "x",
    ]
    for malo in malos:
        with pytest.raises(TransicionInvalida):
            sim.simular(adm, EMP, sucursal, cafe, malo)
    for e in (Decimal("0.5"), Decimal("-11"), "abc", True):
        with pytest.raises(TransicionInvalida):
            sim.simular(adm, EMP, sucursal, cafe, BASE, elasticidad=e)
    for kw in ({"costo_variable_neto_clp": -1}, {"costo_variable_neto_clp": 10.5}, {"benchmark_neto_clp": 0}, {"vigencia_dias": 0}, {"vigencia_dias": 91}):
        with pytest.raises(TransicionInvalida):
            sim.simular(adm, EMP, sucursal, cafe, BASE, **kw)
    # Sin costo indicado y sin costo histórico conocido no se inventa uno.
    c.execute("UPDATE insumos SET costo_referencia_clp = NULL WHERE empresa_id = %s AND id = 'pan'", (EMP,))
    with pytest.raises(TransicionInvalida, match="falta el costo"):
        sim.simular(adm, EMP, sucursal, cafe, BASE)
    ok = sim.simular(adm, EMP, sucursal, cafe, BASE, costo_variable_neto_clp=1200)
    assert ok["supuestos"]["costo_historico_clp"] is None and any("costo_historico_desconocido" in a for a in ok["alertas"])
    assert c.execute("SELECT count(*) FROM simulaciones_precio WHERE producto_id = %s", (cafe,)).fetchone()[0] == 1  # lo inválido no deja nada


def test_migracion_0129_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev29_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0129_simulacion_precios.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name IN "
                                    "('simulaciones_precio', 'simulacion_precio_decisiones')").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0129_simulacion_precios"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
