"""RF-075 (D-06, CP-C01.02) · precio pagado contra precio de mercado y cotizaciones. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

from decimal import Decimal

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.precios import Precios, factor_unidad
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, sucursal, url)
from servicio.core.permisos import Denegado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def pre(c):  # noqa: F811
    return Precios(c)


@pytest.fixture
def leche(c):  # noqa: F811
    """Insumo nuevo por prueba: precios y referencias son de la empresa y no se mezclan entre casos."""
    i = f"leche-{k()[:6]}"
    c.execute("INSERT INTO insumos VALUES (%s, %s, 'Leche', 'ml', NULL)", (EMP, i))
    return i


def _fila(pre, suc, insumo):
    return next(f for f in pre.comparacion(actor(pre.c, "u-admin"), EMP, suc) if f["insumo_id"] == insumo)


def test_unidades_de_referencia_se_llevan_a_la_unidad_del_insumo():
    assert factor_unidad("L", "ml") == 1000
    assert factor_unidad("kg", "g") == 1000
    assert factor_unidad("bandeja 30 un", "u") == 30
    with pytest.raises(TransicionInvalida):
        factor_unidad("kg", "ml")


@pytest.mark.rf("RF-075", "CP-C01.02")
def test_cp_c01_02_menor_precio_de_chillan_con_comercio_fecha_y_diferencia(pre, c, sucursal, leche):  # noqa: F811
    hoy = lotes.hoy()
    prv = proveedor(pre, c, rut_nuevo())
    # Último pagado: 1.250 por litro, neto (12 L a 15.000 la caja, recibidos hoy).
    pre.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv,
                            [{"insumo_id": leche, "recibida": 1, "factor": 12000, "costo_unitario_clp": 15000}])
    adm = actor(c, "u-admin")
    # Tres comercios de Chillán (precio con IVA, como en góndola) y uno de otra localidad, más barato, que no cuenta.
    for comercio, precio in (("Unimarc", 1190), ("Santa Isabel", 1309), ("Alvi", 1428)):
        pre.registrar_referencia(adm, EMP, sucursal, leche, comercio=comercio, producto="Leche 1 L", precio_clp=precio,
                                 contenido=1000, tipo_precio="vigente", fecha_consulta=hoy, clave=k())
    c.execute("INSERT INTO precios_mercado (empresa_id, id, insumo_id, localidad, comercio, producto, precio_clp, contenido, "
              "tipo_precio, fecha_consulta, actor) VALUES (%s, %s, %s, 'Concepción', 'Otro', 'Leche 1 L', 500, 1000, "
              "'vigente', %s, 'u-admin')", (EMP, f"PMR-{k()[:8]}", leche, hoy))
    f = _fila(pre, sucursal, leche)
    assert Decimal(f["pagado"]["neto_por_unidad"]) * 1000 == 1250
    m = f["mercado"]
    assert (m["comercio"], m["fecha_consulta"], m["referencias"]) == ("Unimarc", hoy.isoformat(), 3)
    assert m["neto_por_unidad"] * 1000 == 1000  # 1.190 con IVA = 1.000 neto por litro
    assert f["diferencia_por_unidad"] * 1000 == 250 and f["diferencia_pct"] == 25
    assert f["localidad"] == "Chillán"
    assert m["ultima_consulta"] == hoy.isoformat() and m["por_actualizar"] is False
    # Una consulta más nueva del mismo comercio reemplaza a la anterior al comparar; la anterior queda en el historial.
    pre.registrar_referencia(adm, EMP, sucursal, leche, comercio="Unimarc", producto="Leche 1 L", precio_clp=1666,
                             contenido=1000, tipo_precio="regular", fecha_consulta=hoy, clave=k())
    f = _fila(pre, sucursal, leche)
    assert f["mercado"]["comercio"] == "Santa Isabel" and f["mercado"]["neto_por_unidad"] * 1000 == 1100
    assert len(pre.referencias(adm, EMP, sucursal, leche)) == 4
    # Nada de esto cambia el costo del inventario.
    assert lotes.costo_vigente(c, EMP, leche) * 1000 == 1250
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE precios_mercado SET precio_clp = 1 WHERE insumo_id = %s", (leche,))


@pytest.mark.rf("RF-075", "CP-C01.02")
def test_cotizaciones_del_mismo_proveedor_se_comparan_con_unidad_normalizada(pre, c, sucursal, leche):  # noqa: F811
    prv = proveedor(pre, c, rut_nuevo())
    com = actor(c, "u-compras")
    hoy = lotes.hoy()
    # Caja de 12 L a 14.400 neto y, después, bidón de 5 L a 6.500 neto: 1.200 y 1.300 por litro.
    pre.registrar_cotizacion(com, EMP, sucursal, prv, leche, precio_clp=14400, contenido=12000, fecha=hoy.replace(day=1), clave=k())
    pre.registrar_cotizacion(com, EMP, sucursal, prv, leche, precio_clp=6500, contenido=5000, fecha=hoy, clave=k())
    cot = pre.cotizaciones(actor(c, "u-admin"), EMP, sucursal, leche)
    assert [x["neto_por_unidad"] * 1000 for x in cot] == [1300, 1200]
    assert cot[0]["variacion_pct"] == Decimal("8.3") and cot[1]["variacion_pct"] is None
    # Las cotizaciones no son precio pagado ni mercado.
    f = _fila(pre, sucursal, leche)
    assert f["pagado"] is None and f["mercado"] is None
    with pytest.raises(Denegado):
        pre.registrar_cotizacion(actor(c, "u-bodega"), EMP, sucursal, prv, leche, precio_clp=1, contenido=1, fecha=hoy)
    with pytest.raises(Denegado):
        pre.comparacion(actor(c, "u-caja"), EMP, sucursal)


@pytest.mark.rf("RF-075")
def test_importar_el_estudio_de_mercado_no_duplica_e_informa_lo_que_no_calza(pre, c, sucursal, leche):  # noqa: F811
    filas = [
        {"insumo_id": leche, "unidad": "L", "comercio": "Eltit Chillan", "producto": "Surlat 1 L", "precio_clp": "1199",
         "precio_por_unidad_clp": "1199", "tipo_precio": "vigente", "fecha_consulta": "2026-12-02"},
        {"insumo_id": leche, "unidad": "L", "comercio": "Eltit Chillan", "producto": "Parral 900 ml", "precio_clp": "1990",
         "precio_por_unidad_clp": "2211", "tipo_precio": "vigente", "fecha_consulta": "2026-12-02"},
        {"insumo_id": "pan", "unidad": "kg", "comercio": "Unimarc", "producto": "Marraqueta granel", "precio_clp": "1095",
         "precio_por_unidad_clp": "2190", "tipo_precio": "vigente por 500 g", "fecha_consulta": "2026-12-02"},
        {"insumo_id": "", "unidad": "kg", "comercio": "Alvi", "producto": "Azúcar", "precio_clp": "990",
         "precio_por_unidad_clp": "990", "tipo_precio": "regular", "fecha_consulta": "2026-12-02"},
    ]
    adm = actor(c, "u-admin")
    r = pre.importar_referencias(adm, EMP, sucursal, filas)
    assert r["cargadas"] == 2 and [o["fila"] for o in r["omitidas"]] == [3, 4]  # pan es por unidad, no por kg; sin insumo
    refs = pre.referencias(adm, EMP, sucursal, leche)
    assert sorted(Decimal(x["contenido"]).quantize(Decimal(1)) for x in refs) == [900, 1000]
    again = pre.importar_referencias(adm, EMP, sucursal, filas)
    assert again["cargadas"] == 0 and {o["motivo"] for o in again["omitidas"][:2]} == {"ya estaba cargada"}
    with pytest.raises(Denegado):
        pre.importar_referencias(actor(c, "u-bodega"), EMP, sucursal, filas)


def test_migracion_0119_se_revierte():
    import uuid
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev19_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as c:  # noqa: F811
            c.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0119_cafeteria_precios_mercado.sql").read_text(encoding="utf-8"))
            c.commit()
            assert c.execute("SELECT to_regclass('precios_mercado'), to_regclass('cotizaciones_proveedor')").fetchone() == (None, None)
        assert aplicar_migraciones(_url(nombre)) == ["0119_cafeteria_precios_mercado"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-075")
def test_precio_de_mercado_por_actualizar_si_es_de_antes_de_esta_semana_de_compras(pre, c, sucursal, leche):  # noqa: F811
    """Gerencia (2026-12-14): los precios de mercado se actualizan cada vez que se va a comprar (lista del lunes)."""
    from datetime import timedelta
    hoy = lotes.hoy()
    lunes = hoy - timedelta(days=hoy.weekday())
    adm = actor(c, "u-admin")
    pre.registrar_referencia(adm, EMP, sucursal, leche, comercio="Alvi", producto="Leche 1 L", precio_clp=1190, contenido=1000,
                             tipo_precio="regular", fecha_consulta=lunes - timedelta(days=1), clave=k())
    assert _fila(pre, sucursal, leche)["mercado"]["por_actualizar"] is True
    pre.registrar_referencia(adm, EMP, sucursal, leche, comercio="Unimarc", producto="Leche 1 L", precio_clp=1290, contenido=1000,
                             tipo_precio="vigente", fecha_consulta=lunes, clave=k())
    m = _fila(pre, sucursal, leche)["mercado"]
    assert m["por_actualizar"] is False and m["comercio"] == "Alvi"  # el más bajo sigue siendo el de Alvi
