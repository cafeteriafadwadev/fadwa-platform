"""RF-063 · SDD-19 · API de operabilidad por HTTP: sesión, ámbito y permisos."""
from __future__ import annotations

import json
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-OPER"
CLAVE = "clave-de-prueba-larga-2"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno
    from servicio.core import operabilidad

    nombre = f"fadwa_http_oper_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa operabilidad", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            ids = []  # noqa
            for usuario, sucursal, rol in (("adm-a", "A", "administracion"), ("adm-b", "B", "administracion"), ("caja-a", "A", "caja")):
                uid = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, EMP, sucursal, rol))
                ids.append(uid)
            c.execute("INSERT INTO outbox_eventos (empresa_id, tipo, agregado_id, correlacion, carga) VALUES (%s, 'PedidoEnviado', 'AGR-1', 'corr-1', %s)",
                      (EMP, json.dumps({"sucursal_id": "A", "email": "privado@correo.cl"})))
            def roto(_e):
                raise RuntimeError("secreto-interno")
            for _ in range(3):
                operabilidad.procesar_con_alertas(c, "prov", roto)
        sesiones = {"url": _url(nombre)}
        for usuario in ("adm-a", "adm-b", "caja-a"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        # Administración opera solo con segundo factor activado (RF-060); se marca tras abrir la sesión de prueba.
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", (ids[:2],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-063", "SDD-19", "CA-19.08")
def test_fallos_por_http_ambito_permisos_y_sin_fuga(clientes):
    caja, otra = clientes["caja-a"], clientes["adm-b"]
    assert caja.get("/cafeteria/operabilidad/fallos", params={"sucursal_id": "A"}).status_code == 403
    assert otra.get("/cafeteria/operabilidad/fallos", params={"sucursal_id": "A"}).status_code == 404
    adm = clientes["adm-a"]
    r = adm.get("/cafeteria/operabilidad/fallos", params={"sucursal_id": "A"})
    assert r.status_code == 200, r.text
    (f,) = r.json()["fallos"]
    assert (f["sucursal_id"], f["operacion"], f["estado"], f["error_clase"]) == ("A", "PedidoEnviado", "en_revision", "RuntimeError")
    assert "secreto-interno" not in r.text and "privado@correo.cl" not in r.text
    assert caja.post(f"/cafeteria/operabilidad/fallos/{f['fallo_id']}/reintento").status_code == 403
    assert otra.post(f"/cafeteria/operabilidad/fallos/{f['fallo_id']}/reintento").status_code == 404
    assert adm.post(f"/cafeteria/operabilidad/fallos/{f['fallo_id']}/reintento").status_code == 200
    assert adm.post(f"/cafeteria/operabilidad/fallos/{f['fallo_id']}/reintento").status_code == 409
