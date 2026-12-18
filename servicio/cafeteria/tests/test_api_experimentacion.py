"""RF-083 · SDD-14 · API de experimentación por HTTP: sesión, ámbito, idempotencia y cuerpos (422, no 500)."""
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

EMP = "EMP-FADWA-EXPE"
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

    nombre = f"fadwa_http_expe_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa experimentos", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = []
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            for usuario, sucursal, rol in (("adm-a", "A", "administracion"), ("adm-b", "B", "administracion"), ("caja-a", "A", "caja")):
                uid = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, EMP, sucursal, rol))
                ids.append(uid)
        sesiones = {"url": _url(nombre)}
        for usuario in ("adm-a", "adm-b", "caja-a"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        with psycopg.connect(_url(nombre), autocommit=True) as c:  # administración exige segundo factor (RF-060)
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", (ids[:2],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


def cuerpo(**extra):
    hoy = date.today()
    base = {"hipotesis": "Un combo de desayuno sube las ventas netas del local", "kpi_primario": "ventas_netas_clp",
            "base_desde": str(hoy - timedelta(days=28)), "base_hasta": str(hoy - timedelta(days=15)),
            "periodo_desde": str(hoy - timedelta(days=14)), "periodo_hasta": str(hoy - timedelta(days=1)),
            "grupo_comparable": "mismo local, dos semanas completas", "exclusiones": ["feriados"], "minimo_dias_evidencia": 5,
            "presupuesto_clp": 50000}
    return {**base, **extra}


@pytest.mark.rf("RF-083", "SDD-14", "CA-14.08", "RF-004")
def test_experimento_por_http_plan_incompleto_idempotencia_ambito_y_cierre(clientes):
    adm, caja, otra = clientes["adm-a"], clientes["caja-a"], clientes["adm-b"]
    ruta = "/cafeteria/experimentos/sucursales/A"
    assert caja.post(ruta, json=cuerpo(), headers=h()).status_code == 403
    assert adm.post(ruta, json=cuerpo()).status_code == 400  # sin clave de idempotencia
    # Plan incompleto o mal formado: 422, no 500; el experimento no se crea.
    for malo in ({"hipotesis": "corta"}, {"kpi_primario": "popularidad"}, {"exclusiones": []}, {"minimo_dias_evidencia": 0},
                 {"presupuesto_clp": "gratis"}, {"extra": 1}):
        assert adm.post(ruta, json=cuerpo(**malo), headers=h()).status_code == 422, malo
    incompleto = {k: v for k, v in cuerpo().items() if k != "presupuesto_clp"}
    assert adm.post(ruta, json=incompleto, headers=h()).status_code == 422
    assert adm.post(ruta, json=cuerpo(base_hasta=str(date.today())), headers=h()).status_code == 409  # base que pisa el período
    assert adm.get(ruta).json()["experimentos"] == []
    clave = h()
    r1, r2 = adm.post(ruta, json=cuerpo(), headers=clave), adm.post(ruta, json=cuerpo(), headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json() and r1.json()["version"] == 1
    e = r1.json()["experimento_id"]
    assert len(adm.get(ruta).json()["experimentos"]) == 1
    # Otra sucursal no ve ni opera el experimento; la caja no lo ve.
    assert otra.get(f"/cafeteria/experimentos/{e}").status_code == 404
    assert otra.post(f"/cafeteria/experimentos/{e}/inicio").status_code == 404
    assert caja.get(f"/cafeteria/experimentos/{e}").status_code == 403
    v2 = adm.post(f"{ruta}/{e}/plan", json=cuerpo(presupuesto_clp=70000), headers=h())
    assert v2.status_code == 200 and v2.json()["version"] == 2
    assert adm.post(f"/cafeteria/experimentos/{e}/inicio").status_code == 200
    assert adm.post(f"/cafeteria/experimentos/{e}/inicio").status_code == 409
    assert adm.post(f"{ruta}/{e}/plan", json=cuerpo(), headers=h()).status_code == 409  # iniciado: el plan ya no cambia
    assert adm.post(f"/cafeteria/experimentos/{e}/exposicion",
                    json={"fecha": str(date.today() - timedelta(days=3)), "descripcion": "Cartel en la caja", "expuestos": 40}).status_code == 200
    assert adm.post(f"/cafeteria/experimentos/{e}/exposicion", json={"fecha": "ayer", "descripcion": "x", "expuestos": -1}).status_code == 422
    # Sin ventas en el POS, el cierre queda inconcluso (base incompleta) y dice por qué; nunca atribuye causalidad.
    cierre = adm.post(f"/cafeteria/experimentos/{e}/cierre")
    assert cierre.status_code == 200, cierre.text
    j = cierre.json()
    assert j["estado"] == "inconcluso" and j["metricas"]["causalidad"] == "no_atribuible"
    assert any("la base tiene 0 días con ventas" in x for x in j["limitaciones"])
    assert adm.post(f"/cafeteria/experimentos/{e}/cierre").status_code == 409
    assert adm.post(f"/cafeteria/experimentos/{e}/decision", json={"decision": "Repetir con más días", "motivo": "La base era insuficiente"}).status_code == 200
    ver = adm.get(f"/cafeteria/experimentos/{e}").json()
    assert ver["estado"] == "inconcluso" and [p["version"] for p in ver["planes"]] == [1, 2]
    assert [x["tipo"] for x in ver["eventos"]] == ["plan", "plan", "inicio", "exposicion", "decision"]
    # Cancelar otro experimento conserva su historia.
    e2 = adm.post(ruta, json=cuerpo(), headers=h()).json()["experimento_id"]
    assert adm.post(f"/cafeteria/experimentos/{e2}/cancelacion", json={"motivo": "corto"}).status_code == 422
    assert adm.post(f"/cafeteria/experimentos/{e2}/cancelacion", json={"motivo": "Cambió la prioridad comercial"}).status_code == 200
    assert adm.get(f"/cafeteria/experimentos/{e2}").json()["estado"] == "cancelado"
    assert len(adm.get(f"/cafeteria/experimentos/{e2}").json()["eventos"]) == 2
