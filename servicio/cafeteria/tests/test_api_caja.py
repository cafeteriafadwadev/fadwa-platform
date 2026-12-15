"""Incremento 3 · API de caja por HTTP: sesión, ámbito, idempotencia y validación de cuerpos (422, no 500)."""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-FADWA-CAJA"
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
    from servicio.core.permisos import cargar_actor
    from servicio.cafeteria.operacion import Nucleo

    nombre = f"fadwa_http_caja_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    claves = ("DATABASE_URL", "ADMIN_USUARIO", "ADMIN_CLAVE", "EMPRESA_ID", "EMPRESA_NOMBRE", "EMPRESA_ES_SINTETICA")
    previo = {k: os.environ.get(k) for k in claves}
    os.environ.update(DATABASE_URL=_url(nombre), ADMIN_USUARIO="admin", ADMIN_CLAVE="clave-de-prueba-larga-1",
                      EMPRESA_ID=EMP, EMPRESA_NOMBRE="Fadwa caja", EMPRESA_ES_SINTETICA="1")
    try:
        app = crear_app(configuracion=cargar_desde_entorno())
        TestClient(app).get("/salud")  # arranque: aplica migraciones
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas VALUES (%s, '76000009-7', 'Herencia SpA (sintética)')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
                      "(%s, 'A', 'CAFETERIA', 'Local A', true), (%s, 'B', 'CAFETERIA', 'Local B', true)", (EMP, EMP))
            c.execute("INSERT INTO mesas VALUES (%s, 'A', 'A1', 'Mesa A1')", (EMP,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
            ids = {}
            for usuario, sucursal, rol in (("cajera-a", "A", "caja"), ("cajera-b", "B", "caja"), ("gerente", None, "gerencia")):
                ids[usuario] = seguridad.crear_usuario(c, EMP, usuario, "caja", CLAVE)
                c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)",
                          (ids[usuario], EMP, sucursal, rol))
            Nucleo(c).publicar_producto(cargar_actor(c, ids["gerente"]), EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, ["A", "B"])
        sesiones = {"url": _url(nombre)}
        for usuario in ("cajera-a", "cajera-b"):
            cliente = TestClient(app)
            r = cliente.post("/sesion", json={"usuario": usuario, "clave": CLAVE})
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


@pytest.mark.rf("RF-040", "CP-02.03", "RF-004")
def test_turno_completo_por_http(clientes):
    caja = clientes["cajera-a"]
    assert caja.get("/cafeteria/caja/A/estado").json()["turno"] is None
    assert caja.post("/cafeteria/caja/A/turnos", json={"fondo_inicial_clp": 20000}).status_code == 400  # sin clave
    clave = h()
    r1 = caja.post("/cafeteria/caja/A/turnos", json={"fondo_inicial_clp": 20000}, headers=clave)
    r2 = caja.post("/cafeteria/caja/A/turnos", json={"fondo_inicial_clp": 20000}, headers=clave)
    assert r1.status_code == 200 and r1.json() == r2.json()
    turno = r1.json()["turno_id"]
    assert caja.post("/cafeteria/caja/A/turnos", json={"fondo_inicial_clp": 0}, headers=h()).status_code == 409
    cuenta = caja.post("/cafeteria/cuentas", json={"sucursal_id": "A", "modalidad": "ordinaria", "mesa_id": "A1"}, headers=h()).json()["cuenta_id"]
    caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 1}]}, headers=h())
    caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "efectivo", "monto_clp": 5000, "referencia_externa": "EF-1"},
              headers=h())
    r = caja.post(f"/cafeteria/caja/turnos/{turno}/movimientos",
                  json={"tipo": "retiro", "monto_clp": 10000, "motivo": "Depósito", "custodio_receptor": "Enrique"}, headers=h())
    assert r.status_code == 200 and r.json()["efectivo_esperado_clp"] == 14000
    estado = caja.get("/cafeteria/caja/A/estado").json()
    assert estado["turno"]["totales"]["por_medio_clp"]["efectivo"] == 4000
    assert estado["denominaciones"][0] == 20000
    r = caja.post(f"/cafeteria/caja/turnos/{turno}/cierre", json={"arqueo": {"10000": 1, "2000": 2}}, headers=h())
    assert r.status_code == 200, r.text
    assert (r.json()["diferencia_clp"], r.json()["entrega_siguiente_clp"]) == (0, 14000)
    assert caja.post(f"/cafeteria/caja/turnos/{turno}/cierre", json={"arqueo": {"10000": 1}}, headers=h()).status_code == 409
    dia = caja.get("/cafeteria/caja/A/dia").json()
    assert dia["ventas_por_medio_clp"]["efectivo"] == 4000 and len(dia["turnos"]) == 1
    assert len(caja.get("/cafeteria/caja/A/turnos").json()) == 1


