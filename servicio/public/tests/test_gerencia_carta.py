"""Pantalla de gerencia: cambiar precio, estado de la carta pública y estado/emisión del QR de mesa (RF-010, RF-050)."""
from __future__ import annotations

import dataclasses
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from servicio.public.tests.test_api_publica import EMP, _publicar_revision, clientes  # noqa: F401

pytestmark = [pytest.mark.postgres]
CLAVE = "clave-de-prueba-larga-2"


def _h():
    return {"Idempotency-Key": uuid.uuid4().hex}


def _entrar(clientes, usuario):
    c = TestClient(clientes["cliente"].app)
    r = c.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def gerente(clientes):
    c = _entrar(clientes, "gerente")
    with psycopg.connect(clientes["url"], autocommit=True) as db:  # gerencia es rol privilegiado: operar exige segundo factor
        db.execute("UPDATE usuarios SET totp_activado = true WHERE nombre = 'gerente'")  # tras el login, que pediría el código
    app = c.app
    app.state.configuracion = dataclasses.replace(app.state.configuracion, origen_landing="https://landing.ejemplo.cl/")
    return c


@pytest.mark.rf("RF-010")
def test_cambio_de_precio_es_versionado_conserva_receta_y_no_llega_al_publico_hasta_publicar(clientes, gerente):
    _publicar_revision(clientes, motivo="base")
    antes = gerente.get("/cafeteria/sucursales/CENTRO/carta-publica").json()
    assert antes["pendientes"] == 0 and antes["revision"]["numero"] >= 1

    r = gerente.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": 2500, "motivo": "alza"}, headers=_h())
    assert r.status_code == 200 and r.json()["cambio"] is True and r.json()["precio_clp"] == 2500
    version = r.json()["version"]

    estado = gerente.get("/cafeteria/sucursales/CENTRO/carta-publica").json()
    fila = next(p for p in estado["productos"] if p["producto_id"] == "espresso")
    assert fila["precio_clp"] == 2500 and fila["precio_publicado_clp"] == 2200 and fila["pendiente"] is True
    assert estado["pendientes"] == 1
    with psycopg.connect(clientes["url"]) as c:  # la receta se copió a la versión nueva
        assert c.execute("SELECT cantidad FROM receta_lineas WHERE producto_id = 'espresso' AND version = %s", (version,)).fetchone()[0] == 9
        assert c.execute("SELECT detalle FROM (SELECT datos->>'precio_anterior_clp' AS detalle FROM auditoria_operaciones "
                         "WHERE accion = 'cambiar_precio' ORDER BY id DESC LIMIT 1) t").fetchone()[0] == "2200"

    pub = gerente.post("/cafeteria/catalogo/publicar", json={"sucursal_id": "CENTRO", "motivo": "alza"}, headers=_h())
    assert pub.status_code == 200 and pub.json()["cambio"] is True
    assert gerente.get("/cafeteria/sucursales/CENTRO/carta-publica").json()["pendientes"] == 0


@pytest.mark.rf("RF-010", "RF-004")
def test_precio_igual_no_crea_version_y_repetir_la_clave_no_duplica(clientes, gerente):
    clave = _h()
    a = gerente.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": 2700}, headers=clave)
    b = gerente.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": 2700}, headers=clave)
    assert a.status_code == b.status_code == 200 and a.json() == b.json() and a.json()["cambio"] is True
    c = gerente.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": 2700}, headers=_h())
    assert c.json()["cambio"] is False and c.json()["version"] == a.json()["version"]
    otro = gerente.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": 2800}, headers=clave)
    assert otro.status_code == 409  # misma clave con otro contenido


@pytest.mark.rf("RF-010")
@pytest.mark.parametrize("precio", [0, -100, 12.5, "2500", True, None])
def test_precio_invalido_se_rechaza_sin_500(gerente, precio):
    r = gerente.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": precio}, headers=_h())
    assert r.status_code in (409, 422), r.text


@pytest.mark.rf("RF-010")
def test_producto_o_sucursal_inexistente_es_404_y_caja_no_cambia_precios(clientes, gerente):
    assert gerente.post("/cafeteria/sucursales/CENTRO/productos/no-existe/precio", json={"precio_clp": 100}, headers=_h()).status_code == 404
    assert gerente.post("/cafeteria/sucursales/NADA/productos/espresso/precio", json={"precio_clp": 100}, headers=_h()).status_code in (403, 404)
    caja = _entrar(clientes, "cajera")
    assert caja.post("/cafeteria/sucursales/CENTRO/productos/espresso/precio", json={"precio_clp": 100}, headers=_h()).status_code == 403


@pytest.mark.rf("RF-050")
def test_estado_qr_nunca_trae_token_ni_pin_y_emitir_devuelve_enlace_y_svg_una_vez(clientes, gerente):
    sin = gerente.get("/cafeteria/sucursales/CENTRO/mesas-qr").json()
    m1 = next(m for m in sin if m["mesa_id"] == "M1")
    emitido = gerente.post("/cafeteria/mesas/M1/qr", json={"sucursal_id": "CENTRO", "accion": "emitir"})
    assert emitido.status_code == 200
    q = emitido.json()
    assert len(q["pin"]) == 4 and q["enlace"] == f"https://landing.ejemplo.cl/carta.html?m={q['token']}"
    assert q["qr_svg"].startswith("data:image/svg+xml;base64,")
    despues = next(m for m in gerente.get("/cafeteria/sucursales/CENTRO/mesas-qr").json() if m["mesa_id"] == "M1")
    assert despues["emitido"] is True and despues["epoca"] == (m1["epoca"] or 0) + 1 and despues["canal"] == "abierto"
    assert q["token"] not in str(despues) and q["pin"] not in str(despues) and set(despues) == {
        "mesa_id", "nombre", "emitido", "epoca", "canal", "bloqueada", "actualizado_en"}
    caja = _entrar(clientes, "cajera")
    assert caja.post("/cafeteria/mesas/M1/qr", json={"sucursal_id": "CENTRO", "accion": "cerrar"}).json()["canal_qr"] == "cerrado"
    assert next(m for m in gerente.get("/cafeteria/sucursales/CENTRO/mesas-qr").json() if m["mesa_id"] == "M1")["canal"] == "cerrado"
    assert caja.post("/cafeteria/mesas/M1/qr", json={"sucursal_id": "CENTRO", "accion": "emitir"}).status_code == 403
