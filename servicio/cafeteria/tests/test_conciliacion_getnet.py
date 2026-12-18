"""RF-041 · SDD-02 (CP-02.02, CP-02.03) y SDD-11 · conciliación Getnet SIMULADA sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from datetime import timedelta

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.conciliacion_getnet import ConciliacionGetnet
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_caja import (  # noqa: F401 - fixtures compartidas
    EMP, EMP2, URL_SERVIDOR, _url, actor, c, cobrar, cuenta_con, k, n, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def g(c):  # noqa: F811
    return ConciliacionGetnet(c)


def pagar(n, c, suc, producto, monto, ref, estado="confirmado", mesa="M1"):  # noqa: F811
    cuenta = cuenta_con(n, c, suc, [{"producto_id": producto, "cantidad": 1}], mesa=mesa)
    n.registrar_pago(actor(c, "u-caja"), EMP, cuenta, "tarjeta", monto, ref, estado, clave=k())
    return cuenta


def lote(*lineas, fecha=None):
    return {"fecha_liquidacion": (fecha or lotes.hoy()).isoformat(), "lineas": list(lineas)}


def linea(ref, monto, tipo="venta", estado="aprobada", comision=0):
    return {"referencia": ref, "tipo": tipo, "monto_clp": monto, "comision_clp": comision, "estado": estado}


def resultado(g, ref, tipo="venta"):
    return g.c.execute("SELECT resultado, diferencia_clp, decision FROM getnet_transacciones WHERE empresa_id = %s AND referencia = %s AND tipo = %s",
                       (EMP, ref, tipo)).fetchone()


@pytest.mark.rf("RF-041", "SDD-02", "CP-02.02")
def test_lote_simulado_concilia_marca_diferencias_y_es_idempotente(g, n, c, sucursal):  # noqa: F811
    r1, r2, r3, r4, r5 = (f"GN-{k()[:10]}" for _ in range(5))
    pagar(n, c, sucursal, "cafe", 4000, r1)                       # coincide
    pagar(n, c, sucursal, "sandwich", 6000, r2, mesa="M2")        # Getnet dirá 5.000
    fin = actor(c, "u-fin")
    entrada = lote(linea(r1, 4000, comision=80), linea(r2, 5000, comision=100), linea(r4, 3000), linea(r5, 2000, estado="incierta"))
    res = g.importar(fin, EMP, sucursal, entrada, clave=k())
    assert res["simulado"] is True and res["origen"] == "simulado" and res["repetido"] is False
    assert (res["lineas"], res["bruto_clp"], res["comision_clp"], res["neto_clp"]) == (4, 14000, 180, 13820)
    assert res["resultados"] == {"conciliada": 1, "monto_distinto": 1, "sin_pago": 1, "incierta": 1}
    assert resultado(g, r1) == ("conciliada", 0, None)
    assert resultado(g, r2) == ("monto_distinto", -1000, None)        # Getnet liquidó 1.000 menos que el sistema
    assert resultado(g, r4) == ("sin_pago", 3000, None)
    assert resultado(g, r5)[0] == "incierta"
    # Repetir el mismo contenido no importa nada de nuevo (huella del lote).
    again = g.importar(fin, EMP, sucursal, entrada, clave=k())
    assert again["repetido"] is True and again["lote_id"] == res["lote_id"]
    assert c.execute("SELECT count(*) FROM getnet_lotes WHERE empresa_id = %s AND sucursal_id = %s", (EMP, sucursal)).fetchone()[0] == 1
    # Las diferencias quedan visibles hasta una decisión humana, y quien importó no decide.
    pend = {t["referencia"] for t in g.estado(fin, EMP, sucursal)["transacciones"]}
    assert pend == {r2, r4, r5}
    with pytest.raises(Denegado):
        g.decidir(fin, EMP, r2, "venta", "aceptar_diferencia", "diferencia de comisión confirmada con Getnet")
    adm = actor(c, "u-admin")
    for malo in ("", "corto"):
        with pytest.raises(TransicionInvalida):
            g.decidir(adm, EMP, r2, "venta", "aceptar_diferencia", malo)
    with pytest.raises(TransicionInvalida):
        g.decidir(adm, EMP, r1, "venta", "rechazar", "esta ya está conciliada, no hay diferencia")
    with pytest.raises(TransicionInvalida):
        g.decidir(adm, EMP, r5, "venta", "rechazar", "una confirmación incierta aún no es diferencia")
    with pytest.raises(Denegado):
        g.decidir(actor(c, "u-caja"), EMP, r2, "venta", "aceptar_diferencia", "caja no decide las diferencias")
    out = g.decidir(adm, EMP, r2, "venta", "aceptar_diferencia", "Getnet descontó 1.000 por ajuste de comisión confirmado")
    assert out["diferencia_clp"] == -1000
    with pytest.raises(TransicionInvalida):
        g.decidir(adm, EMP, r2, "venta", "rechazar", "segunda decisión sobre la misma diferencia")
    assert {t["referencia"] for t in g.estado(fin, EMP, sucursal)["transacciones"]} == {r4, r5}
    with pytest.raises(psycopg.errors.InsufficientPrivilege):    # decisiones y lotes son de solo inserción
        c.execute("UPDATE getnet_decisiones SET motivo = 'cambiado a escondidas' WHERE referencia = %s", (r2,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM getnet_lotes WHERE empresa_id = %s", (EMP,))
    auditoria = c.execute("SELECT accion FROM auditoria_operaciones WHERE sucursal_id = %s AND accion LIKE %s ORDER BY id",
                          (sucursal, "%getnet%")).fetchall()
    assert [a[0] for a in auditoria] == ["importar_liquidacion_getnet", "decidir_conciliacion_getnet"]


@pytest.mark.rf("RF-041", "SDD-02", "CP-02.02")
def test_confirmacion_incierta_queda_pendiente_y_no_duplica_el_efecto(g, n, c, sucursal):  # noqa: F811
    ref = f"GN-{k()[:10]}"
    cuenta = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}])
    n.registrar_pago(actor(c, "u-caja"), EMP, cuenta, "tarjeta", 4000, ref, "pendiente", clave=k())   # respuesta incierta
    fin, adm = actor(c, "u-fin"), actor(c, "u-admin")
    g.importar(fin, EMP, sucursal, lote(linea(ref, 4000, estado="incierta")), clave=k())
    assert resultado(g, ref)[0] == "incierta"
    saldo = n.ver_cuenta(actor(c, "u-caja"), EMP, cuenta)["saldo_clp"]
    assert saldo == 4000                                                # lo incierto no cambia el saldo
    # Getnet confirma en otra liquidación: queda pendiente de aplicar, nada se aplica solo.
    g.importar(fin, EMP, sucursal, lote(linea(ref, 4000), fecha=lotes.hoy() + timedelta(days=1)), clave=k())
    assert resultado(g, ref)[0] == "pago_pendiente" and n.ver_cuenta(actor(c, "u-caja"), EMP, cuenta)["saldo_clp"] == 4000
    with pytest.raises(Denegado):
        g.confirmar_pago_pendiente(actor(c, "u-caja"), EMP, ref)
    a = g.confirmar_pago_pendiente(adm, EMP, ref)
    b = g.confirmar_pago_pendiente(adm, EMP, ref)                       # repetir el aviso confirmado no aplica dos veces
    assert (a["aplicado"], b["aplicado"], b["resultado"]) == (True, False, "conciliada")
    assert n.ver_cuenta(actor(c, "u-caja"), EMP, cuenta)["saldo_clp"] == 0
    assert c.execute("SELECT count(*), count(*) FILTER (WHERE estado = 'confirmado') FROM pagos WHERE empresa_id = %s AND referencia_externa = %s",
                     (EMP, ref)).fetchone() == (1, 1)
    # Una incierta repetida o una aprobada ya recibida no cambian nada ni se duplican.
    g.importar(fin, EMP, sucursal, lote(linea(ref, 4000, estado="incierta"), fecha=lotes.hoy() + timedelta(days=2)), clave=k())
    assert resultado(g, ref)[0] == "conciliada"
    assert c.execute("SELECT count(*) FROM getnet_transacciones WHERE empresa_id = %s AND referencia = %s", (EMP, ref)).fetchone()[0] == 1


@pytest.mark.rf("RF-041", "SDD-02")
def test_reversas_conciliadas_y_reversa_sin_registrar(g, n, c, sucursal):  # noqa: F811
    r1, r2 = f"GN-{k()[:10]}", f"GN-{k()[:10]}"
    pagar(n, c, sucursal, "cafe", 4000, r1)
    pagar(n, c, sucursal, "sandwich", 6000, r2, mesa="M2")
    pago1 = c.execute("SELECT id FROM pagos WHERE empresa_id = %s AND referencia_externa = %s", (EMP, r1)).fetchone()[0]
    n.revertir_pago(actor(c, "u-admin"), EMP, pago1, "el cliente devolvió el café", clave=k())
    g.importar(actor(c, "u-fin"), EMP, sucursal,
               lote(linea(r1, 4000, tipo="reversa"), linea(r2, 6000, tipo="reversa"), linea(r1, 4000)), clave=k())
    assert resultado(g, r1, "reversa")[0] == "conciliada" and resultado(g, r1, "venta")[0] == "conciliada"
    assert resultado(g, r2, "reversa") == ("sin_reversa", 6000, None)    # Getnet reversó algo que el sistema no registró


@pytest.mark.rf("RF-041", "SDD-02", "CP-02.03")
def test_subtotal_getnet_por_turno_y_pagos_sin_liquidar(g, n, c, sucursal):  # noqa: F811
    caja = actor(c, "u-caja")
    turno = n.abrir_turno(caja, EMP, sucursal, 20000, clave=k())["turno_id"]
    r1, r2, r3 = (f"GN-{k()[:10]}" for _ in range(3))
    pagar(n, c, sucursal, "cafe", 4000, r1)
    pagar(n, c, sucursal, "sandwich", 6000, r2, mesa="M2")
    pagar(n, c, sucursal, "cafe", 4000, r3, mesa="M1")
    g.importar(actor(c, "u-fin"), EMP, sucursal, lote(linea(r1, 4000), linea(r2, 4500)), clave=k())
    s = g.subtotal_turno(caja, EMP, turno)
    assert (s["sistema_tarjeta_clp"], s["conciliado_getnet_clp"], s["con_diferencia_clp"], s["pendiente_getnet_clp"]) == (14000, 4000, 6000, 4000)
    assert s["simulado"] is True and s["declarado_cierre_clp"] is None and len(s["detalle"]) == 3
    sin = g.pagos_sin_liquidar(actor(c, "u-admin"), EMP, sucursal, lotes.hoy(), lotes.hoy())
    assert [p["referencia"] for p in sin] == [r3]
    with pytest.raises(TransicionInvalida):
        g.pagos_sin_liquidar(actor(c, "u-admin"), EMP, sucursal, lotes.hoy(), lotes.hoy() - timedelta(days=1))
    # Al cerrar el turno el subtotal declarado (Getnet) se compara con el del sistema.
    n.cerrar_turno(caja, EMP, turno, {"20000": 1}, declarado={"tarjeta": 13000}, justificacion="el voucher del terminal marcó 13.000", clave=k())
    s2 = g.subtotal_turno(caja, EMP, turno)
    assert (s2["declarado_cierre_clp"], s2["diferencia_declarado_clp"], s2["estado_turno"]) == (13000, -1000, "cerrado")


@pytest.mark.rf("RF-041", "RF-002", "RF-060")
def test_modo_real_bloqueado_validaciones_permisos_y_aislamiento(g, n, c, sucursal):  # noqa: F811
    fin = actor(c, "u-fin")
    with pytest.raises(TransicionInvalida, match="VT-03"):
        g.importar(fin, EMP, sucursal, lote(linea("GN-REAL-1", 1000)), origen="real", clave=k())
    ok = g.importar(fin, EMP, sucursal, lote(linea("GN-REAL-1", 1000)), origen="real", real_habilitado=True, clave=k())
    assert ok["origen"] == "real" and ok["simulado"] is False
    malos = [lote(), {"fecha_liquidacion": "2026-13-45", "lineas": [linea("X", 1)]}, lote(linea("X", 0)), lote(linea("X", 1, comision=5)),
             lote(linea("X", 1), linea("X", 2)), lote(linea("con espacio", 1)), lote({"referencia": "X", "monto_clp": 1.5}),
             {"fecha_liquidacion": lotes.hoy().isoformat(), "lineas": [linea("X", 1)], "extra": 1}]
    for m in malos:
        with pytest.raises(TransicionInvalida):
            g.importar(fin, EMP, sucursal, m, clave=k())
    for uid in ("u-caja", "u-prod", "u-ger", "u-audit"):             # solo administración y finanzas importan
        with pytest.raises(Denegado):
            g.importar(actor(c, uid), EMP, sucursal, lote(linea("GN-X", 1000)), clave=k())
    assert g.estado(actor(c, "u-audit"), EMP, sucursal)["simulado"] is True
    with pytest.raises(Denegado):
        g.estado(actor(c, "u-prod"), EMP, sucursal)
    with pytest.raises(NoEncontrado):                                 # otra sociedad no ve nada de esta
        g.estado(actor(c, "u-sb"), EMP, sucursal)
    with pytest.raises(NoEncontrado):
        g.importar(actor(c, "u-sb"), EMP, sucursal, lote(linea("GN-X", 1000)), clave=k())
    with pytest.raises(NoEncontrado):
        g.decidir(actor(c, "u-sb"), EMP2, "GN-REAL-1", "venta", "rechazar", "una sociedad ajena no puede decidir esto")


def test_migracion_0138_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    if not URL_SERVIDOR:
        pytest.skip("define DATABASE_URL_TEST (servidor PostgreSQL)")
    nombre = f"fadwa_rev38_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0138_conciliacion_getnet.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'getnet_%'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0138_conciliacion_getnet"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
