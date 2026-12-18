"""RF-063 · SDD-19 (CA-19.08) · operabilidad: fallo de integración simulado, alerta con ámbito y operación, recuperación sin fuga.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import json
import logging
import uuid

import psycopg
import pytest

from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, sucursal, url)
from servicio.core import operabilidad
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

SECRETO = "token=SECRETO-9f3a"
PII = "cliente.privado@correo.cl"


def evento(c, sucursal_id, tipo="PedidoEnviado", **carga) -> str:
    agregado = f"AGR-{uuid.uuid4().hex}"
    c.execute("INSERT INTO outbox_eventos (empresa_id, tipo, agregado_id, correlacion, carga) VALUES (%s, %s, %s, %s, %s)",
              (EMP, tipo, agregado, f"corr-{agregado[-8:]}", json.dumps({"sucursal_id": sucursal_id, "email": PII, **carga})))
    return agregado


def roto(_evento):
    raise ConnectionError(f"el proveedor respondió 503 con {SECRETO} para {PII}")


@pytest.mark.rf("RF-063", "SDD-19", "CA-19.08")
def test_fallo_simulado_alerta_ambito_y_operacion_y_se_recupera_sin_fuga(c, sucursal, caplog):  # noqa: F811
    consumidor = f"proveedor-{k()[:6]}"
    malo, bueno = evento(c, sucursal), evento(c, sucursal, tipo="CuentaCerrada")
    vistos = []

    def manejar(e):
        if e["agregado_id"] == malo:
            roto(e)
        vistos.append(e["agregado_id"])

    caplog.set_level(logging.DEBUG)
    # Un evento roto no detiene a los demás, y se reintenta en cada pasada hasta el umbral.
    r1 = operabilidad.procesar_con_alertas(c, consumidor, manejar)
    assert (r1["procesados"], r1["fallidos"], r1["en_revision"]) == (1, 1, 0) and vistos == [bueno]
    assert c.execute("SELECT count(*) FROM notificaciones WHERE referencia LIKE %s", (f"fallo:{consumidor}:%",)).fetchone()[0] == 0
    operabilidad.procesar_con_alertas(c, consumidor, manejar)
    r3 = operabilidad.procesar_con_alertas(c, consumidor, manejar)
    assert (r3["fallidos"], r3["en_revision"]) == (1, 1)
    fila = c.execute("SELECT empresa_id, sucursal_id, operacion, referencia, intentos, error_clase, estado FROM fallos_integracion "
                     "WHERE consumidor = %s", (consumidor,)).fetchone()
    assert fila == (EMP, sucursal, "PedidoEnviado", malo, 3, "ConnectionError", "en_revision")
    assert c.execute("SELECT estado FROM outbox_eventos WHERE agregado_id = %s", (malo,)).fetchone()[0] == "en_revision"
    # La alerta identifica ámbito y operación y llega a administración y gerencia.
    avisos = c.execute("SELECT destinatario_rol, sucursal_id, titulo, texto FROM notificaciones WHERE referencia LIKE %s "
                       "ORDER BY destinatario_rol", (f"fallo:{consumidor}:%",)).fetchall()
    assert [a[0] for a in avisos] == ["administracion", "gerencia"]
    for _, suc, titulo, texto in avisos:
        assert suc == sucursal and "PedidoEnviado" in titulo and malo in texto and sucursal in texto and EMP in texto
    # Sin fuga: ni el mensaje del error ni los datos de la carga llegan al registro, a los avisos, a la auditoría ni al log.
    todo = json.dumps([c.execute("SELECT * FROM fallos_integracion").fetchall(), c.execute("SELECT * FROM notificaciones").fetchall(),
                       c.execute("SELECT * FROM auditoria_operaciones").fetchall()], default=str)
    todo += "\n".join(r.getMessage() + str(getattr(r, "__dict__", {})) for r in caplog.records if r.name.startswith("servicio.operabilidad"))
    assert SECRETO not in todo and PII not in todo and "respondió" not in todo  # frase propia del mensaje de error
    assert any(r.name == "servicio.operabilidad" and getattr(r, "operacion", None) == "PedidoEnviado" for r in caplog.records)
    # Lo que está en revisión no se reintenta solo.
    assert operabilidad.procesar_con_alertas(c, consumidor, manejar) == {"procesados": 0, "fallidos": 0, "en_revision": 0, "recuperados": 0}
    # Ver y reintentar exigen permiso y ámbito.
    (visto,) = operabilidad.listar(c, actor(c, "u-admin"), EMP, sucursal)
    assert (visto["operacion"], visto["referencia"], visto["estado"]) == ("PedidoEnviado", malo, "en_revision") and "carga" not in visto
    assert operabilidad.listar(c, actor(c, "u-ger"), EMP, sucursal) and operabilidad.listar(c, actor(c, "u-ger"), EMP)
    for uid in ("u-caja", "u-bodega", "u-fin"):
        with pytest.raises(Denegado):
            operabilidad.listar(c, actor(c, uid), EMP, sucursal)
    with pytest.raises(Denegado):
        operabilidad.reintentar(c, actor(c, "u-caja"), EMP, visto["fallo_id"])
    with pytest.raises(NoEncontrado):
        operabilidad.reintentar(c, actor(c, "u-admin"), EMP, 10**9)
    # Recuperación: el administrador reintenta, el consumidor ya funciona y el fallo queda recuperado; no se repite el efecto.
    operabilidad.reintentar(c, actor(c, "u-admin"), EMP, visto["fallo_id"])
    with pytest.raises(TransicionInvalida):
        operabilidad.reintentar(c, actor(c, "u-admin"), EMP, visto["fallo_id"])
    recuperado = operabilidad.procesar_con_alertas(c, consumidor, lambda e: vistos.append(e["agregado_id"]))
    assert (recuperado["procesados"], recuperado["recuperados"], recuperado["fallidos"]) == (1, 1, 0)
    assert vistos.count(malo) == 1 and vistos.count(bueno) == 1
    assert c.execute("SELECT estado, recuperado_en IS NOT NULL FROM fallos_integracion WHERE consumidor = %s", (consumidor,)).fetchone() == ("recuperado", True)
    assert c.execute("SELECT estado FROM outbox_eventos WHERE agregado_id = %s", (malo,)).fetchone()[0] == "publicado"
    assert operabilidad.listar(c, actor(c, "u-admin"), EMP, sucursal) == []
    assert len(operabilidad.listar(c, actor(c, "u-admin"), EMP, sucursal, solo_abiertos=False)) == 1
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'reintentar_integracion'").fetchone()[0] == 1
    todo = json.dumps(c.execute("SELECT * FROM auditoria_operaciones WHERE accion = 'reintentar_integracion'").fetchall(), default=str)
    assert SECRETO not in todo and PII not in todo


@pytest.mark.rf("RF-063", "RF-002", "CA-19.08")
def test_el_fallo_de_una_sucursal_no_se_ve_desde_otra(c, sucursal):  # noqa: F811
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-adm-otra', %s, 'Admin otra', 'caja', 'x') "
              "ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-adm-otra', %s, %s, 'administracion')", (EMP, otra))
    consumidor = f"c-{k()[:6]}"
    evento(c, sucursal)
    for _ in range(3):
        operabilidad.procesar_con_alertas(c, consumidor, roto)
    ajeno = actor(c, "u-adm-otra")
    assert [f for f in operabilidad.listar(c, ajeno, EMP, otra) if f["consumidor"] == consumidor] == []
    with pytest.raises(NoEncontrado):
        operabilidad.listar(c, ajeno, EMP, sucursal)
    (fallo,) = [f for f in operabilidad.listar(c, actor(c, "u-admin"), EMP, sucursal) if f["consumidor"] == consumidor]
    with pytest.raises(NoEncontrado):
        operabilidad.reintentar(c, ajeno, EMP, fallo["fallo_id"])


def test_migracion_0127_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev27_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0127_fallos_integracion.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'fallos_integracion'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0127_fallos_integracion"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
