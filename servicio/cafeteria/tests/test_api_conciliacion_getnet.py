"""RF-041 · SDD-02 · API de conciliación Getnet (simulada) por HTTP: sesión, ámbito, idempotencia, validación y modo real bloqueado."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-GETNET"
CLAVE = "clave-de-prueba-larga-2"
BASE = "/cafeteria/conciliacion-getnet"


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

    nombre = f"fadwa_http_getnet_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA", "GETNET_REAL_HABILITADO")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.pop("GETNET_REAL_HABILITADO", None)
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa Getnet", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO mesas VALUES (%s, 'A', 'A1', 'Mesa A1')", (EMP,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            ids = {}
            for usuario, sucursal, rol in (("adm-a", "A", "administracion"), ("adm-b", "B", "administracion"), ("caja-a", "A", "caja"),
                                           ("ger", None, "gerencia")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["ger"]), EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, ["A", "B"])
        sesiones = {"url": _url(nombre)}
        for usuario in ("adm-a", "adm-b", "caja-a"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        with psycopg.connect(_url(nombre), autocommit=True) as c:   # administración exige segundo factor (RF-060): se activa tras abrir sesión
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["adm-a"], ids["adm-b"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


def cuerpo(*lineas, **extra):
    return {"fecha_liquidacion": "2026-12-18", "lineas": list(lineas), **extra}


@pytest.mark.rf("RF-041", "SDD-02", "RF-004")
def test_conciliacion_getnet_por_http(clientes):
    caja, adm, otra = clientes["caja-a"], clientes["adm-a"], clientes["adm-b"]
    ref = f"GN-{uuid.uuid4().hex[:10]}"
    cuenta = caja.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "ordinaria", "mesa_id": "A1"}, headers=h()).json()["cuenta_id"]
    caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 1}]}, headers=h())
    assert caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "tarjeta", "monto_clp": 4000, "referencia_externa": ref}, headers=h()).status_code == 200
    lote = cuerpo({"referencia": ref, "monto_clp": 4000, "comision_clp": 80}, {"referencia": "GN-SIN-PAGO", "monto_clp": 1500})
    # Sin clave de idempotencia, 400; caja ve pero no importa; otra sucursal no ve nada.
    assert adm.post(f"{BASE}/A/lotes", json=lote).status_code == 400
    assert caja.post(f"{BASE}/A/lotes", json=lote, headers=h()).status_code == 403
    assert otra.post(f"{BASE}/A/lotes", json=lote, headers=h()).status_code == 404
    clave = h()
    r1 = adm.post(f"{BASE}/A/lotes", json=lote, headers=clave)
    r2 = adm.post(f"{BASE}/A/lotes", json=lote, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert r1.json()["simulado"] is True and r1.json()["resultados"] == {"conciliada": 1, "sin_pago": 1}
    assert adm.post(f"{BASE}/A/lotes", json=lote, headers=h()).json()["repetido"] is True      # mismo contenido, otra clave
    estado = caja.get(f"{BASE}/A").json()
    assert [t["referencia"] for t in estado["transacciones"]] == ["GN-SIN-PAGO"] and estado["simulado"] is True
    assert otra.get(f"{BASE}/A").status_code == 404
    # Decidir: quien importó no decide; caja no decide; se decide una sola vez.
    d = {"tipo": "venta", "decision": "rechazar", "motivo": "Getnet liquidó una venta que no existe en el sistema"}
    assert adm.post(f"{BASE}/transacciones/GN-SIN-PAGO/decision", json=d).status_code == 403
    assert caja.post(f"{BASE}/transacciones/GN-SIN-PAGO/decision", json=d).status_code == 403
    # Validación: 422, no 500; el modo real queda bloqueado (409) mientras VT-03 no se levante por configuración.
    for malo in (cuerpo(), cuerpo({"referencia": "X", "monto_clp": 0}), cuerpo({"referencia": "X", "monto_clp": 5, "extra": 1}),
                 cuerpo({"referencia": "X", "monto_clp": "5"}), cuerpo({"referencia": "X", "monto_clp": 5}, origen="otro")):
        assert adm.post(f"{BASE}/A/lotes", json=malo, headers=h()).status_code == 422, malo
    real = adm.post(f"{BASE}/A/lotes", json=cuerpo({"referencia": "GN-R", "monto_clp": 5}, origen="real"), headers=h())
    assert real.status_code == 409 and "VT-03" in real.text
    sin = adm.get(f"{BASE}/A/pagos-sin-liquidar", params={"desde": "2026-12-01", "hasta": "2026-12-31"})
    assert sin.status_code == 200 and "pagos" in sin.json()
    assert adm.get(f"{BASE}/A/pagos-sin-liquidar", params={"desde": "2026-12-31", "hasta": "2026-12-01"}).status_code == 409
