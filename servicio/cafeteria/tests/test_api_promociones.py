"""RF-082 · SDD-14 · API de promociones por HTTP: sesión, ámbito, permisos, idempotencia y cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-PROM"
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
    from servicio.cafeteria.operacion import Nucleo
    from servicio.configuracion import cargar_desde_entorno
    from servicio.core.permisos import cargar_actor

    nombre = f"fadwa_http_prom_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa promociones", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        ids = {}
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'torta', 'Torta', 'porcion', NULL)", (EMP,))
            for usuario, sucursal, rol in (("adm", None, "administracion"), ("ger", None, "gerencia"), ("caja-a", "A", "caja"),
                                           ("adm-b", "B", "administracion")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["ger"]), EMP, "torta-1", "Torta", 4000, "cocina", {"torta": 1}, ["A"])
            hoy = lotes.hoy()
            lote, _ = lotes.crear_lote(c, EMP, "A", "torta", fecha_recepcion=hoy, vencimiento=hoy + timedelta(days=2),
                                       costo_unitario=Decimal(1000))
            c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, causa, lote_id, actor) "
                      "VALUES (%s, 'A', 'torta', %s, 10, 'recepcion', %s, 'prueba')", (EMP, lotes.ubicacion_principal(c, EMP, "A"), lote))
        sesiones = {"url": _url(nombre)}
        for usuario in ("adm", "ger", "caja-a", "adm-b"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        # Administración y gerencia operan solo con segundo factor activado (RF-060); se marca tras abrir la sesión.
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["adm"], ids["ger"], ids["adm-b"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


CUERPO = {"items": [{"producto_id": "torta-1", "cantidad": 1}], "descuento_pct": "25", "demanda_base_diaria": "2",
          "incremento_demanda_pct": "100"}
BASE = "/cafeteria/promociones"


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_promocion_por_http_politica_propuesta_aprobacion_y_activacion(clientes):
    adm, ger, caja, otra = clientes["adm"], clientes["ger"], clientes["caja-a"], clientes["adm-b"]
    # Sin margen mínimo aprobado no se propone; solo gerencia lo fija.
    assert adm.post(f"{BASE}/sucursales/A/propuestas", json=CUERPO, headers=h()).status_code == 409
    assert adm.post(f"{BASE}/politica", json={"margen_minimo_pct": "30", "ventana_dias": 3}).status_code == 403
    assert ger.post(f"{BASE}/politica", json={"margen_minimo_pct": "100", "ventana_dias": 3}).status_code == 422
    assert ger.post(f"{BASE}/politica", json={"margen_minimo_pct": "30", "ventana_dias": 3}).status_code == 200
    # Propuesta: clave obligatoria, idempotente, cuerpos malos 422, permisos y ámbito.
    assert adm.post(f"{BASE}/sucursales/A/propuestas", json=CUERPO).status_code == 400
    clave = h()
    r1 = adm.post(f"{BASE}/sucursales/A/propuestas", json=CUERPO, headers=clave)
    r2 = adm.post(f"{BASE}/sucursales/A/propuestas", json=CUERPO, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json(), r1.text
    p = r1.json()
    assert (p["estado"], p["precio_promo_clp"], p["margen_pct"], p["merma_evitable_unidades"]) == ("propuesta", 3000, "66.67", 4)
    for malo in ({**CUERPO, "items": []}, {**CUERPO, "descuento_pct": "0"}, {**CUERPO, "extra": 1},
                 {**CUERPO, "items": [{"producto_id": "torta-1", "cantidad": "1"}]}):
        assert adm.post(f"{BASE}/sucursales/A/propuestas", json=malo, headers=h()).status_code == 422, malo
    assert caja.post(f"{BASE}/sucursales/A/propuestas", json=CUERPO, headers=h()).status_code == 403
    assert otra.post(f"{BASE}/sucursales/A/propuestas", json=CUERPO, headers=h()).status_code == 404
    assert otra.get(f"{BASE}/{p['promocion_id']}").status_code == 404
    assert caja.get(f"{BASE}/sucursales/A").status_code == 403
    # Decisión: quien propone no aprueba; sin aprobación no se activa; la aprobación no cambia la carta.
    pid = p["promocion_id"]
    assert adm.post(f"{BASE}/{pid}/decision", json={"aprobar": True}).status_code == 409
    assert adm.post(f"{BASE}/{pid}/activacion").status_code == 409
    assert ger.post(f"{BASE}/{pid}/decision", json={"aprobar": True}).status_code == 200
    assert ger.post(f"{BASE}/{pid}/decision", json={"aprobar": True}).status_code == 409
    r = adm.post(f"{BASE}/{pid}/activacion")
    assert r.status_code == 200 and r.json() == {"promocion_id": pid, "estado": "activa", "modifica_carta": False}
    d = adm.get(f"{BASE}/{pid}").json()
    assert [e["evento"] for e in d["eventos"]] == ["propuesta", "aprobada", "activada"]
    assert [x["promocion_id"] for x in adm.get(f"{BASE}/sucursales/A", params={"estado": "activa"}).json()["promociones"]] == [pid]
    assert adm.get(f"{BASE}/sucursales/A", params={"estado": "otro"}).status_code == 422
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT precio_clp FROM producto_versiones WHERE producto_id = 'torta-1'").fetchall() == [(4000,)]
    # Un descuento que deja el margen bajo el piso queda bloqueado y no se aprueba.
    b = adm.post(f"{BASE}/sucursales/A/propuestas", json={**CUERPO, "descuento_pct": "80"}, headers=h()).json()
    assert b["estado"] == "bloqueada" and "bajo_piso_margen" in b["motivo_bloqueo"]
    assert ger.post(f"{BASE}/{b['promocion_id']}/decision", json={"aprobar": True}).status_code == 409
    assert adm.post(f"{BASE}/{pid}/cierre", json={"motivo": "corto"}).status_code == 409
    assert adm.post(f"{BASE}/{pid}/cierre", json={"motivo": "terminó la campaña de la semana"}).status_code == 200
    assert adm.get(f"{BASE}/sucursales/A/candidatos").status_code == 200
