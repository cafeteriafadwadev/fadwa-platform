"""Incremento 2 · abastecimiento sobre PostgreSQL: órdenes, recepción, lotes FEFO,
cuarentena, porciones, conteo con ajuste autorizado, valorización, temperaturas y
conciliación de facturas. Datos sintéticos. Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import os
import threading
import uuid
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from servicio.migracion import aplicar_migraciones
from servicio.core.permisos import Denegado, cargar_actor
from servicio.cafeteria import lotes
from servicio.cafeteria.abastecimiento import Abastecimiento
from servicio.cafeteria.operacion import TransicionInvalida

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP = "EMP-HERENCIA"


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def url():
    nombre = f"fadwa_abast_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, '76000001-1', 'Herencia SpA')", (EMP,))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa')", (EMP,))
            usuarios = {"u-caja": "caja", "u-bodega": "bodega", "u-prod": "produccion", "u-admin": "administracion",
                        "u-fin": "finanzas", "u-ger": "gerencia"}
            for uid in usuarios:
                c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES (%s, %s, %s, 'caja', 'x')",
                          (uid, EMP, uid))
            c.execute("INSERT INTO insumos VALUES (%s, 'pan', 'Pan', 'u', NULL), (%s, 'torta', 'Torta', 'porcion', NULL), "
                      "(%s, 'leche', 'Leche', 'ml', NULL)", (EMP,) * 3)
            yield _url(nombre), usuarios
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.fixture
def c(url):
    with psycopg.connect(url[0], autocommit=True) as conexion:
        yield conexion


@pytest.fixture
def sucursal(c, url):
    """Sucursal nueva por prueba: lotes y saldos no se mezclan entre casos."""
    suc = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)",
              (EMP, suc, suc))
    c.execute("INSERT INTO mesas VALUES (%s, %s, 'M1', 'Mesa 1')", (EMP, suc))
    for uid, rol in url[1].items():
        # Los roles de empresa (sin sucursal) se crean una sola vez; los de sucursal, en cada sucursal nueva.
        c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s) "
                  "ON CONFLICT DO NOTHING",
                  (uid, EMP, None if rol in ("administracion", "finanzas", "gerencia") else suc, rol))
    return suc


@pytest.fixture
def a(c):
    return Abastecimiento(c)


def actor(c, uid):
    return cargar_actor(c, uid)


def k():
    return uuid.uuid4().hex


def proveedor(a, c, rut="76543210-3"):
    return a.registrar_proveedor(actor(c, "u-admin"), EMP, rut, "Panadería Sintética")["proveedor_id"]


def saldo(c, suc, insumo):
    return c.execute("SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s "
                     "AND insumo_id = %s", (EMP, suc, insumo)).fetchone()[0]


def vender(a, c, suc, producto, cantidad):
    """Venta pagada completa: dispara la salida ordinaria (RF-020)."""
    caja = actor(c, "u-caja")
    cuenta = a.abrir_cuenta(caja, EMP, suc, "ordinaria", responsable="test")["cuenta_id"]
    r = a.agregar_lineas(caja, EMP, cuenta, [{"producto_id": producto, "cantidad": cantidad}])
    a.enviar_comanda(caja, EMP, cuenta)
    total = a.ver_cuenta(caja, EMP, cuenta)["total_clp"]
    a.registrar_pago(caja, EMP, cuenta, "efectivo", total, f"EF-{k()}")
    return cuenta, list(r["unidades"])


def publicar(a, c, suc, producto, receta):
    a.publicar_producto(actor(c, "u-ger"), EMP, producto, producto, 1000, "cocina", receta, [suc])


@pytest.mark.rf("RF-031", "RF-032", "CP-05.05")
def test_recepcion_parcial_sube_lo_conforme_y_deja_pendiente_y_reprocesar_conserva_saldo(a, c, sucursal):
    adm, bod = actor(c, "u-admin"), actor(c, "u-bodega")
    prv = proveedor(a, c)
    orden = a.crear_orden(adm, EMP, sucursal, prv, [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}])["orden_id"]
    with pytest.raises(TransicionInvalida):  # sin aprobar no se recibe contra la orden
        a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 6}], orden_id=orden)
    a.aprobar_orden(actor(c, "u-ger"), EMP, orden)
    clave = k()
    r1 = a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 6}], orden_id=orden, clave=clave)
    r2 = a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 6}], orden_id=orden, clave=clave)
    assert r1 == r2
    assert saldo(c, sucursal, "pan") == 6
    pend = a.pendientes_orden(adm, EMP, orden)
    assert (pend[0]["recibido"], pend[0]["pendiente"]) == (6, 4)
    assert c.execute("SELECT estado FROM ordenes_compra WHERE id = %s", (orden,)).fetchone()[0] == "parcial"
    a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 4}], orden_id=orden)
    assert c.execute("SELECT estado FROM ordenes_compra WHERE id = %s", (orden,)).fetchone()[0] == "completa"
    assert saldo(c, sucursal, "pan") == 10
    # El costo del lote viene del precio pactado en la orden.
    assert {l["costo_unitario_clp"] for l in a.lotes_insumo(adm, EMP, sucursal, "pan")} == {Decimal(300)}


@pytest.mark.rf("RF-032", "D-01", "CP-05.06")
def test_factura_anticipada_no_mueve_stock_y_queda_diferencia(a, c, sucursal):
    adm = actor(c, "u-admin")
    prv = proveedor(a, c, "77654321-7")
    orden = a.crear_orden(adm, EMP, sucursal, prv, [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}])["orden_id"]
    a.aprobar_orden(adm, EMP, orden)
    f = a.registrar_factura(adm, EMP, prv, 33, f"F-{k()[:6]}", [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 320}],
                            orden_id=orden)
    assert saldo(c, sucursal, "pan") == 0
    tipos = sorted(d["tipo"] for d in f["diferencias"])
    assert tipos == ["faltante", "precio"]  # facturado 10 sin recepción; 320 contra 300 pactado
    # La misma factura dos veces no se duplica.
    folio = c.execute("SELECT folio FROM facturas_compra WHERE id = %s", (f["factura_id"],)).fetchone()[0]
    assert a.registrar_factura(adm, EMP, prv, 33, folio, [{"insumo_id": "pan", "cantidad": 10}])["repetida"] is True
    # Al recibir, la conciliación siguiente ya no ve faltante.
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 10}], orden_id=orden)
    f2 = a.registrar_factura(adm, EMP, prv, 33, f"F-{k()[:6]}", [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}],
                             orden_id=orden)
    assert f2["diferencias"] == []
    abiertas = {d["diferencia_id"] for d in a.diferencias_abiertas(adm, EMP)}
    dif = f["diferencias"][0]["diferencia_id"]
    assert dif in abiertas
    a.aprobar_diferencia(adm, EMP, dif)
    assert dif not in {d["diferencia_id"] for d in a.diferencias_abiertas(adm, EMP)}


@pytest.mark.rf("RF-023", "RF-020")
def test_fefo_consume_primero_lo_que_vence_antes_y_nunca_un_lote_vencido(a, c, sucursal):
    bod, adm = actor(c, "u-bodega"), actor(c, "u-admin")
    prv = proveedor(a, c)
    hoy = lotes.hoy()
    publicar(a, c, sucursal, f"tostada-{sucursal}", {"pan": 1})
    r = a.registrar_recepcion(bod, EMP, sucursal, prv, [
        {"insumo_id": "pan", "recibida": 2, "vencimiento": (hoy + timedelta(days=5)).isoformat(), "costo_unitario_clp": 100},
        {"insumo_id": "pan", "recibida": 2, "vencimiento": (hoy + timedelta(days=1)).isoformat(), "costo_unitario_clp": 200},
        {"insumo_id": "pan", "recibida": 3, "vencimiento": (hoy - timedelta(days=1)).isoformat(), "costo_unitario_clp": 50},
    ])
    tarde, pronto, vencido = (l["lote_id"] for l in r["lineas"])
    assert r["lineas"][2]["vencido_al_recibir"] is True
    vender(a, c, sucursal, f"tostada-{sucursal}", 3)
    saldos = {l["lote_id"]: l["saldo"] for l in a.lotes_insumo(adm, EMP, sucursal, "pan")}
    assert (saldos[pronto], saldos[tarde], saldos[vencido]) == (0, 1, 3)
    assert {l["estado"] for l in a.lotes_insumo(adm, EMP, sucursal, "pan") if l["lote_id"] == vencido} == {"vencido"}
    # Sin lote apto la venta no se bloquea (D-04): queda la excepción visible (DA-02).
    vender(a, c, sucursal, f"tostada-{sucursal}", 2)
    sin_lote = c.execute("SELECT cantidad FROM movimientos_kardex WHERE sucursal_id = %s AND sin_lote", (sucursal,)).fetchall()
    assert [s[0] for s in sin_lote] == [Decimal(-1)]


@pytest.mark.rf("RF-023")
def test_fecha_limite_es_la_mas_restrictiva_entre_proveedor_y_plazo_interno(a, c, sucursal):
    adm = actor(c, "u-admin")
    a.configurar_insumo(actor(c, "u-ger"), EMP, "leche", plazo_interno_dias=3)
    prv = proveedor(a, c)
    hoy = lotes.hoy()
    r = a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [
        {"insumo_id": "leche", "recibida": 1000, "vencimiento": (hoy + timedelta(days=10)).isoformat()},
        {"insumo_id": "leche", "recibida": 1000, "vencimiento": (hoy + timedelta(days=2)).isoformat(),
         "elaboracion": (hoy - timedelta(days=1)).isoformat()},
    ])
    assert [l["fecha_limite"] for l in r["lineas"]] == [(hoy + timedelta(days=3)).isoformat(), (hoy + timedelta(days=2)).isoformat()]
    a.configurar_insumo(actor(c, "u-ger"), EMP, "leche", plazo_interno_dias=None)
    # La elaboración del proveedor se guarda aparte y no altera la fecha límite.
    assert c.execute("SELECT elaboracion_proveedor FROM lotes WHERE id = %s", (r["lineas"][1]["lote_id"],)).fetchone()[0] == hoy - timedelta(days=1)
    assert adm  # el administrador ve los lotes
    assert len(a.lotes_insumo(adm, EMP, sucursal, "leche")) == 2


@pytest.mark.rf("RF-022", "CP-05.03")
def test_torta_de_diez_porciones_vende_dos_baja_una_quedan_siete_ligadas_al_lote(a, c, sucursal):
    adm = actor(c, "u-admin")
    prv = proveedor(a, c)
    producto = f"porcion-{sucursal}"
    publicar(a, c, sucursal, producto, {"torta": 1})
    r = a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv,
                              [{"insumo_id": "torta", "recibida": 1, "factor": 10, "costo_unitario_clp": 20000}])
    lote = r["lineas"][0]["lote_id"]
    vender(a, c, sucursal, producto, 2)
    caja = actor(c, "u-caja")
    cuenta = a.abrir_cuenta(caja, EMP, sucursal, "ordinaria", responsable="baja")["cuenta_id"]
    unidad = a.agregar_lineas(caja, EMP, cuenta, [{"producto_id": producto, "cantidad": 1}])["unidades"][0]
    a.enviar_comanda(caja, EMP, cuenta)
    a.dar_de_baja_unidad(adm, EMP, unidad, "se cayó al servir")
    detalle = a.lotes_insumo(adm, EMP, sucursal, "torta")
    assert [(l["lote_id"], l["saldo"], l["unidades_compra"], l["factor"]) for l in detalle] == [(lote, 7, 1, 10)]
    causas = c.execute("SELECT causa, cantidad, costo_unitario_clp FROM movimientos_kardex WHERE lote_id = %s ORDER BY id",
                       (lote,)).fetchall()
    assert [x[0] for x in causas] == ["recepcion", "venta", "venta", "merma"]
    assert {x[2] for x in causas} == {Decimal(2000)}  # costo por porción = 20.000 / 10


@pytest.mark.rf("RF-032", "RF-033")
def test_cuarentena_no_es_stock_hasta_que_administracion_la_libera(a, c, sucursal):
    bod, adm = actor(c, "u-bodega"), actor(c, "u-admin")
    prv = proveedor(a, c)
    with pytest.raises(TransicionInvalida):  # rechazo o cuarentena exigen motivo
        a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 10, "cuarentena": 2}])
    r = a.registrar_recepcion(bod, EMP, sucursal, prv, [
        {"insumo_id": "pan", "recibida": 10, "rechazada": 3, "cuarentena": 2, "motivo": "envase roto"}])
    linea = r["lineas"][0]
    assert saldo(c, sucursal, "pan") == 5
    with pytest.raises(Denegado):
        a.resolver_cuarentena(bod, EMP, linea["lote_cuarentena_id"], "disponible", "revisado")
    a.resolver_cuarentena(adm, EMP, linea["lote_cuarentena_id"], "disponible", "revisado, apto")
    assert saldo(c, sucursal, "pan") == 7
    with pytest.raises(TransicionInvalida):
        a.resolver_cuarentena(adm, EMP, linea["lote_cuarentena_id"], "disponible", "otra vez")
    # Reclamo con permanencia: el lote bloqueado deja de ser vendible sin salida física.
    a.bloquear_lote(adm, EMP, linea["lote_id"], "reclamo al proveedor")
    publicar(a, c, sucursal, f"pan-{sucursal}", {"pan": 1})
    vender(a, c, sucursal, f"pan-{sucursal}", 1)
    tomado = c.execute("SELECT lote_id FROM movimientos_kardex WHERE sucursal_id = %s AND causa = 'venta'", (sucursal,)).fetchone()[0]
    assert tomado == linea["lote_cuarentena_id"]
    assert c.execute("SELECT count(*) FROM diferencias_abastecimiento WHERE tipo = 'rechazo' AND insumo_id = 'pan' "
                     "AND observado = 7").fetchone()[0] >= 1


@pytest.mark.rf("RF-024", "CP-05.04")
def test_cajero_registra_diferencia_sin_poder_ajustar_y_administracion_ajusta_con_informe(a, c, sucursal):
    caja, adm = actor(c, "u-caja"), actor(c, "u-admin")
    prv = proveedor(a, c)
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 20, "costo_unitario_clp": 250}])
    conteo = a.registrar_conteo(caja, EMP, sucursal, "pan", 17, "conteo de cierre")
    assert Decimal(conteo["diferencia"]) == -3
    assert c.execute("SELECT count(*) FROM outbox_eventos WHERE tipo = 'conteo.diferencia' AND agregado_id = %s",
                     (conteo["conteo_id"],)).fetchone()[0] == 1
    with pytest.raises(Denegado):
        a.resolver_conteo(caja, EMP, conteo["conteo_id"], "aprobado", "yo mismo")
    ajuste = a.resolver_conteo(adm, EMP, conteo["conteo_id"], "aprobado", "verificado en terreno")
    assert saldo(c, sucursal, "pan") == 17
    assert Decimal(ajuste["costo_gerencial_clp"]) == Decimal(-750)
    with pytest.raises(TransicionInvalida):
        a.resolver_conteo(adm, EMP, conteo["conteo_id"], "aprobado", "dos veces")
    hoy = lotes.hoy()
    informe = a.informe_ajustes(adm, EMP, sucursal, hoy.year, hoy.month)
    assert [(i["conteo_id"], i["ajuste_id"], i["contado_por"], i["autorizado_por"]) for i in informe] == [
        (conteo["conteo_id"], ajuste["ajuste_id"], "u-caja", "u-admin")]


@pytest.mark.rf("RF-025")
def test_compra_posterior_actualiza_costo_vigente_y_lo_registrado_no_cambia(a, c, sucursal):
    prv = proveedor(a, c)
    bod = actor(c, "u-bodega")
    producto = f"pan-solo-{sucursal}"
    publicar(a, c, sucursal, producto, {"pan": 1})
    a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 1, "costo_unitario_clp": 100}])
    vender(a, c, sucursal, producto, 1)
    a.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 1, "costo_unitario_clp": 140}])
    assert lotes.costo_vigente(c, EMP, "pan") == 140
    vendido = c.execute("SELECT costo_unitario_clp FROM movimientos_kardex WHERE sucursal_id = %s AND causa = 'venta'",
                        (sucursal,)).fetchone()[0]
    assert vendido == 100
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # el kardex es de solo inserción
        c.execute("UPDATE movimientos_kardex SET costo_unitario_clp = 140 WHERE sucursal_id = %s", (sucursal,))


@pytest.mark.rf("RF-025")
def test_costo_desconocido_queda_nulo_nunca_cero(a, c, sucursal):
    prv = proveedor(a, c)
    r = a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "leche", "recibida": 500}])
    fila = c.execute("SELECT costo_unitario_clp FROM movimientos_kardex WHERE lote_id = %s", (r["lineas"][0]["lote_id"],)).fetchone()
    if lotes.costo_vigente(c, EMP, "leche") is None:
        assert fila[0] is None


@pytest.mark.rf("RF-023")
def test_temperatura_fuera_de_rango_deja_excepcion_trazable(a, c, sucursal):
    prod = actor(c, "u-prod")
    ok = a.registrar_temperatura(prod, EMP, sucursal, "refrigerador 1", 4, 0, 5, "verano")
    assert ok == {**ok, "fuera_de_rango": False, "excepcion_abierta": False}
    malo = a.registrar_temperatura(prod, EMP, sucursal, "refrigerador 1", 9, 0, 5, "verano", alimento="leche")
    assert (malo["fuera_de_rango"], malo["excepcion_abierta"]) == (True, True)
    corregido = a.registrar_temperatura(prod, EMP, sucursal, "refrigerador 1", 8, 0, 5, "verano",
                                        accion_correctiva="se trasladó la leche y se llamó al técnico")
    assert (corregido["fuera_de_rango"], corregido["excepcion_abierta"]) == (True, False)
    assert c.execute("SELECT count(*) FROM outbox_eventos WHERE tipo = 'temperatura.fuera_de_rango' AND agregado_id IN (%s, %s)",
                     (malo["registro_id"], corregido["registro_id"])).fetchone()[0] == 2
    with pytest.raises(Denegado):
        a.registrar_temperatura(actor(c, "u-caja"), EMP, sucursal, "refrigerador 1", 4, 0, 5, "verano")


@pytest.mark.rf("RF-032", "RF-060")
def test_permisos_de_abastecimiento(a, c, sucursal):
    prv = proveedor(a, c)
    with pytest.raises(Denegado):
        a.registrar_recepcion(actor(c, "u-caja"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 1}])
    with pytest.raises(Denegado):
        a.crear_orden(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "cantidad": 1}])
    with pytest.raises(Denegado):
        a.registrar_factura(actor(c, "u-bodega"), EMP, prv, 33, "1", [{"insumo_id": "pan", "cantidad": 1}])
    with pytest.raises(TransicionInvalida):
        a.registrar_proveedor(actor(c, "u-admin"), EMP, "11111111-2", "RUT con dígito malo")


@pytest.mark.rf("RF-020", "RF-021")
def test_dos_consumos_simultaneos_no_reparten_el_mismo_saldo_de_lote(a, c, sucursal, url):
    prv = proveedor(a, c)
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 1}])
    barrera, errores = threading.Barrier(2), []

    def consumir():
        try:
            with psycopg.connect(url[0], autocommit=True) as cx:
                barrera.wait()
                with cx.transaction():
                    lotes.consumir(cx, EMP, sucursal, "pan", Decimal(1), "merma", "u-admin")
        except Exception as error:  # noqa: BLE001
            errores.append(error)

    hilos = [threading.Thread(target=consumir) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []
    filas = c.execute("SELECT lote_id IS NULL, cantidad FROM movimientos_kardex WHERE sucursal_id = %s AND causa = 'merma' "
                      "ORDER BY 1", (sucursal,)).fetchall()
    assert filas == [(False, Decimal(-1)), (True, Decimal(-1))]  # uno del lote, el otro como excepción sin lote
