"""Incremento 1 · pruebas P0 del núcleo transaccional sobre PostgreSQL.

Casos de las fichas SDD-01 a SDD-06 (Especificaciones SDD de Ventas e Inventario,
actualizada 2026-12-02). Corren solo con DATABASE_URL_TEST: cada módulo crea su
propia base `*_test`, aplica todas las migraciones y la borra al terminar.
Datos sintéticos; la guía de despacho es SIMULADA (VT-02).
"""
from __future__ import annotations

import os
import threading
import uuid
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from servicio import idempotencia
from servicio.migracion import aplicar_migraciones
from servicio.core.permisos import Denegado, NoEncontrado, cargar_actor
from servicio.cafeteria.operacion import ConflictoVersion, Nucleo, TransicionInvalida
from servicio.core.outbox import procesar_outbox

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP, EMP2 = "EMP-HERENCIA", "EMP-SB"
A, B = "SUC-FADWA-A", "SUC-FADWA-B"


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def url():
    nombre = f"fadwa_nucleo_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            _sembrar(c)
        yield _url(nombre)
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


def _sembrar(c):
    """RF-001: cinco sociedades; Herencia SpA con Cafetería Fadwa y Hotel Herencia."""
    sociedades = [
        (EMP, "76000001-1", "Herencia SpA"), ("EMP-CONSTRUCTORA", "76000002-K", "Constructora"),
        ("EMP-INMOBILIARIA", "76000003-8", "Inmobiliaria"), ("EMP-DIGITAL", "76000004-6", "Digital Venturas"),
        (EMP2, "76000005-4", "SB Inversiones"),
    ]
    for s in sociedades:
        c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, %s, %s)", s)
        c.execute("INSERT INTO empresa_servicios (empresa_id, servicio) VALUES (%s, 'compras')", (s[0],))
    c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa'), (%s, 'HOTEL', 'Hotel Herencia')", (EMP, EMP))
    c.execute("INSERT INTO unidades_negocio VALUES (%s, 'RENTA', 'Renta inmobiliaria')", (EMP2,))
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES "
              "(%s, %s, 'CAFETERIA', 'Fadwa local A', true), (%s, %s, 'CAFETERIA', 'Fadwa local B', true), "
              "(%s, 'SUC-HOTEL', 'HOTEL', 'Hotel', false), (%s, 'SUC-SB', 'RENTA', 'Oficina', false)",
              (EMP, A, EMP, B, EMP, EMP2))
    for suc in (A, B):
        c.execute("INSERT INTO mesas VALUES (%s, %s, 'A1', 'Mesa A1')", (EMP, suc))
    c.execute("INSERT INTO mesas VALUES (%s, 'SUC-SB', 'A1', 'Mesa A1')", (EMP2,))
    usuarios = {
        "u-caja-a": [(EMP, A, "caja")], "u-caja-b": [(EMP, B, "caja")], "u-prod-a": [(EMP, A, "produccion")],
        "u-admin": [(EMP, None, "administracion")], "u-fin": [(EMP, None, "finanzas")],
        "u-ger": [(EMP, None, "gerencia")], "u-audit": [(EMP, None, "auditoria")],
        "u-sb": [(EMP2, None, "administracion"), (EMP2, None, "gerencia")],
    }
    for uid, membresias in usuarios.items():
        c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES (%s, %s, %s, 'caja', 'sin-clave')",
                  (uid, membresias[0][0], uid))
        for m in membresias:
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, *m))
    for emp in (EMP, EMP2):
        c.execute("INSERT INTO insumos VALUES (%s, 'pan', 'Pan', 'u', 350), (%s, 'pollo', 'Pollo', 'g', 9.5), "
                  "(%s, 'lechuga', 'Lechuga', 'g', NULL), (%s, 'cafe', 'Café', 'g', 30), (%s, 'torta', 'Torta', 'porcion', 2500)",
                  (emp,) * 5)
    c.execute("INSERT INTO clientes_credito VALUES (%s, 'CLI-EMP', '77000001-1', 'Empresa Cliente', 'empresa', true), "
              "(%s, 'CLI-NAT', '12345678-5', 'Persona Natural', 'persona_natural', false)", (EMP, EMP))
    ger = cargar_actor(c, "u-ger")
    n = Nucleo(c)
    n.publicar_producto(ger, EMP, "sandwich", "Sándwich de pollo", 6000, "cocina",
                        {"pan": 1, "pollo": "120", "lechuga": "20"}, [A, B])
    n.publicar_producto(ger, EMP, "cafe", "Café americano", 4000, "barra", {"cafe": 18}, [A, B])
    n.publicar_producto(ger, EMP, "torta", "Porción de torta", 3500, "vitrina", {"torta": 1}, [A, B])
    sb = cargar_actor(c, "u-sb")
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'RENTA', 'Café SB', true)",
              (EMP2, A))
    c.execute("INSERT INTO mesas VALUES (%s, %s, 'A1', 'Mesa A1')", (EMP2, A))
    n.publicar_producto(sb, EMP2, "cafe", "Café", 4000, "barra", {"cafe": 18}, [A])
    adm = cargar_actor(c, "u-admin")
    n.inventario_inicial(adm, EMP, A, {"pan": 50, "pollo": "5000", "lechuga": "1000", "cafe": "2000", "torta": 10})
    n.inventario_inicial(adm, EMP, B, {"pan": 50, "pollo": "5000", "lechuga": "1000", "cafe": "2000", "torta": 10})


