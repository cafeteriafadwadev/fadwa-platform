"""RF-073 · SDD-10 · API de ciclo de vida del catálogo por HTTP: sesión, permisos, idempotencia y cuerpos."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]

EMP = "EMP-FADWA-CVC"
CLAVE = "clave-de-prueba-larga-3"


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

    nombre = f"fadwa_http_cvc_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(
        DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
        EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa ciclo vida", EMPRESA_ES_SINTETICA="1",
    )
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000011-9', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'A', 'CAFETERIA', 'Local A', true)", (EMP,))
            c.execute("INSERT INTO insumos (empresa_id, id, nombre, unidad) VALUES (%s, 'ins-old', 'Insumo antiguo', 'u')", (EMP,))
            for usuario, sucursal, rol in (("adm", None, "administracion"), ("comp", None, "compras"), ("caja", "A", "caja"), ("ger", None, "gerencia")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["ger"]), EMP, "sku-old", "SKU antiguo", 2500, "vitrina", {}, ["A"])
        sesiones = {}
        for usuario in ("adm", "comp", "caja", "ger"):
            cli = TestClient(app)
            assert cli.post("/sesion", json={"usuario": usuario, "clave": CLAVE}).status_code == 200
            sesiones[usuario] = cli
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["adm"], ids["comp"], ids["ger"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


BASE = "/cafeteria/catalogo/ciclo-vida"


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-073", "SDD-10", "CA-10.01")
def test_flujo_http_ciclo_vida_catalogo(clientes):
    adm, comp, caja = clientes["adm"], clientes["comp"], clientes["caja"]
    assert caja.get(f"{BASE}/candidatos").status_code == 403
    r = comp.get(f"{BASE}/candidatos", params={"ventana_dias": 90})
    assert r.status_code == 200 and r.json()["politica_ventana_aprobada"] is False

    cuerpo = {"tipo_item": "producto", "item_id": "sku-old", "clasificacion": "discontinuado", "justificacion": "Sin ventas hace meses"}
    assert comp.post(f"{BASE}/propuestas", json=cuerpo).status_code == 400
    assert comp.post(f"{BASE}/propuestas", json={**cuerpo, "extra": 1}, headers=h()).status_code == 422
    clave = h()
    p1 = comp.post(f"{BASE}/propuestas", json=cuerpo, headers=clave)
    p2 = comp.post(f"{BASE}/propuestas", json=cuerpo, headers=clave)
    assert p1.status_code == 200 and p1.json() == p2.json()
    pid = p1.json()["propuesta_id"]

    # Compras no aprueba; Administración aprueba.
    assert comp.post(f"{BASE}/propuestas/{pid}/decision", json={"aprobar": True, "motivo": "Intento sin rol"}).status_code == 403
    d = adm.post(f"{BASE}/propuestas/{pid}/decision", json={"aprobar": True, "motivo": "Discontinuación aprobada"})
    assert d.status_code == 200 and d.json()["estado"] == "archivado"

    # Reactivación con permiso e historial visible.
    reac = adm.post(f"{BASE}/reactivaciones", json={"tipo_item": "producto", "item_id": "sku-old", "motivo": "Vuelve a carta"}, headers=h())
    assert reac.status_code == 200 and reac.json()["activo"] is True
    hist = adm.get(f"{BASE}/historial", params={"tipo_item": "producto", "item_id": "sku-old"})
    assert hist.status_code == 200 and [e["evento"] for e in hist.json()["eventos"]] == ["reactivado", "archivado", "propuesta"]
