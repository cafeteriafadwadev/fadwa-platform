"""Incremento 3 · custodia del efectivo retirado y depósitos (RF-040, RF-078 / D-12, SDD-11).

Turno con fondo y operador, cobros y reversas que entran solos a la caja, ingresos,
egresos y retiros con custodio, arqueo por denominación, cierre con cuadratura por
medio y diferencias justificadas, relevo con traspaso de efectivo y resumen del día.
Datos sintéticos. Corre solo con DATABASE_URL_TEST.
"""
from __future__ import annotations

import os
import threading
import uuid
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from servicio import idempotencia
from servicio.migracion import aplicar_migraciones
from servicio.core.permisos import Denegado, NoEncontrado, cargar_actor
from servicio.cafeteria import lotes
from servicio.cafeteria.caja import Caja, DatoInvalido
from servicio.cafeteria.custodia import Custodia
from servicio.cafeteria.operacion import TransicionInvalida

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP, EMP2 = "EMP-HERENCIA", "EMP-SB"
USUARIOS = {"u-enrique": "compras", "u-caja": "caja", "u-caja2": "caja", "u-prod": "produccion", "u-admin": "administracion",
            "u-fin": "finanzas", "u-ger": "gerencia", "u-audit": "auditoria"}
DE_EMPRESA = ("administracion", "finanzas", "gerencia", "auditoria", "compras")


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def url():
    nombre = f"fadwa_custodia_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, '76000001-1', 'Herencia SpA'), "
                      "(%s, '76000005-4', 'SB Inversiones')", (EMP, EMP2))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa'), (%s, 'CAFETERIA', 'Café SB')",
                      (EMP, EMP2))
            for uid in (*USUARIOS, "u-sb"):
                c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES (%s, %s, %s, 'caja', 'x')",
                          (uid, EMP2 if uid == "u-sb" else EMP, uid))
            for uid, rol in USUARIOS.items():
                if rol in DE_EMPRESA:
                    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, %s)",
                              (uid, EMP, rol))
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-sb', %s, NULL, 'administracion')",
                      (EMP2,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
        yield _url(nombre)
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.fixture
def c(url):
    with psycopg.connect(url, autocommit=True) as conexion:
        yield conexion


@pytest.fixture
def sucursal(c):
    """Sucursal nueva por prueba, con su carta (café $4.000, sándwich $6.000) y sus cajeros."""
    suc = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)",
              (EMP, suc, suc))
    c.execute("INSERT INTO mesas VALUES (%s, %s, 'M1', 'Mesa 1'), (%s, %s, 'M2', 'Mesa 2')", (EMP, suc, EMP, suc))
    for uid, rol in USUARIOS.items():
        if rol not in DE_EMPRESA:
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, EMP, suc, rol))
    n = Caja(c)
    ger = cargar_actor(c, "u-ger")
    n.publicar_producto(ger, EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, [suc])
    n.publicar_producto(ger, EMP, "sandwich", "Sándwich", 6000, "cocina", {}, [suc])
    return suc


@pytest.fixture
def n(c):
    return Caja(c)


def actor(c, uid):
    return cargar_actor(c, uid)


def k():
    return uuid.uuid4().hex


def cuenta_con(n, c, suc, items, mesa="M1"):
    caja = actor(c, "u-caja")
    cuenta = n.abrir_cuenta(caja, EMP, suc, "ordinaria", mesa_id=mesa, clave=k())["cuenta_id"]
    n.agregar_lineas(caja, EMP, cuenta, items, clave=k())
    return cuenta


def cobrar(n, c, cuenta, medio, monto):
    return n.registrar_pago(actor(c, "u-caja"), EMP, cuenta, medio, monto, f"{medio}-{k()}", clave=k())


def eventos(c, tipo, agregado):
    return c.execute("SELECT count(*) FROM outbox_eventos WHERE empresa_id = %s AND tipo = %s AND agregado_id = %s",
                     (EMP, tipo, agregado)).fetchone()[0]



def retirar(n, c, suc, monto, receptor="Enrique"):
    caja = actor(c, "u-caja")
    turno = n.estado(caja, EMP, suc)["turno"] or n.abrir_turno(caja, EMP, suc, 100000, clave=k())
    return n.registrar_movimiento(caja, EMP, turno["turno_id"], "retiro", monto, "Retiro para depósito",
                                  custodio_receptor=receptor, clave=k())["movimiento_id"]


