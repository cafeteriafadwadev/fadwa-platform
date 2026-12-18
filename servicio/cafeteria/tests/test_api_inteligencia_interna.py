"""RF-075 / RF-053 · SDD-12 y D-14 · API HTTP de inteligencia comercial interna y estadísticas."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]

EMP = "EMP-FADWA-INT"
CLAVE = "clave-de-prueba-larga-4"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.cafeteria.operacion import Nucleo
    from servicio.configuracion import cargar_desde_entorno
    from servicio.core.permisos import cargar_actor

    nombre = f"fadwa_http_int_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(
        DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
        EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa inteligencia", EMPRESA_ES_SINTETICA="1",
    )
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000012-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            for usuario, sucursal, rol in (("ger", None, "gerencia"), ("caja", "A", "caja"), ("adm-b", "B", "administracion")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["ger"]), EMP, "latte", "Latte", 3200, "barra", {}, ["A"])
        sesiones = {}
        for usuario in ("ger", "caja", "adm-b"):
            cli = TestClient(app)
            assert cli.post("/sesion", json={"usuario": usuario, "clave": CLAVE}).status_code == 200
            sesiones[usuario] = cli
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["ger"], ids["adm-b"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-075", "RF-053", "SDD-12")
def test_http_inteligencia_comercial_estadisticas_y_export(clientes):
    ger, caja, otra = clientes["ger"], clientes["caja"], clientes["adm-b"]
    assert caja.get("/cafeteria/inteligencia/sucursales/A/comercial").status_code == 403
    assert otra.get("/cafeteria/inteligencia/sucursales/A/comercial").status_code == 404

    r = ger.get("/cafeteria/inteligencia/sucursales/A/comercial")
    assert r.status_code == 200
    body = r.json()
    assert body["separacion"]["cobranza_excluida_de_ventas"] is True
    assert body["ranking"][0]["producto_id"] == "latte"
    assert body["ranking"][0]["disponibilidad"] == "disponible_sin_ventas"

    est = ger.get("/cafeteria/inteligencia/sucursales/A/estadisticas", params={"agrupar_por": "tipo"})
    assert est.status_code == 200 and est.json()["regla_d14"] == "sin_descuentos_ni_devoluciones"
    assert ger.get("/cafeteria/inteligencia/sucursales/A/estadisticas", params={"agrupar_por": "invalido"}).status_code == 422

    csv_r = ger.get("/cafeteria/inteligencia/sucursales/A/exportar.csv")
    assert csv_r.status_code == 200 and "text/csv" in csv_r.headers["content-type"] and "latte" in csv_r.text
