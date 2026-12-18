"""RF-005 · SDD-18 · API de financiamiento por HTTP: sesión, permisos, idempotencia, validación (422, no 500) y expediente."""
from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-FIN"
CLAVE = "clave-de-prueba-larga-2"
BASE = "/cafeteria/financiamiento"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_http_fin_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa financiamiento", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = []
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'A', 'CAFETERIA', 'Local A', true)", (EMP,))
            for usuario, sucursal, rol in (("finanzas", None, "finanzas"), ("gerente", None, "gerencia"), ("cajera-a", "A", "caja")):
                uid = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, EMP, sucursal, rol))
                ids.append(uid)
        sesiones = {"url": _url(nombre)}
        for usuario in ("finanzas", "gerente", "cajera-a"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        # Finanzas y gerencia operan solo con segundo factor activado (RF-060); se marca tras abrir la sesión de prueba.
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", (ids[:2],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-005", "SDD-18", "CA-18.01")
def test_flujo_completo_por_http(clientes):
    fin, ger, caja = clientes["finanzas"], clientes["gerente"], clientes["cajera-a"]
    cuerpo = {"titulo": "Capital de trabajo (sintético)", "monto_necesario_clp": 8_000_000, "motivo": "Reponer caja"}
    assert fin.post(BASE, json=cuerpo).status_code == 400  # sin clave de idempotencia
    clave = h()
    r1, r2 = fin.post(BASE, json=cuerpo, headers=clave), fin.post(BASE, json=cuerpo, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json() and r1.json()["solicitud_externa"] is False
    fid = r1.json()["financiamiento_id"]
    vigente = (date.today() + timedelta(days=20)).isoformat()
    of = {"entidad": "Entidad A (sintética)", "monto_clp": 8_000_000, "plazo_meses": 24, "tasa_anual_bps": 1100, "vigente_hasta": vigente}
    a = fin.post(f"{BASE}/{fid}/ofertas", json=of, headers=h())
    b = fin.post(f"{BASE}/{fid}/ofertas", json={**of, "entidad": "Entidad B (sintética)", "plazo_meses": 36, "tasa_anual_bps": 950}, headers=h())
    assert a.status_code == 200 and b.status_code == 200
    cmp = fin.get(f"{BASE}/{fid}/comparacion").json()
    assert len(cmp["ofertas"]) == 2 and cmp["referencial"] is True
    # Permisos: la caja no ve nada; finanzas no decide; gerencia decide; nada se contrata.
    assert caja.get(BASE).status_code == 403 and caja.get(f"{BASE}/{fid}").status_code == 403
    assert caja.post(BASE, json=cuerpo, headers=h()).status_code == 403
    decision = {"decision": "aceptar", "oferta_id": cmp["ofertas"][0]["oferta_id"], "motivo": "Menor costo por cada $100",
                "referencia_contable": "TES-001"}
    assert fin.post(f"{BASE}/{fid}/decision", json=decision, headers=h()).status_code == 403
    d = ger.post(f"{BASE}/{fid}/decision", json=decision, headers=h())
    assert d.status_code == 200 and d.json()["solicitud_externa"] is False
    assert ger.post(f"{BASE}/{fid}/decision", json=decision, headers=h()).status_code == 409  # ya decidida
    assert fin.post(f"{BASE}/{fid}/ofertas", json=of, headers=h()).status_code == 409
    exp = ger.get(f"{BASE}/{fid}").json()
    assert exp["estado"] == "decidida" and exp["decision"]["decidida_por"] and len(exp["comparacion"]["ofertas"]) == 2
    assert [x["financiamiento_id"] for x in fin.get(BASE).json()["financiamientos"]] == [fid]
    assert fin.get(f"{BASE}/vencimientos", params={"dias": 3650}).status_code == 200
    # Cuerpos malos: 422, no 500; un id inexistente: 404.
    for malo in ({"titulo": "x", "monto_necesario_clp": 0, "motivo": "m"}, {"titulo": "x", "monto_necesario_clp": "5", "motivo": "m"},
                 {"titulo": "x", "monto_necesario_clp": 5, "motivo": "m", "extra": 1}, {"titulo": "", "monto_necesario_clp": 5, "motivo": "m"}):
        assert fin.post(BASE, json=malo, headers=h()).status_code == 422, malo
    assert fin.post(f"{BASE}/{fid}/decision", json={"decision": "otra", "motivo": "x"}, headers=h()).status_code == 422
    assert fin.get(f"{BASE}/FIN-inexistente").status_code == 404
