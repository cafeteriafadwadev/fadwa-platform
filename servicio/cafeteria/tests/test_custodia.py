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
    # D-12: el aviso por WhatsApp queda registrado (pendiente de envío) y la tarea aparece por recoger.
    avisos = c.execute("SELECT parametros, destinatario_rol, texto FROM notificaciones WHERE empresa_id = %s AND referencia IN (%s, %s)",
                       (EMP, r1, r2)).fetchall()
    assert len(avisos) == 2 and {a[1] for a in avisos} == {"compras"}
    assert sorted(a[0][1] for a in avisos) == ["$20.000", "$30.000"]
    assert "$30.000" in next(a[2] for a in avisos if "30.000" in a[2])
    vista = {r["movimiento_id"]: r for r in cu.custodia(enrique, EMP)["retiros"]}
    assert vista[r1]["estado"] == "por_recoger" and vista[r1]["aviso_whatsapp"] == "pendiente"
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
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0113_cafeteria_custodia_depositos.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('custodia_depositos'), to_regclass('notificaciones')").fetchone() == (None, None)
        assert aplicar_migraciones(_url(nombre)) == ["0113_cafeteria_custodia_depositos"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


# ------------------------------------------------------------------ envío por WhatsApp Business Platform (sin red)
def _cliente(respuestas, llamadas):
    import httpx
    from servicio.cafeteria.avisos_whatsapp import ClienteWhatsApp, ConfigWhatsApp

    def responder(request):
        llamadas.append(request)
        return respuestas.pop(0)
    config = ConfigWhatsApp("token-sintetico", "1234567890", "retiro_efectivo", "es", {"compras": "56900000000"})
    return ClienteWhatsApp(config, transporte=httpx.MockTransport(responder))


@pytest.mark.rf("RF-078")
def test_despachador_envia_una_vez_reintenta_fallas_y_no_guarda_telefonos(n, c, sucursal):
    import json
    import httpx
    from servicio.cafeteria import avisos_whatsapp as wa

    cu = Custodia(c)
    # Avisos de otras pruebas: los marcamos enviados para aislar este caso.
    for (nid,) in c.execute("SELECT id FROM notificaciones WHERE empresa_id = %s", (EMP,)).fetchall():
        c.execute("INSERT INTO notificacion_envios (empresa_id, notificacion_id, intento, estado, mensaje_id) "
                  "SELECT %s, %s, 99, 'enviado', 'previo' WHERE NOT EXISTS (SELECT 1 FROM notificacion_envios "
                  "WHERE empresa_id = %s AND notificacion_id = %s AND estado = 'enviado')", (EMP, nid, EMP, nid))
    r1 = retirar(n, c, sucursal, 15000, receptor="Enrique")
    llamadas = []
    caido = _cliente([httpx.Response(500, json={"error": {"message": "temporal"}})], llamadas)
    assert wa.despachar(c, caido) == {"enviados": 0, "fallidos": 1, "sin_destino": 0}
    vista = {r["movimiento_id"]: r for r in cu.custodia(actor(c, "u-enrique"), EMP)["retiros"]}
    assert vista[r1]["aviso_whatsapp"] == "fallido"
    ok = _cliente([httpx.Response(200, json={"messages": [{"id": "wamid.SINTETICO"}]})], llamadas)
    assert wa.despachar(c, ok) == {"enviados": 1, "fallidos": 0, "sin_destino": 0}
    assert wa.despachar(c, ok) == {"enviados": 0, "fallidos": 0, "sin_destino": 0}  # no se reenvía
    cuerpo = json.loads(llamadas[-1].content)
    assert llamadas[-1].url.path == "/v21.0/1234567890/messages"
    assert llamadas[-1].headers["Authorization"] == "Bearer token-sintetico"
    assert cuerpo["to"] == "56900000000" and cuerpo["template"]["name"] == "retiro_efectivo"
    assert [p["text"] for p in cuerpo["template"]["components"][0]["parameters"]] == [sucursal, "$15.000", "Enrique"]
    vista = {r["movimiento_id"]: r for r in cu.custodia(actor(c, "u-enrique"), EMP)["retiros"]}
    assert vista[r1]["aviso_whatsapp"] == "enviado"
    # El teléfono no queda en la base.
    assert c.execute("SELECT count(*) FROM notificaciones WHERE texto LIKE '%%56900000000%%' OR parametros::text LIKE '%%56900000000%%'"
                     ).fetchone()[0] == 0
    # Tras MAX_INTENTOS fallidos el aviso deja de intentarse.
    r2 = retirar(n, c, sucursal, 5000)
    for _ in range(wa.MAX_INTENTOS + 2):
        wa.despachar(c, _cliente([httpx.Response(400, json={"error": {"message": "plantilla no aprobada"}})], []))
    (intentos,) = c.execute("SELECT count(*) FROM notificacion_envios e JOIN notificaciones n ON n.empresa_id = e.empresa_id "
                            "AND n.id = e.notificacion_id WHERE n.referencia = %s", (r2,)).fetchone()
    assert intentos == wa.MAX_INTENTOS


def test_configuracion_de_whatsapp_incompleta_deja_el_canal_apagado():
    from types import SimpleNamespace
    from servicio.cafeteria.avisos_whatsapp import ConfigWhatsApp, normalizar_telefono

    assert normalizar_telefono("+56 9 0000 0000") == "56900000000"
    assert normalizar_telefono("abc") is None and normalizar_telefono(None) is None
    base = dict(whatsapp_access_token="t", whatsapp_phone_number_id="1", aviso_whatsapp_plantilla_retiro="retiro_efectivo",
                aviso_whatsapp_destino_compras="+56900000000", aviso_whatsapp_idioma="es")
    assert ConfigWhatsApp.desde(SimpleNamespace(**base)).destinos == {"compras": "56900000000"}
    for falta in ("whatsapp_access_token", "whatsapp_phone_number_id", "aviso_whatsapp_plantilla_retiro", "aviso_whatsapp_destino_compras"):
        assert ConfigWhatsApp.desde(SimpleNamespace(**{**base, falta: None})) is None
    assert ConfigWhatsApp.desde(None) is None
