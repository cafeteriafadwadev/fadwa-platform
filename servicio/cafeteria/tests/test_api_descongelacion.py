"""RF-071 · SDD-08 · API de descongelación por HTTP: sesión, ámbito, idempotencia y cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-DESC"
CLAVE = "clave-de-prueba-larga-2"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.cafeteria import lotes
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_http_desc_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA",
              "PROTOCOLO_DESCONGELACION_APROBADO")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.pop("PROTOCOLO_DESCONGELACION_APROBADO", None)
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa descongelación", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'torta', 'Torta', 'porcion', NULL)", (EMP,))
            for usuario, sucursal, rol in (("prod-a", "A", "produccion"), ("caja-a", "A", "caja"), ("prod-b", "B", "produccion")):
                uid = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (uid, EMP, sucursal, rol))
            lote, _ = lotes.crear_lote(c, EMP, "A", "torta", fecha_recepcion=lotes.hoy())
            c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, causa, lote_id, actor) "
                      "VALUES (%s, 'A', 'torta', %s, 10, 'recepcion', %s, 'prueba')",
                      (EMP, lotes.ubicacion_principal(c, EMP, "A"), lote))
        sesiones = {"url": _url(nombre), "lote": lote}
        for usuario in ("prod-a", "caja-a", "prod-b"):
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


@pytest.mark.rf("RF-071", "SDD-08", "RF-004")
def test_descongelacion_por_http_idempotencia_ambito_y_validacion(clientes):
    lote, prod = clientes["lote"], clientes["prod-a"]
    base = f"/cafeteria/descongelacion/A/lotes/{lote}"
    # Sin la condición «congelado» no se descongela; solo producción/bodega/administración definen y descongelan.
    assert prod.post(base, json={"porciones": 1, "plazo_horas": 4}, headers=h()).status_code == 409
    assert clientes["caja-a"].post(f"/cafeteria/descongelacion/lotes/{lote}/condicion", json={"condicion": "congelado"}).status_code == 403
    assert prod.post(f"/cafeteria/descongelacion/lotes/{lote}/condicion", json={"condicion": "congelado"}).status_code == 403  # recepción es de bodega
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute("INSERT INTO lote_condiciones (empresa_id, lote_id, condicion, actor) VALUES (%s, %s, 'congelado', 'prueba')", (EMP, lote))
    assert prod.post(base, json={"porciones": 3, "plazo_horas": 4}).status_code == 400  # sin clave de idempotencia
    clave = h()
    r1 = prod.post(base, json={"porciones": 3, "plazo_horas": 4}, headers=clave)
    r2 = prod.post(base, json={"porciones": 3, "plazo_horas": 4}, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json() and r1.json()["stock_creado"] == 0
    estado = prod.get("/cafeteria/descongelacion/A/insumos/torta").json()["lotes"]
    assert (estado[0]["saldo"], estado[0]["congeladas"], estado[0]["asignadas_aptas"]) == (10, 7, 3)
    prop = prod.get("/cafeteria/descongelacion/A/insumos/torta/propuesta", params={"demanda": 5}).json()
    assert prop["propuestas"] == [{"lote_id": lote, "porciones": 2}] and prop["requiere_aprobacion"] is True
    # Cuerpos malos: 422, no 500; el modo real sin protocolo aprobado es 409; la caja no descongela; otra sucursal no ve el lote.
    for malo in ({"porciones": 0, "plazo_horas": 4}, {"porciones": 1}, {"porciones": 1, "plazo_horas": 4, "extra": 1},
                 {"porciones": "1", "plazo_horas": 4}, {"porciones": 1, "plazo_horas": 4, "modo": "otro"}):
        assert prod.post(base, json=malo, headers=h()).status_code == 422, malo
    assert prod.post(base, json={"porciones": 1, "plazo_horas": 4, "modo": "real"}, headers=h()).status_code == 409
    assert clientes["caja-a"].post(base, json={"porciones": 1, "plazo_horas": 4}, headers=h()).status_code == 403
    assert clientes["prod-b"].post(f"/cafeteria/descongelacion/B/lotes/{lote}", json={"porciones": 1, "plazo_horas": 4},
                                   headers=h()).status_code == 404
    assert clientes["prod-b"].get("/cafeteria/descongelacion/A/insumos/torta").status_code == 404
    # Cierre con motivo.
    desc = r1.json()["descongelacion_id"]
    assert prod.post(f"/cafeteria/descongelacion/{desc}/cierre", json={"estado": "descartada", "motivo": "x"}).status_code == 409
    assert prod.post(f"/cafeteria/descongelacion/{desc}/cierre", json={"estado": "usada"}).status_code == 200
