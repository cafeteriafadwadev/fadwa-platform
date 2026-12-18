"""Pedidos públicos (RF-050, RF-004): idempotencia, precio de la revisión publicada, cocina real.

Reutiliza la base y la app de test_api_publica. Pago en el local: el pedido no registra cobro.
"""
from __future__ import annotations

import json
import uuid

import psycopg
import pytest

from servicio.public.tests.test_api_publica import (  # noqa: F401  (fixture reutilizada)
    EMP, TOKEN, _assert_sin_secretos, _auth, _publicar_revision, clientes,
)

pytestmark = [pytest.mark.postgres]


def _post(clientes, cuerpo, clave=None, auth=True):
    headers = _auth() if auth else {}
    if clave is not False:
        headers["Idempotency-Key"] = clave or uuid.uuid4().hex
    return clientes["cliente"].post("/api/v1/public/orders", json=cuerpo, headers=headers)


@pytest.fixture(scope="module", autouse=True)
def _revision(clientes):
    _publicar_revision(clientes, motivo="carta para pedidos")


@pytest.mark.rf("RF-050", "RF-004")
def test_pedido_exige_bearer_y_clave(clientes):
    assert _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}, auth=False).status_code == 401
    assert _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}, clave=False).status_code == 400


@pytest.mark.rf("RF-050", "RF-004")
def test_misma_clave_no_duplica_y_distinto_cuerpo_da_409(clientes):
    cuerpo = {"items": [{"id": "espresso", "quantity": 2}], "name": "Ana"}
    r1 = _post(clientes, cuerpo, clave="orden-1")
    assert r1.status_code == 202, r1.text
    r2 = _post(clientes, cuerpo, clave="orden-1")
    assert r2.status_code == 202 and r2.json() == r1.json()
    r3 = _post(clientes, {"items": [{"id": "espresso", "quantity": 3}]}, clave="orden-1")
    assert r3.status_code == 409
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT count(*) FROM pedidos_publicos").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM cuentas WHERE abierta_por = 'servicio:landing'").fetchone()[0] == 1
    body = r1.json()
    _assert_sin_secretos(body)
    assert body["status"] == "recibido" and body["total"] == 4400


@pytest.mark.rf("RF-050", "RF-010")
def test_precio_sale_de_la_revision_publicada_no_de_la_carta_operativa(clientes):
    from servicio.cafeteria.operacion import Nucleo
    from servicio.core.permisos import cargar_actor

    antes = _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}).json()
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        n = Nucleo(c)
        n.publicar_producto(cargar_actor(c, clientes["ger_id"]), EMP, "espresso", "Espresso", 9900, "barra",
                            {"cafe": 9}, ["CENTRO"])
    despues = _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}).json()
    assert despues["total"] == antes["total"] != 9900  # operativo subió, el público sigue en su revisión
    _publicar_revision(clientes, motivo="publica 9900")
    ultimo = _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}).json()
    assert ultimo["total"] == 9900 and ultimo["catalogRevision"] > despues["catalogRevision"]


@pytest.mark.rf("RF-050")
def test_pedido_llega_a_la_comanda_real_y_se_sigue_por_token(clientes):
    r = _post(clientes, {"items": [{"id": "espresso", "quantity": 2}]})
    token = r.json()["orderToken"]
    with psycopg.connect(clientes["url"]) as c:
        fila = c.execute(
            "SELECT cu.id, cu.total_clp, cu.pagado_clp FROM pedidos_publicos p JOIN cuentas cu "
            "ON cu.empresa_id = p.empresa_id AND cu.id = p.cuenta_id WHERE p.token = %s", (token,)).fetchone()
        cuenta, total, pagado = fila
        assert pagado == 0 and total == r.json()["total"]
        assert c.execute("SELECT count(*) FROM comandas WHERE cuenta_id = %s AND estacion = 'barra'", (cuenta,)).fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM unidades_consumo WHERE cuenta_id = %s AND estado = 'enviada'", (cuenta,)).fetchone()[0] == 2
        assert c.execute("SELECT count(*) FROM outbox_eventos WHERE agregado_id = %s AND tipo = 'PedidoPublicoRecibido'", (cuenta,)).fetchone()[0] == 1
    seg = clientes["cliente"].get(f"/api/v1/public/orders/{token}", headers=_auth())
    assert seg.status_code == 200
    assert seg.json()["status"] == "en_preparacion"
    assert seg.json()["items"] == [{"id": "espresso", "title": "Espresso", "quantity": 2}]
    _assert_sin_secretos(seg.json())
    assert "cuenta" not in json.dumps(seg.json()).lower()
    # Avanza la cocina: preparada → listo.
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute("UPDATE unidades_consumo SET estado = 'preparada' WHERE cuenta_id = %s", (cuenta,))
    assert clientes["cliente"].get(f"/api/v1/public/orders/{token}", headers=_auth()).json()["status"] == "listo"


@pytest.mark.rf("RF-050", "RF-002")
def test_token_desconocido_o_sin_bearer(clientes):
    assert clientes["cliente"].get("/api/v1/public/orders/inventado", headers=_auth()).status_code == 404
    assert clientes["cliente"].get("/api/v1/public/orders/inventado").status_code == 401


