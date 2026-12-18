"""RF-042 · SDD-02 (CP-02.04) · documento de venta SIMULADO por pago, sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST. Sin VT-01 no hay emisión tributaria real: todo documento es simulado y no válido tributariamente."""
from __future__ import annotations

import uuid
from decimal import Decimal

import psycopg
import pytest

from servicio.cafeteria.documentos_venta import DocumentosVenta
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def dv(c):  # noqa: F811
    return DocumentosVenta(c)


def venta(dv, c, suc, pagos: list[tuple[str, int]], *, estado="confirmado") -> tuple[str, list[str]]:  # noqa: F811
    """Venta de $10.000 pagada con los medios indicados. Devuelve (cuenta_id, [pago_id])."""
    caja = actor(c, "u-caja")
    producto = f"doc-{uuid.uuid4().hex[:8]}"
    dv.publicar_producto(actor(c, "u-ger"), EMP, producto, "Producto documento", 10000, estacion="cocina",
                         receta={"pan": Decimal(1)}, sucursales=[suc])
    cuenta = dv.abrir_cuenta(caja, EMP, suc, "ordinaria", responsable="doc")["cuenta_id"]
    dv.agregar_lineas(caja, EMP, cuenta, [{"producto_id": producto, "cantidad": 1}])
    dv.enviar_comanda(caja, EMP, cuenta)
    for medio, monto in pagos:
        dv.registrar_pago(caja, EMP, cuenta, medio, monto, f"{medio[:2].upper()}-{k()}", estado=estado)
    ids = [r[0] for r in c.execute("SELECT id FROM pagos WHERE empresa_id = %s AND cuenta_id = %s ORDER BY creado_en, id", (EMP, cuenta)).fetchall()]
    return cuenta, ids


def snapshot(c, cuenta):  # noqa: F811
    return (c.execute("SELECT count(*), COALESCE(sum(monto_clp), 0) FROM pagos WHERE cuenta_id = %s", (cuenta,)).fetchone(),
            c.execute("SELECT pagado_clp, estado FROM cuentas WHERE id = %s", (cuenta,)).fetchone(),
            c.execute("SELECT count(*) FROM movimientos_kardex").fetchone()[0])


@pytest.mark.rf("RF-042", "SDD-02", "CP-02.04")
def test_pago_mixto_cada_pago_recibe_su_tratamiento_y_no_toca_saldo_ni_kardex(dv, c, sucursal):  # noqa: F811
    cuenta, (p_tarjeta, p_efectivo) = venta(dv, c, sucursal, [("tarjeta", 4000), ("efectivo", 6000)])
    antes = snapshot(c, cuenta)
    caja = actor(c, "u-caja")
    v = dv.emitir(caja, EMP, p_tarjeta)
    e = dv.emitir(caja, EMP, p_efectivo)
    # Tarjeta: voucher con la referencia del pago. Efectivo: DTE SIMULADO con folio sintético. Nada es válido tributariamente.
    ref = c.execute("SELECT referencia_externa FROM pagos WHERE id = %s", (p_tarjeta,)).fetchone()[0]
    assert (v["tipo"], v["estado"], v["referencia"], v["folio_simulado"], v["monto_clp"]) == ("voucher", "emitido", ref, None, 4000)
    assert (e["tipo"], e["estado"], e["monto_clp"]) == ("dte_simulado", "emitido", 6000) and e["folio_simulado"].startswith("SIM-")
    assert e["referencia"] == e["folio_simulado"]
    for d in (v, e):
        assert d["simulado"] is True and d["valido_tributariamente"] is False and d["cuenta_id"] == cuenta
    # Trazabilidad venta -> pago -> documento, y el mixto queda completo.
    r = dv.de_cuenta(caja, EMP, cuenta)
    assert r["mixto"] is True and r["completo"] is True and r["simulado"] is True
    assert [(p["pago_id"], p["tipo"]) for p in r["pagos"]] == [(p_tarjeta, "voucher"), (p_efectivo, "dte_simulado")]
    assert r["sin_documento"] == [] and r["sin_tratamiento_tributario"] == []
    # El documento no altera saldo, pagos ni kardex.
    assert snapshot(c, cuenta) == antes
    assert c.execute("SELECT count(*) FROM documento_venta_eventos WHERE estado = 'emitido'").fetchone()[0] >= 2
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'emitir_documento_venta' AND entidad_id = ANY(%s)",
                     ([p_tarjeta, p_efectivo],)).fetchone()[0] == 2