@pytest.mark.rf("RF-040", "RF-002")
def test_caja_de_otro_local_responde_404(clientes):
    r = clientes["cajera-b"].post("/cafeteria/caja/B/turnos", json={"fondo_inicial_clp": 1000}, headers=h())
    assert r.status_code == 200
    turno_b = r.json()["turno_id"]
    caja_a = clientes["cajera-a"]
    assert caja_a.get(f"/cafeteria/caja/turnos/{turno_b}").status_code == 404
    assert caja_a.get("/cafeteria/caja/B/estado").status_code == 404
    assert caja_a.post(f"/cafeteria/caja/turnos/{turno_b}/movimientos",
                       json={"tipo": "ingreso", "monto_clp": 1, "motivo": "intruso"}, headers=h()).status_code == 404
    assert caja_a.post("/cafeteria/caja/B/turnos", json={"fondo_inicial_clp": 0}, headers=h()).status_code == 404


@pytest.mark.rf("RF-040")
def test_datos_malos_responden_422_y_no_500(clientes):
    caja = clientes["cajera-b"]
    turno = caja.get("/cafeteria/caja/B/estado").json()["turno"]["turno_id"]
    malos_apertura = [{"fondo_inicial_clp": "abc"}, {"fondo_inicial_clp": -1}, {"fondo_inicial_clp": 10.5},
                      {"fondo_inicial_clp": 1000, "extra": 1}, {}, {"fondo_inicial_clp": True}]
    for cuerpo in malos_apertura:
        assert caja.post("/cafeteria/caja/B/turnos", json=cuerpo, headers=h()).status_code == 422, cuerpo
    malos_mov = [{"tipo": "regalo", "monto_clp": 1, "motivo": "xxx"}, {"tipo": "ingreso", "monto_clp": "mil", "motivo": "xxx"},
                 {"tipo": "ingreso", "monto_clp": 0, "motivo": "xxx"}, {"tipo": "retiro", "monto_clp": 100, "motivo": "xxx"}]
    for cuerpo in malos_mov:
        assert caja.post(f"/cafeteria/caja/turnos/{turno}/movimientos", json=cuerpo, headers=h()).status_code == 422, cuerpo
    malos_cierre = [{"arqueo": {"3000": 1}}, {"arqueo": {"1000": "dos"}}, {"arqueo": {}}, {"arqueo": {"1000": 1}, "declarado": {"cheque": 1}},
                    {"arqueo": {"1000": 1}, "declarado": {"tarjeta": -5}}]
    for cuerpo in malos_cierre:
        assert caja.post(f"/cafeteria/caja/turnos/{turno}/cierre", json=cuerpo, headers=h()).status_code == 422, cuerpo
    assert caja.get("/cafeteria/caja/B/dia?fecha=ayer").status_code == 422
    # El pago del núcleo también: un monto que no es entero en pesos es 422.
    cuenta = caja.post("/cafeteria/cuentas", json={"sucursal_id": "B", "modalidad": "ordinaria", "responsable": "Ana"},
                       headers=h()).json()["cuenta_id"]
    r = caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "efectivo", "monto_clp": "abc", "referencia_externa": "x"},
                  headers=h())
    assert r.status_code == 422