@pytest.mark.rf("RF-050")
def test_pedidos_invalidos_no_crean_nada(clientes):
    with psycopg.connect(clientes["url"]) as c:
        antes = c.execute("SELECT count(*) FROM cuentas").fetchone()[0]
    malos = [
        {"items": []},
        {"items": [{"id": "no-existe", "quantity": 1}]},
        {"items": [{"id": "espresso", "quantity": 0}]},
        {"items": [{"id": "espresso", "quantity": 99}]},
        {"items": [{"id": "espresso", "quantity": 1}], "email": "a@b.cl"},   # PII no admitida
        {"items": [{"id": "espresso", "quantity": 1}], "total": 1},          # el cliente no manda montos
    ]
    for cuerpo in malos:
        assert _post(clientes, cuerpo).status_code == 422, cuerpo
    with psycopg.connect(clientes["url"]) as c:
        assert c.execute("SELECT count(*) FROM cuentas").fetchone()[0] == antes


@pytest.mark.rf("RF-050")
def test_producto_agotado_se_rechaza(clientes):
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute("UPDATE carta_sucursal SET disponible = false WHERE producto_id = 'espresso'")
    try:
        assert _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}).status_code == 422
    finally:
        with psycopg.connect(clientes["url"], autocommit=True) as c:
            c.execute("UPDATE carta_sucursal SET disponible = true WHERE producto_id = 'espresso'")


@pytest.mark.rf("RF-050", "RF-002")
def test_mesa_en_claro_ya_no_existe_en_el_contrato(clientes):
    """ADR-0020: el id de mesa suelto se rechaza; la mesa solo entra con QR firmado y PIN (ver test_mesa_qr.py)."""
    r = _post(clientes, {"items": [{"id": "espresso", "quantity": 1}], "mesaId": "M1"})
    assert r.status_code == 422
    assert "mesaId" in json.dumps(r.json()) or "solo admite" in json.dumps(r.json())


@pytest.mark.rf("RF-050")
def test_tokens_son_opacos_y_distintos(clientes):
    a = _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}).json()["orderToken"]
    b = _post(clientes, {"items": [{"id": "espresso", "quantity": 1}]}).json()["orderToken"]
    assert a != b and len(a) >= 30


@pytest.mark.rf("RF-052", "SDD-17", "CA-17.02")
def test_ca_17_02_dos_sucursales_con_carta_distinta_enrutan_y_concilian_en_su_local(clientes):
    """SDD-17 CA-17.02: dos sucursales con carta distinta; el pedido web va al local correcto y se concilia."""
    from servicio.cafeteria.operacion import Nucleo
    from servicio.core.permisos import cargar_actor

    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute(
            "INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) "
            "VALUES (%s, 'NORTE', 'CAFETERIA', 'Local Norte', true) ON CONFLICT DO NOTHING", (EMP,),
        )
        n = Nucleo(c)
        ger = cargar_actor(c, clientes["ger_id"])
        n.publicar_producto(ger, EMP, "matcha-norte", "Matcha Norte", 4800, "barra", {}, ["NORTE"])
        n.publicar_catalogo_publico(ger, EMP, "NORTE", "carta inicial norte", clave=uuid.uuid4().hex)

    # Cada sucursal expone su propia carta publicada.
    cat_centro = clientes["cliente"].get("/api/v1/public/catalog", headers=_auth())
    cat_norte = clientes["cliente"].get("/api/v1/public/catalog?branch=NORTE", headers=_auth())
    assert cat_centro.status_code == 200 and cat_norte.status_code == 200
    ids_centro = {i["id"] for cat in cat_centro.json()["categories"] for i in cat["items"]}
    ids_norte = {i["id"] for cat in cat_norte.json()["categories"] for i in cat["items"]}
    assert "matcha-norte" in ids_norte and "matcha-norte" not in ids_centro
    assert "espresso" in ids_centro and "espresso" not in ids_norte

    # Sucursal inexistente da 404.
    assert clientes["cliente"].get("/api/v1/public/catalog?branch=INEXISTENTE", headers=_auth()).status_code == 404

    # Pedido web con ?branch=NORTE entra en la cuenta y comanda de NORTE, nunca en CENTRO.
    headers = {**_auth(), "Idempotency-Key": uuid.uuid4().hex}
    r_norte = clientes["cliente"].post(
        "/api/v1/public/orders?branch=NORTE",
        json={"items": [{"id": "matcha-norte", "quantity": 2}], "name": "Camila"},
        headers=headers,
    )
    assert r_norte.status_code == 202 and r_norte.json()["total"] == 9600
    tok = r_norte.json()["orderToken"]
    with psycopg.connect(clientes["url"]) as c:
        row = c.execute(
            "SELECT p.sucursal_id, cu.sucursal_id, cu.total_clp FROM pedidos_publicos p "
            "JOIN cuentas cu ON cu.empresa_id = p.empresa_id AND cu.id = p.cuenta_id WHERE p.token = %s",
            (tok,),
        ).fetchone()
        assert row == ("NORTE", "NORTE", 9600)
    # Producto exclusivo de NORTE se rechaza al pedirlo en CENTRO.
    assert _post(clientes, {"items": [{"id": "matcha-norte", "quantity": 1}]}).status_code == 422
