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
                        "u-fin": "finanzas", "u-ger": "gerencia", "u-compras": "compras"}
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
                  (uid, EMP, None if rol in ("administracion", "finanzas", "gerencia", "compras") else suc, rol))
    return suc


@pytest.fixture
def a(c):
    return Abastecimiento(c)


def actor(c, uid):
    return cargar_actor(c, uid)


def k():
    return uuid.uuid4().hex


def rut_nuevo() -> str:
    """RUT sintético válido y distinto por prueba: la conciliación mira todo lo del proveedor."""
    cuerpo = 60_000_000 + uuid.uuid4().int % 9_000_000
    suma, factor = 0, 2
    for d in reversed(str(cuerpo)):
        suma += int(d) * factor
        factor = 2 if factor == 7 else factor + 1
    dv = 11 - suma % 11
    return f"{cuerpo}-{'0' if dv == 11 else 'K' if dv == 10 else dv}"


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
    prv = proveedor(a, c, rut_nuevo())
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
    # Al recibir, la factura anticipada queda cubierta; una segunda factura por lo mismo es un cobro duplicado.
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 10}], orden_id=orden)
    f2 = a.registrar_factura(adm, EMP, prv, 33, f"F-{k()[:6]}", [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}],
                             orden_id=orden)
    assert [(d["tipo"], Decimal(d["observado"])) for d in f2["diferencias"]] == [("faltante", 0)]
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


def _xml_factura(folio, cantidad, rut):
    return (
        "<EnvioDTE><SetDTE><DTE><Documento><Encabezado><IdDoc><TipoDTE>33</TipoDTE>"
        f"<Folio>{folio}</Folio><FchEmis>2026-12-01</FchEmis></IdDoc><Emisor><RUTEmisor>{rut}</RUTEmisor>"
        "<RznSoc>Panadería Sintética</RznSoc></Emisor><Totales><MntTotal>3000</MntTotal></Totales></Encabezado>"
        "<Detalle><CdgItem><TpoCodigo>INT</TpoCodigo><VlrCodigo>PAN-01</VlrCodigo></CdgItem><NmbItem>Pan  Marraqueta</NmbItem>"
        f"<QtyItem>{cantidad}</QtyItem><PrcItem>300</PrcItem><MontoItem>{300 * cantidad}</MontoItem></Detalle>"
        "</Documento></DTE></SetDTE></EnvioDTE>").encode("utf-8")


@pytest.mark.rf("RF-070", "RF-032", "CP-05.06")
def test_item_de_xml_sin_insumo_se_asocia_una_vez_y_la_siguiente_factura_lo_reconoce(a, c, sucursal):
    adm = actor(c, "u-admin")
    rut = rut_nuevo()
    prv = proveedor(a, c, rut)
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 10, "costo_unitario_clp": 300}])
    folio = str(uuid.uuid4().int % 10**9)
    r = a.registrar_factura_xml(adm, EMP, _xml_factura(folio, 10, rut), {})
    assert len(r) == 1 and [d["tipo"] for d in r[0]["diferencias"]] == ["sin_insumo"]
    dif = r[0]["diferencias"][0]["diferencia_id"]
    abierta = next(d for d in a.diferencias_abiertas(adm, EMP) if d["diferencia_id"] == dif)
    assert (abierta["item"], abierta["descripcion"], abierta["folio"]) == ("pan-01", "Pan  Marraqueta", folio)
    with pytest.raises(Denegado):
        a.asociar_item(actor(c, "u-caja"), EMP, dif, "pan")
    asociado = a.asociar_item(adm, EMP, dif, "pan")
    assert asociado["diferencias"] == []  # 10 facturados = 10 recibidos conformes
    with pytest.raises(TransicionInvalida):
        a.asociar_item(adm, EMP, dif, "pan")
    assert {"item": "pan-01", "insumo_id": "pan", "factor": Decimal(1)} in a.equivalencias(adm, EMP, prv)
    # La siguiente factura del mismo proveedor ya reconoce el ítem y concilia: se facturan 12, se recibieron 10.
    r2 = a.registrar_factura_xml(adm, EMP, _xml_factura(str(int(folio) + 1), 12, rut), {})
    # Lo facturado antes (la línea asociada) ya cubrió los 10 recibidos: los 12 nuevos no tienen recepción.
    assert [(d["tipo"], d["insumo_id"], Decimal(d["observado"])) for d in r2[0]["diferencias"]] == [("faltante", "pan", 0)]
    # Repetir el mismo XML no duplica la factura.
    assert a.registrar_factura_xml(adm, EMP, _xml_factura(folio, 10, rut), {})[0]["repetida"] is True
    # Ninguna factura movió inventario.
    assert saldo(c, sucursal, "pan") == 10


@pytest.mark.rf("RF-032", "CP-05.06")
def test_entrega_facturada_en_dos_facturas_no_deja_diferencia_falsa(a, c, sucursal):
    adm = actor(c, "u-admin")
    prv = proveedor(a, c, rut_nuevo())
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "leche", "recibida": 8, "costo_unitario_clp": 1000}])
    f1 = a.registrar_factura(adm, EMP, prv, 33, f"L-{k()[:8]}", [{"insumo_id": "leche", "cantidad": 2, "precio_unitario_clp": 1000}])
    assert [(d["tipo"], Decimal(d["observado"])) for d in f1["diferencias"]] == [("excedente", 8)]  # quedan 6 sin facturar
    f2 = a.registrar_factura(adm, EMP, prv, 33, f"L-{k()[:8]}", [{"insumo_id": "leche", "cantidad": 6, "precio_unitario_clp": 1000}])
    assert f2["diferencias"] == []


def _xml_nota_credito(folio, folio_factura, monto, rut):
    return (
        "<EnvioDTE><SetDTE><DTE><Documento><Encabezado><IdDoc><TipoDTE>61</TipoDTE>"
        f"<Folio>{folio}</Folio><FchEmis>2026-12-05</FchEmis></IdDoc><Emisor><RUTEmisor>{rut}</RUTEmisor>"
        f"<RznSoc>Panadería Sintética</RznSoc></Emisor><Totales><MntTotal>{monto}</MntTotal></Totales></Encabezado>"
        "<Detalle><NmbItem>Devolución pan</NmbItem><QtyItem>2</QtyItem><PrcItem>300</PrcItem><MontoItem>600</MontoItem></Detalle>"
        f"<Referencia><NroLinRef>1</NroLinRef><TpoDocRef>33</TpoDocRef><FolioRef>{folio_factura}</FolioRef>"
        "<RazonRef>Pan rechazado en la recepción</RazonRef></Referencia>"
        "</Documento></DTE></SetDTE></EnvioDTE>").encode("utf-8")