@pytest.fixture
def c(url):
    with psycopg.connect(url, autocommit=True) as conexion:
        yield conexion


@pytest.fixture
def n(c):
    return Nucleo(c)


def actor(c, uid):
    return cargar_actor(c, uid)


def salidas(c, cuenta_id):
    return c.execute("SELECT count(*) FROM salidas_inventario s JOIN unidades_consumo u ON u.empresa_id = s.empresa_id "
                     "AND u.id = s.unidad_id WHERE u.cuenta_id = %s", (cuenta_id,)).fetchone()[0]


def k():
    return uuid.uuid4().hex


def mesa_con(n, c, items, suc=A, uid="u-caja-a", emp=EMP):
    caja = actor(c, uid)
    cuenta = n.abrir_cuenta(caja, emp, suc, "ordinaria", mesa_id="A1", clave=k())["cuenta_id"]
    unidades = n.agregar_lineas(caja, emp, cuenta, items, clave=k())["unidades"]
    return cuenta, unidades


# ------------------------------------------------------------------ RF-001 / RF-002 / RF-060
@pytest.mark.rf("RF-001")
def test_rf001_cinco_sociedades_y_unidades_de_herencia(c):
    assert c.execute("SELECT count(*) FROM empresas").fetchone()[0] == 5
    unidades = c.execute("SELECT id FROM unidades_negocio WHERE empresa_id = %s ORDER BY id", (EMP,)).fetchall()
    assert [u[0] for u in unidades] == ["CAFETERIA", "HOTEL"]
    # Una sociedad sin POS en ninguna sucursal puede tener compras habilitadas.
    sin_pos = c.execute("SELECT count(*) FROM empresa_servicios es WHERE es.servicio = 'compras' AND NOT EXISTS "
                        "(SELECT 1 FROM sucursales s WHERE s.empresa_id = es.empresa_id AND s.pos_habilitado)").fetchone()[0]
    assert sin_pos == 3


@pytest.mark.rf("RF-002", "CP-01.04", "CP-06.04")
def test_operador_de_otro_local_o_empresa_recibe_no_encontrado_y_no_crea_registros(n, c):
    cuenta_b, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}], suc=B, uid="u-caja-b")
    antes = c.execute("SELECT count(*) FROM lineas_cuenta").fetchone()[0]
    with pytest.raises(NoEncontrado):
        n.agregar_lineas(actor(c, "u-caja-a"), EMP, cuenta_b, [{"producto_id": "cafe", "cantidad": 1}])
    with pytest.raises(NoEncontrado):
        n.ver_cuenta(actor(c, "u-sb"), EMP, cuenta_b)
    with pytest.raises(NoEncontrado):
        n.abrir_cuenta(actor(c, "u-caja-a"), EMP, B, "ordinaria", mesa_id="A1")
    assert c.execute("SELECT count(*) FROM lineas_cuenta").fetchone()[0] == antes


@pytest.mark.rf("RF-002", "CP-06.04")
def test_mismas_referencias_externas_en_dos_empresas_quedan_separadas(n, c):
    ref = f"GETNET-{k()}"
    cuenta1, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    cuenta2, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}], uid="u-sb", emp=EMP2)
    n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta1, "tarjeta", 4000, ref)
    r2 = n.registrar_pago(actor(c, "u-sb"), EMP2, cuenta2, "tarjeta", 4000, ref)
    assert r2["repetido"] is False and r2["liquidada"] is True
    assert c.execute("SELECT count(DISTINCT empresa_id) FROM pagos WHERE referencia_externa = %s", (ref,)).fetchone()[0] == 2


