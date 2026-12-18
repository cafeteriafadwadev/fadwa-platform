"""RF-042 · SDD-02 · API del documento de venta simulado por HTTP: sesión, ámbito, idempotencia y cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-DOCV"
CLAVE = "clave-de-prueba-larga-2"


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

    nombre = f"fadwa_http_docv_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA", "EMISION_DTE_REAL_APROBADA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.pop("EMISION_DTE_REAL_APROBADA", None)
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa documentos", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            ids = {}
            for usuario, sucursal, rol in (("caja-a", "A", "caja"), ("caja-b", "B", "caja"), ("bodega-a", "A", "bodega"), ("gerente", None, "gerencia")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["gerente"]), EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, ["A", "B"])
        sesiones = {"url": _url(nombre)}
        for usuario in ("caja-a", "caja-b", "bodega-a"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-042", "SDD-02", "CP-02.04", "VT-01")
def test_documento_simulado_por_http_idempotencia_ambito_y_bloqueo_real(clientes):
    caja = clientes["caja-a"]
    cuenta = caja.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "ordinaria"}, headers=h()).json()["cuenta_id"]
    caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 1}]}, headers=h())
    caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "tarjeta", "monto_clp": 1500, "referencia_externa": f"TJ-{uuid.uuid4().hex}"}, headers=h())
    caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "efectivo", "monto_clp": 2500, "referencia_externa": f"EF-{uuid.uuid4().hex}"}, headers=h())
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        pagos = [r[0] for r in c.execute("SELECT id FROM pagos WHERE cuenta_id = %s ORDER BY creado_en, id", (cuenta,)).fetchall()]
    assert len(pagos) == 2
    clave = h()
    r1 = caja.post(f"/cafeteria/documentos-venta/pagos/{pagos[1]}", headers=clave)
    r2 = caja.post(f"/cafeteria/documentos-venta/pagos/{pagos[1]}", headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert (r1.json()["tipo"], r1.json()["simulado"], r1.json()["valido_tributariamente"]) == ("dte_simulado", True, False)
    assert caja.post(f"/cafeteria/documentos-venta/pagos/{pagos[0]}", json={"resultado_emisor": "incierto"}).json()["estado"] == "pendiente_conciliacion"
    estado = caja.get(f"/cafeteria/documentos-venta/cuentas/{cuenta}").json()
    assert estado["mixto"] is True and estado["completo"] is False and len(estado["pendientes_de_conciliacion"]) == 1
    # Cuerpos malos: 422, no 500; el modo real está bloqueado (409); la caja no concilia (403).
    for malo in ({"modo": "otro"}, {"resultado_emisor": "mágico"}, {"extra": 1}):
        assert caja.post(f"/cafeteria/documentos-venta/pagos/{pagos[1]}", json=malo).status_code == 422, malo
    assert caja.post(f"/cafeteria/documentos-venta/pagos/{pagos[1]}", json={"modo": "real"}).status_code == 409
    doc = estado["pagos"][0]["documento_id"]
    assert caja.post(f"/cafeteria/documentos-venta/{doc}/conciliacion", json={"resultado": "emitido"}).status_code == 403
    assert caja.post(f"/cafeteria/documentos-venta/{doc}/conciliacion", json={"resultado": "talvez"}).status_code == 422
    # Otra sucursal y rol sin permiso: el recurso no existe / está denegado.
    assert clientes["caja-b"].post(f"/cafeteria/documentos-venta/pagos/{pagos[1]}").status_code == 404
    assert clientes["caja-b"].get(f"/cafeteria/documentos-venta/cuentas/{cuenta}").status_code == 404
    assert clientes["bodega-a"].get(f"/cafeteria/documentos-venta/cuentas/{cuenta}").status_code == 403
    assert clientes["bodega-a"].post(f"/cafeteria/documentos-venta/pagos/{pagos[1]}").status_code == 403