@pytest.mark.rf("RF-033", "D-01")
def test_reclamo_se_cierra_con_la_nota_de_credito_del_xml_y_no_mueve_inventario(a, c, sucursal):
    adm, fin = actor(c, "u-admin"), actor(c, "u-fin")
    rut = rut_nuevo()
    prv = proveedor(a, c, rut)
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv,
                          [{"insumo_id": "pan", "recibida": 10, "rechazada": 2, "motivo": "pan quemado", "costo_unitario_clp": 300}])
    folio = str(uuid.uuid4().int % 10**9)
    factura = a.registrar_factura(adm, EMP, prv, 33, folio, [{"insumo_id": "pan", "cantidad": 10, "precio_unitario_clp": 300}],
                                  monto_total_clp=3000)
    faltante = next(d for d in factura["diferencias"] if d["tipo"] == "faltante")  # 10 facturados, 8 recibidos conformes
    stock_antes = saldo(c, sucursal, "pan")
    # Caja y bodega no reclaman; finanzas sí. Sin motivo o por más que la factura, no.
    with pytest.raises(Denegado):
        a.abrir_reclamo(actor(c, "u-bodega"), EMP, factura["factura_id"], 600, "pan quemado")
    with pytest.raises(TransicionInvalida):
        a.abrir_reclamo(fin, EMP, factura["factura_id"], 600, "  ")
    with pytest.raises(TransicionInvalida):
        a.abrir_reclamo(fin, EMP, factura["factura_id"], 3001, "más que la factura")
    clave = k()
    reclamo = a.abrir_reclamo(fin, EMP, factura["factura_id"], 600, "2 panes quemados facturados",
                              diferencia_id=faltante["diferencia_id"], clave=clave)
    assert a.abrir_reclamo(fin, EMP, factura["factura_id"], 600, "2 panes quemados facturados",
                           diferencia_id=faltante["diferencia_id"], clave=clave) == reclamo  # reintento: el mismo
    with pytest.raises(TransicionInvalida):  # la misma diferencia no se reclama dos veces
        a.abrir_reclamo(fin, EMP, factura["factura_id"], 600, "otra vez", diferencia_id=faltante["diferencia_id"])
    assert [r["reclamo_id"] for r in a.reclamos(actor(c, "u-ger"), EMP) if r["factura_id"] == factura["factura_id"]] == [reclamo["reclamo_id"]]

    # El proveedor manda su nota de crédito en el XML del SII: rebaja la factura y cierra el reclamo.
    nc = a.registrar_factura_xml(adm, EMP, _xml_nota_credito(f"9{folio}", f"000{folio}", 600, rut), {})
    assert len(nc) == 1 and nc[0]["factura_id"] == factura["factura_id"] and nc[0]["reclamo_id"] == reclamo["reclamo_id"]
    assert nc[0]["estado_reclamo"] == "acreditado" and nc[0]["saldo_factura_clp"] == 2400
    assert a.registrar_factura_xml(adm, EMP, _xml_nota_credito(f"9{folio}", folio, 600, rut), {})[0]["repetida"] is True
    cuenta = next(f for f in a.facturas_con_saldo(fin, EMP, proveedor_id=prv) if f["factura_id"] == factura["factura_id"])
    assert (cuenta["monto_total_clp"], cuenta["notas_credito_clp"], cuenta["saldo_clp"], cuenta["reclamos_abiertos"]) == (3000, 600, 2400, 0)
    assert saldo(c, sucursal, "pan") == stock_antes  # la nota de crédito no toca el inventario
    assert reclamo["reclamo_id"] not in [r["reclamo_id"] for r in a.reclamos(fin, EMP)]
    # Un reclamo cerrado no se puede desistir ni editar; la nota de crédito no se borra.
    with pytest.raises(TransicionInvalida):
        a.desistir_reclamo(adm, EMP, reclamo["reclamo_id"], "ya no")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE reclamos_compra SET monto_clp = 1 WHERE empresa_id = %s AND id = %s", (EMP, reclamo["reclamo_id"]))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM notas_credito_compra WHERE empresa_id = %s AND id = %s", (EMP, nc[0]["nota_credito_id"]))


@pytest.mark.rf("RF-033")
def test_nota_de_credito_no_supera_la_factura_y_el_reclamo_parcial_sigue_abierto(a, c, sucursal):
    adm, fin = actor(c, "u-admin"), actor(c, "u-fin")
    prv = proveedor(a, c, rut_nuevo())
    otro = proveedor(a, c, rut_nuevo())
    folio = str(uuid.uuid4().int % 10**9)
    fac = a.registrar_factura(adm, EMP, prv, 33, folio, [{"insumo_id": "pan", "cantidad": 5, "precio_unitario_clp": 200}],
                              monto_total_clp=1000)["factura_id"]
    rec = a.abrir_reclamo(fin, EMP, fac, 800, "precio distinto al acordado")["reclamo_id"]
    with pytest.raises(TransicionInvalida):  # sin factura registrada del proveedor no hay nota de crédito
        a.registrar_nota_credito(fin, EMP, prv, "NC-1", 100, folio_factura="999999999999")
    with pytest.raises(TransicionInvalida):  # la factura es de otro proveedor
        a.registrar_nota_credito(fin, EMP, otro, "NC-1", 100, factura_id=fac)
    with pytest.raises(TransicionInvalida):  # monto desconocido no es cero
        a.registrar_nota_credito(fin, EMP, prv, "NC-1", None, factura_id=fac)
    parcial = a.registrar_nota_credito(fin, EMP, prv, "NC-1", 500, factura_id=fac, motivo="primera parte", clave=k())
    assert (parcial["reclamo_id"], parcial["estado_reclamo"], parcial["saldo_factura_clp"]) == (rec, "abierto", 500)
    with pytest.raises(TransicionInvalida):  # 500 + 600 > 1000
        a.registrar_nota_credito(fin, EMP, prv, "NC-2", 600, factura_id=fac)
    resto = a.registrar_nota_credito(fin, EMP, prv, "NC-2", 300, factura_id=fac, reclamo_id=rec)
    assert resto["estado_reclamo"] == "acreditado" and resto["saldo_factura_clp"] == 200
    # Otro reclamo sobre lo que queda: Administración puede desistir con motivo; finanzas no.
    rec2 = a.abrir_reclamo(fin, EMP, fac, 200, "flete cobrado")["reclamo_id"]
    with pytest.raises(TransicionInvalida):
        a.abrir_reclamo(fin, EMP, fac, 201, "más que el saldo")
    with pytest.raises(Denegado):
        a.desistir_reclamo(fin, EMP, rec2, "acordado con el proveedor")
    with pytest.raises(TransicionInvalida):
        a.desistir_reclamo(adm, EMP, rec2, "")
    assert a.desistir_reclamo(adm, EMP, rec2, "acordado con el proveedor")["estado"] == "desistido"
    cerrado = next(r for r in a.reclamos(fin, EMP, solo_abiertos=False) if r["reclamo_id"] == rec2)
    assert (cerrado["estado"], cerrado["motivo_cierre"]) == ("desistido", "acordado con el proveedor")
    with pytest.raises(Denegado):  # caja no ve cuentas con proveedores
        a.facturas_con_saldo(actor(c, "u-caja"), EMP)


