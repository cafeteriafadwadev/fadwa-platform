"""Incremento 2 · API de bodega y abastecimiento sobre la aplicación real (sesión, ámbito,
idempotencia y decisiones protegidas por estado). Datos sintéticos."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-BODEGA"
BASE = "/cafeteria/abastecimiento"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_bodega_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa bodega", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos (empresa_id, id, nombre, unidad, costo_referencia_clp) VALUES "
                      "(%s, 'leche', 'Leche', 'ml', NULL), (%s, 'torta', 'Torta', 'porcion', NULL)", (EMP, EMP))
            ids = {}
            for usuario, sucursal, rol in (("bodega-a", "A", "bodega"), ("cajera-a", "A", "caja"),
                                           ("bodega-b", "B", "bodega"), ("administra", None, "administracion")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", "clave-de-prueba-larga-2")
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
        sesiones = {}
        for usuario in ids:
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": "clave-de-prueba-larga-2"})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        # Administración opera solo con segundo factor activado (RF-060); se marca tras abrir la sesión de prueba.
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = %s", (ids["administra"],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


def _proveedor(clientes):
    r = clientes["administra"].post(f"{BASE}/proveedores", json={"rut": "76543210-3", "razon_social": "Lácteos Sintéticos"})
    assert r.status_code == 200, r.text
    return r.json()["proveedor_id"]


def _saldo(cliente, sucursal, insumo):
    r = cliente.get(f"{BASE}/{sucursal}/existencias")
    assert r.status_code == 200, r.text
    return next(float(x["saldo"]) for x in r.json() if x["insumo_id"] == insumo)


@pytest.mark.rf("RF-032", "RF-023", "RF-004", "CP-05.05")
def test_bodega_recibe_por_http_con_cuarentena_y_reintento_sin_duplicar(clientes):
    bod, adm = clientes["bodega-a"], clientes["administra"]
    prv = _proveedor(clientes)
    cuerpo = {"proveedor_id": prv, "lineas": [{"insumo_id": "leche", "recibida": 10, "factor": 1000, "cuarentena": 2,
                                               "motivo": "caja abollada", "vencimiento": "2099-01-31"}]}
    assert bod.post(f"{BASE}/A/recepciones", json=cuerpo).status_code == 400  # sin Idempotency-Key
    clave = h()
    r1, r2 = bod.post(f"{BASE}/A/recepciones", json=cuerpo, headers=clave), bod.post(f"{BASE}/A/recepciones", json=cuerpo, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert _saldo(bod, "A", "leche") == 8000
    pendientes = bod.get(f"{BASE}/A/cuarentena").json()
    assert len(pendientes) == 1 and float(pendientes[0]["cantidad"]) == 2000
    lote = pendientes[0]["lote_id"]
    assert bod.post(f"{BASE}/lotes/{lote}/cuarentena", json={"decision": "disponible", "motivo": "ok"}).status_code == 403
    assert adm.post(f"{BASE}/lotes/{lote}/cuarentena", json={"decision": "disponible", "motivo": "revisado"}).status_code == 200
    assert adm.post(f"{BASE}/lotes/{lote}/cuarentena", json={"decision": "disponible", "motivo": "otra"}).status_code == 409
    assert _saldo(bod, "A", "leche") == 10000
    # Bodega ve lotes sin costo; administración los ve con costo.
    assert all("costo_unitario_clp" not in l for l in bod.get(f"{BASE}/A/insumos/leche/lotes").json())
    assert all("costo_unitario_clp" in l for l in adm.get(f"{BASE}/A/insumos/leche/lotes").json())
    # Rechazo sin motivo: el servicio responde 409 y no registra nada.
    malo = {"proveedor_id": prv, "lineas": [{"insumo_id": "leche", "recibida": 1, "rechazada": 1}]}
    assert bod.post(f"{BASE}/A/recepciones", json=malo, headers=h()).status_code == 409
    assert _saldo(bod, "A", "leche") == 10000


@pytest.mark.rf("RF-002", "CP-01.04")
def test_bodega_de_otro_local_no_ve_ni_recibe(clientes):
    bod_b = clientes["bodega-b"]
    assert bod_b.get(f"{BASE}/A/existencias").status_code in (403, 404)
    prv = _proveedor(clientes)
    r = bod_b.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [{"insumo_id": "leche", "recibida": 1}]},
                   headers=h())
    assert r.status_code in (403, 404)


@pytest.mark.rf("RF-024", "CP-05.04")
def test_conteo_por_http_lo_ajusta_solo_administracion_una_vez(clientes):
    bod, caja, adm = clientes["bodega-a"], clientes["cajera-a"], clientes["administra"]
    prv = _proveedor(clientes)
    bod.post(f"{BASE}/A/recepciones", json={"proveedor_id": prv, "lineas": [{"insumo_id": "torta", "recibida": 1, "factor": 10}]},
             headers=h())
    antes = _saldo(caja, "A", "torta")
    r = caja.post(f"{BASE}/A/conteos", json={"insumo_id": "torta", "cantidad_fisica": antes - 1, "causa": "cierre"}, headers=h())
    assert r.status_code == 200 and float(r.json()["diferencia"]) == -1
    conteo = r.json()["conteo_id"]
    assert [x["conteo_id"] for x in adm.get(f"{BASE}/A/conteos").json()] == [conteo]
    assert caja.post(f"{BASE}/conteos/{conteo}/resolucion", json={"decision": "aprobado", "motivo": "x"}).status_code == 403
    assert adm.post(f"{BASE}/conteos/{conteo}/resolucion", json={"decision": "aprobado", "motivo": "porción caída"}).status_code == 200
    assert adm.post(f"{BASE}/conteos/{conteo}/resolucion", json={"decision": "aprobado", "motivo": "otra"}).status_code == 409
    assert _saldo(caja, "A", "torta") == antes - 1
    assert adm.get(f"{BASE}/A/conteos").json() == []


@pytest.mark.rf("RF-023")
def test_temperatura_por_http_reintento_no_duplica_y_fuera_de_rango_queda_abierta(clientes):
    bod = clientes["bodega-a"]
    clave = h()
    cuerpo = {"equipo": "refrigerador 1", "temperatura_c": 9, "minimo_c": 0, "maximo_c": 5, "temporada": "verano"}
    r1 = bod.post(f"{BASE}/A/temperaturas", json=cuerpo, headers=clave)
    r2 = bod.post(f"{BASE}/A/temperaturas", json=cuerpo, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    assert r1.json()["excepcion_abierta"] is True
    assert bod.post(f"{BASE}/A/temperaturas", json={**cuerpo, "minimo_c": 6}, headers=h()).status_code == 409
