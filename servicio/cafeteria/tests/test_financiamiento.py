"""RF-005 · SDD-18 (CA-18.01) · financiamiento empresarial (simulación interna) sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import json
import uuid
from datetime import timedelta

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.financiamiento import Financiamiento, _sumar_meses, cuota_clp
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP_AJENA = "EMP-SOCIEDAD-AJENA"


@pytest.fixture
def fin(c, sucursal):  # noqa: F811
    return Financiamiento(c)


@pytest.fixture
def ajena(c):  # noqa: F811
    """Otra sociedad con su propia persona de finanzas (a nivel de empresa)."""
    c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, '76000099-5', 'Sociedad Ajena SpA') ON CONFLICT DO NOTHING", (EMP_AJENA,))
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-fin-ajena', %s, 'Finanzas ajena', 'caja', 'x') "
              "ON CONFLICT DO NOTHING", (EMP_AJENA,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-fin-ajena', %s, NULL, 'finanzas') "
              "ON CONFLICT DO NOTHING", (EMP_AJENA,))
    return actor(c, "u-fin-ajena")


def necesidad(fin, c, monto=10_000_000):  # noqa: F811
    return fin.crear(actor(c, "u-fin"), EMP, "Capital de trabajo (sintético)", monto, "Reponer caja antes de temporada")["financiamiento_id"]


def dos_ofertas(fin, c, fid):  # noqa: F811
    hoy = lotes.hoy()
    a = fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "Entidad A (sintética)", 10_000_000, 24, 1_200, hoy + timedelta(days=30))
    b = fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "Entidad B (sintética)", 10_000_000, 36, 900, hoy + timedelta(days=45))
    return a["oferta_id"], b["oferta_id"]


@pytest.mark.rf("RF-005", "SDD-18", "CA-18.01")
def test_compara_dos_ofertas_y_registra_la_decision_con_expediente_y_auditoria(fin, c):  # noqa: F811
    fid = necesidad(fin, c)
    a, b = dos_ofertas(fin, c, fid)
    cmp = fin.comparar(actor(c, "u-fin"), EMP, fid)
    assert cmp["referencial"] is True and [o["oferta_id"] for o in cmp["ofertas"]] and len(cmp["ofertas"]) == 2
    por_id = {o["oferta_id"]: o for o in cmp["ofertas"]}
    # La de 36 meses al 9 % cuesta más intereses en total pero se compara por costo financiero por cada $100; el orden es estable.
    assert por_id[a]["cuota_clp"] == cuota_clp(10_000_000, 24, 1_200) and por_id[b]["costo_total_clp"] == por_id[b]["cuota_clp"] * 36
    assert sum(o["menor_costo"] for o in cmp["ofertas"]) == 1 and cmp["ofertas"][0]["menor_costo"] is True
    assert all(o["vigente"] and o["cubre_la_necesidad"] for o in cmp["ofertas"])
    # Solo gerencia decide; finanzas gestiona pero no decide.
    with pytest.raises(Denegado):
        fin.decidir(actor(c, "u-fin"), EMP, fid, "aceptar", "Menor costo financiero del período", oferta_id=a)
    elegida = cmp["ofertas"][0]["oferta_id"]
    r = fin.decidir(actor(c, "u-ger"), EMP, fid, "aceptar", "Menor costo financiero del período", oferta_id=elegida,
                    referencia_contable="TES-2026-001")
    assert (r["decision"], r["estado"], r["solicitud_externa"], r["no_es_la_de_menor_costo"]) == ("aceptar", "decidida", False, False)
    assert "no se envió ninguna solicitud" in r["nota"]
    # Una vez decidida: ni más ofertas ni otra decisión.
    with pytest.raises(TransicionInvalida):
        fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "Entidad C", 1_000_000, 12, 0, lotes.hoy())
    with pytest.raises(TransicionInvalida):
        fin.decidir(actor(c, "u-ger"), EMP, fid, "rechazar", "Cambio de opinión no permitido")
    # Expediente: necesidad, comparación, decisión y quién; leerlo queda auditado.
    exp = fin.expediente(actor(c, "u-ger"), EMP, fid)
    assert exp["decision"]["oferta_id"] == elegida and exp["decision"]["decidida_por"] == "u-ger" and exp["solicitud_externa"] is False
    assert exp["decision"]["referencia_contable"] == "TES-2026-001" and exp["estado"] == "decidida"
    acciones = [f[0] for f in c.execute("SELECT accion FROM auditoria_operaciones WHERE entidad_id = %s ORDER BY id", (fid,)).fetchall()]
    assert acciones == ["crear_financiamiento", "registrar_oferta_financiamiento", "registrar_oferta_financiamiento",
                        "aceptar_financiamiento", "ver_expediente_financiamiento"]
    # Ofertas y decisión no se editan ni se borran.
    for sql in ("UPDATE financiamiento_ofertas SET monto_clp = 1 WHERE financiamiento_id = %s",
                "DELETE FROM financiamiento_decisiones WHERE financiamiento_id = %s"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(sql, (fid,))


@pytest.mark.rf("RF-005", "SDD-18", "RF-002", "RF-060")
def test_una_sociedad_ajena_no_accede_y_los_roles_sin_permiso_tampoco(fin, c, ajena):  # noqa: F811
    fid = necesidad(fin, c)
    dos_ofertas(fin, c, fid)
    # La sociedad ajena ve el recurso como inexistente en todo (leer, comparar, ofertar, decidir) y su lista está vacía.
    for llamada in (lambda: fin.expediente(ajena, EMP, fid), lambda: fin.comparar(ajena, EMP, fid), lambda: fin.listar(ajena, EMP),
                    lambda: fin.registrar_oferta(ajena, EMP, fid, "Intrusa", 1, 1, 0, lotes.hoy()),
                    lambda: fin.decidir(ajena, EMP, fid, "rechazar", "Intento de otra sociedad")):
        with pytest.raises(NoEncontrado):
            llamada()
    assert fin.listar(ajena, EMP_AJENA) == []
    with pytest.raises(NoEncontrado):  # tampoco puede apuntar su propia empresa a un expediente ajeno
        fin.expediente(ajena, EMP_AJENA, fid)
    # Dentro de la sociedad: administración, caja, bodega, producción y compras no tienen acceso (ni a leer).
    for uid in ("u-admin", "u-caja", "u-bodega", "u-prod", "u-compras"):
        with pytest.raises(Denegado):
            fin.expediente(actor(c, uid), EMP, fid)
        with pytest.raises(Denegado):
            fin.crear(actor(c, uid), EMP, "x", 1, "y")
    # Finanzas y gerencia sí ven; nada de lo anterior dejó rastro de lecturas ajenas.
    assert fid in [f["financiamiento_id"] for f in fin.listar(actor(c, "u-ger"), EMP)]
    leyeron = c.execute("SELECT actor FROM auditoria_operaciones WHERE accion = 'ver_expediente_financiamiento' AND entidad_id = %s", (fid,)).fetchall()
    assert leyeron == []


@pytest.mark.rf("RF-005", "SDD-18")
def test_validaciones_oferta_vencida_y_motivo(fin, c):  # noqa: F811
    for malo in (0, -5, True, 2.5, "1000", None, 10**13):
        with pytest.raises(TransicionInvalida):
            fin.crear(actor(c, "u-fin"), EMP, "Necesidad", malo, "motivo")
    with pytest.raises(TransicionInvalida):
        fin.crear(actor(c, "u-fin"), EMP, "", 1000, "motivo")
    fid = necesidad(fin, c)
    hoy = lotes.hoy()
    for kw in ({"monto_clp": 0}, {"plazo_meses": 0}, {"plazo_meses": 601}, {"tasa_anual_bps": -1}, {"tasa_anual_bps": 20_001},
               {"vigente_hasta": "no-es-fecha"}, {"entidad": ""}):
        base = {"entidad": "E", "monto_clp": 1_000_000, "plazo_meses": 12, "tasa_anual_bps": 500, "vigente_hasta": hoy}
        with pytest.raises(TransicionInvalida):
            fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, **{**base, **kw})
    vencida = fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "Vieja", 5_000_000, 12, 0, hoy - timedelta(days=1))["oferta_id"]
    buena = fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "Buena", 9_000_000, 12, 800, hoy + timedelta(days=5))["oferta_id"]
    ger = actor(c, "u-ger")
    with pytest.raises(TransicionInvalida, match="vencida"):
        fin.decidir(ger, EMP, fid, "aceptar", "Intento con oferta vencida", oferta_id=vencida)
    with pytest.raises(TransicionInvalida):
        fin.decidir(ger, EMP, fid, "aceptar", "Sin indicar la oferta")
    with pytest.raises(TransicionInvalida):
        fin.decidir(ger, EMP, fid, "rechazar", "Rechazo con oferta indicada", oferta_id=buena)
    with pytest.raises(TransicionInvalida):
        fin.decidir(ger, EMP, fid, "aceptar", "corto", oferta_id=buena)
    with pytest.raises(TransicionInvalida):
        fin.decidir(ger, EMP, fid, "aceptar", "Oferta inexistente aquí", oferta_id="OFE-no-existe")
    assert fin.comparar(ger, EMP, fid)["estado"] == "abierta"  # nada de lo rechazado cambió el estado
    r = fin.decidir(ger, EMP, fid, "aceptar", "Única oferta vigente que cubre", oferta_id=buena)
    assert r["no_es_la_de_menor_costo"] in (True, False)
    # Rechazar también es una decisión humana válida y definitiva.
    otro = necesidad(fin, c)
    assert fin.decidir(ger, EMP, otro, "rechazar", "Ninguna oferta conviene este año")["decision"] == "rechazar"
    assert fin.expediente(ger, EMP, otro)["estado"] == "decidida"


@pytest.mark.rf("RF-005", "SDD-18", "RF-004")
def test_idempotencia_y_vencimientos(fin, c):  # noqa: F811
    clave = k()
    a = fin.crear(actor(c, "u-fin"), EMP, "Línea de crédito (sintética)", 4_000_000, "Cubrir invierno", clave=clave)
    b = fin.crear(actor(c, "u-fin"), EMP, "Línea de crédito (sintética)", 4_000_000, "Cubrir invierno", clave=clave)
    assert a == b and c.execute("SELECT count(*) FROM financiamientos WHERE id = %s", (a["financiamiento_id"],)).fetchone()[0] == 1
    fid = a["financiamiento_id"]
    hoy = lotes.hoy()
    ok = fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "E1", 4_000_000, 6, 600, hoy + timedelta(days=10), clave=k())
    fin.registrar_oferta(actor(c, "u-fin"), EMP, fid, "E2", 4_000_000, 6, 700, hoy + timedelta(days=400))
    venc = [v for v in fin.vencimientos(actor(c, "u-fin"), EMP, 60) if v["financiamiento_id"] == fid]
    assert [(v["tipo"], v["oferta_id"], v["vencida"]) for v in venc] == [("oferta", ok["oferta_id"], False)]
    fin.decidir(actor(c, "u-ger"), EMP, fid, "aceptar", "Menor tasa y plazo corto", oferta_id=ok["oferta_id"])
    fin_plazo = [v for v in fin.vencimientos(actor(c, "u-fin"), EMP, 400) if v["financiamiento_id"] == fid]
    assert [v["tipo"] for v in fin_plazo] == ["plazo_final"] and fin_plazo[0]["fecha"] == _sumar_meses(hoy, 6).isoformat()


def test_cuota_y_meses_son_correctos():
    assert cuota_clp(1_200_000, 12, 0) == 100_000
    assert cuota_clp(10_000_000, 12, 1_200) == 888_488  # 12 % nominal anual, sistema francés
    from datetime import date
    assert _sumar_meses(date(2026, 1, 31), 1) == date(2026, 2, 28) and _sumar_meses(date(2026, 11, 15), 3) == date(2027, 2, 15)


def test_migracion_0128_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev28_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0128_financiamiento.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'financiamiento%'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0128_financiamiento"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
