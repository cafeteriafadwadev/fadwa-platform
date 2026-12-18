"""RF-076..RF-080 y RF-085 · SDD-14 · API HTTP de inteligencia de mercado y gobernanza."""
from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]

EMP = "EMP-FADWA-MI"
CLAVE = "clave-de-prueba-larga-5"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno

    nombre = f"fadwa_http_mi_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(
        DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
        EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa mercado", EMPRESA_ES_SINTETICA="1",
    )
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000013-5', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'A', 'CAFETERIA', 'Local A', true)", (EMP,))
            for usuario, sucursal, rol in (("adm", None, "administracion"), ("ger", None, "gerencia"), ("caja", "A", "caja")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
        sesiones = {}
        for usuario in ("adm", "ger", "caja"):
            cli = TestClient(app)
            assert cli.post("/sesion", json={"usuario": usuario, "clave": CLAVE}).status_code == 200
            sesiones[usuario] = cli
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["adm"], ids["ger"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


BASE = "/cafeteria/mercado"


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-076", "RF-077", "RF-078", "RF-079", "RF-080", "RF-085", "SDD-14")
def test_flujo_http_sdd14_completo(clientes):
    adm, ger, caja = clientes["adm"], clientes["ger"], clientes["caja"]
    vig = (date.today() + timedelta(days=30)).isoformat()

    assert caja.post(f"{BASE}/competidores", json={"nombre": "X", "categoria": "cafe", "zona": "Chillán"}, headers=h()).status_code == 403
    comp = adm.post(f"{BASE}/competidores", json={"nombre": "Café HTTP", "categoria": "cafe", "zona": "Chillán"}, headers=h())
    assert comp.status_code == 200
    cid = comp.json()["competidor_id"]

    fnt = adm.post(f"{BASE}/fuentes", json={
        "competidor_id": cid, "url": "https://cafehttp.example/carta", "metodo": "manual",
        "responsable": "analista", "licencia": "publica", "uso_comercial": True, "vigencia_hasta": vig,
    }, headers=h())
    assert fnt.status_code == 200
    fid = fnt.json()["fuente_id"]

    # Segregación: adm registró -> no puede aprobar (409); ger aprueba (200).
    assert adm.post(f"{BASE}/fuentes/{fid}/aprobar", json={"motivo": "autoaprobacion"}).status_code == 409
    assert ger.post(f"{BASE}/fuentes/{fid}/aprobar", json={"motivo": "revisado ok"}).status_code == 200

    rec = adm.post(f"{BASE}/fuentes/{fid}/recolectar", json={"items": [{"texto": "Latte 250ml $3.300"}]})
    assert rec.status_code == 200 and rec.json()["items_nuevos"] == 1
    oid = rec.json()["observaciones"][0]

    sen = adm.post(f"{BASE}/senales", json={"observacion_id": oid, "salida_ia": {
        "categoria": "cafe", "producto_nombre": "Latte", "variante_tamano": "250ml", "precio_clp": 3300,
        "canal": "carta", "tipo_precio": "regular", "extractor_version": "v1", "confianza": "0.9",
    }})
    assert sen.status_code == 200 and sen.json()["comparable_equivalente"] is True

    tend = ger.get(f"{BASE}/sucursales/A/tendencias")
    assert tend.status_code == 200 and tend.json()["observaciones"][0]["competidores_distintos"] == 1
    cat_mi = ger.get(f"{BASE}/fuentes")
    assert cat_mi.status_code == 200 and len(cat_mi.json()["competidores"]) == 1 and len(cat_mi.json()["fuentes"]) == 1

    ev = adm.post(f"{BASE}/sucursales/A/eventos", json={
        "titulo": "Encuentro Baristas", "organizador": "Asociación", "fecha_inicio": "2026-12-23T18:00:00-03:00",
    })
    assert ev.status_code == 200
    eid = ev.json()["evento_id"]
    prop = adm.post(f"{BASE}/eventos/{eid}/propuestas", json={
        "titulo_actividad": "Barra de filtrado", "aforo": 20, "costo_fijo_clp": 60000, "contribucion_unitaria_clp": 4000,
    }, headers=h())
    assert prop.status_code == 200 and prop.json()["punto_equilibrio"] == 15
    assert len(ger.get(f"{BASE}/sucursales/A/eventos").json()["propuestas"]) == 1
    assert ger.post(f"{BASE}/propuestas-evento/{prop.json()['propuesta_id']}/decision",
                    json={"aprobar": True, "motivo": "Aprobado por gerencia"}).status_code == 200
    assert adm.post(f"{BASE}/eventos/{eid}/cancelar", json={"motivo": "Cancelado por organizador"}).json()["propuestas_en_revision"] == 1