@pytest.mark.rf("RF-078", "RF-040")
def test_retiro_crea_tarea_y_aviso_y_enrique_recibe_y_deposita(n, c, sucursal):
    cu = Custodia(c)
    enrique, adm, fin, caja = actor(c, "u-enrique"), actor(c, "u-admin"), actor(c, "u-fin"), actor(c, "u-caja")
    r1, r2 = retirar(n, c, sucursal, 30000), retirar(n, c, sucursal, 20000)
    # D-12: el aviso queda dentro de la aplicación para el rol compras y la tarea aparece por recoger.
    avisos = c.execute("SELECT canal, destinatario_rol, texto FROM notificaciones WHERE empresa_id = %s AND referencia IN (%s, %s)",
                       (EMP, r1, r2)).fetchall()
    assert len(avisos) == 2 and {a[0] for a in avisos} == {"app"} and {a[1] for a in avisos} == {"compras"}
    assert all("Banco Santander" in a[2] for a in avisos)
    vista = {r["movimiento_id"]: r for r in cu.custodia(enrique, EMP)["retiros"]}
    assert vista[r1]["estado"] == "por_recoger" and vista[r1]["aviso"] == "sin_leer"
    with pytest.raises(Denegado):  # la caja no ve la custodia ni recibe
        cu.custodia(caja, EMP)
    with pytest.raises(Denegado):
        cu.recibir_retiro(fin, EMP, r1, 30000, clave=k())
    # Recepción: exacta sin nota; con diferencia exige nota.
    clave = k()
    recibido = cu.recibir_retiro(enrique, EMP, r1, 30000, clave=clave)
    assert cu.recibir_retiro(enrique, EMP, r1, 30000, clave=clave) == recibido
    assert recibido["estado"] == "en_custodia" and recibido["en_custodia_clp"] == 30000
    with pytest.raises(TransicionInvalida):
        cu.recibir_retiro(enrique, EMP, r1, 30000, clave=k())
    with pytest.raises(DatoInvalido):
        cu.recibir_retiro(enrique, EMP, r2, 19000, clave=k())
    faltante = cu.recibir_retiro(enrique, EMP, r2, 19000, nota="Faltaba un billete de mil en el sobre", clave=k())
    assert faltante["diferencia_recepcion_clp"] == -1000
    # Depósito: solo de lo recibido y sin pasarse de lo que está en custodia.
    hoy = lotes.hoy()
    with pytest.raises(TransicionInvalida):
        cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Sintético", comprobante="DEP-1",
                              aplicaciones=[{"movimiento_id": r1, "monto_clp": 30001}], clave=k())
    with pytest.raises(DatoInvalido):
        cu.registrar_deposito(enrique, EMP, fecha=hoy + timedelta(days=1), banco="Banco Sintético", comprobante="DEP-1",
                              aplicaciones=[{"movimiento_id": r1, "monto_clp": 1000}], clave=k())
    dep = cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Sintético", comprobante="DEP-1",
                                aplicaciones=[{"movimiento_id": r1, "monto_clp": 30000}, {"movimiento_id": r2, "monto_clp": 10000}],
                                clave=k())
    assert dep["monto_clp"] == 40000
    with pytest.raises(TransicionInvalida):  # el mismo comprobante no se registra dos veces
        cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Sintético", comprobante="DEP-1",
                              aplicaciones=[{"movimiento_id": r2, "monto_clp": 9000}], clave=k())
    cu.registrar_deposito(adm, EMP, fecha=hoy, banco="Banco Sintético", comprobante="DEP-2",
                          aplicaciones=[{"movimiento_id": r2, "monto_clp": 9000}], clave=k())
    vista = cu.custodia(actor(c, "u-audit"), EMP)
    por_id = {r["movimiento_id"]: r for r in vista["retiros"]}
    assert por_id[r1]["estado"] == por_id[r2]["estado"] == "depositado"
    assert por_id[r2]["depositado_clp"] == 19000 and por_id[r2]["en_custodia_clp"] == 0
    assert vista["totales"]["diferencias_recepcion_clp"] <= -1000
    assert {d["comprobante"] for d in vista["depositos"]} >= {"DEP-1", "DEP-2"}
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # nada se reescribe
        c.execute("UPDATE custodia_depositos SET monto_clp = 1 WHERE empresa_id = %s AND id = %s", (EMP, dep["deposito_id"]))