@pytest.mark.rf("RF-060", "CP-03.03")
def test_permisos_por_rol(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    with pytest.raises(Denegado):
        n.registrar_pago(actor(c, "u-audit"), EMP, cuenta, "efectivo", 4000, k())
    assert n.ver_cuenta(actor(c, "u-audit"), EMP, cuenta)["saldo_clp"] == 4000
    with pytest.raises(Denegado):
        n.abrir_cuenta(actor(c, "u-caja-a"), EMP, A, "virtual", responsable="Gerencia")
    with pytest.raises(Denegado):
        n.publicar_producto(actor(c, "u-caja-a"), EMP, "cafe", "Café", 1, "barra", {"cafe": 1}, [A])


# ------------------------------------------------------------------ SDD-01 venta y comandas
@pytest.mark.rf("RF-011", "CP-01.01")
def test_comanda_llega_una_vez_a_cada_estacion(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1, "observacion": "sin azúcar"},
                                       {"producto_id": "sandwich", "cantidad": 1}])
    clave = k()
    r1 = n.enviar_comanda(actor(c, "u-caja-a"), EMP, cuenta, clave=clave)
    r2 = n.enviar_comanda(actor(c, "u-caja-a"), EMP, cuenta, clave=clave)
    assert r1 == r2
    assert set(r1["comandas"]) == {"barra", "cocina"}
    assert c.execute("SELECT count(*) FROM comandas WHERE cuenta_id = %s", (cuenta,)).fetchone()[0] == 2
    assert c.execute("SELECT count(*) FROM outbox_eventos WHERE correlacion = %s AND tipo = 'ComandaEnviada'",
                     (cuenta,)).fetchone()[0] == 2
    obs = c.execute("SELECT observacion FROM lineas_cuenta WHERE cuenta_id = %s AND producto_id = 'cafe'", (cuenta,)).fetchone()[0]
    assert obs == "sin azúcar"


@pytest.mark.rf("RF-011", "CP-01.02")
def test_cambio_posterior_al_envio_genera_revision_y_conflicto_sobre_la_anterior(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 2}])
    n.enviar_comanda(actor(c, "u-caja-a"), EMP, cuenta)
    r = n.cancelar_unidad(actor(c, "u-caja-a"), EMP, unidades[0], "cliente cambió", revision_esperada=1)
    assert r["revision"] == 2
    with pytest.raises(ConflictoVersion):
        n.cancelar_unidad(actor(c, "u-caja-a"), EMP, unidades[1], "otro cambio", revision_esperada=1)
    eventos = c.execute("SELECT evento, revision FROM comanda_eventos WHERE unidad_id = %s ORDER BY id", (unidades[0],)).fetchall()
    assert eventos == [("enviada", 1), ("cancelada", 2)]
    assert n.ver_cuenta(actor(c, "u-caja-a"), EMP, cuenta)["total_clp"] == 6000


@pytest.mark.rf("RF-010", "CP-01.03")
def test_cambio_de_precio_y_receta_no_altera_la_venta_historica(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "torta", "cantidad": 1}], suc=B, uid="u-caja-b")
    n.publicar_producto(actor(c, "u-ger"), EMP, "torta", "Porción de torta", 3900, "vitrina", {"torta": 2}, [B])
    n.registrar_pago(actor(c, "u-caja-b"), EMP, cuenta, "tarjeta", 3500, k())
    linea = c.execute("SELECT precio_unitario_clp, producto_version FROM lineas_cuenta WHERE cuenta_id = %s", (cuenta,)).fetchone()
    assert linea == (3500, 1)
    mov = c.execute("SELECT m.cantidad FROM movimientos_kardex m JOIN salidas_inventario s ON s.empresa_id = m.empresa_id "
                    "AND s.id = m.salida_id WHERE s.unidad_id = %s", (unidades[0],)).fetchall()
    assert mov == [(Decimal("-1.000000"),)]
    # Las versiones son inmutables.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE producto_versiones SET precio_clp = 1 WHERE producto_id = 'torta'")


