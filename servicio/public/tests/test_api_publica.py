"""Contrato público /api/v1/public (ADR-0019, RF-010).

Falla si el payload filtra costo/stock/PII/receta, si no exige Bearer,
o si catalog no refleja publicar_producto dejando intacta la venta histórica.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]

EMP = "EMP-FADWA-PUBLIC"
TOKEN = "token-publico-de-prueba-fase1"
PROHIBIDOS = ("cost", "stock", "receta", "email", "margen", "proveedor", "kardex", "insumo")


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


def _auth() -> dict:
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.cafeteria.operacion import Nucleo
    from servicio.configuracion import cargar_desde_entorno
    from servicio.core.permisos import cargar_actor

    nombre = f"fadwa_public_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = (
        "DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE",
        "EMPRESA_ES_SINTETICA", "PUBLIC_API_TOKEN", "PUBLIC_SUCURSAL_ID", "TAREAS_DE_FONDO",
    )
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(
        DATABASE_URL=_url(nombre),
        ADMIN_USUARIO="admin",
        ADMIN_CLAVE="clave-de-prueba-larga-1",
        EMPRESA_ID=EMP,
        EMPRESA_NOMBRE="Fadwa public",
        EMPRESA_ES_SINTETICA="1",
        PUBLIC_API_TOKEN=TOKEN,
        PUBLIC_SUCURSAL_ID="CENTRO",
        TAREAS_DE_FONDO="0",
    )
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Fadwa public (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute(
                "INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                "(%s, 'CENTRO', 'CAFETERIA', 'Local Centro', true)",
                (EMP,),
            )
            c.execute("INSERT INTO mesas VALUES (%s, 'CENTRO', 'M1', 'Mesa 1')", (EMP,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            ger_id = seguridad.crear_usuario(c, EMP, "gerente", "caja", "clave-de-prueba-larga-2")
            caja_id = seguridad.crear_usuario(c, EMP, "cajera", "caja", "clave-de-prueba-larga-2")
            c.execute(
                "INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, 'gerencia')",
                (ger_id, EMP),
            )
            c.execute(
                "INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, 'CENTRO', 'caja')",
                (caja_id, EMP),
            )
            Nucleo(c).publicar_producto(
                cargar_actor(c, ger_id), EMP, "espresso", "Espresso", 2200, "barra", {"cafe": 9}, ["CENTRO"],
            )
        cliente = TestClient(app)
        yield {
            "cliente": cliente,
            "url": _url(nombre),
            "ger_id": ger_id,
            "caja_id": caja_id,
            "app": app,
        }
    finally:
        for k, v in previo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def _assert_sin_secretos(payload) -> None:
    blob = json.dumps(payload, ensure_ascii=False).lower()
    for palabra in PROHIBIDOS:
        assert palabra not in blob, f"filtró secreto: {palabra}"
    if isinstance(payload, dict):
        claves = {k.lower() for k in _claves_anidadas(payload)}
        for palabra in PROHIBIDOS:
            assert palabra not in claves, f"clave prohibida: {palabra}"


def _claves_anidadas(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _claves_anidadas(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _claves_anidadas(item)


@pytest.mark.rf("RF-010")
def test_sin_token_responde_401(clientes):
    r = clientes["cliente"].get("/api/v1/public/catalog")
    assert r.status_code == 401
    r2 = clientes["cliente"].get("/api/v1/public/catalog", headers={"Authorization": "Bearer otro"})
    assert r2.status_code == 401


@pytest.mark.rf("RF-010")
def test_catalog_sin_costo_stock_pii(clientes):
    r = clientes["cliente"].get("/api/v1/public/catalog", headers=_auth())
    assert r.status_code == 200, r.text
    body = r.json()
    _assert_sin_secretos(body)
    assert "ETag" in r.headers
    assert body["sucursalId"] == "CENTRO"
    items = [i for cat in body["categories"] for i in cat["items"]]
    espresso = next(i for i in items if i["id"] == "espresso")
    assert espresso["price"] == 2200
    assert espresso["currency"] == "CLP"
    assert espresso["revision"] == 1
    assert espresso["categoryId"] == "barra"
    assert espresso["active"] is True


@pytest.mark.rf("RF-010")
def test_categories_y_availability_sin_cantidades(clientes):
    cats = clientes["cliente"].get("/api/v1/public/categories", headers=_auth())
    assert cats.status_code == 200
    _assert_sin_secretos(cats.json())
    assert any(c["id"] == "barra" for c in cats.json()["categories"])

    avail = clientes["cliente"].get("/api/v1/public/availability", headers=_auth())
    assert avail.status_code == 200
    body = avail.json()
    _assert_sin_secretos(body)
    espresso = next(i for i in body["items"] if i["id"] == "espresso")
    assert espresso["status"] in ("disponible", "agotado", "no_publicado")
    # Sin números de inventario en el payload
    blob = json.dumps(body)
    assert not re.search(r'"cantidad"|"units"|"stock"|\bml\b|\bg\b', blob, re.I)


@pytest.mark.rf("RF-010", "CP-01.03")
def test_publicar_producto_refleja_catalog_y_no_toca_venta_historica(clientes):
    from servicio.cafeteria.operacion import Nucleo
    from servicio.core.permisos import cargar_actor

    with psycopg.connect(clientes["url"], autocommit=True) as c:
        n = Nucleo(c)
        gerente = cargar_actor(c, clientes["ger_id"])
        cajera = cargar_actor(c, clientes["caja_id"])
        cuenta = n.abrir_cuenta(cajera, EMP, "CENTRO", "ordinaria", mesa_id="M1")
        n.agregar_lineas(cajera, EMP, cuenta["cuenta_id"], [{"producto_id": "espresso", "cantidad": 1}])
        precio_antes = c.execute(
            "SELECT precio_unitario_clp, producto_version FROM lineas_cuenta WHERE cuenta_id = %s",
            (cuenta["cuenta_id"],),
        ).fetchone()
        assert precio_antes == (2200, 1)

        publicado = n.publicar_producto(
            gerente, EMP, "espresso", "Espresso", 2800, "barra", {"cafe": 9}, ["CENTRO"],
        )
        assert publicado["version"] == 2

        linea = c.execute(
            "SELECT precio_unitario_clp, producto_version FROM lineas_cuenta WHERE cuenta_id = %s",
            (cuenta["cuenta_id"],),
        ).fetchone()
        assert linea == (2200, 1)

    r = clientes["cliente"].get("/api/v1/public/catalog", headers=_auth())
    assert r.status_code == 200
    items = [i for cat in r.json()["categories"] for i in cat["items"]]
    espresso = next(i for i in items if i["id"] == "espresso")
    assert espresso["price"] == 2800
    assert espresso["revision"] == 2
    _assert_sin_secretos(r.json())


@pytest.mark.rf("RF-010")
def test_catalog_etag_condicional_304(clientes):
    c = clientes["cliente"]
    r = c.get("/api/v1/public/catalog", headers=_auth())
    etag = r.headers["ETag"]
    assert etag.startswith('"') and etag.endswith('"')
    igual = c.get("/api/v1/public/catalog", headers={**_auth(), "If-None-Match": etag})
    assert igual.status_code == 304
    assert igual.content == b""
    otro = c.get("/api/v1/public/catalog", headers={**_auth(), "If-None-Match": '"otro"'})
    assert otro.status_code == 200
    # El 304 no exime de auth: sin token sigue siendo 401.
    assert c.get("/api/v1/public/catalog", headers={"If-None-Match": etag}).status_code == 401