@pytest.mark.rf("RF-033")
def test_migracion_0109_se_revierte_y_se_vuelve_a_aplicar():
    """La reversión documentada quita reclamos y notas de crédito sin tocar facturas, y 0109 se aplica de nuevo."""
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0109_cafeteria_reclamos_notas_credito.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('reclamos_compra'), to_regclass('notas_credito_compra')").fetchone() == (None, None)
            assert c.execute("SELECT to_regclass('facturas_compra')").fetchone()[0] == "facturas_compra"
        assert aplicar_migraciones(_url(nombre)) == ["0109_cafeteria_reclamos_notas_credito"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-031")
def test_solicitud_de_bodega_se_convierte_en_orden_o_se_rechaza_con_motivo(a, c, sucursal):
    adm, bod = actor(c, "u-admin"), actor(c, "u-bodega")
    prv = proveedor(a, c, rut_nuevo())
    with pytest.raises(Denegado):  # caja no pide compras
        a.solicitar_compra(actor(c, "u-caja"), EMP, sucursal, [{"insumo_id": "pan", "cantidad": 5}])
    with pytest.raises(TransicionInvalida):
        a.solicitar_compra(bod, EMP, sucursal, [{"insumo_id": "pan", "cantidad": 5}, {"insumo_id": "pan", "cantidad": 1}])
    with pytest.raises(TransicionInvalida):
        a.solicitar_compra(bod, EMP, sucursal, [{"insumo_id": "pan", "cantidad": 0}])
    clave = k()
    sol = a.solicitar_compra(bod, EMP, sucursal, [{"insumo_id": "pan", "cantidad": 30}, {"insumo_id": "leche", "cantidad": 6}],
                             "se acaba el fin de semana", clave=clave)
    assert a.solicitar_compra(bod, EMP, sucursal, [{"insumo_id": "pan", "cantidad": 30}, {"insumo_id": "leche", "cantidad": 6}],
                              "se acaba el fin de semana", clave=clave) == sol
    pendientes = a.solicitudes(bod, EMP, sucursal)
    assert [s["solicitud_id"] for s in pendientes] == [sol["solicitud_id"]] and len(pendientes[0]["lineas"]) == 2
    with pytest.raises(Denegado):  # bodega pide, no convierte
        a.convertir_solicitud(bod, EMP, sol["solicitud_id"], prv)
    # Administración ajusta cantidades y fija precios al convertirla: queda una orden en borrador ligada a la solicitud.
    r = a.convertir_solicitud(adm, EMP, sol["solicitud_id"], prv,
                              [{"insumo_id": "pan", "cantidad": 24, "precio_unitario_clp": 300}, {"insumo_id": "leche", "cantidad": 6}])
    orden = c.execute("SELECT estado, solicitud_id FROM ordenes_compra WHERE empresa_id = %s AND id = %s", (EMP, r["orden_id"])).fetchone()
    assert orden == ("borrador", sol["solicitud_id"])
    assert [(l["insumo_id"], l["pedido"]) for l in a.pendientes_orden(adm, EMP, r["orden_id"])] == [("pan", 24), ("leche", 6)]
    assert a.solicitudes(bod, EMP, sucursal) == []
    with pytest.raises(TransicionInvalida):  # ya convertida
        a.convertir_solicitud(adm, EMP, sol["solicitud_id"], prv)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE solicitudes_compra SET motivo = 'otro' WHERE empresa_id = %s AND id = %s", (EMP, sol["solicitud_id"]))
    # Otra solicitud se rechaza con motivo y queda en el historial.
    otra = a.solicitar_compra(actor(c, "u-prod"), EMP, sucursal, [{"insumo_id": "torta", "cantidad": 2}])["solicitud_id"]
    with pytest.raises(TransicionInvalida):
        a.rechazar_solicitud(adm, EMP, otra, " ")
    assert a.rechazar_solicitud(adm, EMP, otra, "hay stock en la vitrina")["estado"] == "rechazada"
    historial = {s["solicitud_id"]: s for s in a.solicitudes(adm, EMP, sucursal, solo_pendientes=False)}
    assert historial[otra]["motivo_rechazo"] == "hay stock en la vitrina"
    assert historial[sol["solicitud_id"]]["orden_id"] == r["orden_id"]


def _xml_leche(folio, cajas, rut):
    return (
        "<EnvioDTE><SetDTE><DTE><Documento><Encabezado><IdDoc><TipoDTE>33</TipoDTE>"
        f"<Folio>{folio}</Folio><FchEmis>2026-12-08</FchEmis></IdDoc><Emisor><RUTEmisor>{rut}</RUTEmisor>"
        "<RznSoc>Lácteos Sintéticos</RznSoc></Emisor><Totales><MntTotal>24000</MntTotal></Totales></Encabezado>"
        "<Detalle><CdgItem><TpoCodigo>INT</TpoCodigo><VlrCodigo>LCH-12</VlrCodigo></CdgItem><NmbItem>Leche entera caja 12 x 1 L</NmbItem>"
        f"<QtyItem>{cajas}</QtyItem><UnmdItem>CJ</UnmdItem><PrcItem>12000</PrcItem><MontoItem>{12000 * cajas}</MontoItem></Detalle>"
        "</Documento></DTE></SetDTE></EnvioDTE>").encode("utf-8")


@pytest.mark.rf("RF-070", "RF-032", "RF-025")
def test_factura_en_cajas_se_convierte_a_la_unidad_recibida_con_el_factor_del_item(a, c, sucursal):
    adm = actor(c, "u-admin")
    rut = rut_nuevo()
    prv = proveedor(a, c, rut)
    # Bodega recibe 24 litros (unidad de compra = 1 litro); el proveedor factura 2 cajas de 12.
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "leche", "recibida": 24, "factor": 1000}])
    folio = str(uuid.uuid4().int % 10**9)
    r = a.registrar_factura_xml(adm, EMP, _xml_leche(folio, 2, rut), {})
    dif = r[0]["diferencias"][0]["diferencia_id"]
    with pytest.raises(TransicionInvalida):
        a.asociar_item(adm, EMP, dif, "leche", factor=0)
    asociado = a.asociar_item(adm, EMP, dif, "leche", factor=12)
    assert asociado["diferencias"] == [] and asociado["factor"] == 12  # 2 cajas x 12 = 24 recibidos
    assert {"item": "lch-12", "insumo_id": "leche", "factor": Decimal(12)} in a.equivalencias(adm, EMP, prv)
    # La siguiente factura convierte sola: 3 cajas = 36 litros facturados, precio por litro = 12000 / 12.
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, prv, [{"insumo_id": "leche", "recibida": 36, "factor": 1000}])
    r2 = a.registrar_factura_xml(adm, EMP, _xml_leche(str(int(folio) + 1), 3, rut), {})
    assert r2[0]["diferencias"] == []
    linea = c.execute("SELECT cantidad, precio_unitario_clp, cantidad_documento, unidad_documento, precio_documento_clp, factor "
                      "FROM factura_lineas WHERE empresa_id = %s AND factura_id = %s", (EMP, r2[0]["factura_id"])).fetchone()
    assert linea == (Decimal(36), Decimal(1000), Decimal(3), "CJ", Decimal(12000), Decimal(12))
    ultimo = c.execute("SELECT costo_unitario_clp FROM precios_compra WHERE empresa_id = %s AND referencia = %s",
                       (EMP, r2[0]["factura_id"])).fetchone()[0]
    assert ultimo == 1000  # el precio comparable queda por unidad de compra, no por caja


