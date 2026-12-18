"""RF-051 · SDD-13 · API HTTP del ledger de fidelización, opt-out y migraciones."""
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

EMP = "EMP-FADWA-FID"
CLAVE = "clave-de-prueba-larga-6"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_http_fid_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(
        DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
        EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa fidelizacion", EMPRESA_ES_SINTETICA="1",
    )
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000014-3', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'A', 'CAFETERIA', 'Local A', true)", (EMP,))
            for usuario, sucursal, rol in (("adm", None, "administracion"), ("ger", None, "gerencia"), ("caja", "A", "caja")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
        sesiones = {}
        for usuario in ("adm", "ger", "caja"):
            cli = TestClient(app)
            assert cli.post("/sesion", json={"usuario": usuario, "clave": CLAVE}).status_code == 200
            sesiones[usuario] = cli
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["adm"], ids["ger"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


BASE = "/cafeteria/fidelizacion"


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-051", "SDD-13", "CA-13.01")
def test_http_fidelizacion_ledger_opt_out_y_migracion(clientes):
    adm, ger, caja = clientes["adm"], clientes["ger"], clientes["caja"]
    assert caja.post(f"{BASE}/socios", json={"identificador": "x@x.cl", "nombre": "X"}, headers=h()).status_code == 403

    s = adm.post(f"{BASE}/socios", json={"identificador": "cli1@example.invalid", "nombre": "Cliente 1"}, headers=h())
    assert s.status_code == 200
    sid = s.json()["socio_id"]

    a1 = adm.post(f"{BASE}/socios/{sid}/acumulaciones", json={"puntos": 120, "referencia_venta": "V-1"}, headers=h())
    a2 = adm.post(f"{BASE}/socios/{sid}/acumulaciones", json={"puntos": 120, "referencia_venta": "V-1"}, headers=h())
    assert a1.status_code == 200 and a1.json()["saldo_puntos"] == 120 and a2.json()["repetido"] is True

    c1 = adm.post(f"{BASE}/socios/{sid}/canjes", json={"puntos": 50, "recompensa": "te-sobre"}, headers=h())
    assert c1.status_code == 200 and c1.json()["saldo_puntos"] == 70
    assert adm.post(f"{BASE}/socios/{sid}/canjes", json={"puntos": 80, "recompensa": "te-sobre"}, headers=h()).status_code == 409

    assert adm.post(f"{BASE}/socios/{sid}/opt-out", json={"opt_out_campanas": True}).status_code == 200
    assert all(e["socio_id"] != sid for e in ger.get(f"{BASE}/campanas/elegibles").json()["elegibles"])
    assert any(x["socio_id"] == sid and x["opt_out_campanas"] is True for x in ger.get(f"{BASE}/socios").json()["socios"])

    mig = ger.post(f"{BASE}/migraciones/ensayo", json={
        "origen": "club-v1",
        "registros": [{"identificador": "m1@example.invalid", "nombre": "M1", "saldo_puntos": 300}],
        "puntos_esperados_total": 300,
    })
    assert mig.status_code == 200 and mig.json()["estado"] == "ensayo_ok"
    assert ger.post(f"{BASE}/migraciones/{mig.json()['migracion_id']}/activar").json()["estado"] == "activada"