# ------------------------------------------------------------------ SDD-02 liquidación
@pytest.mark.rf("RF-012", "RF-020", "CP-02.01")
def test_pago_parcial_no_descuenta_y_el_que_cubre_el_saldo_descuenta_una_vez(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 1}, {"producto_id": "cafe", "cantidad": 1}])
    caja = actor(c, "u-caja-a")
    pan_antes = n.saldo_insumo(caja, EMP, A, "pan")
    r1 = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 4000, k())
    assert (r1["saldo_clp"], r1["liquidada"], salidas(c, cuenta)) == (6000, False, 0)
    rechazado = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 6000, k(), estado="rechazado")
    assert (rechazado["estado"], rechazado["saldo_clp"], salidas(c, cuenta)) == ("rechazado", 6000, 0)
    r2 = n.registrar_pago(caja, EMP, cuenta, "efectivo", 10000, k())
    assert (r2["saldo_clp"], r2["liquidada"], r2["cambio_clp"], r2["salidas"]) == (0, True, 4000, 2)
    assert salidas(c, cuenta) == 2
    assert n.saldo_insumo(caja, EMP, A, "pan") == pan_antes - 1
    vista = n.ver_cuenta(caja, EMP, cuenta)
    assert vista["pagado_desde_historial"] == vista["pagado_clp"] == vista["total_desde_historial"] == 10000


@pytest.mark.rf("RF-004", "RF-012", "CP-02.02")
def test_pago_incierto_queda_pendiente_y_se_aplica_una_vez_al_confirmarse(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    caja, ref = actor(c, "u-caja-a"), f"GETNET-{k()}"
    p = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 4000, ref, estado="pendiente")
    assert (p["estado"], p["saldo_clp"], salidas(c, cuenta)) == ("pendiente", 4000, 0)
    conf = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 4000, ref, estado="confirmado")
    assert (conf["estado"], conf["saldo_clp"], conf["liquidada"]) == ("confirmado", 0, True)
    repetido = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 4000, ref, estado="confirmado")
    assert repetido["repetido"] is True and salidas(c, cuenta) == 1
    assert c.execute("SELECT count(*) FROM pagos WHERE referencia_externa = %s", (ref,)).fetchone()[0] == 1


@pytest.mark.rf("RF-003", "RF-021", "CP-06.01")
def test_dos_confirmaciones_simultaneas_aplican_un_pago_y_una_salida_por_unidad(url, n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 2}])
    ref, barrera, resultados = f"GETNET-{k()}", threading.Barrier(2), []

    def terminal():
        with psycopg.connect(url, autocommit=True) as conn:
            nucleo = Nucleo(conn)
            barrera.wait()
            resultados.append(nucleo.registrar_pago(cargar_actor(conn, "u-caja-a"), EMP, cuenta, "tarjeta", 12000, ref, clave=k()))

    hilos = [threading.Thread(target=terminal) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(r["repetido"] for r in resultados) == [False, True]
    assert salidas(c, cuenta) == 2
    assert c.execute("SELECT sum(aplicado_clp) FROM pagos WHERE cuenta_id = %s", (cuenta,)).fetchone()[0] == 12000


@pytest.mark.rf("RF-003")
def test_dos_terminales_con_la_misma_version_solo_una_gana(url, n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    version = n.ver_cuenta(actor(c, "u-caja-a"), EMP, cuenta)["version"]
    barrera, errores = threading.Barrier(2), []

    def terminal():
        with psycopg.connect(url, autocommit=True) as conn:
            barrera.wait()
            try:
                Nucleo(conn).agregar_lineas(cargar_actor(conn, "u-caja-a"), EMP, cuenta, [{"producto_id": "cafe", "cantidad": 1}],
                                            version_esperada=version)
            except ConflictoVersion as e:
                errores.append(e)

    hilos = [threading.Thread(target=terminal) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(errores) == 1
    vista = n.ver_cuenta(actor(c, "u-caja-a"), EMP, cuenta)
    assert vista["total_clp"] == vista["total_desde_historial"] == 8000


@pytest.mark.rf("RF-004", "SDD-06")
def test_misma_clave_con_otro_contenido_es_conflicto(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 2}])
    clave = k()
    n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta, "efectivo", 1000, k(), clave=clave)
    with pytest.raises(idempotencia.ConflictoIdempotencia):
        n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta, "efectivo", 2000, k(), clave=clave)


