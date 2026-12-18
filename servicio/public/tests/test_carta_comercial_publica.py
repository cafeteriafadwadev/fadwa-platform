"""Proyección pública 0.5.0: categorías comerciales, description/note/extra y variantes."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from servicio import seguridad
from servicio.aplicacion import crear_app
from servicio.cafeteria.importar_carta_menu import SNAPSHOT_DEFAULT, importar_carta_menu
from servicio.cafeteria.operacion import Nucleo
from servicio.configuracion import cargar_desde_entorno
from servicio.core.permisos import cargar_actor

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]

EMP = "EMP-FADWA-COMERCIAL"
TOKEN = "token-carta-comercial-050"
SUC = "CENTRO"


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


def _auth() -> dict:
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="module")
def entorno_comercial():
    nombre = f"fadwa_com_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = (
        "DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE",
        "EMPRESA_ES_SINTETICA", "PUBLIC_API_TOKEN", "PUBLIC_SUCURSAL_ID", "TAREAS_DE_FONDO", "MESA_QR_SECRET",
    )
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(
        DATABASE_URL=_url(nombre),
        ADMIN_USUARIO="admin",
        ADMIN_CLAVE="clave-de-prueba-larga-1",
        EMPRESA_ID=EMP,
        EMPRESA_NOMBRE="Fadwa comercial",
        EMPRESA_ES_SINTETICA="1",
        PUBLIC_API_TOKEN=TOKEN,
        PUBLIC_SUCURSAL_ID=SUC,
        MESA_QR_SECRET="secreto-de-prueba-del-qr-de-mesa-0123456789",
        TAREAS_DE_FONDO="0",
    )
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000049-6', 'Fadwa comercial')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería')", (EMP,))
            c.execute(
                "INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) "
                "VALUES (%s, %s, 'CAFETERIA', 'Centro', true)",
                (EMP, SUC),
            )
            ger_id = seguridad.crear_usuario(c, EMP, "gerente", "caja", "clave-de-prueba-larga-2")
            c.execute(
                "INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'gerencia')",
                (ger_id, EMP),
            )
            informe = importar_carta_menu(c, EMP, SUC, ruta_snapshot=SNAPSHOT_DEFAULT, publicar=False)
            assert informe.items_activos == 137
            # Sin publicar: catálogo público vacío (gobernanza).
            Nucleo(c).publicar_catalogo_publico(
                cargar_actor(c, ger_id), EMP, SUC, "publica carta comercial de prueba",
                clave=uuid.uuid4().hex,
            )
        cliente = TestClient(app)
        yield {"cliente": cliente, "url": _url(nombre), "ger_id": ger_id, "informe": informe}
    finally:
        for k, v in previo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-010")
def test_catalog_expone_7_categorias_comerciales_descripciones_y_variantes(entorno_comercial):
    r = entorno_comercial["cliente"].get("/api/v1/public/catalog", headers=_auth())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["contractVersion"] == "0.5.0"
    assert body["catalogRevision"] >= 1
    cats = body["categories"]
    assert [c["id"] for c in cats] == [
        "salado", "sandwiches", "fajitas", "dulces", "frios", "calientes", "para-llevar",
    ]
    assert cats[0]["subtitle"]
    assert cats[1]["extra"]  # sandwiches extra pan
    assert cats[2]["extra"]  # fajitas salsa
    items = [i for c in cats for i in c["items"]]
    assert len(items) == 137
    con_desc = [i for i in items if i.get("description")]
    assert len(con_desc) == 85
    waffle = next(i for i in items if i["id"] == "dulces-7")
    assert waffle["price"] == 1900
    assert len(waffle["variants"]) == 2
    assert waffle["variants"][0]["price"] == 4000
    assert waffle["station"] == "vitrina"
    iced = next(i for i in items if i["id"].startswith("c8b9fa3f"))
    assert iced["categoryId"] == "frios" and iced["variants"]
    assert iced["station"] == "barra"
    note_item = next(i for i in items if i.get("note"))
    assert note_item["id"] == "frios-5"


@pytest.mark.rf("RF-010")
def test_categories_incluye_subtitle_note_extra_y_orden(entorno_comercial):
    r = entorno_comercial["cliente"].get("/api/v1/public/categories", headers=_auth())
    assert r.status_code == 200
    cats = r.json()["categories"]
    assert len(cats) == 7
    assert cats[0]["id"] == "salado" and cats[0]["position"] == 0
    assert "subtitle" in cats[0] and "extra" in cats[1]


@pytest.mark.rf("RF-010", "RF-050")
def test_pedido_con_variant_id_usa_precio_de_variante(entorno_comercial):
    c = entorno_comercial["cliente"]
    cat = c.get("/api/v1/public/catalog", headers=_auth()).json()
    waffle = next(i for cat_ in cat["categories"] for i in cat_["items"] if i["id"] == "dulces-7")
    variante = waffle["variants"][0]
    r = c.post(
        "/api/v1/public/orders",
        headers={**_auth(), "Idempotency-Key": f"var-{uuid.uuid4().hex}"},
        json={"items": [{"id": "dulces-7", "quantity": 1, "variantId": variante["id"]}], "name": "Ana"},
    )
    assert r.status_code == 202, r.text
    assert r.json()["total"] == variante["price"]
    assert r.json()["currency"] == "CLP"


@pytest.mark.rf("RF-010")
def test_availability_y_etag_con_carta_comercial(entorno_comercial):
    c = entorno_comercial["cliente"]
    cat = c.get("/api/v1/public/catalog", headers=_auth())
    etag = cat.headers["ETag"]
    assert c.get("/api/v1/public/catalog", headers={**_auth(), "If-None-Match": etag}).status_code == 304
    av = c.get("/api/v1/public/availability", headers=_auth()).json()
    assert av["contractVersion"] == "0.5.0"
    assert sum(1 for i in av["items"] if i["status"] == "disponible") == 137
