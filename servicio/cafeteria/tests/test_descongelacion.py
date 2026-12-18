"""RF-071 · SDD-08 (CA-08.01) · caducidad y descongelación por porciones sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.descongelacion import Descongelacion
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, saldo, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def des(c):  # noqa: F811
    return Descongelacion(c)


def torta(des, suc, porciones=10, *, vencimiento: date | None = None, condicion="congelado") -> str:
    """Recibe una torta (porciones) y la deja con su condición de guardado. Devuelve el id del lote."""
    prv = proveedor(des, des.c, rut_nuevo())
    linea = {"insumo_id": "torta", "recibida": porciones}
    if vencimiento:
        linea["vencimiento"] = vencimiento.isoformat()
    des.registrar_recepcion(actor(des.c, "u-bodega"), EMP, suc, prv, [linea])
    (lote,) = des.c.execute("SELECT id FROM lotes WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = 'torta' "
                            "ORDER BY creado_en DESC, id DESC LIMIT 1", (EMP, suc)).fetchone()
    des.definir_condicion(actor(des.c, "u-bodega"), EMP, lote, condicion)
    return lote


def ahora() -> datetime:
    return datetime.now(lotes.ZONA)


@pytest.mark.rf("RF-071", "SDD-08", "CA-08.01")
def test_torta_de_10_descongelar_3_conserva_7_congeladas_3_asignadas_y_no_crea_stock(des, c, sucursal):  # noqa: F811
    lote = torta(des, sucursal)
    movimientos = c.execute("SELECT count(*) FROM movimientos_kardex WHERE lote_id = %s", (lote,)).fetchone()[0]
    r = des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 3, 4)
    assert (r["porciones"], r["congeladas"], r["asignadas_aptas"], r["stock_creado"], r["modo"]) == (3, 7, 3, 0, "simulado")
    (e,) = des.estado(actor(c, "u-prod"), EMP, sucursal, "torta")
    assert (e["saldo"], e["congeladas"], e["asignadas_aptas"], e["asignadas_vencidas"], e["apto"]) == (10, 7, 3, 0, True)
    # No crea stock: el kardex y el saldo no cambian.
    assert c.execute("SELECT count(*) FROM movimientos_kardex WHERE lote_id = %s", (lote,)).fetchone()[0] == movimientos
    assert saldo(c, sucursal, "torta") == 10
    # Queda quién, cuándo, cuánto y el vencimiento efectivo; y la auditoría.
    fila = c.execute("SELECT actor, porciones, plazo_horas, vence_en - iniciada_en, modo FROM descongelaciones WHERE lote_id = %s", (lote,)).fetchone()
    assert (fila[0], fila[1], fila[2], fila[3], fila[4]) == ("u-prod", 3, 4, timedelta(hours=4), "simulado")
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'descongelar' AND entidad_id = %s", (lote,)).fetchone()[0] == 1


@pytest.mark.rf("RF-071", "SDD-08", "CA-08.01")
def test_repetir_la_transicion_con_la_misma_clave_no_duplica(des, c, sucursal):  # noqa: F811
    lote = torta(des, sucursal)
    clave = k()
    a = des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 3, 4, clave=clave)
    b = des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 3, 4, clave=clave)
    assert a == b
    assert c.execute("SELECT count(*) FROM descongelaciones WHERE lote_id = %s", (lote,)).fetchone()[0] == 1
    (e,) = des.estado(actor(c, "u-prod"), EMP, sucursal, "torta")
    assert (e["congeladas"], e["asignadas_aptas"]) == (7, 3)
    with pytest.raises(Exception):  # misma clave con otro contenido: conflicto, no un segundo efecto
        des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 5, 4, clave=clave)
    assert c.execute("SELECT count(*) FROM descongelaciones WHERE lote_id = %s", (lote,)).fetchone()[0] == 1


@pytest.mark.rf("RF-071", "SDD-08", "CA-08.01")
def test_el_vencimiento_efectivo_es_el_menor_y_bloquea_el_uso(des, c, sucursal):  # noqa: F811
    hoy = lotes.hoy()
    lote = torta(des, sucursal, vencimiento=hoy + timedelta(days=1))
    # El plazo interno (200 h) supera la fecha límite del lote: manda la fecha límite (fin de mañana, hora de Chile).
    r = des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 2, 200)
    assert datetime.fromisoformat(r["vence_en"]) <= datetime.combine(hoy + timedelta(days=2), datetime.min.time(), tzinfo=lotes.ZONA)
    # Con un plazo corto manda el plazo; pasado ese plazo la porción queda vencida y no cuenta como apta.
    r2 = des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 3, 2)
    assert datetime.fromisoformat(r2["vence_en"]) - datetime.fromisoformat(r2["iniciada_en"]) == timedelta(hours=2)
    despues = ahora() + timedelta(hours=3)
    (e,) = des.estado(actor(c, "u-prod"), EMP, sucursal, "torta", ahora=despues)
    assert (e["asignadas_aptas"], e["asignadas_vencidas"], e["congeladas"]) == (2, 3, 5)
    # Lo vencido se descarta con motivo y no vuelve a ser apto; una descongelación cerrada no cambia.
    with pytest.raises(TransicionInvalida):
        des.cerrar(actor(c, "u-prod"), EMP, r2["descongelacion_id"], "descartada", "corto")
    des.cerrar(actor(c, "u-prod"), EMP, r2["descongelacion_id"], "descartada", "pasó el plazo interno de 2 horas")
    with pytest.raises(TransicionInvalida):
        des.cerrar(actor(c, "u-prod"), EMP, r2["descongelacion_id"], "usada")
    # Un lote cuyo vencimiento ya pasó no se descongela: se mira con el reloj adelantado.
    with pytest.raises(TransicionInvalida, match="vencido"):
        des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 1, 1, ahora=ahora() + timedelta(days=3))


@pytest.mark.rf("RF-071", "SDD-08", "CA-08.01")
def test_sin_protocolo_aprobado_solo_se_simula(des, c, sucursal):  # noqa: F811
    lote = torta(des, sucursal)
    with pytest.raises(TransicionInvalida, match="protocolo"):
        des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 1, 4, modo="real")
    assert c.execute("SELECT count(*) FROM descongelaciones WHERE lote_id = %s", (lote,)).fetchone()[0] == 0
    ok = des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 1, 4, modo="real", protocolo_aprobado=True)
    assert ok["modo"] == "real"
    with pytest.raises(TransicionInvalida):  # el plazo lo indica una persona: sin plazo no hay descongelación
        des.descongelar(actor(c, "u-prod"), EMP, sucursal, lote, 1, None)


@pytest.mark.rf("RF-071", "SDD-08", "CA-08.01")
def test_bloquea_lote_no_congelado_en_cuarentena_o_con_mas_porciones_de_las_que_hay(des, c, sucursal):  # noqa: F811
    prod = actor(c, "u-prod")
    fresco = torta(des, sucursal, condicion="refrigerado")
    with pytest.raises(TransicionInvalida, match="no está congelado"):
        des.descongelar(prod, EMP, sucursal, fresco, 1, 4)
    lote = torta(des, sucursal)
    with pytest.raises(TransicionInvalida, match="solo quedan 10"):
        des.descongelar(prod, EMP, sucursal, lote, 11, 4)
    des.descongelar(prod, EMP, sucursal, lote, 8, 4)
    with pytest.raises(TransicionInvalida, match="solo quedan 2"):
        des.descongelar(prod, EMP, sucursal, lote, 3, 4)
    c.execute("INSERT INTO lote_eventos (empresa_id, lote_id, estado, motivo, actor) VALUES (%s, %s, 'cuarentena', 'revisión', 'u-admin')",
              (EMP, lote))
    with pytest.raises(TransicionInvalida, match="cuarentena"):
        des.descongelar(prod, EMP, sucursal, lote, 1, 4)
    for malo in (0, -1, True, 2.5, "3"):
        with pytest.raises(TransicionInvalida):
            des.descongelar(prod, EMP, sucursal, lote, malo, 4)


@pytest.mark.rf("RF-071", "SDD-08", "CA-08.01")
def test_propone_descongelar_segun_demanda_y_fefo_y_exige_aprobacion(des, c, sucursal):  # noqa: F811
    hoy = lotes.hoy()
    tarde = torta(des, sucursal, vencimiento=hoy + timedelta(days=30))
    pronto = torta(des, sucursal, porciones=4, vencimiento=hoy + timedelta(days=5))
    vencido = torta(des, sucursal, porciones=9, vencimiento=hoy - timedelta(days=1))
    p = des.proponer(actor(c, "u-prod"), EMP, sucursal, "torta", 6)
    # Primero lo que vence primero entre lo apto; el lote vencido no se ofrece.
    assert p["propuestas"] == [{"lote_id": pronto, "porciones": 4}, {"lote_id": tarde, "porciones": 2}]
    assert (p["sin_cubrir"], p["requiere_aprobacion"]) == (0, True)
    assert vencido not in [x["lote_id"] for x in p["propuestas"]]
    # Lo ya descongelado y apto cuenta como cubierto: no se propone de más.
    des.descongelar(actor(c, "u-prod"), EMP, sucursal, pronto, 4, 8)
    p2 = des.proponer(actor(c, "u-prod"), EMP, sucursal, "torta", 6)
    assert (p2["listas_aptas"], p2["propuestas"]) == (4, [{"lote_id": tarde, "porciones": 2}])
    # Una propuesta no cambia nada: solo descongelar (con permiso) lo hace.
    assert c.execute("SELECT count(*) FROM descongelaciones WHERE lote_id = %s", (tarde,)).fetchone()[0] == 0
    assert des.proponer(actor(c, "u-prod"), EMP, sucursal, "torta", 100)["sin_cubrir"] == 100 - 4 - 10 - 0


@pytest.mark.rf("RF-071", "RF-060", "SDD-08")
def test_permisos_y_aislamiento(des, c, sucursal):  # noqa: F811
    lote = torta(des, sucursal)
    for uid in ("u-caja", "u-fin", "u-ger"):
        with pytest.raises(Denegado):
            des.descongelar(actor(c, uid), EMP, sucursal, lote, 1, 4)
    for uid in ("u-bodega", "u-admin"):
        des.descongelar(actor(c, uid), EMP, sucursal, lote, 1, 4)
    # El lote de otra sucursal responde como si no existiera; sin membresía tampoco se ve.
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)",
              (EMP, otra, otra))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-prod', %s, %s, 'produccion')", (EMP, otra))
    with pytest.raises(NoEncontrado):
        des.descongelar(actor(c, "u-prod"), EMP, otra, lote, 1, 4)
    with pytest.raises(Denegado):
        des.definir_condicion(actor(c, "u-caja"), EMP, lote, "ambiente")
    with pytest.raises(TransicionInvalida):
        des.definir_condicion(actor(c, "u-bodega"), EMP, lote, "hirviendo")


def test_migracion_0126_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    if not URL_SERVIDOR:
        pytest.skip("define DATABASE_URL_TEST (servidor PostgreSQL)")
    nombre = f"fadwa_rev26_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0126_descongelacion.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'descongelaciones'").fetchone() == (0,)
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'lote_condiciones'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0126_descongelacion"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