@pytest.mark.rf("RF-042", "SDD-02", "CP-02.04")
def test_transferencia_no_se_documenta_hasta_contrastarla_con_la_matriz_tributaria(dv, c, sucursal):  # noqa: F811
    cuenta, (p_transf, p_tarjeta) = venta(dv, c, sucursal, [("transferencia", 3000), ("tarjeta", 7000)])
    caja = actor(c, "u-caja")
    t = dv.emitir(caja, EMP, p_transf)
    assert (t["tipo"], t["estado"], t["folio_simulado"], t["referencia"]) == ("sin_tratamiento", "sin_tratamiento", None, None)
    dv.emitir(caja, EMP, p_tarjeta)
    r = dv.de_cuenta(caja, EMP, cuenta)
    assert r["completo"] is False and r["sin_tratamiento_tributario"] == [p_transf] and r["mixto"] is True
    with pytest.raises(TransicionInvalida):  # no hay nada que conciliar: no es una emisión incierta
        dv.conciliar(actor(c, "u-admin"), EMP, t["documento_id"], "emitido")


@pytest.mark.rf("RF-042", "SDD-02", "CP-02.04", "RF-004")
def test_un_intento_repetido_no_duplica_el_documento(dv, c, sucursal):  # noqa: F811
    _, (pago,) = venta(dv, c, sucursal, [("efectivo", 10000)])
    caja, clave = actor(c, "u-caja"), k()
    a = dv.emitir(caja, EMP, pago, clave=clave)
    b = dv.emitir(caja, EMP, pago, clave=clave)       # misma clave de idempotencia: misma respuesta
    otro = dv.emitir(caja, EMP, pago)                  # sin clave: el documento del pago ya existe
    assert a == b and otro["documento_id"] == a["documento_id"] and otro["repetido"] is True
    assert otro["folio_simulado"] == a["folio_simulado"]
    assert c.execute("SELECT count(*) FROM documentos_venta WHERE pago_id = %s", (pago,)).fetchone()[0] == 1
    with pytest.raises(psycopg.errors.UniqueViolation):  # la base también lo garantiza
        c.execute("INSERT INTO documentos_venta (empresa_id, id, sucursal_id, cuenta_id, pago_id, medio, tipo, estado, monto_clp, creado_por) "
                  "SELECT empresa_id, 'DOC-DUP', sucursal_id, cuenta_id, pago_id, medio, tipo, estado, monto_clp, creado_por "
                  "FROM documentos_venta WHERE pago_id = %s", (pago,))


