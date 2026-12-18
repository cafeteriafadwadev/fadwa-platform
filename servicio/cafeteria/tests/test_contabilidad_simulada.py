"""RF-044 · SDD-16 (CA-16.01) · exportación contable SIMULADA a Nubox sobre PostgreSQL. Datos sintéticos. VT-04 sin definir.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime

import psycopg
import pytest

from servicio.cafeteria.abastecimiento import Abastecimiento
from servicio.cafeteria.contabilidad_simulada import ContabilidadSimulada
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def cont(c):  # noqa: F811
    return ContabilidadSimulada(c)


def venta(c, suc, total, dia, mes="02"):  # noqa: F811
    cuenta = f"CTA-{uuid.uuid4().hex}"
    c.execute("INSERT INTO cuentas (empresa_id, sucursal_id, id, modalidad, estado, total_clp, pagado_clp, abierta_por, liquidada_en) "
              "VALUES (%s, %s, %s, 'ordinaria', 'liquidada', %s, %s, 'u-caja', %s)",
              (EMP, suc, cuenta, total, total, f"2026-{mes}-{dia:02d} 12:00:00-03"))
    return cuenta


def pago(c, prv, monto, fecha):  # noqa: F811
    pid = f"PGP-{uuid.uuid4().hex}"
    c.execute("INSERT INTO pagos_proveedor (empresa_id, id, proveedor_id, fecha, medio, comprobante, monto_clp, actor) "
              "VALUES (%s, %s, %s, %s, 'transferencia', %s, %s, 'u-fin')", (EMP, pid, prv, fecha, f"T-{k()[:8]}", monto))
    return pid


def factura(c, prv, total, fecha):  # noqa: F811
    fid = f"FAC-{uuid.uuid4().hex}"
    c.execute("INSERT INTO facturas_compra (empresa_id, id, proveedor_id, tipo_dte, folio, fecha_emision, monto_total_clp, origen, actor) "
              "VALUES (%s, %s, %s, 33, %s, %s, %s, 'manual', 'u-fin')", (EMP, fid, prv, k()[:10], fecha, total))
    return fid


def sembrar(c, cont, suc, mes="02"):  # noqa: F811
    prv = proveedor(Abastecimiento(c), c, rut_nuevo())
    ids = {"v1": venta(c, suc, 10000, 5, mes), "v2": venta(c, suc, 4500, 20, mes),
           "p1": pago(c, prv, 3000, date(2026, int(mes), 15)), "f1": factura(c, prv, 11900, date(2026, int(mes), 10))}
    return prv, ids


@pytest.mark.rf("RF-044", "SDD-16", "CA-16.01")
def test_exportar_dos_veces_el_mismo_periodo_no_duplica_y_concilia_aceptados_y_rechazados(cont, c, sucursal):  # noqa: F811
    _, ids = sembrar(c, cont, sucursal)
    fin = actor(c, "u-fin")
    uno = cont.exportar(fin, EMP, "2026-02")
    assert (uno["repetido"], uno["nuevos"], uno["lineas"], uno["total_clp"], uno["estado"], uno["simulado"]) == (False, 4, 4, 29400, "generado", True)
    # Segunda exportación del mismo período: devuelve el mismo lote y no crea nada.
    dos = cont.exportar(fin, EMP, "2026-02")
    assert (dos["repetido"], dos["nuevos"], dos["lote_id"]) == (True, 0, uno["lote_id"])
    assert c.execute("SELECT count(*) FROM exportaciones_contables WHERE empresa_id = %s AND periodo = '2026-02'", (EMP,)).fetchone()[0] == 1
    assert c.execute("SELECT count(*) FROM exportacion_items WHERE empresa_id = %s AND activo", (EMP,)).fetchone()[0] >= 4
    # Manifiesto: cada movimiento una vez, debe = haber y huella reproducible.
    m = cont.manifiesto(fin, EMP, uno["lote_id"])
    assert m["debe_clp"] == m["haber_clp"] == 29400 and {i["origen_id"] for i in m["items"]} == set(ids.values())
    assert len(m["huella"]) == 64 and m["plan_de_cuentas"].startswith("simulado")
    # Un movimiento nuevo del mismo período va en un lote nuevo, sin repetir lo ya exportado.
    nueva = venta(c, sucursal, 2000, 25)
    tres = cont.exportar(fin, EMP, "2026-02")
    assert (tres["repetido"], tres["nuevos"], tres["total_clp"]) == (False, 1, 2000) and tres["lote_id"] != uno["lote_id"]
    assert cont.manifiesto(fin, EMP, tres["lote_id"])["items"][0]["origen_id"] == nueva
    # Envío simulado: la factura se rechaza; aceptado + rechazado = total del lote y lo rechazado vuelve a la cola.
    env = cont.enviar(fin, EMP, uno["lote_id"], rechazar=[ids["f1"]])
    assert (env["estado"], env["aceptado_clp"], env["rechazado_clp"], env["total_clp"]) == ("conciliado_con_rechazos", 17500, 11900, 29400)
    assert env["aceptado_clp"] + env["rechazado_clp"] == env["total_clp"] and env["repetido"] is False
    assert cont.enviar(fin, EMP, uno["lote_id"])["repetido"] is True       # repetir el envío no cambia nada
    rechazado = [i for i in cont.manifiesto(fin, EMP, uno["lote_id"])["items"] if i["estado"] == "rechazado"]
    assert [(i["origen_id"], i["motivo"]) for i in rechazado] == [(ids["f1"], "rechazado por la simulación")]
    cuatro = cont.exportar(fin, EMP, "2026-02")
    assert (cuatro["nuevos"], cuatro["total_clp"]) == (1, 11900)            # solo la factura rechazada vuelve a salir
    # Ningún movimiento queda en dos lotes originales activos.
    assert c.execute("SELECT count(*) FROM (SELECT origen, origen_id FROM exportacion_items WHERE empresa_id = %s AND sentido = 'original' "
                     "AND activo GROUP BY 1, 2 HAVING count(*) > 1) d", (EMP,)).fetchone()[0] == 0
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion IN ('exportar_contabilidad', 'enviar_exportacion_contable')").fetchone()[0] >= 4


@pytest.mark.rf("RF-044", "SDD-16", "CA-16.01")
def test_reverso_por_contra_asiento_conserva_todo_y_permite_exportar_de_nuevo(cont, c, sucursal):  # noqa: F811
    sembrar(c, cont, sucursal, mes="03")
    fin = actor(c, "u-fin")
    lote = cont.exportar(fin, EMP, "2026-03")["lote_id"]
    cont.enviar(fin, EMP, lote)
    with pytest.raises(TransicionInvalida):
        cont.revertir(fin, EMP, lote, "corto")
    r = cont.revertir(fin, EMP, lote, "se exportó con el plan de cuentas equivocado")
    rev = cont.manifiesto(fin, EMP, r["reverso"]["lote_id"])
    orig = cont.manifiesto(fin, EMP, lote)
    assert (rev["tipo"], rev["reversa_de"], rev["total_clp"]) == ("reverso", lote, 29400) and orig["estado"] == "revertido"
    por_origen = {i["origen_id"]: i for i in orig["items"]}
    for i in rev["items"]:   # debe y haber invertidos
        o = por_origen[i["origen_id"]]
        assert (i["cuenta_debe"], i["cuenta_haber"], i["monto_clp"]) == (o["cuenta_haber"], o["cuenta_debe"], o["monto_clp"])
    with pytest.raises(TransicionInvalida):
        cont.revertir(fin, EMP, lote, "se exportó con el plan de cuentas equivocado")
    with pytest.raises(TransicionInvalida):
        cont.revertir(fin, EMP, r["reverso"]["lote_id"], "un reverso no se revierte nunca")
    nuevo = cont.exportar(fin, EMP, "2026-03")    # los movimientos pueden exportarse otra vez
    assert (nuevo["repetido"], nuevo["nuevos"], nuevo["total_clp"]) == (False, 4, 29400)
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'revertir_exportacion_contable' AND entidad_id = %s", (lote,)).fetchone()[0] == 1


@pytest.mark.rf("RF-044", "SDD-16", "RF-060")
def test_permisos_ambito_y_aislamiento_entre_sociedades(cont, c, sucursal):  # noqa: F811
    sembrar(c, cont, sucursal, mes="04")
    lote = cont.exportar(actor(c, "u-fin"), EMP, "2026-04")["lote_id"]
    for uid in ("u-caja", "u-bodega", "u-prod", "u-admin", "u-compras"):     # sin permiso (o con ámbito de sucursal)
        with pytest.raises((Denegado, NoEncontrado)):
            cont.exportar(actor(c, uid), EMP, "2026-04")
        with pytest.raises((Denegado, NoEncontrado)):
            cont.manifiesto(actor(c, uid), EMP, lote)
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-aud', %s, 'Auditoría', 'caja', 'x') ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-aud', %s, NULL, 'auditoria') ON CONFLICT DO NOTHING", (EMP,))
    aud = actor(c, "u-aud")
    assert cont.manifiesto(aud, EMP, lote)["lote_id"] == lote and cont.listar(aud, EMP, "2026-04")
    with pytest.raises(Denegado):
        cont.exportar(aud, EMP, "2026-04")
    with pytest.raises(Denegado):
        cont.enviar(aud, EMP, lote)
    assert cont.exportar(actor(c, "u-ger"), EMP, "2026-04")["repetido"] is True    # gerencia también puede
    # Otra sociedad no ve ni toca el lote.
    c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES ('EMP-OTRA-CONT', '76000099-9', 'Otra SpA') ON CONFLICT DO NOTHING")
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-fin-otra', 'EMP-OTRA-CONT', 'Fin otra', 'caja', 'x') ON CONFLICT DO NOTHING")
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-fin-otra', 'EMP-OTRA-CONT', NULL, 'finanzas') ON CONFLICT DO NOTHING")
    ajena = actor(c, "u-fin-otra")
    with pytest.raises(NoEncontrado):
        cont.manifiesto(ajena, "EMP-OTRA-CONT", lote)
    with pytest.raises(NoEncontrado):
        cont.enviar(ajena, "EMP-OTRA-CONT", lote)
    assert cont.listar(ajena, "EMP-OTRA-CONT") == []
    with pytest.raises(NoEncontrado):
        cont.manifiesto(actor(c, "u-fin"), EMP, "EXC-inexistente")
    with pytest.raises(NoEncontrado):
        cont.manifiesto(ajena, EMP, lote)       # tampoco pidiéndolo con el ámbito de la otra


@pytest.mark.rf("RF-044", "SDD-16")
def test_el_modo_real_esta_bloqueado_y_los_datos_invalidos_se_rechazan(cont, c, sucursal, monkeypatch):  # noqa: F811
    sembrar(c, cont, sucursal, mes="05")
    fin = actor(c, "u-fin")
    with pytest.raises(TransicionInvalida, match="VT-04"):
        cont.exportar(fin, EMP, "2026-05", modo="real")
    monkeypatch.setenv("NUBOX_INTEGRACION_APROBADA", "1")
    with pytest.raises(TransicionInvalida, match="no está implementada"):
        cont.exportar(fin, EMP, "2026-05", modo="real")
    assert c.execute("SELECT count(*) FROM exportaciones_contables WHERE periodo = '2026-05'").fetchone()[0] == 0
    for malo in ("2026-13", "2026-1", "26-05", "x", "", "2026/05"):
        with pytest.raises(TransicionInvalida):
            cont.exportar(fin, EMP, malo)
    with pytest.raises(TransicionInvalida, match="no tiene movimientos"):
        cont.exportar(fin, EMP, "2020-01")
    lote = cont.exportar(fin, EMP, "2026-05")["lote_id"]
    with pytest.raises(TransicionInvalida, match="no están en el lote"):
        cont.enviar(fin, EMP, lote, rechazar=["CTA-no-existe"])
    assert cont.manifiesto(fin, EMP, lote)["estado"] == "generado"
    # Idempotencia por clave: el mismo comando con la misma clave devuelve lo mismo.
    clave = k()
    a, b = cont.exportar(fin, EMP, "2026-05", clave=clave), cont.exportar(fin, EMP, "2026-05", clave=clave)
    assert a == b
    auditoria = json.dumps(c.execute("SELECT datos FROM auditoria_operaciones WHERE accion = 'exportar_contabilidad'").fetchall(), default=str)
    assert "simulado" in auditoria


def test_migracion_0141_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev41_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0141_contabilidad_personal.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name IN ('exportaciones_contables', "
                                    "'exportacion_items', 'personal_turnos', 'remuneraciones_simuladas', 'planillas_previred_simuladas')").fetchone() == (0,)
            assert conexion.execute("SELECT count(*) FROM pg_proc WHERE proname = 'personal_no_borrar'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0141_contabilidad_personal"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
