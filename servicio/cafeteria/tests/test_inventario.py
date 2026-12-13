"""INV · inventario por ubicación: las diez pruebas de aceptación que exige Gerencia (§10) sobre PostgreSQL.
Datos sintéticos. Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import threading
import uuid
from datetime import timedelta
from decimal import Decimal

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.lista_compras import ListaCompras
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, a, actor, c, k, proveedor, publicar, rut_nuevo, sucursal, url, vender)
from servicio.cafeteria.ubicaciones import Inventario
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture(autouse=True)
def se_guarda(c):  # noqa: F811
    c.execute("UPDATE insumos SET se_guarda_en_bodega = true")


@pytest.fixture
def inv(c):  # noqa: F811
    return Inventario(c)


def saldos(inv, suc, insumo="leche") -> tuple:
    """(bodega, cocina, total) y comprueba que el total sea la suma (criterio 7)."""
    p = next(p for p in inv.inventario(actor(inv.c, "u-admin"), EMP, suc)["productos"] if p["insumo_id"] == insumo)
    por = {u["ubicacion_id"]: u["saldo"] for u in p["ubicaciones"]}
    assert sum(por.values()) == p["saldo"]
    return por["BODEGA"], por["COCINA"], p["saldo"]


def recibir(inv, suc, cantidad, insumo="leche", **extra):
    return inv.registrar_recepcion(actor(inv.c, "u-bodega"), EMP, suc, proveedor(inv, inv.c, rut_nuevo()),
                                   [{"insumo_id": insumo, "recibida": cantidad, **extra}])


def titulos(c, suc, rol):  # noqa: F811
    return [t for (t,) in c.execute("SELECT titulo FROM notificaciones WHERE empresa_id = %s AND sucursal_id = %s AND destinatario_rol = %s "
                                    "ORDER BY creado_en", (EMP, suc, rol)).fetchall()]


@pytest.mark.rf("INV", "RF-032", "RF-023")
def test_1_la_recepcion_aumenta_solo_la_ubicacion_de_destino(inv, c, sucursal):  # noqa: F811
    recibir(inv, sucursal, 40)
    assert saldos(inv, sucursal) == (40, 0, 40)  # sin indicar, lo envasado entra a la bodega
    recibir(inv, sucursal, 10, ubicacion_id="COCINA")
    assert saldos(inv, sucursal) == (40, 10, 50)
    inv.configurar_guardado(actor(c, "u-admin"), EMP, "pan", False)  # frutas, verduras y masas van a la cocina
    recibir(inv, sucursal, 7, "pan")
    assert saldos(inv, sucursal, "pan") == (0, 7, 7)
    # Lo apartado en cuarentena entra, al liberarlo, a la ubicación donde se recibió.
    r = recibir(inv, sucursal, 5, cuarentena=5, motivo="caja golpeada", ubicacion_id="BODEGA")
    assert saldos(inv, sucursal) == (40, 10, 50)
    inv.resolver_cuarentena(actor(c, "u-admin"), EMP, r["lineas"][0]["lote_cuarentena_id"], "disponible", "revisada, está bien")
    assert saldos(inv, sucursal) == (45, 10, 55)
    with pytest.raises(NoEncontrado):
        recibir(inv, sucursal, 1, ubicacion_id="OTRA")


@pytest.mark.rf("INV", "RF-004", "RF-060")
def test_2_el_traslado_no_altera_el_total_y_no_se_duplica(inv, c, sucursal):  # noqa: F811
    recibir(inv, sucursal, 40)
    recibir(inv, sucursal, 10, ubicacion_id="COCINA")
    clave = k()
    t = inv.trasladar(actor(c, "u-prod"), EMP, sucursal, "leche", 15, nota="para el desayuno", clave=clave)
    assert inv.trasladar(actor(c, "u-prod"), EMP, sucursal, "leche", 15, nota="para el desayuno", clave=clave) == t
    assert saldos(inv, sucursal) == (25, 25, 50)  # el ejemplo del requisito
    movs = c.execute("SELECT ubicacion_id, cantidad, lote_id, actor FROM movimientos_kardex WHERE traslado_id = %s ORDER BY cantidad",
                     (t["traslado_id"],)).fetchall()
    assert [(u, q) for u, q, _, _ in movs] == [("BODEGA", -15), ("COCINA", 15)]
    assert movs[0][2] == movs[1][2] and movs[0][3] == "u-prod"  # mismo lote: conserva su vencimiento
    for uid in ("u-caja", "u-bodega", "u-admin", "u-compras"):  # cualquier trabajador
        inv.trasladar(actor(c, uid), EMP, sucursal, "leche", 1)
    with pytest.raises(Denegado):  # finanzas solo mira
        inv.trasladar(actor(c, "u-fin"), EMP, sucursal, "leche", 1)
    with pytest.raises(Denegado):  # devolver a la bodega es una corrección
        inv.trasladar(actor(c, "u-caja"), EMP, sucursal, "leche", 1, origen_id="COCINA", destino_id="BODEGA")
    for mala in (0, -1, "abc", "NaN", "Infinity"):
        with pytest.raises(TransicionInvalida):
            inv.trasladar(actor(c, "u-caja"), EMP, sucursal, "leche", mala)
    with pytest.raises(TransicionInvalida):
        inv.trasladar(actor(c, "u-admin"), EMP, sucursal, "leche", 1, origen_id="BODEGA", destino_id="BODEGA")


@pytest.mark.rf("INV", "RF-020", "RF-021")
def test_3_y_4_las_ventas_descuentan_de_la_cocina_una_sola_vez(inv, c, sucursal):  # noqa: F811
    adm = actor(c, "u-admin")
    recibir(inv, sucursal, 40)
    recibir(inv, sucursal, 10, ubicacion_id="COCINA")
    producto = f"p-{k()[:6]}"
    publicar(inv, c, sucursal, producto, {"leche": 2})
    vender(inv, c, sucursal, producto, 1)  # ordinaria: al pagar
    assert saldos(inv, sucursal) == (40, 8, 48)
    cuenta = inv.abrir_cuenta(adm, EMP, sucursal, "virtual", responsable="Gerencia")["cuenta_id"]
    (unidad,) = inv.agregar_lineas(adm, EMP, cuenta, [{"producto_id": producto, "cantidad": 1}])["unidades"]
    inv.enviar_comanda(adm, EMP, cuenta)
    inv.marcar_preparada(actor(c, "u-prod"), EMP, unidad)
    assert saldos(inv, sucursal) == (40, 8, 48)
    inv.confirmar_entrega(actor(c, "u-prod"), EMP, unidad)  # virtual: al entregar
    assert saldos(inv, sucursal) == (40, 6, 46)
    inv.registrar_pago(adm, EMP, cuenta, "efectivo", inv.ver_cuenta(adm, EMP, cuenta)["total_clp"], f"EF-{k()}")
    assert saldos(inv, sucursal) == (40, 6, 46)  # pagar después no descuenta de nuevo
    # Venta sin traslado anotado: no se bloquea; la cocina queda en negativo, a la vista, y la bodega no se toca.
    vender(inv, c, sucursal, producto, 4)
    assert saldos(inv, sucursal) == (40, -2, 38)
    inv.trasladar(actor(c, "u-caja"), EMP, sucursal, "leche", 10)  # se anota después: cuadra y no quedan lotes inflados
    assert saldos(inv, sucursal) == (30, 8, 38)
    assert lotes.disponible_en(c, EMP, sucursal, "leche", "COCINA") == sum(s for _, _, s in lotes.con_saldo(c, EMP, sucursal, "leche", "COCINA")) == 8


@pytest.mark.rf("INV", "RF-022", "RF-023")
def test_5_la_baja_disminuye_la_ubicacion_que_corresponde(inv, c, sucursal):  # noqa: F811
    adm, ayer = actor(c, "u-admin"), lotes.hoy() - timedelta(days=1)
    recibir(inv, sucursal, 40)
    recibir(inv, sucursal, 10, ubicacion_id="COCINA")
    recibir(inv, sucursal, 6, vencimiento=ayer.isoformat())  # vencida, en la bodega
    with pytest.raises(Denegado):
        inv.dar_de_baja(actor(c, "u-bodega"), EMP, sucursal, "BODEGA", "leche", 6, "vencido", "venció ayer")
    with pytest.raises(TransicionInvalida):  # solo hay 6 vencidas
        inv.dar_de_baja(adm, EMP, sucursal, "BODEGA", "leche", 7, "vencido", "venció ayer")
    clave = k()
    for _ in range(2):
        inv.dar_de_baja(adm, EMP, sucursal, "BODEGA", "leche", 6, "vencido", "venció ayer", clave=clave)
    assert saldos(inv, sucursal) == (40, 10, 50)
    inv.dar_de_baja(adm, EMP, sucursal, "COCINA", "leche", 3, "danado", "se rompió el envase")
    assert saldos(inv, sucursal) == (40, 7, 47)
    with pytest.raises(TransicionInvalida):
        inv.dar_de_baja(adm, EMP, sucursal, "COCINA", "leche", 8, "danado", "más de lo que hay")
    hoy = lotes.hoy()
    mermas = inv.movimientos(adm, EMP, sucursal, hoy, hoy, tipo="mermas")
    assert {(m["ubicacion"], m["cantidad"], m["motivo"]) for m in mermas} == {("Bodega", -6, "venció ayer"), ("Cocina", -3, "se rompió el envase")}


@pytest.mark.rf("INV", "RF-024", "RF-025")
def test_6_la_diferencia_se_ajusta_solo_con_autorizacion_y_en_su_ubicacion(inv, c, sucursal):  # noqa: F811
    adm, bod, hoy = actor(c, "u-admin"), actor(c, "u-bodega"), lotes.hoy()
    recibir(inv, sucursal, 40, costo_unitario_clp=100)
    recibir(inv, sucursal, 10, ubicacion_id="COCINA", costo_unitario_clp=100)
    b = inv.registrar_conteo(bod, EMP, sucursal, "leche", 38, "conteo semanal", ubicacion_id="BODEGA")
    co = inv.registrar_conteo(bod, EMP, sucursal, "leche", 11, "conteo semanal", ubicacion_id="COCINA")
    assert (Decimal(b["diferencia"]), Decimal(co["diferencia"])) == (-2, 1)
    assert saldos(inv, sucursal) == (40, 10, 50)  # contar no corrige
    assert titulos(c, sucursal, "administracion") == ["Diferencia al contar: Leche"] * 2
    with pytest.raises(Denegado):
        inv.resolver_conteo(bod, EMP, b["conteo_id"], "aprobado", "yo mismo")
    r = inv.diferencias(adm, EMP, sucursal, hoy.year, hoy.month)
    assert (r["pendientes"], r["total_clp"]) == (2, -100)  # -200 en bodega y +100 en cocina
    inv.resolver_conteo(adm, EMP, b["conteo_id"], "aprobado", "recontado en bodega")
    inv.resolver_conteo(adm, EMP, co["conteo_id"], "rechazado", "estaba mal contado")
    assert saldos(inv, sucursal) == (38, 10, 48)
    r = inv.diferencias(adm, EMP, sucursal, hoy.year, hoy.month)
    assert (r["pendientes"], r["total_clp"]) == (0, -200)
    assert [(f["ubicacion"], f["diferencia"], f["decision"], f["autorizado_por"]) for f in r["filas"]] == [
        ("Bodega", -2, "aprobado", "u-admin"), ("Cocina", 1, "rechazado", "u-admin")]
    assert inv.diferencias(adm, EMP, sucursal, hoy.year - 1, hoy.month)["filas"] == []
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE conteos_inventario SET cantidad_fisica = 40 WHERE id = %s", (b["conteo_id"],))


@pytest.mark.rf("INV", "RF-030", "RF-072")
def test_8_la_lista_mira_ambas_ubicaciones_y_recomienda_trasladar_en_vez_de_comprar(inv, c, sucursal):  # noqa: F811
    adm, lista = actor(c, "u-admin"), ListaCompras(c)
    recibir(inv, sucursal, 10, factor=1000)
    inv.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=4000, objetivo=12000, factor_compra=1000, canal="compras",
                              minimo_operativa=1500)
    r = lista.calcular(adm, EMP, sucursal)
    assert r["lineas"] == []  # en la bodega sobra: no se propone comprar
    (t,) = [x for x in r["traslados"] if x["insumo_id"] == "leche"]
    assert (t["en_bodega"], t["en_cocina"], t["cantidad"]) == (10000, 0, 2000)  # dos envases cubren el mínimo de la cocina
    inv.trasladar(adm, EMP, sucursal, "leche", 2, en_envases=True)
    assert saldos(inv, sucursal) == (8000, 2000, 10000)
    assert lista.calcular(adm, EMP, sucursal)["traslados"] == []
    producto = f"p-{k()[:6]}"
    publicar(inv, c, sucursal, producto, {"leche": 600})
    vender(inv, c, sucursal, producto, 1)  # la cocina baja a 1400: hay que traer, no comprar
    assert titulos(c, sucursal, "bodega") == ["Trae de bodega: Leche"] and titulos(c, sucursal, "compras") == []
    vender(inv, c, sucursal, producto, 5)
    r = lista.calcular(adm, EMP, sucursal)
    (l,) = r["lineas"]  # quedan 6400 y esta semana se usaron 3600: no alcanza para otra igual
    assert (l["estado"], l["disponible"], l["consumo_semanal"], l["sugerido"]) == ("semana", 6400, 3600, 6)
    assert len(r["traslados"]) == 1


@pytest.mark.rf("INV", "RF-030", "RF-023")
def test_8b_lo_vencido_o_bloqueado_no_cuenta_como_disponible(inv, c, sucursal):  # noqa: F811
    adm = actor(c, "u-admin")
    inv.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=5, objetivo=20, factor_compra=1, canal="compras")
    r = recibir(inv, sucursal, 30)
    assert ListaCompras(c).calcular(adm, EMP, sucursal)["lineas"] == []
    inv.bloquear_lote(adm, EMP, r["lineas"][0]["lote_id"], "olor extraño")
    (l,) = ListaCompras(c).calcular(adm, EMP, sucursal)["lineas"]
    assert (l["estado"], l["disponible"], l["sugerido"]) == ("agotado", 0, 20)
    with pytest.raises(TransicionInvalida):  # y no se lleva a la cocina
        inv.trasladar(adm, EMP, sucursal, "leche", 1)


@pytest.mark.rf("INV", "RF-061")
def test_9_los_reportes_reconstruyen_movimientos_y_saldos(inv, c, sucursal):  # noqa: F811
    adm, hoy = actor(c, "u-admin"), lotes.hoy()
    recibir(inv, sucursal, 40, costo_unitario_clp=50)
    t = inv.trasladar(actor(c, "u-caja"), EMP, sucursal, "leche", 15, nota="almuerzo")
    producto = f"p-{k()[:6]}"
    publicar(inv, c, sucursal, producto, {"leche": 2})
    vender(inv, c, sucursal, producto, 1)
    movs = inv.movimientos(adm, EMP, sucursal, hoy, hoy, insumo_id="leche")
    assert [(m["ubicacion"], m["causa"], m["cantidad"], m["saldo"]) for m in reversed(movs)] == [
        ("Bodega", "recepcion", 40, 40), ("Bodega", "traslado", -15, 25), ("Cocina", "traslado", 15, 15), ("Cocina", "venta", -2, 13)]
    sacado = next(m for m in movs if m["causa"] == "traslado")
    assert (sacado["origen"], sacado["destino"], sacado["usuario"], sacado["motivo"], sacado["traslado_id"]) == (
        "Bodega", "Cocina", "u-caja", "almuerzo", t["traslado_id"])
    assert saldos(inv, sucursal) == (25, 13, 38)
    assert {m["ubicacion"] for m in inv.movimientos(adm, EMP, sucursal, hoy, hoy, ubicacion_id="BODEGA")} == {"Bodega"}
    assert [m["causa"] for m in inv.movimientos(adm, EMP, sucursal, hoy, hoy, tipo="consumos")] == ["venta"]
    valor = inv.inventario(adm, EMP, sucursal)["valor"]
    assert (valor["por_ubicacion"], valor["total_clp"]) == ({"BODEGA": 1250, "COCINA": 650}, 1900)
    recibir(inv, sucursal, 3, "torta")  # sin precio conocido: no vale cero, se informa aparte
    r = inv.inventario(adm, EMP, sucursal)
    assert next(p for p in r["productos"] if p["insumo_id"] == "torta")["valor_clp"] is None and r["valor"]["sin_precio"] == 1
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM traslados_inventario WHERE id = %s", (t["traslado_id"],))


@pytest.mark.rf("INV", "RF-060")
def test_10_no_se_traslada_mas_de_lo_disponible_salvo_correccion_autorizada(inv, c, sucursal):  # noqa: F811
    adm, caja = actor(c, "u-admin"), actor(c, "u-caja")
    recibir(inv, sucursal, 10)
    with pytest.raises(TransicionInvalida, match="quedan 10"):
        inv.trasladar(caja, EMP, sucursal, "leche", 11)
    with pytest.raises(Denegado):
        inv.trasladar(caja, EMP, sucursal, "leche", 11, excepcional=True, nota="de verdad había once")
    with pytest.raises(TransicionInvalida):
        inv.trasladar(adm, EMP, sucursal, "leche", 11, excepcional=True, nota="corto")
    assert saldos(inv, sucursal) == (10, 0, 10)
    t = inv.trasladar(adm, EMP, sucursal, "leche", 11, excepcional=True, nota="de verdad había once")
    assert saldos(inv, sucursal) == (-1, 11, 10)
    assert c.execute("SELECT excepcional, nota FROM traslados_inventario WHERE id = %s", (t["traslado_id"],)).fetchone() == (
        True, "de verdad había once")
    assert c.execute("SELECT actor FROM auditoria_operaciones WHERE accion = 'trasladar_inventario' AND entidad_id = %s",
                     (t["traslado_id"],)).fetchone()[0] == "u-admin"


@pytest.mark.rf("INV", "RF-060", "RF-061")
def test_anular_un_traslado_deja_ambos_en_el_historial(inv, c, sucursal):  # noqa: F811
    adm = actor(c, "u-admin")
    recibir(inv, sucursal, 10)
    t = inv.trasladar(actor(c, "u-caja"), EMP, sucursal, "leche", 4)["traslado_id"]
    with pytest.raises(Denegado):
        inv.anular_traslado(actor(c, "u-bodega"), EMP, t, "me equivoqué de producto")
    with pytest.raises(TransicionInvalida):
        inv.anular_traslado(adm, EMP, t, "no")
    inv.anular_traslado(adm, EMP, t, "me equivoqué de producto")
    assert saldos(inv, sucursal) == (10, 0, 10)
    with pytest.raises(TransicionInvalida):
        inv.anular_traslado(adm, EMP, t, "me equivoqué de producto")
    hoy = lotes.hoy()
    assert len(inv.movimientos(adm, EMP, sucursal, hoy, hoy, tipo="traslados")) == 4
    t = inv.trasladar(adm, EMP, sucursal, "leche", 4)["traslado_id"]
    inv.dar_de_baja(adm, EMP, sucursal, "COCINA", "leche", 1, "danado", "se derramó")
    with pytest.raises(TransicionInvalida):  # ya se usó una parte
        inv.anular_traslado(adm, EMP, t, "me equivoqué de producto")


@pytest.mark.rf("INV", "RF-004")
def test_dos_traslados_simultaneos_no_sacan_lo_mismo(inv, c, sucursal, url):  # noqa: F811
    recibir(inv, sucursal, 10)
    resultados, barrera = [], threading.Barrier(2)

    def uno():
        with psycopg.connect(url[0], autocommit=True) as otra:
            quien = actor(otra, "u-caja")
            barrera.wait()
            try:
                Inventario(otra).trasladar(quien, EMP, sucursal, "leche", 7)
                resultados.append("ok")
            except TransicionInvalida:
                resultados.append("no")

    hilos = [threading.Thread(target=uno) for _ in range(2)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(resultados) == ["no", "ok"] and saldos(inv, sucursal) == (3, 7, 10)


@pytest.mark.rf("INV")
def test_una_ubicacion_nueva_funciona_sin_cambiar_el_codigo(inv, c, sucursal):  # noqa: F811
    c.execute("INSERT INTO ubicaciones (empresa_id, sucursal_id, id, nombre, tipo) VALUES (%s, %s, 'BODEGA2', 'Bodega chica', 'almacen')",
              (EMP, sucursal))
    recibir(inv, sucursal, 8, ubicacion_id="BODEGA2")
    inv.trasladar(actor(c, "u-caja"), EMP, sucursal, "leche", 3, origen_id="BODEGA2")
    p = next(p for p in inv.inventario(actor(c, "u-admin"), EMP, sucursal)["productos"] if p["insumo_id"] == "leche")
    assert {u["nombre"]: u["saldo"] for u in p["ubicaciones"]} == {"Bodega": 0, "Bodega chica": 5, "Cocina": 3}


@pytest.mark.rf("INV")
def test_migracion_0117_conserva_los_saldos_y_se_revierte():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0117_cafeteria_inventario_por_ubicacion.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:  # noqa: F811
            # Las posteriores se revierten antes, en orden inverso.
            c.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0118_cafeteria_correcciones_supervisor.sql").read_text(encoding="utf-8"))
            c.execute(reversion)
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES ('E', '76000001-1', 'E')")
            c.execute("INSERT INTO unidades_negocio VALUES ('E', 'CAFETERIA', 'Cafetería')")
            c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES ('E', 'S', 'CAFETERIA', 'S', true)")
            c.execute("INSERT INTO insumos VALUES ('E', 'leche', 'Leche', 'ml', NULL)")
            c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, actor) "
                      "VALUES ('E', 'S', 'leche', 10, 'inventario_inicial', 'u')")
            c.commit()
        assert aplicar_migraciones(_url(nombre))[0] == "0117_cafeteria_inventario_por_ubicacion"
        with psycopg.connect(_url(nombre)) as c:
            assert c.execute("SELECT ubicacion_id, cantidad FROM movimientos_kardex").fetchall() == [("COCINA", 10)]
            assert c.execute("SELECT count(*) FROM ubicaciones WHERE sucursal_id = 'S'").fetchone()[0] == 2
            c.execute("INSERT INTO traslados_inventario (empresa_id, id, sucursal_id, insumo_id, origen_id, destino_id, cantidad, actor) "
                      "VALUES ('E', 'T', 'S', 'leche', 'COCINA', 'BODEGA', 4, 'u')")
            for lugar, q in (("COCINA", -4), ("BODEGA", 4)):
                c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, actor, ubicacion_id, traslado_id, "
                          "sin_lote) VALUES ('E', 'S', 'leche', %s, 'traslado', 'u', %s, 'T', true)", (q, lugar))
            c.commit()
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT sum(cantidad) FROM movimientos_kardex").fetchone()[0] == 10
            assert c.execute("SELECT to_regclass('ubicaciones')").fetchone()[0] is None
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