@pytest.mark.rf("RF-042", "SDD-02", "CP-02.04")
def test_resultado_incierto_queda_pendiente_de_conciliacion_y_se_concilia_una_vez(dv, c, sucursal):  # noqa: F811
    _, (pago,) = venta(dv, c, sucursal, [("efectivo", 10000)])
    caja, adm = actor(c, "u-caja"), actor(c, "u-admin")
    d = dv.emitir(caja, EMP, pago, resultado_emisor="incierto")
    assert (d["estado"], d["folio_simulado"]) == ("pendiente_conciliacion", None)
    # Repetir el intento NO emite otro documento ni inventa un folio: queda pendiente de conciliar.
    again = dv.emitir(caja, EMP, pago, resultado_emisor="emitido")
    assert again["documento_id"] == d["documento_id"] and again["estado"] == "pendiente_conciliacion" and again["folio_simulado"] is None
    with pytest.raises(Denegado):                       # la caja no concilia
        dv.conciliar(caja, EMP, d["documento_id"], "emitido")
    ok = dv.conciliar(adm, EMP, d["documento_id"], "emitido")
    assert ok["estado"] == "emitido" and ok["folio_simulado"].startswith("SIM-")
    with pytest.raises(TransicionInvalida):             # una sola vez
        dv.conciliar(adm, EMP, d["documento_id"], "rechazado")
    assert c.execute("SELECT estado, folio_simulado = %s FROM documentos_venta WHERE id = %s", (ok["folio_simulado"], d["documento_id"])).fetchone() == ("emitido", True)
    assert [x[0] for x in c.execute("SELECT evento FROM documento_venta_eventos WHERE documento_id = %s ORDER BY id", (d["documento_id"],)).fetchall()] == ["creado", "conciliado"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # la bitácora es de solo inserción
        c.execute("UPDATE documento_venta_eventos SET estado = 'x' WHERE documento_id = %s", (d["documento_id"],))
    # Una emisión incierta puede terminar rechazada; el pago original no cambia.
    _, (p2,) = venta(dv, c, sucursal, [("tarjeta", 10000)])
    d2 = dv.emitir(caja, EMP, p2, resultado_emisor="incierto")
    assert dv.conciliar(adm, EMP, d2["documento_id"], "rechazado")["estado"] == "rechazado"
    assert c.execute("SELECT estado FROM pagos WHERE id = %s", (p2,)).fetchone()[0] == "confirmado"
    with pytest.raises(TransicionInvalida):
        dv.conciliar(adm, EMP, d["documento_id"], "otro")


@pytest.mark.rf("RF-042", "SDD-02", "VT-01")
def test_la_emision_real_esta_bloqueada_y_la_base_no_acepta_un_documento_real(dv, c, sucursal):  # noqa: F811
    _, (pago,) = venta(dv, c, sucursal, [("efectivo", 10000)])
    caja = actor(c, "u-caja")
    with pytest.raises(TransicionInvalida, match="VT-01"):
        dv.emitir(caja, EMP, pago, modo="real")
    with pytest.raises(TransicionInvalida, match="emisor tributario real"):   # ni con evidencia hay emisor conectado
        dv.emitir(caja, EMP, pago, modo="real", protocolo_aprobado=True)
    for malo in ({"modo": "otro"}, {"resultado_emisor": "mágico"}):
        with pytest.raises(TransicionInvalida):
            dv.emitir(caja, EMP, pago, **malo)
    assert c.execute("SELECT count(*) FROM documentos_venta WHERE pago_id = %s", (pago,)).fetchone()[0] == 0
    d = dv.emitir(caja, EMP, pago)
    for columna in ("simulado = false", "valido_tributariamente = true"):
        with pytest.raises(psycopg.errors.CheckViolation):
            c.execute(f"UPDATE documentos_venta SET {columna} WHERE id = %s", (d["documento_id"],))


@pytest.mark.rf("RF-042", "SDD-02", "CP-02.04")
def test_solo_un_pago_confirmado_y_no_revertido_tiene_documento(dv, c, sucursal):  # noqa: F811
    caja, adm = actor(c, "u-caja"), actor(c, "u-admin")
    _, (pendiente,) = venta(dv, c, sucursal, [("tarjeta", 5000)], estado="pendiente")
    with pytest.raises(TransicionInvalida, match="confirmado"):
        dv.emitir(caja, EMP, pendiente)
    _, (revertido,) = venta(dv, c, sucursal, [("efectivo", 10000)])
    dv.revertir_pago(adm, EMP, revertido, "se cobró dos veces")
    with pytest.raises(TransicionInvalida, match="revertido"):
        dv.emitir(caja, EMP, revertido)
    with pytest.raises(NoEncontrado):
        dv.emitir(caja, EMP, "PAG-no-existe")


@pytest.mark.rf("RF-042", "RF-060", "RF-002")
def test_permisos_y_aislamiento_por_sucursal(dv, c, sucursal):  # noqa: F811
    cuenta, (pago,) = venta(dv, c, sucursal, [("efectivo", 10000)])
    for uid in ("u-bodega", "u-prod", "u-compras", "u-ger"):
        with pytest.raises(Denegado):
            dv.emitir(actor(c, uid), EMP, pago)
    d = dv.emitir(actor(c, "u-fin"), EMP, pago)           # finanzas también emite
    for uid in ("u-bodega", "u-prod", "u-compras"):
        with pytest.raises(Denegado):
            dv.de_cuenta(actor(c, uid), EMP, cuenta)
    for uid in ("u-ger", "u-fin", "u-admin", "u-caja"):
        assert dv.de_cuenta(actor(c, uid), EMP, cuenta)["pagos"][0]["documento_id"] == d["documento_id"]
    # Otra sucursal: quien no tiene membresía ahí ve el recurso como inexistente.
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-caja-solo', %s, 'Caja solo', 'caja', 'x')", (EMP,))
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-caja-solo', %s, %s, 'caja')", (EMP, otra))
    with pytest.raises(NoEncontrado):
        dv.emitir(actor(c, "u-caja-solo"), EMP, pago)
    with pytest.raises(NoEncontrado):
        dv.de_cuenta(actor(c, "u-caja-solo"), EMP, cuenta)
    with pytest.raises(NoEncontrado):
        dv.conciliar(actor(c, "u-caja-solo"), EMP, d["documento_id"], "emitido")


def test_migracion_0139_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev39_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0139_documento_venta.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name IN "
                                    "('documentos_venta', 'documento_venta_eventos')").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0139_documento_venta"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
