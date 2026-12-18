"""RF-014 y RF-043 · SDD-04 · API de crédito empresarial por HTTP: sesión, ámbito, permisos, idempotencia y cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from datetime import date
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-CRED"
CLAVE = "clave-de-prueba-larga-2"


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

    nombre = f"fadwa_http_cred_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA",
              "EMISION_CREDITO_REAL_APROBADA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.pop("EMISION_CREDITO_REAL_APROBADA", None)
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa crédito", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            c.execute("INSERT INTO clientes_credito VALUES (%s, 'CLI-1', '77000001-1', 'Empresa Uno', 'empresa', true)", (EMP,))
            ids = {}
            for usuario, sucursal, rol in (("fin", None, "finanzas"), ("adm", None, "administracion"), ("ger", None, "gerencia"),
                                           ("caja-a", "A", "caja"), ("fin-b", "B", "finanzas")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            n = Nucleo(c)
            ger, adm, fin = (cargar_actor(c, ids[u]) for u in ("ger", "adm", "fin"))
            n.publicar_producto(ger, EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, ["A", "B"])
            n.inventario_inicial(adm, EMP, "A", {"cafe": "2000"})
            cuenta = n.abrir_cuenta(adm, EMP, "A", "credito", cliente_id="CLI-1")["cuenta_id"]
            unidades = n.agregar_lineas(adm, EMP, cuenta, [{"producto_id": "cafe", "cantidad": 3}])["unidades"]
            n.enviar_comanda(adm, EMP, cuenta)
            for u in unidades:
                n.confirmar_entrega(adm, EMP, u)
            n.registrar_guia_emitida(fin, EMP, cuenta, "SIM-HTTP-1", unidades)
        sesiones = {"url": _url(nombre)}
        for usuario in ids:
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        with psycopg.connect(_url(nombre), autocommit=True) as c:  # administración, finanzas y gerencia exigen segundo factor (RF-060)
            c.execute("UPDATE usuarios SET totp_activado = true WHERE id = ANY(%s)", ([ids["fin"], ids["adm"], ids["ger"], ids["fin-b"]],))
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-014", "RF-043", "CP-04.02", "CP-04.04", "RF-004")
def test_ciclo_de_facturacion_y_cobranza_por_http(clientes):
    fin, adm, ger, caja, fin_b = (clientes[u] for u in ("fin", "adm", "ger", "caja-a", "fin-b"))
    mes = date.today().strftime("%Y-%m")
    base = "/cafeteria/credito/A/clientes/CLI-1"
    # Sin permiso o sin ámbito.
    assert caja.get(f"{base}/cuenta-corriente").status_code == 403
    assert fin_b.get(f"{base}/cuenta-corriente").status_code == 404  # finanzas de otro local no ve este ámbito
    assert ger.post(f"{base}/facturas", json={"periodo": mes}, headers=h()).status_code == 403
    e = fin.get(f"{base}/guias-elegibles", params={"periodo": mes})
    assert e.status_code == 200 and e.json()["total_clp"] == 12000 and len(e.json()["guias"]) == 1
    # Cuerpos malos: 422, no 500; sin clave: 400; modo real: 409.
    assert fin.post(f"{base}/facturas", json={"periodo": mes}).status_code == 400
    for malo in ({"periodo": "2026-13"}, {"periodo": mes, "plazo_dias": 999}, {"periodo": mes, "extra": 1}, {"periodo": mes, "plazo_dias": "30"},
                 {"periodo": mes, "modo": "otro"}, {"periodo": mes, "guias": []}):
        assert fin.post(f"{base}/facturas", json=malo, headers=h()).status_code == 422, malo
    assert fin.post(f"{base}/facturas", json={"periodo": mes, "modo": "real"}, headers=h()).status_code == 409
    clave = h()
    r1 = fin.post(f"{base}/facturas", json={"periodo": mes, "plazo_dias": 15}, headers=clave)
    r2 = fin.post(f"{base}/facturas", json={"periodo": mes, "plazo_dias": 15}, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json() and r1.json()["simulada"] is True and r1.json()["monto_clp"] == 12000
    fid = r1.json()["factura_id"]
    assert fin.post(f"{base}/facturas", json={"periodo": mes}, headers=h()).status_code == 409  # nada más que facturar
    # Cobranza.
    ab = {"monto_clp": 5000, "medio": "transferencia", "referencia": "TRF-HTTP-1"}
    assert fin.post(f"/cafeteria/credito/facturas/{fid}/abonos", json=ab).status_code == 400
    a1 = fin.post(f"/cafeteria/credito/facturas/{fid}/abonos", json=ab, headers=h())
    assert a1.status_code == 200 and a1.json()["saldo_clp"] == 7000
    assert fin.post(f"/cafeteria/credito/facturas/{fid}/abonos", json={**ab, "monto_clp": 99999, "referencia": "TRF-HTTP-2"}, headers=h()).status_code == 409
    for malo in ({**ab, "monto_clp": 0}, {**ab, "medio": "bitcoin"}, {**ab, "referencia": "a"}, {**ab, "extra": 1}):
        assert fin.post(f"/cafeteria/credito/facturas/{fid}/abonos", json=malo, headers=h()).status_code == 422, malo
    assert caja.post(f"/cafeteria/credito/facturas/{fid}/abonos", json={**ab, "referencia": "TRF-HTTP-3"}, headers=h()).status_code == 403
    cc = fin.get(f"{base}/cuenta-corriente").json()
    assert (cc["saldo_clp"], cc["abonado_clp"], cc["facturas"][0]["cobranza"]) == (7000, 5000, "parcial")
    # Documentos simulados y anulación (con abonos no se anula; solo administración o gerencia anulan).
    doc = ger.get(f"/cafeteria/credito/facturas/{fid}/documento").json()
    assert (doc["simulado"], doc["valido_tributariamente"], doc["saldo_clp"]) == (True, False, 7000)
    gid = doc["guias"][0]["guia_id"]
    assert fin.get(f"/cafeteria/credito/guias/{gid}/documento").json()["tipo"] == "guia_de_despacho"
    assert fin.post(f"/cafeteria/credito/facturas/{fid}/anulacion", json={"motivo": "motivo largo suficiente"}).status_code == 403
    assert adm.post(f"/cafeteria/credito/facturas/{fid}/anulacion", json={"motivo": "motivo largo suficiente"}).status_code == 409
    assert fin.get("/cafeteria/credito/facturas/FMC-NO-EXISTE/documento").status_code == 404