@pytest.mark.rf("RF-040", "RF-060")
def test_cierre_y_reapertura_del_dia_por_http_exigen_permiso_y_datos_validos(clientes):
    caja = clientes["cajera-b"]
    hoy = caja.get("/cafeteria/caja/B/dia").json()["fecha"]
    assert caja.get("/cafeteria/caja/B/dia").json()["cierre"]["estado"] == "abierto"
    assert caja.post("/cafeteria/caja/B/dia/cierre", json={"fecha": hoy}).status_code == 400  # sin clave
    assert caja.post("/cafeteria/caja/B/dia/cierre", json={"fecha": hoy}, headers=h()).status_code == 403
    assert caja.post("/cafeteria/caja/B/dia/reapertura", json={"fecha": hoy, "motivo": "Se debe corregir un cobro"},
                     headers=h()).status_code == 403
    assert caja.post("/cafeteria/caja/B/dia/reapertura", json={"fecha": hoy, "motivo": "corto"}, headers=h()).status_code == 422
    assert caja.post("/cafeteria/caja/B/dia/cierre", json={"fecha": "ayer"}, headers=h()).status_code == 422


@pytest.mark.rf("RF-078", "RF-060")
def test_custodia_por_http_exige_permiso_y_datos_validos(clientes):
    caja = clientes["cajera-a"]
    assert caja.get("/cafeteria/custodia").status_code == 403
    assert caja.post("/cafeteria/custodia/retiros/MOV-X/recepcion", json={"monto_recibido_clp": 1000}).status_code == 400
    assert caja.post("/cafeteria/custodia/retiros/MOV-X/recepcion", json={"monto_recibido_clp": "mil"}, headers=h()).status_code == 422
    assert caja.post("/cafeteria/custodia/retiros/MOV-X/recepcion", json={"monto_recibido_clp": 1000}, headers=h()).status_code == 404
    assert caja.post("/cafeteria/custodia/depositos", json={"fecha": "2026-12-01", "banco": "B", "comprobante": "123",
                                                          "aplicaciones": []}, headers=h()).status_code == 422
    assert caja.post("/cafeteria/custodia/depositos", json={"fecha": "2026-12-01", "banco": "Banco", "comprobante": "123",
                                                          "aplicaciones": [{"movimiento_id": "MOV-X", "monto_clp": 1}]},
                     headers=h()).status_code == 403


@pytest.mark.rf("RF-078")
def test_avisos_por_http(clientes):
    caja = clientes["cajera-a"]
    r = caja.get("/cafeteria/avisos")
    assert r.status_code == 200 and set(r.json()) == {"sin_leer", "avisos"}
    assert caja.post("/cafeteria/avisos/NOT-NO-EXISTE/leido").status_code == 404


@pytest.mark.rf("RF-078")
def test_suscripcion_al_telefono_por_http(clientes):
    caja = clientes["cajera-a"]
    assert caja.get("/cafeteria/avisos/push/clave").status_code == 404  # sin claves VAPID: apagado
    claves = {"p256dh": "B" + "A" * 86, "auth": "A" * 22}
    assert caja.post("/cafeteria/avisos/push/suscripcion", json={"endpoint": "https://intranet.local/x", "keys": claves}).status_code == 422
    assert caja.post("/cafeteria/avisos/push/suscripcion", json={"endpoint": "https://fcm.googleapis.com/fcm/send/z",
                                                                "keys": {"p256dh": "x", "auth": "y"}}).status_code == 422
    r = caja.post("/cafeteria/avisos/push/suscripcion", json={"endpoint": "https://fcm.googleapis.com/fcm/send/z", "keys": claves,
                                                             "expirationTime": None})
    assert r.status_code == 200 and r.json() == {"activo": True}
    assert caja.post("/cafeteria/avisos/push/baja", json={"endpoint": "https://fcm.googleapis.com/fcm/send/z"}).json() == {"activo": False}