# ------------------------------------------------------------------ SDD-03 cuentas virtuales
@pytest.mark.rf("RF-013", "RF-020", "CP-03.01")
def test_cuenta_virtual_descuenta_en_cada_entrega_y_el_cobro_no_agrega_salidas(n, c):
    adm, prod = actor(c, "u-admin"), actor(c, "u-prod-a")
    cuenta = n.abrir_cuenta(adm, EMP, A, "virtual", responsable="Gerencia")["cuenta_id"]
    unidades = n.agregar_lineas(adm, EMP, cuenta, [{"producto_id": "sandwich", "cantidad": 2}])["unidades"]
    n.enviar_comanda(adm, EMP, cuenta)
    assert salidas(c, cuenta) == 0
    n.confirmar_entrega(prod, EMP, unidades[0])
    assert salidas(c, cuenta) == 1
    n.confirmar_entrega(prod, EMP, unidades[1])
    assert salidas(c, cuenta) == 2
    pago = n.registrar_pago(adm, EMP, cuenta, "transferencia", 12000, k())
    assert pago["liquidada"] is True and pago["salidas"] == 0
    assert salidas(c, cuenta) == 2


@pytest.mark.rf("RF-013", "RF-021", "CP-03.02")
def test_entrega_repetida_desde_dos_terminales_genera_una_salida(url, n, c):
    adm = actor(c, "u-admin")
    cuenta = n.abrir_cuenta(adm, EMP, A, "virtual", responsable="Gerencia")["cuenta_id"]
    unidad = n.agregar_lineas(adm, EMP, cuenta, [{"producto_id": "cafe", "cantidad": 1}])["unidades"][0]
    n.enviar_comanda(adm, EMP, cuenta)
    barrera, resultados = threading.Barrier(2), []

    def terminal():
        with psycopg.connect(url, autocommit=True) as conn:
            barrera.wait()
            resultados.append(Nucleo(conn).confirmar_entrega(cargar_actor(conn, "u-prod-a"), EMP, unidad))

    hilos = [threading.Thread(target=terminal) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert sorted(r["salida"] for r in resultados) == [False, True]
    assert salidas(c, cuenta) == 1
    assert c.execute("SELECT count(*) FROM comanda_eventos WHERE unidad_id = %s AND evento = 'entregada'",
                     (unidad,)).fetchone()[0] == 1


# ------------------------------------------------------------------ SDD-04 crédito empresarial (SIMULATED)
@pytest.mark.rf("RF-014", "CP-04.01")
def test_credito_rechazado_a_persona_natural(n, c):
    antes = c.execute("SELECT count(*) FROM cuentas").fetchone()[0]
    with pytest.raises(Denegado):
        n.abrir_cuenta(actor(c, "u-admin"), EMP, A, "credito", cliente_id="CLI-NAT")
    assert c.execute("SELECT count(*) FROM cuentas").fetchone()[0] == antes


@pytest.mark.rf("RF-014", "RF-020", "CP-04.02", "CP-04.03")
def test_guia_simulada_dispara_una_salida_por_consumo(n, c):
    adm, fin = actor(c, "u-admin"), actor(c, "u-fin")
    cuenta = n.abrir_cuenta(adm, EMP, A, "credito", cliente_id="CLI-EMP")["cuenta_id"]
    unidades = n.agregar_lineas(adm, EMP, cuenta, [{"producto_id": "sandwich", "cantidad": 2}])["unidades"]
    n.enviar_comanda(adm, EMP, cuenta)
    for u in unidades:
        n.confirmar_entrega(adm, EMP, u)
    assert salidas(c, cuenta) == 0
    folio = f"SIM-{k()[:6]}"
    g1 = n.registrar_guia_emitida(fin, EMP, cuenta, folio, [unidades[0]])
    assert (g1["salidas"], salidas(c, cuenta)) == (1, 1)
    # Recuperación tras corte: el mismo folio no crea otra guía ni otra salida.
    assert n.registrar_guia_emitida(fin, EMP, cuenta, folio, [unidades[0]])["repetida"] is True
    n.registrar_guia_emitida(fin, EMP, cuenta, f"SIM-{k()[:6]}", [unidades[1]])
    assert salidas(c, cuenta) == 2
    assert c.execute("SELECT bool_and(simulada) FROM guias WHERE cuenta_id = %s", (cuenta,)).fetchone()[0] is True


# ------------------------------------------------------------------ SDD-05 inventario y excepciones
@pytest.mark.rf("RF-015", "CP-05.01")
def test_sandwich_preparado_y_rechazado_genera_merma_y_su_reemplazo_otra_salida(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 1}])
    caja, prod, adm = actor(c, "u-caja-a"), actor(c, "u-prod-a"), actor(c, "u-admin")
    n.enviar_comanda(caja, EMP, cuenta)
    n.marcar_preparada(prod, EMP, unidades[0])
    with pytest.raises(TransicionInvalida):
        n.cancelar_unidad(caja, EMP, unidades[0], "rechazo")
    baja = n.dar_de_baja_unidad(adm, EMP, unidades[0], "cliente rechazó: pan quemado")
    assert baja["merma"] is True
    reemplazo = n.agregar_lineas(caja, EMP, cuenta, [{"producto_id": "sandwich", "cantidad": 1, "reemplaza_a": unidades[0]}])["unidades"][0]
    n.enviar_comanda(caja, EMP, cuenta)
    pago = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 6000, k())
    assert pago["liquidada"] is True and pago["salidas"] == 1
    causas = c.execute("SELECT s.unidad_id, s.causa FROM salidas_inventario s JOIN unidades_consumo u ON u.empresa_id = s.empresa_id "
                       "AND u.id = s.unidad_id WHERE u.cuenta_id = %s ORDER BY s.causa", (cuenta,)).fetchall()
    assert causas == [(unidades[0], "merma"), (reemplazo, "venta")]


