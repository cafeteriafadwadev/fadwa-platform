"""RF-084 · SDD-14 · API de memoria y aprendizaje por HTTP: sesión, ámbito, idempotencia y validación de cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-MEM"
CLAVE = "clave-de-prueba-larga-2"
BASE = "/cafeteria/memoria"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_http_mem_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa memoria", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            for usuario, sucursal, rol in (("gerente", None, "gerencia"), ("adm-a", "A", "administracion"), ("caja-a", "A", "caja")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
        sesiones = {"url": _url(nombre)}
        for usuario in ids:
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        with psycopg.connect(_url(nombre), autocommit=True) as c:  # gerencia y administración operan con segundo factor (RF-060)
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["gerente"], ids["adm-a"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


CUERPO = {"tipo": "campana", "referencia": "CAMP-1", "hipotesis": "Un combo de desayuno sube el ticket promedio",
          "decision_humana": "Gerencia aprobó probar dos semanas", "resultado": "fracaso",
          "leccion": "El combo canibalizó el café solo", "evidencia": "Ticket promedio -3% en dos semanas", "sucursal_id": "A"}


@pytest.mark.rf("RF-084", "SDD-14", "RF-004")
def test_experiencias_por_http_ambito_idempotencia_y_validacion(clientes):
    adm, ger, caja = clientes["adm-a"], clientes["gerente"], clientes["caja-a"]
    assert adm.post(f"{BASE}/experiencias", json=CUERPO).status_code == 400  # sin clave de idempotencia
    assert caja.post(f"{BASE}/experiencias", json=CUERPO, headers=h()).status_code == 403
    clave = h()
    r1 = adm.post(f"{BASE}/experiencias", json=CUERPO, headers=clave)
    r2 = adm.post(f"{BASE}/experiencias", json=CUERPO, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json() and r1.json()["es_exito"] is False
    # Cuerpos malos: 422, no 500.
    for malo in ({**CUERPO, "tipo": "otro-tipo"}, {**CUERPO, "resultado": "éxito"}, {**CUERPO, "extra": 1}, {**CUERPO, "leccion": ""},
                 {k: v for k, v in CUERPO.items() if k != "evidencia"}, {**CUERPO, "referencias": ["x"] * 21}):
        assert adm.post(f"{BASE}/experiencias", json=malo, headers=h()).status_code == 422, malo
    assert adm.post(f"{BASE}/experiencias", json={**CUERPO, "hipotesis": "corta"}, headers=h()).status_code == 409  # regla de dominio
    # Ámbito: la administración local ve lo suyo, no lo de B ni «todo»; gerencia ve todo.
    ger.post(f"{BASE}/experiencias", json={**CUERPO, "referencia": "CAMP-B", "sucursal_id": "B"}, headers=h())
    mias = adm.get(f"{BASE}/experiencias", params={"sucursal_id": "A"})
    assert mias.status_code == 200 and [e["referencia"] for e in mias.json()["experiencias"]] == ["CAMP-1"]
    assert mias.json()["resumen"] == {"exito": 0, "fracaso": 1, "inconcluso": 0}
    assert adm.get(f"{BASE}/experiencias", params={"sucursal_id": "B"}).status_code == 404
    assert adm.get(f"{BASE}/experiencias").status_code == 403
    assert caja.get(f"{BASE}/experiencias", params={"sucursal_id": "A"}).status_code == 403
    assert {e["referencia"] for e in ger.get(f"{BASE}/experiencias").json()["experiencias"]} == {"CAMP-1", "CAMP-B"}
    # Corrección: registro nuevo enlazado; el fracaso no pasa a éxito con la misma evidencia.
    original = r1.json()
    cuerpo_corr = {"leccion": "La canibalización fue solo por la mañana", "evidencia": original["evidencia"],
                   "motivo": "afinar la lección con los datos de la tarde"}
    c1 = adm.post(f"{BASE}/experiencias/{original['id']}/correccion", json=cuerpo_corr, headers=h())
    assert c1.status_code == 200 and c1.json()["corrige_id"] == original["id"]
    assert adm.post(f"{BASE}/experiencias/{c1.json()['id']}/correccion", headers=h(),
                    json={**cuerpo_corr, "resultado": "exito", "motivo": "quiero mostrar un éxito"}).status_code == 409
    assert adm.post(f"{BASE}/experiencias/{original['id']}/correccion", json=cuerpo_corr, headers=h()).status_code == 409  # ya corregida


@pytest.mark.rf("RF-084", "SDD-14", "CA-14.09")
def test_versiones_evaluacion_y_promocion_por_http(clientes):
    adm, ger, caja = clientes["adm-a"], clientes["gerente"], clientes["caja-a"]
    # Los modelos son de la empresa: la administración con ámbito de una sola sucursal no los registra.
    assert adm.post(f"{BASE}/modelos/versiones", json={"nombre": "m", "version": "v1", "descripcion": "regla vigente"}, headers=h()).status_code == 403
    assert caja.post(f"{BASE}/modelos/versiones", json={"nombre": "m", "version": "v1", "descripcion": "regla vigente"}, headers=h()).status_code == 403
    v1 = ger.post(f"{BASE}/modelos/versiones", json={"nombre": "combos", "version": "v1", "descripcion": "regla vigente"}, headers=h())
    v2 = ger.post(f"{BASE}/modelos/versiones", json={"nombre": "combos", "version": "v2", "descripcion": "regla con piso de margen"}, headers=h())
    assert v1.status_code == 200 and v2.status_code == 200
    assert ger.post(f"{BASE}/modelos/versiones", headers=h(), json={"nombre": "combos", "version": "v1", "descripcion": "duplicada"}).status_code == 409
    assert ger.post(f"{BASE}/modelos/versiones", headers=h(), json={"nombre": "x", "version": "v1", "descripcion": "con externos",
                                                                      "usa_datos_externos": True}).status_code == 409
    assert ger.post(f"{BASE}/modelos/versiones", headers=h(), json={"nombre": "x", "version": "v1", "descripcion": "ok", "otro": 1}).status_code == 422
    v1, v2 = v1.json()["version_id"], v2.json()["version_id"]
    cuerpo = {"linea_base_id": v1, "metrica": "margen_contribucion_clp", "conjunto": "ventas-sinteticas-2026-11 (offline)",
              "valor_linea_base": "180000", "valor_version": "189000"}
    ev = ger.post(f"{BASE}/modelos/versiones/{v2}/evaluacion", json=cuerpo, headers=h())
    assert ev.status_code == 200 and ev.json()["supera"] is True and ev.json()["despliegue_automatico"] is False
    assert ger.post(f"{BASE}/modelos/versiones/{v2}/evaluacion", json={**cuerpo, "valor_version": "nan"}, headers=h()).status_code == 422
    assert ger.post(f"{BASE}/modelos/versiones/{v2}/evaluacion", json={**cuerpo, "linea_base_id": v2}, headers=h()).status_code == 409
    assert ger.get(f"{BASE}/modelos/combos").json()["en_uso"] is None  # evaluar no despliega
    promo = {"evaluacion_id": ev.json()["evaluacion_id"], "decision": "aprobada", "motivo": "supera la línea base en el conjunto sintético"}
    assert adm.post(f"{BASE}/modelos/versiones/{v2}/promocion", json=promo, headers=h()).status_code == 403  # solo gerencia aprueba
    assert ger.post(f"{BASE}/modelos/versiones/{v2}/promocion", json={**promo, "decision": "quizás"}, headers=h()).status_code == 422
    assert ger.post(f"{BASE}/modelos/versiones/{v2}/promocion", json=promo, headers=h()).status_code == 200
    assert ger.post(f"{BASE}/modelos/versiones/{v2}/promocion", json=promo, headers=h()).status_code == 409  # ya aprobada
    m = ger.get(f"{BASE}/modelos/combos").json()
    assert m["en_uso"] == v2 and m["versiones"][1]["ultima_evaluacion"]["supera"] is True
    assert adm.get(f"{BASE}/modelos/combos").status_code == 403  # los modelos exigen ámbito de empresa
    assert ger.get(f"{BASE}/modelos/no-existe").status_code == 404
