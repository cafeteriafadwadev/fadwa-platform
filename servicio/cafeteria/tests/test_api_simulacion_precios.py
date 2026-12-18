"""RF-081 · SDD-14 · API de simulación de precios por HTTP: sesión, ámbito, permisos, idempotencia y validación (422, no 500)."""
from __future__ import annotations

import os
import uuid
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-SIMP"
CLAVE = "clave-de-prueba-larga-2"
BASE = "/cafeteria/simulacion-precios"
ESCENARIOS = [{"nombre": "Actual", "precio_neto_clp": 3000, "unidades": 100}, {"nombre": "Subir", "precio_neto_clp": 3300, "unidades": 90}]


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

    nombre = f"fadwa_http_simp_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa simulación", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'pan', 'Pan', 'u', 400)", (EMP,))
            ids = {}
            for usuario, sucursal, rol in (("adm-a", "A", "administracion"), ("adm-b", "B", "administracion"), ("ger", None, "gerencia"),
                                           ("caja-a", "A", "caja")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["ger"]), EMP, "cafe", "Café", 3570, "barra", {"pan": Decimal(3)}, ["A"])
        sesiones = {"url": _url(nombre)}
        for usuario in ids:
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        with psycopg.connect(_url(nombre), autocommit=True) as c:  # administración y gerencia operan con segundo factor (RF-060)
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["adm-a"], ids["adm-b"], ids["ger"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-081", "SDD-14", "CA-14.06")
def test_simular_y_decidir_por_http_sin_cambiar_precios(clientes):
    adm, ger = clientes["adm-a"], clientes["ger"]
    cuerpo = {"escenarios": ESCENARIOS, "benchmark_neto_clp": 2500}
    ruta = f"{BASE}/A/productos/cafe"
    assert adm.post(ruta, json=cuerpo).status_code == 400  # sin clave de idempotencia
    clave = h()
    r1 = adm.post(ruta, json=cuerpo, headers=clave)
    r2 = adm.post(ruta, json=cuerpo, headers=clave)
    assert r1.status_code == 200, r1.text
    assert r1.json() == r2.json() and r1.json()["version"] == 1 and r1.json()["precios_modificados"] == 0
    sim = r1.json()
    assert [e["contribucion_clp"] for e in sim["escenarios"]] == [180000, 189000]
    assert sim["recomendacion"]["igualacion_automatica"] is False and sim["recomendacion"]["requiere_revision_humana"] is True
    assert adm.get(ruta).json()["simulaciones"][0]["version"] == 1
    assert adm.get(f"{BASE}/{sim['simulacion_id']}").json()["escenarios"] == sim["escenarios"]
    # La decisión es de otra persona, con motivo, y no cambia el precio.
    decision = f"{BASE}/{sim['simulacion_id']}/decision"
    assert adm.post(decision, json={"decision": "aprobada", "motivo": "yo mismo lo apruebo todo"}).status_code == 409
    assert ger.post(decision, json={"decision": "aprobada", "motivo": "ok"}).status_code == 409
    d = ger.post(decision, json={"decision": "aprobada", "motivo": "el volumen supuesto es razonable para el local"})
    assert d.status_code == 200 and d.json()["aplicado"] is False and d.json()["precios_modificados"] == 0
    assert ger.post(decision, json={"decision": "rechazada", "motivo": "cambié de opinión sin motivo nuevo"}).status_code == 409
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT precio_clp FROM producto_versiones WHERE producto_id = 'cafe' ORDER BY version DESC LIMIT 1").fetchone()[0] == 3570
        assert c.execute("SELECT count(*) FROM producto_versiones WHERE producto_id = 'cafe'").fetchone()[0] == 1


@pytest.mark.rf("RF-081", "RF-060", "RF-002")
def test_permisos_ambito_y_cuerpos_invalidos(clientes):
    ruta = f"{BASE}/A/productos/cafe"
    ok = {"escenarios": ESCENARIOS}
    assert clientes["caja-a"].post(ruta, json=ok, headers=h()).status_code == 403
    assert clientes["caja-a"].get(ruta).status_code == 403
    assert clientes["adm-b"].post(f"{BASE}/B/productos/cafe", json=ok, headers=h()).status_code == 404  # no está en la carta de B
    assert clientes["adm-a"].post(f"{BASE}/A/productos/inexistente", json=ok, headers=h()).status_code == 404
    assert clientes["adm-a"].get(f"{BASE}/SIM-inexistente").status_code == 404
    for malo in ({"escenarios": []}, {"escenarios": [{"precio_neto_clp": 0, "unidades": 1}]},
                 {"escenarios": [{"precio_neto_clp": 3000.5, "unidades": 1}]}, {"escenarios": [{"precio_neto_clp": 3000, "unidades": "1"}]},
                 {"escenarios": [{"precio_neto_clp": 3000, "unidades": 1, "igualar_competidor": True}]},
                 {"escenarios": ESCENARIOS, "elasticidad": 0.5}, {"escenarios": ESCENARIOS, "vigencia_dias": 0},
                 {"escenarios": ESCENARIOS, "igualar_competidor": True}, {"escenarios": ESCENARIOS, "benchmark_neto_clp": 0}):
        assert clientes["adm-a"].post(ruta, json=malo, headers=h()).status_code == 422, malo
    # El primer escenario sin unidades es un conflicto de negocio (409), no un 500.
    assert clientes["adm-a"].post(ruta, json={"escenarios": [{"precio_neto_clp": 3000}]}, headers=h()).status_code == 409