@pytest.mark.rf("RF-031", "RF-070")
def test_migracion_0110_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0110_cafeteria_solicitud_compra_unidades.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            # 0114 depende de las solicitudes: se revierte primero.
            c.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0114_cafeteria_registro_bodega.sql").read_text(encoding="utf-8"))
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('solicitudes_compra')").fetchone()[0] is None
            assert c.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'factura_lineas' "
                             "AND column_name = 'factor'").fetchone()[0] == 0
        assert aplicar_migraciones(_url(nombre)) == ["0110_cafeteria_solicitud_compra_unidades", "0114_cafeteria_registro_bodega"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def _recibir_leche(a, c, suc, prv, litros):
    """Entra leche en ml (unidad del insumo): 1 unidad de compra = 1 litro = 1000 ml."""
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, suc, prv, [{"insumo_id": "leche", "recibida": litros, "factor": 1000}])


@pytest.mark.rf("RF-031", "RF-020")
def test_sugerencia_de_compra_por_reposicion_y_autorizacion_por_dos_caminos(a, c, sucursal):
    adm, compras, fin = actor(c, "u-admin"), actor(c, "u-compras"), actor(c, "u-fin")
    pasteleria = proveedor(a, c, rut_nuevo())
    _recibir_leche(a, c, sucursal, pasteleria, 3)  # quedan 3000 ml
    a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, pasteleria, [{"insumo_id": "torta", "recibida": 1, "factor": 10}])
    with pytest.raises(Denegado):  # bodega no configura
        a.configurar_reposicion(actor(c, "u-bodega"), EMP, sucursal, "leche", minimo=5000, objetivo=12000, canal="compras")
    with pytest.raises(TransicionInvalida):  # directo sin proveedor habitual
        a.configurar_reposicion(adm, EMP, sucursal, "torta", minimo=4, objetivo=20, canal="directo")
    with pytest.raises(TransicionInvalida):
        a.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=5000, objetivo=1000, canal="compras")
    # Leche: mínimo 5 L, ideal 12 L, se compra por litro y la pide Enrique. Torta: mínimo 15 porciones, ideal 30,
    # se compra entera (10 porciones) directo a la pastelería.
    a.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=5000, objetivo=12000, canal="compras", factor_compra=1000)
    a.configurar_reposicion(adm, EMP, sucursal, "torta", minimo=15, objetivo=30, canal="directo", proveedor_id=pasteleria,
                            factor_compra=10)
    a.configurar_reposicion(adm, EMP, sucursal, "pan", minimo=0, objetivo=50, canal="compras")  # sin saldo bajo el mínimo: 0 <= 0
    sugerida = {s["insumo_id"]: s for s in a.sugerencia_compra(actor(c, "u-bodega"), EMP, sucursal)}
    assert sugerida["leche"]["sugerido"] == 9      # (12000 - 3000) / 1000
    assert sugerida["torta"]["sugerido"] == 2      # (30 - 10) / 10
    assert sugerida["pan"]["sugerido"] == 50
    # El administrador valida: cambia la leche a 10, deja la torta y quita el pan.
    with pytest.raises(Denegado):
        a.autorizar_sugerencia(actor(c, "u-bodega"), EMP, sucursal, [{"insumo_id": "torta", "cantidad": 2}])
    with pytest.raises(TransicionInvalida):
        a.autorizar_sugerencia(adm, EMP, sucursal, [{"insumo_id": "fruta-sin-config", "cantidad": 1}])
    clave = k()
    lineas = [{"insumo_id": "leche", "cantidad": 10}, {"insumo_id": "torta", "cantidad": 2, "precio_unitario_clp": 18000},
              {"insumo_id": "pan", "cantidad": 0}]
    r = a.autorizar_sugerencia(adm, EMP, sucursal, lineas, clave=clave)
    assert a.autorizar_sugerencia(adm, EMP, sucursal, lineas, clave=clave) == r  # reintento: no duplica
    assert len(r["ordenes"]) == 1 and r["ordenes"][0]["estado"] == "aprobada" and r["solicitud_id"]
    orden = r["ordenes"][0]["orden_id"]
    assert c.execute("SELECT canal, origen, estado FROM ordenes_compra WHERE empresa_id = %s AND id = %s",
                     (EMP, orden)).fetchone() == ("directo", "sugerida", "aprobada")
    assert c.execute("SELECT cantidad, cantidad_sugerida FROM solicitud_lineas WHERE empresa_id = %s AND solicitud_id = %s",
                     (EMP, r["solicitud_id"])).fetchall() == [(Decimal(10), Decimal(9))]
    # Lo pedido ya no se vuelve a sugerir: leche 3 L + 10 en camino supera el ideal; torta 2 enteras en camino.
    assert {s["insumo_id"] for s in a.sugerencia_compra(adm, EMP, sucursal)} == {"pan"}
    # El pedido de leche le llega a Enrique ya aprobado: solo lo recibe (no aprueba ni convierte).
    assert c.execute("SELECT estado, resuelto_por FROM solicitudes_compra WHERE empresa_id = %s AND id = %s",
                     (EMP, r["solicitud_id"])).fetchone() == ("autorizada", "u-admin")
    bandeja = a.pedidos_a_compras(compras, EMP)
    assert [(p["pedido_id"], [(d["insumo"], d["cantidad"]) for d in p["detalle"]]) for p in bandeja] ==         [(r["solicitud_id"], [("Leche", Decimal(10))])]
    for accion in (lambda: a.convertir_solicitud(compras, EMP, r["solicitud_id"], pasteleria),
                   lambda: a.aprobar_orden(compras, EMP, orden),
                   lambda: a.solicitar_compra(compras, EMP, sucursal, [{"insumo_id": "pan", "cantidad": 1}])):
        with pytest.raises((Denegado, TransicionInvalida)):
            accion()
    with pytest.raises(Denegado):  # bodega no ve la bandeja del encargado
        a.pedidos_a_compras(actor(c, "u-bodega"), EMP)
    # Contabilidad ve los dos desde la autorización, con el detalle, y queda el aviso de ambos.
    vistos = {p["id"]: p for p in a.pedidos_para_contabilidad(fin, EMP)}
    assert vistos[orden]["canal"] == "directo" and vistos[orden]["monto_estimado_clp"] == 36000
    assert vistos[r["solicitud_id"]]["tipo"] == "pedido_compras" and vistos[r["solicitud_id"]]["estado"] == "autorizada"
    assert vistos[r["solicitud_id"]]["monto_estimado_clp"] is None
    assert [d["insumo"] for d in vistos[orden]["detalle"]] == ["Torta"]
    avisos = {t for (t,) in c.execute("SELECT tipo FROM outbox_eventos WHERE empresa_id = %s AND agregado_id IN (%s, %s)",
                                      (EMP, orden, r["solicitud_id"])).fetchall()}
    assert avisos == {"pedido_directo_autorizado", "pedido_compras_autorizado"}
    with pytest.raises(Denegado):  # bodega no ve la contabilidad de compras
        a.pedidos_para_contabilidad(actor(c, "u-bodega"), EMP)