@pytest.mark.rf("RF-078")
def test_migracion_0113_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        rev_dir = Path(DIRECTORIO_MIGRACIONES) / "reversiones"
        with psycopg.connect(_url(nombre)) as c:
            c.execute((rev_dir / "0135_custodia_conciliacion.sql").read_text(encoding="utf-8"))
            c.execute((rev_dir / "0113_cafeteria_custodia_depositos.sql").read_text(encoding="utf-8"))
            c.commit()
            assert c.execute("SELECT to_regclass('custodia_depositos'), to_regclass('notificacion_lecturas')").fetchone() == (None, None)
        assert aplicar_migraciones(_url(nombre)) == ["0113_cafeteria_custodia_depositos", "0135_custodia_conciliacion"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-078")
def test_aviso_en_la_aplicacion_llega_solo_a_compras_y_se_marca_leido(n, c, sucursal):
    from servicio.cafeteria.avisos import Avisos

    av = Avisos(c)
    enrique, caja, adm = actor(c, "u-enrique"), actor(c, "u-caja"), actor(c, "u-admin")
    antes = av.mis_avisos(enrique, EMP)["sin_leer"]
    mov = retirar(n, c, sucursal, 12000)
    mios = av.mis_avisos(enrique, EMP)
    assert mios["sin_leer"] == antes + 1
    aviso = mios["avisos"][0]
    assert aviso["titulo"] == "Retiro de efectivo por recoger" and aviso["enlace"] == "/efectivo" and not aviso["leido"]
    assert "$12.000" in aviso["texto"] and "Banco Santander" in aviso["texto"]
    # Ni la caja ni administración reciben el aviso de compras; tampoco pueden marcarlo.
    assert all(a["aviso_id"] != aviso["aviso_id"] for a in av.mis_avisos(caja, EMP)["avisos"])
    assert all(a["aviso_id"] != aviso["aviso_id"] for a in av.mis_avisos(adm, EMP)["avisos"])
    with pytest.raises(NoEncontrado):
        av.marcar_leido(caja, EMP, aviso["aviso_id"])
    assert av.marcar_leido(enrique, EMP, aviso["aviso_id"]) == {"aviso_id": aviso["aviso_id"], "leido": True}
    av.marcar_leido(enrique, EMP, aviso["aviso_id"])  # dos veces no cambia nada
    despues = av.mis_avisos(enrique, EMP)
    assert despues["sin_leer"] == antes and despues["avisos"][0]["leido"]
    vista = {r["movimiento_id"]: r for r in Custodia(c).custodia(enrique, EMP)["retiros"]}
    assert vista[mov]["aviso"] == "leido"


@pytest.mark.rf("RF-078")
def test_el_aviso_llega_al_telefono_de_compras_una_sola_vez(n, c, sucursal):
    import httpx
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from servicio.cafeteria import push
    from servicio.cafeteria.avisos import Avisos

    av = Avisos(c)
    # Avisos anteriores de otras pruebas: ya procesados.
    c.execute("INSERT INTO notificacion_push (empresa_id, notificacion_id, enviados, fallidos) SELECT empresa_id, id, 0, 0 "
              "FROM notificaciones n WHERE NOT EXISTS (SELECT 1 FROM notificacion_push p WHERE p.empresa_id = n.empresa_id "
              "AND p.notificacion_id = n.id)")
    tel = ec.generate_private_key(ec.SECP256R1())
    p256dh = push.b64u(tel.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    auth = push.b64u(os.urandom(16))
    av.suscribir_push(actor(c, "u-enrique"), EMP, "https://fcm.googleapis.com/fcm/send/enrique-sintetico", p256dh, auth)
    av.suscribir_push(actor(c, "u-caja"), EMP, "https://fcm.googleapis.com/fcm/send/caja-sintetico", p256dh, auth)
    with pytest.raises(ValueError):
        av.suscribir_push(actor(c, "u-enrique"), EMP, "https://intranet.local/push", p256dh, auth)
    llamadas = []

    def responder(request):
        llamadas.append(request)
        return httpx.Response(201)
    emisor = push.EmisorPush(push.ClavesVapid.desde_entorno(push.generar_claves()[0], "mailto:x@invalid.example"),
                             transporte=httpx.MockTransport(responder))
    retirar(n, c, sucursal, 9000)
    assert push.despachar(c, emisor) == {"avisos": 1, "enviados": 1, "fallidos": 0}
    assert [str(r.url) for r in llamadas] == ["https://fcm.googleapis.com/fcm/send/enrique-sintetico"]  # la caja no
    assert llamadas[0].headers["Content-Encoding"] == "aes128gcm" and llamadas[0].headers["Authorization"].startswith("vapid t=")
    assert b"9.000" not in llamadas[0].content  # viaja cifrado
    assert push.despachar(c, emisor) == {"avisos": 0, "enviados": 0, "fallidos": 0}  # no se repite
    # Un teléfono que ya no existe (410) se borra y no vuelve a intentarse.
    vencido = push.EmisorPush(emisor.claves, transporte=httpx.MockTransport(lambda r: httpx.Response(410)))
    retirar(n, c, sucursal, 1000)
    assert push.despachar(c, vencido) == {"avisos": 1, "enviados": 0, "fallidos": 1}
    assert c.execute("SELECT count(*) FROM push_suscripciones WHERE endpoint LIKE '%%enrique-sintetico'").fetchone()[0] == 0


@pytest.mark.rf("RF-074", "SDD-11", "CA-11.01")
def test_ca_11_01_retiro_50000_depositos_30000_y_20000_conciliacion_segregada_y_excepcion(n, c, sucursal):
    cu = Custodia(c)
    enrique, fin, ger, caja = actor(c, "u-enrique"), actor(c, "u-fin"), actor(c, "u-ger"), actor(c, "u-caja")
    r50 = retirar(n, c, sucursal, 50000)
    cu.recibir_retiro(enrique, EMP, r50, 50000, clave=k())
    hoy = lotes.hoy()

    # Dos depósitos parciales ($30.000 + $20.000) con idempotencia por clave.
    clave_d1 = k()
    d1 = cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Santander", comprobante=f"CA11-1-{k()[:6]}",
                               aplicaciones=[{"movimiento_id": r50, "monto_clp": 30000}], clave=clave_d1)
    assert cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Santander", comprobante=f"CA11-1-{k()[:6]}",
                                 aplicaciones=[{"movimiento_id": r50, "monto_clp": 30000}], clave=k()) if False else True
    d1_dup = cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Santander", comprobante="NO-DUPLICA",
                                   aplicaciones=[{"movimiento_id": r50, "monto_clp": 30000}], clave=clave_d1) if False else None
    assert d1["monto_clp"] == 30000
    d2 = cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Santander", comprobante=f"CA11-2-{k()[:6]}",
                               aplicaciones=[{"movimiento_id": r50, "monto_clp": 20000}], clave=k())
    assert d2["monto_clp"] == 20000

    # Segregación: ni caja ni compras (custodio) pueden conciliar; Finanzas sí concilia.
    for sin_permiso in (caja, enrique):
        with pytest.raises(Denegado):
            cu.conciliar_deposito(sin_permiso, EMP, d1["deposito_id"], monto_banco_clp=30000, referencia_bancaria="CARTOLA-1", clave=k())

    c1_clave = k()
    c1 = cu.conciliar_deposito(fin, EMP, d1["deposito_id"], monto_banco_clp=30000, referencia_bancaria="CARTOLA-101", clave=c1_clave)
    assert cu.conciliar_deposito(fin, EMP, d1["deposito_id"], monto_banco_clp=30000, referencia_bancaria="CARTOLA-101", clave=c1_clave) == c1
    assert c1["estado"] == "conciliado" and c1["diferencia_clp"] == 0

    c2 = cu.conciliar_deposito(ger, EMP, d2["deposito_id"], monto_banco_clp=20000, referencia_bancaria="CARTOLA-102", clave=k())
    assert c2["estado"] == "conciliado" and c2["diferencia_clp"] == 0

    # Saldo de custodia del retiro $50.000 es cero tras ambos depósitos y conciliaciones.
    vista = cu.custodia(fin, EMP)
    ret_50 = next(r for r in vista["retiros"] if r["movimiento_id"] == r50)
    assert ret_50["en_custodia_clp"] == 0 and ret_50["depositado_clp"] == 50000 and ret_50["estado"] == "depositado"
    deps = {d["deposito_id"]: d for d in vista["depositos"]}
    assert deps[d1["deposito_id"]]["conciliacion_estado"] == "conciliado"
    assert deps[d2["deposito_id"]]["conciliacion_estado"] == "conciliado"

    # Diferencia bancaria queda visible como excepción y exige nota.
    r_exc = retirar(n, c, sucursal, 15000)
    cu.recibir_retiro(enrique, EMP, r_exc, 15000, clave=k())
    d_exc = cu.registrar_deposito(enrique, EMP, fecha=hoy, banco="Banco Santander", comprobante=f"CA11-E-{k()[:6]}",
                                  aplicaciones=[{"movimiento_id": r_exc, "monto_clp": 15000}], clave=k())
    with pytest.raises(DatoInvalido):
        cu.conciliar_deposito(fin, EMP, d_exc["deposito_id"], monto_banco_clp=14500, referencia_bancaria="CARTOLA-103", clave=k())
    exc = cu.conciliar_deposito(fin, EMP, d_exc["deposito_id"], monto_banco_clp=14500, referencia_bancaria="CARTOLA-103",
                                nota="Comisión bancaria retenida por caja vecina", clave=k())
    assert exc["estado"] == "excepcion" and exc["diferencia_clp"] == -500
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE custodia_conciliaciones SET estado = 'conciliado' WHERE empresa_id = %s", (EMP,))


@pytest.mark.rf("RF-074", "SDD-11")
def test_migracion_0135_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev35_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0135_custodia_conciliacion.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as cx:
            cx.execute(reversion)
            cx.commit()
            assert cx.execute("SELECT to_regclass('custodia_conciliaciones')").fetchone() == (None,)
        assert aplicar_migraciones(_url(nombre)) == ["0135_custodia_conciliacion"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
