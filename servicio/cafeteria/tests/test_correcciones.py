"""RF-071 (D-02, CP-05.07) · correcciones de supervisor sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from decimal import Decimal

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.correcciones import Correcciones
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, saldo, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture(autouse=True)
def supervisora(c, sucursal):  # noqa: F811
    """Supervisora autorizada solo en la sucursal de la prueba (permiso asignado por rol y sucursal)."""
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-sup', %s, 'Supervisora', 'caja', 'x') "
              "ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-sup', %s, %s, 'supervisor')", (EMP, sucursal))


@pytest.fixture
def cor(c):  # noqa: F811
    return Correcciones(c)


def recibir(cor, suc, cantidad, prv=None, insumo="pan", **extra):
    prv = prv or proveedor(cor, cor.c, rut_nuevo())
    r = cor.registrar_recepcion(actor(cor.c, "u-bodega"), EMP, suc, prv, [{"insumo_id": insumo, "recibida": cantidad, **extra}])
    return prv, r["recepcion_id"]


def factura(cor, prv, cantidad, total, insumo="pan"):
    f = cor.registrar_factura(actor(cor.c, "u-admin"), EMP, prv, 33, f"F-{k()[:6]}",
                              [{"insumo_id": insumo, "cantidad": cantidad, "precio_unitario_clp": total // cantidad}],
                              monto_total_clp=total)
    return f


@pytest.mark.rf("RF-071", "CP-05.07", "RF-060")
def test_cp_05_07_solo_el_supervisor_rebaja_el_importe_y_corrige_la_cantidad(cor, c, sucursal):  # noqa: F811
    prv, rec = recibir(cor, sucursal, 8)
    fac = factura(cor, prv, 8, 10000)["factura_id"]
    # Un operador sin permiso recibe denegación en ambos casos; tampoco basta con ser administración.
    for uid in ("u-bodega", "u-caja", "u-admin"):
        with pytest.raises(Denegado):
            cor.corregir_importe(actor(c, uid), EMP, fac, 9000, "precio distinto al pactado")
        with pytest.raises(Denegado):
            cor.corregir_recepcion(actor(c, uid), EMP, rec, 1, 7, "llegó una unidad menos")
    sup = actor(c, "u-sup")
    imp = cor.corregir_importe(sup, EMP, fac, 9000, "precio distinto al pactado")
    assert (imp["documento_clp"], imp["anterior_clp"], imp["nuevo_clp"], imp["diferencia_clp"]) == (10000, 10000, 9000, 1000)
    can = cor.corregir_recepcion(sup, EMP, rec, 1, 7, "llegó una unidad menos")
    assert (Decimal(can["anterior"]), Decimal(can["nueva"]), Decimal(can["movimiento"])) == (8, 7, -1)
    # Quedan el importe original, la diferencia, el movimiento compensatorio de una unidad y la auditoría.
    f = next(x for x in cor.facturas_con_saldo(actor(c, "u-admin"), EMP) if x["factura_id"] == fac)
    assert (f["monto_total_clp"], f["reconocido_clp"], f["saldo_clp"]) == (10000, 9000, 10000)  # la deuda sigue el documento
    movs = c.execute("SELECT causa, cantidad, correccion_id IS NOT NULL, lote_id FROM movimientos_kardex WHERE recepcion_id = %s "
                     "OR correccion_id = %s ORDER BY id", (rec, can["correccion_id"])).fetchall()
    assert [(m[0], m[1], m[2]) for m in movs] == [("recepcion", 8, False), ("correccion", -1, True)]
    assert movs[0][3] == movs[1][3]  # del mismo lote; el movimiento original no cambia
    assert saldo(c, sucursal, "pan") == 7
    auditoria = c.execute("SELECT accion, actor, motivo, datos->>'anterior', datos->>'nuevo', datos->>'nueva' FROM auditoria_operaciones "
                          "WHERE entidad_id IN (%s, %s) AND accion LIKE 'corregir%%' ORDER BY id", (fac, rec)).fetchall()
    assert auditoria == [("corregir_importe", "u-sup", "precio distinto al pactado", "10000", "9000", None),
                         ("corregir_recepcion", "u-sup", "llegó una unidad menos", "8.000000", None, "7")]
    hist = cor.historial(actor(c, "u-admin"), EMP, sucursal, lotes.hoy(), lotes.hoy())
    assert {(h["tipo"], h["anterior"], h["nueva"], h["usuario"]) for h in hist} == {
        ("importe", 10000, 9000, "Supervisora"), ("cantidad", Decimal(8), Decimal(7), "Supervisora")}
    assert next(h for h in hist if h["tipo"] == "cantidad")["movimiento"] == -1
    # El día es el de Chile, sea cual sea la zona de la base: con zonas extremas, una sola de ellas basta para que un día
    # mal calculado (medianoche sin zona) deje fuera las correcciones de hoy, a cualquier hora en que corra la prueba.
    for horas in (14, -12):  # UTC+14 y UTC−12
        c.execute(f"SET TIME ZONE {horas}")
        assert len(cor.historial(actor(c, "u-admin"), EMP, sucursal, lotes.hoy(), lotes.hoy())) == 2, horas
    c.execute("RESET TIME ZONE")
    # Gerencia (2026-12-13): la rebaja avisa a contabilidad y queda la diferencia por reclamar; el reclamo es a mano.
    avisos = c.execute("SELECT destinatario_rol, titulo, texto FROM notificaciones WHERE referencia LIKE 'rebaja:%%' "
                       "AND titulo LIKE %s ORDER BY destinatario_rol", (f"%{f['folio']}",)).fetchall()
    assert [a[0] for a in avisos] == ["administracion", "finanzas"] and "diferencia $1.000" in avisos[0][2]
    assert c.execute("SELECT count(*) FROM reclamos_compra WHERE factura_id = %s", (fac,)).fetchone()[0] == 0
    from servicio.cafeteria.pagos_proveedores import CuentasPorPagar
    cxp = next(x for x in CuentasPorPagar(c)._facturas(EMP) if x["factura_id"] == fac)
    assert "rebajada" in cxp["alertas"] and cxp["por_reclamar_clp"] == 1000 and cxp["saldo_clp"] == 10000
    cor.registrar_nota_credito(actor(c, "u-admin"), EMP, prv, f"NC-{k()[:6]}", 1000, factura_id=fac)
    cxp = next(x for x in CuentasPorPagar(c)._facturas(EMP) if x["factura_id"] == fac)
    assert "rebajada" not in cxp["alertas"] and cxp["por_reclamar_clp"] == 0  # la nota de crédito cubrió la diferencia
    # Reporte del mes (y del día, ya visto arriba).
    hoy = lotes.hoy()
    mes = cor.historial(actor(c, "u-fin"), EMP, sucursal, hoy.replace(day=1), hoy)
    assert len([h for h in mes if h["referencia"] in (fac, rec)]) == 2
    with pytest.raises(TransicionInvalida):
        cor.historial(actor(c, "u-fin"), EMP, sucursal, hoy, hoy.replace(year=hoy.year - 2))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # nada se edita ni se borra
        c.execute("UPDATE correcciones_importe SET nuevo_clp = 1 WHERE factura_id = %s", (fac,))


@pytest.mark.rf("RF-071")
def test_el_importe_solo_baja_exige_motivo_y_no_se_corrige_si_es_desconocido(cor, c, sucursal):  # noqa: F811
    prv, _ = recibir(cor, sucursal, 4)
    fac = factura(cor, prv, 4, 4000)["factura_id"]
    sup = actor(c, "u-sup")
    for nuevo, motivo in ((4000, "motivo suficiente"), (4500, "motivo suficiente"), (-1, "motivo suficiente"), (3000, "corto")):
        with pytest.raises(TransicionInvalida):
            cor.corregir_importe(sup, EMP, fac, nuevo, motivo)
    clave = k()
    r = cor.corregir_importe(sup, EMP, fac, 3500, "cobró el flete aparte", clave=clave)
    assert cor.corregir_importe(sup, EMP, fac, 3500, "cobró el flete aparte", clave=clave) == r  # reintento sin duplicar
    segunda = cor.corregir_importe(sup, EMP, fac, 3000, "faltó una bandeja más")
    assert (segunda["anterior_clp"], segunda["nuevo_clp"]) == (3500, 3000)  # parte de lo ya rebajado
    assert c.execute("SELECT count(*) FROM correcciones_importe WHERE factura_id = %s", (fac,)).fetchone()[0] == 2
    sin_total = cor.registrar_factura(actor(c, "u-admin"), EMP, prv, 33, f"F-{k()[:6]}", [{"insumo_id": "pan", "cantidad": 1}])
    with pytest.raises(TransicionInvalida, match="desconocido"):
        cor.corregir_importe(sup, EMP, sin_total["factura_id"], 0, "no corresponde cobrar")


@pytest.mark.rf("RF-071", "RF-032")
def test_corregir_hacia_arriba_suma_al_mismo_lote_y_la_conciliacion_usa_lo_corregido(cor, c, sucursal):  # noqa: F811
    adm, sup = actor(c, "u-admin"), actor(c, "u-sup")
    prv = proveedor(cor, c, rut_nuevo())
    orden = cor.crear_orden(adm, EMP, sucursal, prv, [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}])["orden_id"]
    cor.aprobar_orden(adm, EMP, orden)
    rec = cor.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 8}],
                                  orden_id=orden)["recepcion_id"]
    assert cor.pendientes_orden(adm, EMP, orden)[0]["pendiente"] == 2
    with pytest.raises(TransicionInvalida, match="ya es"):
        cor.corregir_recepcion(sup, EMP, rec, 1, 8, "contado de nuevo, igual")
    cor.corregir_recepcion(sup, EMP, rec, 1, 10, "la caja traía diez, no ocho")
    assert saldo(c, sucursal, "pan") == 10
    assert cor.pendientes_orden(adm, EMP, orden)[0]["pendiente"] == 0
    lote = c.execute("SELECT lote_id FROM recepcion_lineas WHERE recepcion_id = %s", (rec,)).fetchone()[0]
    assert c.execute("SELECT sum(cantidad) FROM movimientos_kardex WHERE lote_id = %s", (lote,)).fetchone()[0] == 10
    # La factura por 10 ya no deja faltante: la conciliación cuenta lo corregido.
    f = cor.registrar_factura(adm, EMP, prv, 33, f"F-{k()[:6]}", [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}],
                              orden_id=orden)
    assert f["diferencias"] == []
    vista = cor.por_corregir(sup, EMP, sucursal)
    fila = next(r for r in vista["recepciones"] if r["recepcion_id"] == rec)
    assert (fila["original"], fila["actual"], fila["corregible"]) == (8, 10, True)
    assert any(x["factura_id"] == f["factura_id"] for x in vista["facturas"])


@pytest.mark.rf("RF-071", "RF-073")
def test_corregir_a_la_baja_lo_ya_usado_no_bloquea_y_queda_visible(cor, c, sucursal):  # noqa: F811
    _, rec = recibir(cor, sucursal, 5)
    lotes.consumir(c, EMP, sucursal, "pan", Decimal(4), "merma", "u-admin")
    r = cor.corregir_recepcion(actor(c, "u-sup"), EMP, rec, 1, 2, "eran dos, se anotó mal")
    assert Decimal(r["movimiento"]) == -3
    partes = c.execute("SELECT cantidad, lote_id IS NULL FROM movimientos_kardex WHERE correccion_id = %s ORDER BY cantidad DESC",
                       (r["correccion_id"],)).fetchall()
    assert partes == [(-1, False), (-2, True)]  # lo que quedaba del lote y el resto sin lote, para que el conteo lo aclare
    assert saldo(c, sucursal, "pan") == -2  # llegaron 2 y se usaron 4: el conteo lo aclara


@pytest.mark.rf("RF-071", "RF-002")
def test_el_supervisor_solo_corrige_en_su_sucursal(cor, c, sucursal):  # noqa: F811
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)",
              (EMP, otra, otra))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-bodega', %s, %s, 'bodega')", (EMP, otra))
    prv, rec = recibir(cor, otra, 3)
    fac = factura(cor, prv, 3, 3000)["factura_id"]
    with pytest.raises(NoEncontrado):
        cor.corregir_recepcion(actor(c, "u-sup"), EMP, rec, 1, 2, "llegó una unidad menos")
    with pytest.raises((Denegado, NoEncontrado)):
        cor.corregir_importe(actor(c, "u-sup"), EMP, fac, 2000, "precio distinto al pactado")
    with pytest.raises(NoEncontrado):
        cor.por_corregir(actor(c, "u-sup"), EMP, otra)


def test_migracion_0118_se_revierte_sin_cambiar_saldos():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev18_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as c:  # noqa: F811
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES ('E', '76000001-1', 'E')")
            c.execute("INSERT INTO unidades_negocio VALUES ('E', 'CAFETERIA', 'Cafetería')")
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES ('E', 'S', 'CAFETERIA', 'S', true)")
            c.execute("INSERT INTO insumos VALUES ('E', 'pan', 'Pan', 'u', NULL)")
            c.execute("INSERT INTO proveedores (empresa_id, id, rut, razon_social) VALUES ('E', 'P', '76543210-3', 'P')")
            c.execute("INSERT INTO recepciones (empresa_id, id, sucursal_id, proveedor_id, fecha_recepcion, actor) "
                      "VALUES ('E', 'R', 'S', 'P', current_date, 'u')")
            c.execute("INSERT INTO recepcion_lineas (empresa_id, recepcion_id, linea, insumo_id, cantidad_recibida, cantidad_conforme) "
                      "VALUES ('E', 'R', 1, 'pan', 8, 8)")
            for q, causa, cid in ((8, "recepcion", None), (-1, "correccion", "C")):
                if cid:
                    c.execute("INSERT INTO correcciones_recepcion (empresa_id, id, sucursal_id, recepcion_id, linea, insumo_id, anterior, "
                              "nueva, motivo, actor) VALUES ('E', 'C', 'S', 'R', 1, 'pan', 8, 7, 'llegó una menos', 'u')")
                c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, actor, ubicacion_id, "
                          "correccion_id, sin_lote) VALUES ('E', 'S', 'pan', %s, %s, 'u', 'COCINA', %s, true)", (q, causa, cid))
            c.commit()
            c.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0118_cafeteria_correcciones_supervisor.sql").read_text(encoding="utf-8"))
            c.commit()
            assert c.execute("SELECT causa, cantidad FROM movimientos_kardex ORDER BY id").fetchall() == [("recepcion", 8), ("ajuste", -1)]
        assert aplicar_migraciones(_url(nombre)) == ["0118_cafeteria_correcciones_supervisor"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
