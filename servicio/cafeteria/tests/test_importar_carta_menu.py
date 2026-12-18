"""Importación idempotente del snapshot real de carta (137 ítems, variantes, categorías comerciales)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from servicio.cafeteria.importar_carta_menu import (
    SNAPSHOT_DEFAULT,
    importar_carta_menu,
    leer_snapshot,
)
from servicio.migracion import aplicar_migraciones

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]

EMP = "EMP-CARTA-MENU"
SUC = "CENTRO"
SNAPSHOT = SNAPSHOT_DEFAULT


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture
def db_carta():
    nombre = f"fadwa_carta_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    url = _url(nombre)
    aplicar_migraciones(url)
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, '76000039-9', 'Carta')", (EMP,))
        c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería')", (EMP,))
        c.execute(
            "INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) "
            "VALUES (%s, %s, 'CAFETERIA', 'Local', true)",
            (EMP, SUC),
        )
    try:
        yield url
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def test_snapshot_fechado_esta_versionado_en_el_repo():
    assert SNAPSHOT.is_file()
    datos = leer_snapshot(SNAPSHOT)
    assert len(datos["categories"]) == 7
    items = [i for c in datos["categories"] for i in c["items"] if i.get("active", True)]
    assert len(items) == 137
    con_var = [i for i in items if i.get("variants")]
    assert len(con_var) == 8
    assert sum(len(i["variants"]) for i in con_var) == 11


@pytest.mark.rf("RF-010")
def test_importacion_idempotente_7_categorias_137_items_11_variantes(db_carta):
    with psycopg.connect(db_carta) as c:
        informe1 = importar_carta_menu(c, EMP, SUC, ruta_snapshot=SNAPSHOT, publicar=False)
        c.commit()
    assert informe1.categorias == 7
    assert informe1.items_activos == 137
    assert informe1.items_con_variantes == 8
    assert informe1.filas_variante == 11
    assert informe1.publicado is False
    assert len(informe1.uuids_frios_con_variantes) == 2
    assert informe1.creados["categorias"] == 7
    assert informe1.creados["productos"] == 137
    assert informe1.creados["variantes"] == 11

    with psycopg.connect(db_carta) as c:
        cats = c.execute("SELECT count(*) FROM carta_categorias WHERE empresa_id = %s", (EMP,)).fetchone()[0]
        prods = c.execute("SELECT count(*) FROM productos_venta WHERE empresa_id = %s", (EMP,)).fetchone()[0]
        vars_ = c.execute(
            "SELECT count(*) FROM producto_variantes WHERE empresa_id = %s AND activo", (EMP,)
        ).fetchone()[0]
        pubs = c.execute("SELECT count(*) FROM catalogo_revisiones WHERE empresa_id = %s", (EMP,)).fetchone()[0]
        assert (cats, prods, vars_, pubs) == (7, 137, 11, 0)

        informe2 = importar_carta_menu(c, EMP, SUC, ruta_snapshot=SNAPSHOT, publicar=False)
        c.commit()
        cats2 = c.execute("SELECT count(*) FROM carta_categorias WHERE empresa_id = %s", (EMP,)).fetchone()[0]
        prods2 = c.execute("SELECT count(*) FROM productos_venta WHERE empresa_id = %s", (EMP,)).fetchone()[0]
        vars2 = c.execute(
            "SELECT count(*) FROM producto_variantes WHERE empresa_id = %s AND activo", (EMP,)
        ).fetchone()[0]
        assert (cats2, prods2, vars2) == (7, 137, 11)
        assert informe2.creados == {"categorias": 0, "productos": 0, "variantes": 0}
        assert informe2.sin_cambio["categorias"] == 7
        assert informe2.sin_cambio["productos"] == 137
        assert informe2.sin_cambio["variantes"] == 11
        assert informe2.cotejo["delta_vs_as_is"] == -1
        assert informe2.cotejo["delta_vs_adenda"] == 7


def test_importador_rechaza_autopublicar(db_carta):
    with psycopg.connect(db_carta) as c:
        with pytest.raises(ValueError, match="publicar"):
            importar_carta_menu(c, EMP, SUC, publicar=True)


@pytest.mark.rf("RF-010")
def test_migracion_0137_se_revierte_y_se_vuelve_a_aplicar():
    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_m137_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = DIRECTORIO_MIGRACIONES / "reversiones" / "0137_carta_comercial_variantes.sql"
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute(reversion.read_text(encoding="utf-8"))
            assert c.execute(
                "SELECT to_regclass('carta_categorias')"
            ).fetchone()[0] is None
        assert aplicar_migraciones(_url(nombre)) == ["0137_carta_comercial_variantes"]
        with psycopg.connect(_url(nombre)) as c:
            assert c.execute("SELECT to_regclass('producto_variantes')").fetchone()[0] == "producto_variantes"
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