@pytest.mark.rf("RF-031")
def test_migracion_0111_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0111_cafeteria_reposicion_sugerida.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('cafeteria_reposicion')").fetchone()[0] is None
        assert aplicar_migraciones(_url(nombre)) == ["0111_cafeteria_reposicion_sugerida"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


# ------------------------------------------------------------------ registro de bodega (ADR-0012)
def _kardex(c, suc):
    return dict(c.execute("SELECT insumo_id, sum(cantidad) FROM movimientos_kardex WHERE sucursal_id = %s GROUP BY 1", (suc,)).fetchall())


def _en_bodega(b, quien, suc, insumo):
    return next(x for x in b.resumen(quien, EMP, suc)["insumos"] if x["insumo_id"] == insumo)


@pytest.mark.rf("RF-032", "RF-004", "RF-060")
def test_bodega_anota_lo_que_llega_y_lo_que_cualquiera_saca_sin_tocar_el_inventario(a, c, sucursal):
    from servicio.cafeteria.bodega import Bodega

    b, bod = Bodega(c), actor(c, "u-bodega")
    rec = a.registrar_recepcion(bod, EMP, sucursal, proveedor(a, c, rut_nuevo()), [
        {"insumo_id": "leche", "recibida": 6, "rechazada": 1, "cuarentena": 2, "motivo": "caja golpeada", "factor": 1000}])
    leche = _en_bodega(b, bod, sucursal, "leche")
    assert leche["saldo"] == 3000 and leche["contenido_envase"] == 1000  # ni lo rechazado ni la cuarentena entran
    a.resolver_cuarentena(actor(c, "u-admin"), EMP, rec["lineas"][0]["lote_cuarentena_id"], "disponible", "revisada, está bien")
    assert _en_bodega(b, bod, sucursal, "leche")["saldo"] == 5000
    antes = _kardex(c, sucursal)
    clave = uuid.uuid4().hex
    r = b.sacar(actor(c, "u-prod"), EMP, sucursal, "leche", 2, en_envases=True, clave=clave)
    assert b.sacar(actor(c, "u-prod"), EMP, sucursal, "leche", 2, en_envases=True, clave=clave) == r  # reintento: no duplica
    for uid in ("u-caja", "u-bodega", "u-admin", "u-compras"):  # cualquier trabajador
        b.sacar(actor(c, uid), EMP, sucursal, "leche", 500)
    assert _en_bodega(b, bod, sucursal, "leche")["saldo"] == 1000
    assert _kardex(c, sucursal) == antes  # el consumo se descuenta al vender, no aquí
    with pytest.raises(Denegado):  # finanzas solo mira
        b.sacar(actor(c, "u-fin"), EMP, sucursal, "leche", 1)
    for mala in (0, -1, "abc", "NaN", "Infinity"):
        with pytest.raises(TransicionInvalida):
            b.sacar(bod, EMP, sucursal, "leche", mala)
    # Sacar más de lo anotado no se rechaza: es un hecho; el saldo negativo avisa que faltó un ingreso.
    assert Decimal(b.sacar(bod, EMP, sucursal, "leche", 1500, nota="para el desayuno")["saldo"]) == -500
    with pytest.raises(Denegado):
        b.contar(actor(c, "u-caja"), EMP, sucursal, "leche", 100, "conteo")
    with pytest.raises(TransicionInvalida):
        b.contar(bod, EMP, sucursal, "leche", 100, " ")
    assert b.contar(bod, EMP, sucursal, "leche", 2000, "conteo de bodega")["saldo"] == "2000"
    assert _en_bodega(b, bod, sucursal, "leche")["saldo"] == 2000
    movs = b.resumen(bod, EMP, sucursal)["movimientos"]
    assert [m["tipo"] for m in movs[:2]] == ["conteo", "salida"]
    assert movs[1]["nota"] == "para el desayuno" and movs[1]["usuario"] == "u-bodega"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM bodega_movimientos WHERE id = %s", (movs[0]["id"],))


@pytest.mark.rf("RF-032")
def test_lo_que_no_se_guarda_en_bodega_no_entra_al_registro(a, c, sucursal):
    from servicio.cafeteria.bodega import Bodega

    b, adm = Bodega(c), actor(c, "u-admin")
    with pytest.raises(Denegado):
        b.configurar(actor(c, "u-bodega"), EMP, "pan", False)
    b.configurar(adm, EMP, "pan", False)  # como la fruta, la verdura o la masa
    try:
        a.registrar_recepcion(actor(c, "u-bodega"), EMP, sucursal, proveedor(a, c, rut_nuevo()), [{"insumo_id": "pan", "recibida": 5}])
        pan = _en_bodega(b, adm, sucursal, "pan")
        assert pan["guardado"] is False and pan["saldo"] == 0
        assert _kardex(c, sucursal)["pan"] == 5  # al inventario sí entra
        with pytest.raises(TransicionInvalida):
            b.sacar(adm, EMP, sucursal, "pan", 1)
    finally:
        b.configurar(adm, EMP, "pan", True)


@pytest.mark.rf("RF-031", "RF-032")
def test_lo_que_trae_el_encargado_de_compras_cierra_su_pedido_y_vuelve_a_sugerirse(a, c, sucursal):
    adm, bod = actor(c, "u-admin"), actor(c, "u-bodega")
    prv = proveedor(a, c, rut_nuevo())
    a.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=2000, objetivo=6000, factor_compra=1000, canal="compras")
    ped = a.autorizar_sugerencia(adm, EMP, sucursal, [{"insumo_id": "leche", "cantidad": 6}])["solicitud_id"]
    assert a.sugerencia_compra(adm, EMP, sucursal) == []  # ya está pedido
    por_recibir = a.pedidos_por_recibir(bod, EMP, sucursal)
    assert [(p["pedido_id"], p["lineas"][0]["cantidad"], p["lineas"][0]["factor"]) for p in por_recibir] == [(ped, 6, 1000)]
    una = [{"insumo_id": "leche", "recibida": 1, "factor": 1000}]
    a.registrar_recepcion(bod, EMP, sucursal, prv, una, pedido_id=ped)
    assert a.pedidos_por_recibir(bod, EMP, sucursal) == []
    assert ped not in [p["pedido_id"] for p in a.pedidos_a_compras(actor(c, "u-compras"), EMP)]
    assert [(s["insumo_id"], s["sugerido"]) for s in a.sugerencia_compra(adm, EMP, sucursal)] == [("leche", 5)]  # trajo 1: faltan 5
    with pytest.raises(TransicionInvalida):
        a.registrar_recepcion(bod, EMP, sucursal, prv, una, pedido_id=ped)
    assert _kardex(c, sucursal)["leche"] == 1000  # la recepción repetida no dejó nada a medias


