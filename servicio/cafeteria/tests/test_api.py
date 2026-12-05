"""Incremento 1 · API del núcleo sobre la aplicación real (sesión, ámbito e idempotencia por HTTP)."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-HTTP"


def _url(nombre):
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def clientes():
    from fastapi.testclient import TestClient

    from servicio import seguridad
    from servicio.aplicacion import crear_app
    from servicio.configuracion import cargar_desde_entorno
    from servicio.core.permisos import cargar_actor
    from servicio.cafeteria.operacion import Nucleo

    nombre = f"fadwa_http_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa http", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO mesas VALUES (%s, 'A', 'A1', 'Mesa A1'), (%s, 'B', 'B1', 'Mesa B1')", (EMP, EMP))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            ids = {}
            for usuario, sucursal, rol in (("cajera-a", "A", "caja"), ("cajera-b", "B", "caja"), ("gerente", None, "gerencia")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", "clave-de-prueba-larga-2")
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            sesiones = {}
            Nucleo(c).publicar_producto(cargar_actor(c, ids["gerente"]), EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, ["A", "B"])
        sesiones["ids"] = ids
        sesiones["url"] = _url(nombre)
        for usuario in ("cajera-a", "cajera-b", "gerente"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": "clave-de-prueba-larga-2"})
            assert r.status_code == 200, r.text
            sesiones[usuario] = cliente
        yield sesiones
    finally:
        for k, v in previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def h():
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.mark.rf("RF-010", "RF-011", "RF-012", "RF-004", "CP-02.01")
def test_flujo_de_mesa_por_http_con_idempotencia(clientes):
    caja = clientes["cajera-a"]
    clave = h()
    r1 = caja.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "ordinaria", "mesa_id": "A1"}, headers=clave)
    r2 = caja.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "ordinaria", "mesa_id": "A1"}, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    cuenta = r1.json()["cuenta_id"]
    assert caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 2}]}).status_code == 400
    r = caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 2}]}, headers=h())
    assert r.status_code == 200 and len(r.json()["unidades"]) == 2
    assert caja.post(f"/cafeteria/cuentas/{cuenta}/comandas", headers=h()).status_code == 200
    p1 = caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "tarjeta", "monto_clp": 4000, "referencia_externa": "V-1"},
                   headers=h()).json()
    assert (p1["saldo_clp"], p1["liquidada"]) == (4000, False)
    p2 = caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "efectivo", "monto_clp": 5000, "referencia_externa": "E-1"},
                   headers=h()).json()
    assert (p2["saldo_clp"], p2["cambio_clp"], p2["liquidada"], p2["salidas"]) == (0, 1000, True, 2)
    clave_conflicto = h()
    caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "tarjeta", "monto_clp": 1, "referencia_externa": "X"}, headers=clave_conflicto)
    r = caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "tarjeta", "monto_clp": 2, "referencia_externa": "Y"},
                  headers=clave_conflicto)
    assert r.status_code == 409


@pytest.mark.rf("RF-002", "CP-01.04")
def test_cuenta_de_otro_local_responde_404_por_http(clientes):
    r = clientes["cajera-b"].post("/cafeteria/cuentas", json={"sucursal_id": "B", "modalidad": "ordinaria", "mesa_id": "B1"}, headers=h())
    cuenta_b = r.json()["cuenta_id"]
    caja_a = clientes["cajera-a"]
    assert caja_a.get(f"/cafeteria/cuentas/{cuenta_b}").status_code == 404
    assert caja_a.get("/cafeteria/cuentas/CTA-inexistente").status_code == 404
    assert caja_a.post(f"/cafeteria/cuentas/{cuenta_b}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 1}]},
                       headers=h()).status_code == 404
    assert caja_a.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "virtual", "responsable": "Gerencia"},
                       headers=h()).status_code == 403


@pytest.mark.rf("RF-060")
def test_rol_privilegiado_sin_segundo_factor_no_opera(clientes):
    gerente = clientes["gerente"]
    r = gerente.get("/cafeteria/cuentas/CTA-cualquiera")
    assert r.status_code == 403 and r.json()["detail"]["codigo"] == "segundo_factor_requerido"
    with psycopg.connect(clientes["url"], autocommit=True) as c:
        c.execute("UPDATE usuarios SET totp_activado = true WHERE id = %s", (clientes["ids"]["gerente"],))
    assert gerente.get("/cafeteria/cuentas/CTA-cualquiera").status_code == 404
    # La caja no necesita segundo factor para operar.
    assert clientes["cajera-a"].get("/cafeteria/cuentas/CTA-cualquiera").status_code == 404


@pytest.mark.rf("RF-062", "CP-06.03")
def test_cola_sin_conexion_reenviada_dos_veces_deja_una_comanda(clientes):
    """La caja sin internet guarda abrir, agregar y enviar con claves estables; al reconectar
    la cola puede llegar dos veces (reintento u otra pestaña) y debe quedar un solo registro."""
    caja = clientes["cajera-a"]
    claves = [uuid.uuid4().hex for _ in range(3)]

    def reenviar():
        r = caja.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "ordinaria", "responsable": "offline"},
                      headers={"Idempotency-Key": claves[0]})
        assert r.status_code == 200, r.text
        cuenta = r.json()["cuenta_id"]
        r = caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 2}]},
                      headers={"Idempotency-Key": claves[1]})
        assert r.status_code == 200, r.text
        r = caja.post(f"/cafeteria/cuentas/{cuenta}/comandas", headers={"Idempotency-Key": claves[2]})
        assert r.status_code == 200, r.text
        return cuenta

    primera, segunda = reenviar(), reenviar()
    assert primera == segunda
    with psycopg.connect(clientes["url"]) as c:
        comandas = c.execute("SELECT count(*) FROM comandas WHERE cuenta_id = %s", (primera,)).fetchone()[0]
        unidades = c.execute("SELECT count(*) FROM unidades_consumo WHERE cuenta_id = %s", (primera,)).fetchone()[0]
        cuentas = c.execute("SELECT count(*) FROM cuentas WHERE responsable = 'offline'").fetchone()[0]
    assert (cuentas, comandas, unidades) == (1, 1, 2)