@pytest.mark.rf("RF-015", "CP-05.02")
def test_unidad_cobrada_y_devuelta_no_vuelve_a_descontar(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    caja = actor(c, "u-caja-a")
    n.enviar_comanda(caja, EMP, cuenta)
    n.registrar_pago(caja, EMP, cuenta, "tarjeta", 4000, k())
    movimientos = c.execute("SELECT count(*) FROM movimientos_kardex").fetchone()[0]
    baja = n.dar_de_baja_unidad(actor(c, "u-admin"), EMP, unidades[0], "devuelto frío")
    assert (baja["merma"], baja["salida_previa"]) == (False, True)
    assert c.execute("SELECT count(*) FROM movimientos_kardex").fetchone()[0] == movimientos


@pytest.mark.rf("RF-025")
def test_costo_desconocido_queda_nulo_y_no_cero(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 1}])
    n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta, "tarjeta", 6000, k())
    costo = c.execute("SELECT m.costo_unitario_clp FROM movimientos_kardex m JOIN salidas_inventario s ON s.empresa_id = m.empresa_id "
                      "AND s.id = m.salida_id WHERE s.unidad_id = %s AND m.insumo_id = 'lechuga'", (unidades[0],)).fetchone()[0]
    assert costo is None


# ------------------------------------------------------------------ SDD-06 resiliencia y trazabilidad
@pytest.mark.rf("RF-004", "CP-06.02")
def test_fallo_antes_de_confirmar_no_deja_salida_parcial(n, c, monkeypatch):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 1}])

    def falla(*args, **kwargs):
        raise RuntimeError("corte simulado antes del commit")

    monkeypatch.setattr(n, "_evento", falla)
    with pytest.raises(RuntimeError):
        n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta, "tarjeta", 6000, k())
    assert salidas(c, cuenta) == 0
    assert c.execute("SELECT count(*) FROM pagos WHERE cuenta_id = %s", (cuenta,)).fetchone()[0] == 0
    assert n.ver_cuenta(actor(c, "u-caja-a"), EMP, cuenta)["saldo_clp"] == 6000


@pytest.mark.rf("RF-004", "CP-06.02")
def test_evento_confirmado_se_entrega_una_vez_aunque_el_consumidor_falle(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta, "tarjeta", 4000, k())
    consumidor, vistos = f"fidelizacion-{k()[:6]}", []

    def roto(evento):
        raise ConnectionError("caída del consumidor tras el commit")

    with pytest.raises(ConnectionError):
        procesar_outbox(c, consumidor, roto)
    procesar_outbox(c, consumidor, lambda e: vistos.append((e["tipo"], e["agregado_id"])))
    procesar_outbox(c, consumidor, lambda e: vistos.append((e["tipo"], e["agregado_id"])))
    assert vistos.count(("VentaLiquidada", cuenta)) == 1


@pytest.mark.rf("RF-061")
def test_auditoria_y_kardex_son_de_solo_insercion(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE entidad_id = %s", (cuenta,)).fetchone()[0] >= 2
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE auditoria_operaciones SET actor = 'otro' WHERE entidad_id = %s", (cuenta,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM movimientos_kardex")


