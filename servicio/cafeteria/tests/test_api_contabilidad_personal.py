"""RF-044 y RF-045 · SDD-16 · API simulada de contabilidad y personal por HTTP: sesión, permisos, ámbito y cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-CONT"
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

    nombre = f"fadwa_http_cont_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA",
              "NUBOX_INTEGRACION_APROBADA", "PREVIRED_INTEGRACION_APROBADA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.pop("NUBOX_INTEGRACION_APROBADA", None)
    os.environ.pop("PREVIRED_INTEGRACION_APROBADA", None)
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa contabilidad", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'A', 'CAFETERIA', 'Local A', true)", (EMP,))
            for usuario, sucursal, rol in (("fin", None, "finanzas"), ("ger", None, "gerencia"), ("adm", None, "administracion"),
                                           ("caja", "A", "caja")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (ids[usuario], EMP, sucursal, rol))
            c.execute("INSERT INTO cuentas (empresa_id, sucursal_id, id, modalidad, estado, total_clp, pagado_clp, abierta_por, liquidada_en) "
                      "VALUES (%s, 'A', 'CTA-HTTP-1', 'ordinaria', 'liquidada', 8900, 8900, 'caja', '2026-10-12 10:00:00-03')", (EMP,))
        sesiones = {"url": _url(nombre)}
        for usuario in ids:
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        with psycopg.connect(_url(nombre), autocommit=True) as c:    # los roles privilegiados exigen segundo factor (RF-060)
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["fin"], ids["ger"], ids["adm"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-044", "SDD-16", "CA-16.01")
def test_contabilidad_simulada_por_http(clientes):
    fin, caja = clientes["fin"], clientes["caja"]
    base = "/cafeteria/contabilidad"
    assert caja.post(f"{base}/periodos/2026-10/exportaciones", json={}, headers=h()).status_code in (403, 404)
    assert fin.post(f"{base}/periodos/2026-10/exportaciones", json={}).status_code == 400            # sin clave de idempotencia
    r = fin.post(f"{base}/periodos/2026-10/exportaciones", json={}, headers=h())
    assert r.status_code == 200, r.text
    lote = r.json()
    assert (lote["repetido"], lote["lineas"], lote["total_clp"], lote["simulado"]) == (False, 1, 8900, True)
    otra = fin.post(f"{base}/periodos/2026-10/exportaciones", json={}, headers=h()).json()
    assert (otra["repetido"], otra["lote_id"]) == (True, lote["lote_id"])                           # exportar dos veces no duplica
    assert fin.get(f"{base}/exportaciones/{lote['lote_id']}").json()["items"][0]["origen_id"] == "CTA-HTTP-1"
    assert caja.get(f"{base}/exportaciones/{lote['lote_id']}").status_code in (403, 404)
    assert fin.post(f"{base}/periodos/2026-10/exportaciones", json={"modo": "real"}, headers=h()).status_code == 409
    for malo in ({"modo": "otro"}, {"extra": 1}):
        assert fin.post(f"{base}/periodos/2026-10/exportaciones", json=malo, headers=h()).status_code == 422, malo
    assert fin.post(f"{base}/periodos/2026-99/exportaciones", json={}, headers=h()).status_code == 409
    env = fin.post(f"{base}/exportaciones/{lote['lote_id']}/envio", json={})
    assert env.status_code == 200 and env.json()["estado"] == "conciliado" and env.json()["aceptado_clp"] == 8900
    assert fin.post(f"{base}/exportaciones/{lote['lote_id']}/envio", json={"rechazar": ["no-esta"]}).json()["repetido"] is True
    assert fin.post(f"{base}/exportaciones/{lote['lote_id']}/reverso", json={"motivo": "corto"}).status_code == 409
    rev = fin.post(f"{base}/exportaciones/{lote['lote_id']}/reverso", json={"motivo": "se exportó el período equivocado"})
    assert rev.status_code == 200 and rev.json()["reverso"]["tipo"] == "reverso"
    assert fin.get(f"{base}/exportaciones", params={"periodo": "2026-10"}).json()["exportaciones"]


@pytest.mark.rf("RF-045", "SDD-16", "CA-16.02")
def test_personal_simulado_por_http_caja_no_ve_remuneraciones(clientes):
    ger, adm, caja, fin = clientes["ger"], clientes["adm"], clientes["caja"], clientes["fin"]
    base = "/cafeteria/personal"
    cuerpo = {"personas": [{"persona_ref": "P-401", "bruto_clp": 700000}]}
    for quien, esperado in ((caja, (403, 404)), (fin, (403, 404)), (adm, (403, 404))):
        assert quien.post(f"{base}/remuneraciones/2026-10", json=cuerpo, headers=h()).status_code in esperado
        assert quien.get(f"{base}/remuneraciones/2026-10").status_code in esperado
        assert quien.post(f"{base}/remuneraciones/2026-10/planilla", json={}).status_code in esperado
    assert ger.post(f"{base}/remuneraciones/2026-10", json=cuerpo).status_code == 400
    ok = ger.post(f"{base}/remuneraciones/2026-10", json=cuerpo, headers=h())
    assert ok.status_code == 200 and ok.json()["estimado"] is True
    assert ger.get(f"{base}/remuneraciones/2026-10").json()["personas"][0]["persona_ref"] == "P-401"
    assert ger.post(f"{base}/remuneraciones/2026-10/planilla", json={}).json()["simulado"] is True
    assert ger.post(f"{base}/remuneraciones/2026-10/planilla", json={"modo": "real"}).status_code == 409
    for malo in ({"personas": []}, {"personas": [{"persona_ref": "12345678-9", "bruto_clp": 1000}]},
                 {"personas": [{"persona_ref": "P-402", "bruto_clp": 0}]}, {"personas": [{"persona_ref": "P-402", "bruto_clp": 1000, "x": 1}]}, {}):
        assert ger.post(f"{base}/remuneraciones/2026-11", json=malo, headers=h()).status_code in (409, 422), malo
    # Turnos: administración registra y ve; caja no. El cambio de turno conserva la historia.
    assert caja.post(f"{base}/A/turnos", json={"persona_ref": "P-401", "turno": "manana"}, headers=h()).status_code == 403
    assert adm.post(f"{base}/A/turnos", json={"persona_ref": "P-401", "turno": "manana", "inicio": "2026-10-01T08:00:00-03:00"}, headers=h()).status_code == 200
    assert adm.post(f"{base}/A/turnos", json={"persona_ref": "P-401", "turno": "tarde", "inicio": "2026-10-02T08:00:00-03:00"}, headers=h()).status_code == 200
    historia = adm.get(f"{base}/A/turnos", params={"persona_ref": "P-401"}).json()["turnos"]
    assert [t["turno"] for t in historia] == ["tarde", "manana"] and historia[1]["fin"] is not None
    assert caja.get(f"{base}/A/turnos").status_code == 403
    assert adm.post(f"{base}/A/turnos", json={"persona_ref": "P-401", "turno": "noche", "x": 1}, headers=h()).status_code == 422