@pytest.mark.rf("RF-032")
def test_migracion_0114_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0114_cafeteria_registro_bodega.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('bodega_movimientos'), to_regclass('pedidos_compras_recibidos')").fetchone() == (None, None)
        assert aplicar_migraciones(_url(nombre)) == ["0114_cafeteria_registro_bodega"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


# ------------------------------------------------------------------ cuentas por pagar y pagos a proveedores (RF-034)
def _factura_de(a, c, prv, total, vence=None, **extra):
    return a.registrar_factura(actor(c, "u-fin"), EMP, prv, 33, f"P-{k()[:8]}",
                               [{"insumo_id": "pan", "cantidad": 1, "precio_unitario_clp": total or 1}],
                               monto_total_clp=total, fecha_emision=lotes.hoy(), fecha_vencimiento=vence, **extra)["factura_id"]


def _de(resumen, factura_id):
    return next((f for f in resumen["facturas"] if f["factura_id"] == factura_id), None)


@pytest.mark.rf("RF-034", "RF-004", "RF-060")
def test_pago_parcial_anticipo_y_anulacion_cuadran_con_lo_que_se_debe(a, c, sucursal):
    from servicio.core.permisos import NoEncontrado
    from servicio.cafeteria.pagos_proveedores import CuentasPorPagar

    p, fin = CuentasPorPagar(c), actor(c, "u-fin")
    prv = proveedor(a, c, rut_nuevo())
    ayer, hoy = lotes.hoy() - timedelta(days=1), lotes.hoy()
    f1, f2 = _factura_de(a, c, prv, 10000, ayer), _factura_de(a, c, prv, 5000, hoy)
    antes = p.resumen(fin, EMP)["totales"]
    assert _de(p.resumen(fin, EMP), f1)["estado"] == "vencida" and _de(p.resumen(fin, EMP), f2)["estado"] == "pendiente"
    for uid in ("u-bodega", "u-caja", "u-ger", "u-compras"):  # gerencia y compras miran, no pagan
        with pytest.raises((Denegado, NoEncontrado)):
            p.registrar_pago(actor(c, uid), EMP, prv, fecha=hoy, medio="transferencia", comprobante="T-0", monto_clp=1)
    datos = dict(fecha=hoy, medio="transferencia", comprobante="T-100", monto_clp=12000,
                 aplicaciones=[{"factura_id": f1, "monto_clp": 4000}, {"factura_id": f2, "monto_clp": 5000}])
    clave = k()
    pago = p.registrar_pago(fin, EMP, prv, **datos, clave=clave)
    assert p.registrar_pago(fin, EMP, prv, **datos, clave=clave) == pago  # reintento: no se paga dos veces
    assert (pago["aplicado_clp"], pago["anticipo_clp"]) == (9000, 3000)
    r = p.resumen(fin, EMP)
    assert _de(r, f1)["saldo_clp"] == 6000 and _de(r, f2) is None  # f2 quedó pagada
    assert r["totales"]["por_pagar_clp"] == antes["por_pagar_clp"] - 9000
    assert r["totales"]["anticipos_clp"] == antes["anticipos_clp"] + 3000
    with pytest.raises(TransicionInvalida):  # mismo comprobante
        p.registrar_pago(fin, EMP, prv, **{**datos, "comprobante": "t-100", "aplicaciones": []})
    with pytest.raises(TransicionInvalida):  # más que lo que se debe
        p.registrar_pago(fin, EMP, prv, **{**datos, "comprobante": "T-101", "aplicaciones": [{"factura_id": f1, "monto_clp": 6001}]})
    otro = proveedor(a, c, rut_nuevo())
    with pytest.raises(NoEncontrado):  # la factura es de otro proveedor
        p.registrar_pago(fin, EMP, otro, **{**datos, "comprobante": "T-102", "aplicaciones": [{"factura_id": f1, "monto_clp": 1}]})
    with pytest.raises(TransicionInvalida):
        p.aplicar_anticipo(fin, EMP, pago["pago_id"], [{"factura_id": f1, "monto_clp": 3001}])
    assert p.aplicar_anticipo(fin, EMP, pago["pago_id"], [{"factura_id": f1, "monto_clp": 3000}])["anticipo_clp"] == 0
    assert _de(p.resumen(fin, EMP), f1)["saldo_clp"] == 3000
    anulado = p.anular_pago(fin, EMP, pago["pago_id"], "comprobante equivocado")
    assert anulado["anulado"] and anulado["anticipo_clp"] == 0
    r = p.resumen(fin, EMP)
    assert r["totales"] == antes and _de(r, f2)["saldo_clp"] == 5000  # todo vuelve a deberse
    for accion in (lambda: p.anular_pago(fin, EMP, pago["pago_id"], "otra vez el mismo"),
                   lambda: p.aplicar_anticipo(fin, EMP, pago["pago_id"], [{"factura_id": f1, "monto_clp": 1}])):
        with pytest.raises(TransicionInvalida):
            accion()
    # El comprobante de un pago anulado se puede volver a anotar bien.
    p.registrar_pago(fin, EMP, prv, **{**datos, "monto_clp": 10000, "aplicaciones": [{"factura_id": f1, "monto_clp": 10000}]})
    assert _de(p.resumen(fin, EMP), f1) is None
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM pagos_proveedor WHERE id = %s", (pago["pago_id"],))


@pytest.mark.rf("RF-034", "RF-033")
def test_lo_excepcional_de_las_cuentas_por_pagar_queda_a_la_vista(a, c, sucursal):
    from servicio.cafeteria.caja import DatoInvalido
    from servicio.cafeteria.pagos_proveedores import CuentasPorPagar

    p, fin, hoy = CuentasPorPagar(c), actor(c, "u-fin"), lotes.hoy()
    prv = proveedor(a, c, rut_nuevo())
    sin_total, pagada = _factura_de(a, c, prv, None), _factura_de(a, c, prv, 8000, hoy)
    f = _de(p.resumen(fin, EMP), sin_total)
    assert f["saldo_clp"] is None and {"sin_total", "sin_vencimiento"} <= set(f["alertas"])  # desconocido nunca es cero
    base = dict(fecha=hoy, medio="cheque", monto_clp=8000)
    with pytest.raises(TransicionInvalida):
        p.registrar_pago(fin, EMP, prv, **base, comprobante="C-01", aplicaciones=[{"factura_id": sin_total, "monto_clp": 1}])
    p.completar_factura(fin, EMP, sin_total, fecha_vencimiento=hoy, monto_total_clp=3000)
    assert _de(p.resumen(fin, EMP), sin_total)["saldo_clp"] == 3000
    with pytest.raises(TransicionInvalida):  # un total conocido no cambia
        p.completar_factura(fin, EMP, sin_total, monto_total_clp=1)
    with pytest.raises(DatoInvalido):
        p.registrar_pago(fin, EMP, prv, **{**base, "fecha": hoy + timedelta(days=1)}, comprobante="C-02")
    with pytest.raises(DatoInvalido):
        p.registrar_pago(fin, EMP, prv, **base, comprobante="C-03", aplicaciones=[{"factura_id": pagada, "monto_clp": 8001}])
    folio = _de(p.resumen(fin, EMP), pagada)["folio"]
    p.registrar_pago(fin, EMP, prv, **base, comprobante="C-04", aplicaciones=[{"factura_id": pagada, "monto_clp": 8000}])
    a.registrar_nota_credito(fin, EMP, prv, f"NC-{k()[:6]}", 2000, factura_id=pagada, motivo="llegó malo")
    favor = _de(p.resumen(fin, EMP), pagada)
    assert (favor["estado"], favor["saldo_clp"]) == ("a_favor", -2000)  # el proveedor quedó debiendo
    libro = [m for m in p.movimientos(fin, EMP, hoy, hoy) if m["documento"] in (folio, "C-04")]
    assert [(m["cargo_clp"], m["abono_clp"]) for m in libro] == [(8000, None), (None, 8000)]
    with pytest.raises((Denegado, LookupError)):
        p.movimientos(actor(c, "u-bodega"), EMP, hoy, hoy)


@pytest.mark.rf("RF-034", "RF-003")
def test_dos_pagos_simultaneos_no_pagan_dos_veces_la_misma_factura(a, c, url, sucursal):
    from servicio.cafeteria.pagos_proveedores import CuentasPorPagar

    prv = proveedor(a, c, rut_nuevo())
    f = _factura_de(a, c, prv, 10000)
    barrera, resultados = threading.Barrier(2), []

    def pagar(n):
        with psycopg.connect(url[0], autocommit=True) as conexion:
            barrera.wait()
            try:
                CuentasPorPagar(conexion).registrar_pago(actor(conexion, "u-fin"), EMP, prv, fecha=lotes.hoy(), medio="transferencia",
                                                         comprobante=f"SIM-{n}", monto_clp=10000,
                                                         aplicaciones=[{"factura_id": f, "monto_clp": 10000}])
                resultados.append("ok")
            except TransicionInvalida:
                resultados.append("rechazado")

    hilos = [threading.Thread(target=pagar, args=(n,)) for n in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(resultados) == ["ok", "rechazado"]


@pytest.mark.rf("RF-034")
def test_migracion_0115_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0115_cafeteria_pagos_proveedores.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('pagos_proveedor'), to_regclass('facturas_compra')::text").fetchone() == (None, "facturas_compra")
        assert aplicar_migraciones(_url(nombre)) == ["0115_cafeteria_pagos_proveedores"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


# ------------------------------------------------------------------ insumo agotado y lista semanal (RF-030, RF-072)
def _avisos_agotado(c, suc):
    return sorted(c.execute("SELECT destinatario_rol, titulo FROM notificaciones WHERE empresa_id = %s AND sucursal_id = %s "
                            "AND referencia LIKE 'agotado:%%'", (EMP, suc)).fetchall())


@pytest.mark.rf("RF-072")
def test_aviso_cuando_un_insumo_se_agota_una_sola_vez_hasta_que_vuelve_a_llegar(a, c, sucursal):
    prv = proveedor(a, c, rut_nuevo())
    _recibir_leche(a, c, sucursal, prv, 1)  # 1000 ml

    def gastar(q):
        with c.transaction():
            lotes.consumir(c, EMP, sucursal, "leche", Decimal(q), "merma", "u-bodega")

    gastar(999)
    assert _avisos_agotado(c, sucursal) == []
    gastar(5)  # se vende igual, aunque falte (D-04)
    esperado = [("administracion", "Se agotó: Leche"), ("compras", "Se agotó: Leche")]
    assert saldo(c, sucursal, "leche") == -4 and _avisos_agotado(c, sucursal) == esperado
    gastar(1)  # sigue agotado: no se repite
    assert _avisos_agotado(c, sucursal) == esperado
    _recibir_leche(a, c, sucursal, prv, 1)
    gastar(995)
    assert len(_avisos_agotado(c, sucursal)) == 4  # llegó y se volvió a agotar


@pytest.mark.rf("RF-072")
def test_aviso_al_llegar_al_minimo_una_sola_vez_y_antes_que_el_de_agotado(a, c, sucursal):
    prv = proveedor(a, c, rut_nuevo())
    _recibir_leche(a, c, sucursal, prv, 1)  # 1000 ml
    a.configurar_reposicion(actor(c, "u-admin"), EMP, sucursal, "leche", minimo=400, objetivo=2000, canal="compras")

    def titulos():
        return [t for (t,) in c.execute("SELECT titulo FROM notificaciones WHERE empresa_id = %s AND sucursal_id = %s "
                                        "AND destinatario_rol = 'compras' ORDER BY creado_en", (EMP, sucursal)).fetchall()]

    vistos = []
    for q in (599, 1, 100, 300):  # 401, 400 (llega al mínimo), 300, 0
        with c.transaction():
            lotes.consumir(c, EMP, sucursal, "leche", Decimal(q), "merma", "u-bodega")
        vistos.append(titulos())
    assert vistos == [[], ["Queda poco: Leche"], ["Queda poco: Leche"], ["Queda poco: Leche", "Se agotó: Leche"]]
    _recibir_leche(a, c, sucursal, prv, 1)
    with c.transaction():  # de una vez hasta cero: solo el de agotado
        lotes.consumir(c, EMP, sucursal, "leche", Decimal(1000), "merma", "u-bodega")
    assert titulos()[2:] == ["Se agotó: Leche"]


@pytest.mark.rf("RF-072", "RF-023")
def test_lo_vencido_no_cuenta_para_saber_si_se_agoto(a, c, sucursal):
    ayer = lotes.hoy() - timedelta(days=1)
    for limite, q in ((ayer, 500), (None, 100)):
        lote, _ = lotes.crear_lote(c, EMP, sucursal, "leche", fecha_recepcion=ayer, vencimiento=limite)
        c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, lote_id, actor) "
                  "VALUES (%s, %s, 'leche', %s, 'inventario_inicial', %s, 'u-bodega')", (EMP, sucursal, q, lote))
    with c.transaction():
        lotes.consumir(c, EMP, sucursal, "leche", Decimal(100), "merma", "u-bodega")
    assert len(_avisos_agotado(c, sucursal)) == 2


@pytest.mark.rf("RF-030", "RF-072", "RF-020")
def test_lista_semanal_una_vez_tras_el_cierre_con_cuentas_abiertas_y_sin_descontar_dos_veces(a, c, sucursal, monkeypatch):
    from servicio.cafeteria.caja import Caja
    from servicio.cafeteria.lista_compras import ListaCompras
    from servicio.cafeteria.operacion import Nucleo

    adm, caja, n, lista = actor(c, "u-admin"), actor(c, "u-caja"), Nucleo(c), ListaCompras(c)
    prv = proveedor(a, c, rut_nuevo())
    _recibir_leche(a, c, sucursal, prv, 10)
    a.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=9700, objetivo=12000, canal="compras", factor_compra=1000)
    producto = f"cafe-{k()[:6]}"
    n.publicar_producto(actor(c, "u-ger"), EMP, producto, "Café con leche", 2500, estacion="barra", receta={"leche": Decimal(200)}, sucursales=[sucursal])
    cuenta = n.abrir_cuenta(adm, EMP, sucursal, "virtual", responsable="Gerencia")["cuenta_id"]
    unidades = n.agregar_lineas(adm, EMP, cuenta, [{"producto_id": producto, "cantidad": 2}])["unidades"]
    (l,) = lista.calcular(adm, EMP, sucursal)["lineas"]
    assert (l["estado"], l["disponible"], l["en_cuentas_abiertas"]) == ("justo", 10000, 400)
    # CP-03.04: lo entregado ya se descontó; deja de contarse como pendiente y el pago posterior no lo repite.
    n.enviar_comanda(adm, EMP, cuenta)
    n.marcar_preparada(actor(c, "u-prod"), EMP, unidades[0])
    n.confirmar_entrega(actor(c, "u-prod"), EMP, unidades[0])
    (l,) = lista.calcular(adm, EMP, sucursal)["lineas"]
    assert (l["disponible"], l["en_cuentas_abiertas"]) == (9800, 200)

    with pytest.raises(Denegado):
        lista.preparar(caja, EMP, sucursal)
    with pytest.raises(TransicionInvalida):  # sin cierre de caja no hay lista
        lista.preparar(adm, EMP, sucursal)
    turno = Caja(c).abrir_turno(caja, EMP, sucursal, 0)["turno_id"]
    with pytest.raises(TransicionInvalida):
        lista.preparar(adm, EMP, sucursal)
    hoy = lotes.hoy()
    with monkeypatch.context() as m:  # al día siguiente, con la caja de ayer sin cerrar
        m.setattr(lotes, "hoy", lambda: hoy + timedelta(days=1))
        with pytest.raises(TransicionInvalida, match="falta cerrar"):
            lista.preparar(adm, EMP, sucursal)
    Caja(c).cerrar_turno(caja, EMP, turno, {"1000": 0})
    Caja(c).cerrar_dia(adm, EMP, sucursal, lotes.hoy(), observacion="queda una cuenta de Gerencia abierta")
    guardada = lista.preparar(adm, EMP, sucursal)
    assert guardada["cuentas_abiertas"] == 1 and [x["insumo_id"] for x in guardada["lineas"]] == ["leche"]
    with pytest.raises(TransicionInvalida):  # una por semana
        lista.preparar(adm, EMP, sucursal)
    # La guardada no cambia aunque el inventario siga moviéndose.
    n.marcar_preparada(actor(c, "u-prod"), EMP, unidades[1])
    n.confirmar_entrega(actor(c, "u-prod"), EMP, unidades[1])
    e = lista.estado(adm, EMP, sucursal)
    assert Decimal(e["guardada"]["lineas"][0]["disponible"]) == 9800 and e["ahora"]["lineas"][0]["disponible"] == 9600
    assert e["ahora"]["cuentas_abiertas"] == 0 and e["ahora"]["lineas"][0]["estado"] == "bajo_minimo"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM listas_compra_semanales WHERE sucursal_id = %s", (sucursal,))


@pytest.mark.rf("RF-030")
def test_migracion_0116_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0116_cafeteria_lista_semanal.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('listas_compra_semanales')").fetchone()[0] is None
        assert aplicar_migraciones(_url(nombre)) == ["0116_cafeteria_lista_semanal"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