# ------------------------------------------------------------------ reversa de pago (RF-012, SDD-02)
@pytest.mark.rf("RF-012", "RF-021", "SDD-02")
def test_reversa_autorizada_reabre_saldo_conserva_pago_y_no_duplica_salidas(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 1}])
    caja, adm = actor(c, "u-caja-a"), actor(c, "u-admin")
    pago = n.registrar_pago(caja, EMP, cuenta, "tarjeta", 6000, k())
    assert salidas(c, cuenta) == 1
    with pytest.raises(Denegado):
        n.revertir_pago(caja, EMP, pago["pago_id"], "error de digitación")
    clave = k()
    r = n.revertir_pago(adm, EMP, pago["pago_id"], "voucher anulado en el terminal", clave=clave)
    assert (r["saldo_clp"], r["estado_cuenta"], r["repetida"]) == (6000, "abierta", False)
    assert n.revertir_pago(adm, EMP, pago["pago_id"], "voucher anulado en el terminal", clave=clave) == r
    assert n.revertir_pago(adm, EMP, pago["pago_id"], "otro motivo")["repetida"] is True
    assert c.execute("SELECT estado, aplicado_clp FROM pagos WHERE id = %s", (pago["pago_id"],)).fetchone() == ("confirmado", 6000)
    nuevo = n.registrar_pago(caja, EMP, cuenta, "efectivo", 6000, k())
    assert nuevo["liquidada"] is True and nuevo["salidas"] == 0
    assert salidas(c, cuenta) == 1
    vista = n.ver_cuenta(caja, EMP, cuenta)
    assert vista["pagado_desde_historial"] == vista["pagado_clp"] == 6000
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM reversas_pago")


@pytest.mark.rf("RF-012")
def test_no_se_revierte_un_pago_pendiente_ni_sin_motivo(n, c):
    cuenta, _ = mesa_con(n, c, [{"producto_id": "cafe", "cantidad": 1}])
    pago = n.registrar_pago(actor(c, "u-caja-a"), EMP, cuenta, "tarjeta", 4000, k(), estado="pendiente")
    with pytest.raises(TransicionInvalida):
        n.revertir_pago(actor(c, "u-admin"), EMP, pago["pago_id"], "x")
    with pytest.raises(TransicionInvalida):
        n.revertir_pago(actor(c, "u-admin"), EMP, pago["pago_id"], "  ")
    with pytest.raises(NoEncontrado):
        n.revertir_pago(actor(c, "u-sb"), EMP, pago["pago_id"], "ajeno")


# ------------------------------------------------------------------ consultas de caja y cocina
@pytest.mark.rf("RF-011", "CP-01.01", "CP-01.02")
def test_pantalla_de_cocina_muestra_cada_unidad_en_su_estacion_y_avisa_cancelaciones(n, c):
    cuenta, unidades = mesa_con(n, c, [{"producto_id": "sandwich", "cantidad": 2, "observacion": "sin lechuga"},
                                       {"producto_id": "cafe", "cantidad": 1}], suc=B, uid="u-caja-b")
    caja = actor(c, "u-caja-b")
    n.enviar_comanda(caja, EMP, cuenta)
    n.cancelar_unidad(caja, EMP, unidades[1], "cliente cambió")
    cocina = n.pendientes_estacion(caja, EMP, B, "cocina")
    mias = [com for com in cocina if any(u["unidad_id"] in unidades for u in com["unidades"])]
    assert len(mias) == 1 and mias[0]["revision"] == 2 and mias[0]["mesa_id"] == "A1" and "mesa" in mias[0]
    estados = sorted(u["estado"] for u in mias[0]["unidades"])
    assert estados == ["cancelada", "enviada"]
    assert all(u["observacion"] == "sin lechuga" for u in mias[0]["unidades"])
    barra = [com for com in n.pendientes_estacion(caja, EMP, B, "barra") if com["unidades"][0]["unidad_id"] in unidades]
    assert len(barra) == 1
    with pytest.raises(NoEncontrado):
        n.pendientes_estacion(actor(c, "u-caja-a"), EMP, B, "cocina")
    detalle = n.detalle_cuenta(caja, EMP, cuenta)
    assert len(detalle["unidades"]) == 3 and detalle["total_clp"] == 10000
    assert any(m["cuenta_id"] == cuenta for m in n.mesas(caja, EMP, B))