@pytest.mark.rf("RF-062", "CP-06.03", "RF-040")
def test_caja_sin_internet_llega_despues_con_su_hora_y_su_dia(clientes):
    """Gerencia (2026-12-14): todo en la caja se puede hacer sin internet. Lo guardado llega después con la hora en que se hizo."""
    from datetime import datetime, timedelta

    from servicio.cafeteria import lotes

    caja = clientes["cajera-b"]
    with psycopg.connect(clientes["url"], autocommit=True) as c:  # local propio de este caso: sin turnos de otras pruebas
        c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, 'C', 'CAFETERIA', 'Local C', true)", (EMP,))
        c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) SELECT id, %s, 'C', 'caja' FROM usuarios WHERE nombre = 'cajera-b'", (EMP,))
        c.execute("INSERT INTO carta_sucursal SELECT empresa_id, 'C', producto_id, version, disponible FROM carta_sucursal WHERE sucursal_id = 'B'")
    ayer = datetime.combine(lotes.hoy() - timedelta(days=1), datetime.min.time(), lotes.ZONA).replace(hour=21)
    abrir = {"fondo_inicial_clp": 10000}
    # Hora inválida, sin zona, adelantada o de hace más de 72 horas: 422 y nada queda registrado.
    for malo in ("ayer", "2026-12-14T10:00:00", (datetime.now(lotes.ZONA) + timedelta(hours=1)).isoformat(),
                 (datetime.now(lotes.ZONA) - timedelta(days=4)).isoformat()):
        r = caja.post("/cafeteria/caja/C/turnos", json=abrir, headers={**h(), "X-Ocurrido-En": malo})
        assert r.status_code == 422 and r.json()["detail"]["codigo"] == "hora_sin_conexion", (malo, r.text)
    assert caja.get("/cafeteria/caja/C/estado").json()["turno"] is None
    # Turno abierto anoche sin internet: queda en el día de ayer aunque llegue hoy; el reintento no duplica.
    clave = h()
    r1, r2 = (caja.post("/cafeteria/caja/C/turnos", json=abrir, headers={**clave, "X-Ocurrido-En": ayer.isoformat()}) for _ in range(2))
    assert r1.status_code == 200 and r1.json() == r2.json(), r1.text
    turno = r1.json()["turno_id"]
    assert r1.json()["fecha_negocio"] == ayer.date().isoformat()
    # El cobro y el cierre hechos sin internet también llegan con su hora.
    cuenta = caja.post("/cafeteria/cuentas", json={"sucursal_id": "C", "modalidad": "ordinaria", "responsable": "Ana"},
                       headers={**h(), "X-Ocurrido-En": (ayer + timedelta(minutes=5)).isoformat()}).json()["cuenta_id"]
    caja.post(f"/cafeteria/cuentas/{cuenta}/lineas", json={"items": [{"producto_id": "cafe", "cantidad": 1}]},
              headers={**h(), "X-Ocurrido-En": (ayer + timedelta(minutes=6)).isoformat()})
    pago = caja.post(f"/cafeteria/cuentas/{cuenta}/pagos", json={"medio": "efectivo", "monto_clp": 4000, "referencia_externa": "EF-sin-red"},
                     headers={**h(), "X-Ocurrido-En": (ayer + timedelta(minutes=7)).isoformat()})
    assert pago.status_code == 200, pago.text
    cierre = caja.post(f"/cafeteria/caja/turnos/{turno}/cierre", json={"arqueo": {"10000": 1, "2000": 2}},
                       headers={**h(), "X-Ocurrido-En": (ayer + timedelta(hours=1)).isoformat()})
    assert cierre.status_code == 200 and cierre.json()["diferencia_clp"] == 0, cierre.text
    with psycopg.connect(clientes["url"]) as c:
        marcas = c.execute("SELECT accion, datos->>'sin_conexion', datos->>'ocurrido_en' FROM auditoria_operaciones "
                           "WHERE sucursal_id = 'C' ORDER BY id").fetchall()
    assert {m[0] for m in marcas} >= {"abrir_turno", "pago_confirmado", "cerrar_turno"}
    assert all(m[1] == "true" and m[2] for m in marcas if m[0] in ("abrir_turno", "pago_confirmado", "cerrar_turno"))
    est = caja.get("/cafeteria/caja/C/estado").json()
    assert est["turno"] is None, (turno, est["turno"], cierre.json().get("estado"))
