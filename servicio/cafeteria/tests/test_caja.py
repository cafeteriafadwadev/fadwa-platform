"""Incremento 3 · caja y custodia sobre PostgreSQL (RF-040, SDD-02, CP-02.03).

Turno con fondo y operador, cobros y reversas que entran solos a la caja, ingresos,
egresos y retiros con custodio, arqueo por denominación, cierre con cuadratura por
medio y diferencias justificadas, relevo con traspaso de efectivo y resumen del día.
Datos sintéticos. Corre solo con DATABASE_URL_TEST.
"""
from __future__ import annotations

import os
import threading
import uuid
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from servicio import idempotencia
from servicio.migracion import aplicar_migraciones
from servicio.core.permisos import Denegado, NoEncontrado, cargar_actor
from servicio.cafeteria import lotes
from servicio.cafeteria.caja import Caja, DatoInvalido, total_arqueo
from servicio.cafeteria.operacion import TransicionInvalida

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")
pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

EMP, EMP2 = "EMP-HERENCIA", "EMP-SB"
USUARIOS = {"u-caja": "caja", "u-caja2": "caja", "u-prod": "produccion", "u-admin": "administracion",
            "u-fin": "finanzas", "u-ger": "gerencia", "u-audit": "auditoria"}
DE_EMPRESA = ("administracion", "finanzas", "gerencia", "auditoria")


def _url(nombre: str) -> str:
    p = urlsplit(URL_SERVIDOR)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


@pytest.fixture(scope="module")
def url():
    nombre = f"fadwa_caja_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre), autocommit=True) as c:
            c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES (%s, '76000001-1', 'Herencia SpA'), "
                      "(%s, '76000005-4', 'SB Inversiones')", (EMP, EMP2))
            c.execute("INSERT INTO unidades_negocio VALUES (%s, 'CAFETERIA', 'Cafetería Fadwa'), (%s, 'CAFETERIA', 'Café SB')",
                      (EMP, EMP2))
            for uid in (*USUARIOS, "u-sb"):
                c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES (%s, %s, %s, 'caja', 'x')",
                          (uid, EMP2 if uid == "u-sb" else EMP, uid))
            for uid, rol in USUARIOS.items():
                if rol in DE_EMPRESA:
                    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, NULL, %s)",
                              (uid, EMP, rol))
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-sb', %s, NULL, 'administracion')",
                      (EMP2,))
            c.execute("INSERT INTO insumos VALUES (%s, 'cafe', 'Café', 'g', 30)", (EMP,))
        yield _url(nombre)
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.fixture
def c(url):
    with psycopg.connect(url, autocommit=True) as conexion:
        yield conexion


@pytest.fixture
def sucursal(c):
    """Sucursal nueva por prueba, con su carta (café $4.000, sándwich $6.000) y sus cajeros."""
    suc = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)",
              (EMP, suc, suc))
    c.execute("INSERT INTO mesas VALUES (%s, %s, 'M1', 'Mesa 1'), (%s, %s, 'M2', 'Mesa 2')", (EMP, suc, EMP, suc))
    for uid, rol in USUARIOS.items():
        if rol not in DE_EMPRESA:
            c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES (%s, %s, %s, %s)", (uid, EMP, suc, rol))
    n = Caja(c)
    ger = cargar_actor(c, "u-ger")
    n.publicar_producto(ger, EMP, "cafe", "Café", 4000, "barra", {"cafe": 18}, [suc])
    n.publicar_producto(ger, EMP, "sandwich", "Sándwich", 6000, "cocina", {}, [suc])
    return suc


@pytest.fixture
def n(c):
    return Caja(c)


def actor(c, uid):
    return cargar_actor(c, uid)


def k():
    return uuid.uuid4().hex


def cuenta_con(n, c, suc, items, mesa="M1"):
    caja = actor(c, "u-caja")
    cuenta = n.abrir_cuenta(caja, EMP, suc, "ordinaria", mesa_id=mesa, clave=k())["cuenta_id"]
    n.agregar_lineas(caja, EMP, cuenta, items, clave=k())
    return cuenta


def cobrar(n, c, cuenta, medio, monto):
    return n.registrar_pago(actor(c, "u-caja"), EMP, cuenta, medio, monto, f"{medio}-{k()}", clave=k())


def eventos(c, tipo, agregado):
    return c.execute("SELECT count(*) FROM outbox_eventos WHERE empresa_id = %s AND tipo = %s AND agregado_id = %s",
                     (EMP, tipo, agregado)).fetchone()[0]


# ------------------------------------------------------------------ apertura y ámbito
@pytest.mark.rf("RF-040", "RF-002", "RF-060")
def test_apertura_con_fondo_un_turno_abierto_por_caja_y_ambito(n, c, sucursal):
    caja = actor(c, "u-caja")
    turno = n.abrir_turno(caja, EMP, sucursal, 50000, clave=k())
    assert turno["estado"] == "abierto" and turno["fondo_inicial_clp"] == 50000 and turno["abierto_por"] == "u-caja"
    assert turno["fecha_negocio"] == lotes.hoy().isoformat()
    assert turno["totales"]["efectivo_esperado_clp"] == 50000
    with pytest.raises(TransicionInvalida):
        n.abrir_turno(actor(c, "u-caja2"), EMP, sucursal, 10000, clave=k())
    # Producción ve la sucursal pero no opera la caja; otra empresa no la ve.
    with pytest.raises(Denegado):
        n.abrir_turno(actor(c, "u-prod"), EMP, sucursal, 0)
    with pytest.raises(Denegado):
        n.estado(actor(c, "u-prod"), EMP, sucursal)
    with pytest.raises(NoEncontrado):
        n.detalle_turno(actor(c, "u-sb"), EMP2, turno["turno_id"])
    with pytest.raises(NoEncontrado):
        n.estado(actor(c, "u-sb"), EMP, sucursal)
    # Auditoría y finanzas leen; auditoría no abre.
    assert n.estado(actor(c, "u-audit"), EMP, sucursal)["turno"]["turno_id"] == turno["turno_id"]
    assert n.detalle_turno(actor(c, "u-fin"), EMP, turno["turno_id"])["estado"] == "abierto"
    with pytest.raises(Denegado):
        n.abrir_turno(actor(c, "u-audit"), EMP, sucursal, 0)
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'abrir_turno' AND entidad_id = %s",
                     (turno["turno_id"],)).fetchone()[0] == 1


@pytest.mark.rf("RF-040", "RF-004")
def test_dos_aperturas_simultaneas_dejan_un_solo_turno(url, c, sucursal):
    barrera = threading.Barrier(2)
    resultados = []

    def abrir(uid):
        with psycopg.connect(url, autocommit=True) as conexion:
            barrera.wait()
            try:
                Caja(conexion).abrir_turno(cargar_actor(conexion, uid), EMP, sucursal, 1000, clave=k())
                resultados.append("ok")
            except TransicionInvalida:
                resultados.append("rechazo")

    hilos = [threading.Thread(target=abrir, args=(u,)) for u in ("u-caja", "u-caja2")]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(resultados) == ["ok", "rechazo"]
    assert c.execute("SELECT count(*) FROM caja_turnos WHERE empresa_id = %s AND sucursal_id = %s AND estado = 'abierto'",
                     (EMP, sucursal)).fetchone()[0] == 1


@pytest.mark.rf("RF-040", "RF-004")
def test_idempotencia_de_apertura_y_movimientos(n, c, sucursal):
    caja = actor(c, "u-caja")
    clave = k()
    t1 = n.abrir_turno(caja, EMP, sucursal, 20000, clave=clave)
    t2 = n.abrir_turno(caja, EMP, sucursal, 20000, clave=clave)
    assert t1["turno_id"] == t2["turno_id"]
    with pytest.raises(idempotencia.ConflictoIdempotencia):
        n.abrir_turno(caja, EMP, sucursal, 30000, clave=clave)
    clave = k()
    m1 = n.registrar_movimiento(caja, EMP, t1["turno_id"], "ingreso", 5000, "Sencillo desde la oficina", clave=clave)
    m2 = n.registrar_movimiento(caja, EMP, t1["turno_id"], "ingreso", 5000, "Sencillo desde la oficina", clave=clave)
    assert m1["movimiento_id"] == m2["movimiento_id"]
    assert n.estado(caja, EMP, sucursal)["turno"]["totales"]["efectivo_esperado_clp"] == 25000


# ------------------------------------------------------------------ cobros desde los pagos
@pytest.mark.rf("RF-040", "RF-012", "CP-02.03")
def test_cobros_y_reversas_entran_solos_al_turno_por_medio(n, c, sucursal):
    turno = n.abrir_turno(actor(c, "u-caja"), EMP, sucursal, 10000, clave=k())
    efectivo = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 2}])
    pago = cobrar(n, c, efectivo, "efectivo", 10000)  # $8.000 con vuelto de $2.000
    assert pago["aplicado_clp"] == 8000 and pago["cambio_clp"] == 2000
    tarjeta = cuenta_con(n, c, sucursal, [{"producto_id": "sandwich", "cantidad": 1}], mesa="M2")
    pago_t = cobrar(n, c, tarjeta, "tarjeta", 6000)
    t = n.detalle_turno(actor(c, "u-caja"), EMP, turno["turno_id"])["totales"]
    assert t["por_medio_clp"] == {"efectivo": 8000, "tarjeta": 6000, "transferencia": 0}
    assert t["efectivo_esperado_clp"] == 18000  # el vuelto no queda en la caja
    assert t["cantidad_cobros"] == 2
    # Reversa autorizada: sale del turno abierto, el pago original no cambia y no se asienta dos veces.
    adm = actor(c, "u-admin")
    clave = k()
    n.revertir_pago(adm, EMP, pago_t["pago_id"], "Cliente pagó dos veces", clave=clave)
    n.revertir_pago(adm, EMP, pago_t["pago_id"], "Cliente pagó dos veces", clave=k())  # repetida: no duplica
    detalle = n.detalle_turno(actor(c, "u-caja"), EMP, turno["turno_id"])
    assert detalle["totales"]["por_medio_clp"]["tarjeta"] == 0 and detalle["totales"]["reversas_clp"]["tarjeta"] == 6000
    tipos = [m["tipo"] for m in detalle["movimientos"]]
    assert tipos.count("cobro") == 2 and tipos.count("reversa_cobro") == 1
    assert all(m["turno_id"] == turno["turno_id"] for m in detalle["movimientos"])


@pytest.mark.rf("RF-040", "CP-02.03")
def test_cobro_con_caja_cerrada_lo_absorbe_el_turno_siguiente(n, c, sucursal):
    cuenta = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}])
    cobrar(n, c, cuenta, "efectivo", 4000)
    estado = n.estado(actor(c, "u-caja"), EMP, sucursal)
    assert estado["turno"] is None and estado["cobros_sin_turno"] == {"monto_clp": 4000, "cantidad": 1}
    turno = n.abrir_turno(actor(c, "u-caja"), EMP, sucursal, 0, clave=k())
    assert turno["totales"]["recibido_sin_turno_clp"] == 4000
    assert turno["totales"]["efectivo_esperado_clp"] == 4000
    assert n.resumen_dia(actor(c, "u-ger"), EMP, sucursal, lotes.hoy())["cobros_sin_turno"]["monto_clp"] == 4000


# ------------------------------------------------------------------ CP-02.03 completo
@pytest.mark.rf("RF-040", "CP-02.03", "RF-061")
def test_cp0203_fondo_cobros_devolucion_retiro_y_cierre_con_diferencia_y_relevo(n, c, sucursal):
    caja = actor(c, "u-caja")
    turno = n.abrir_turno(caja, EMP, sucursal, 20000, clave=k())
    tid = turno["turno_id"]
    c1 = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 3}])
    p1 = cobrar(n, c, c1, "efectivo", 12000)
    c2 = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}], mesa="M2")
    cobrar(n, c, c2, "tarjeta", 4000)
    c3 = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}], mesa="M1")
    p3 = cobrar(n, c, c3, "efectivo", 4000)
    n.revertir_pago(actor(c, "u-admin"), EMP, p3["pago_id"], "Devolución: café frío", clave=k())  # devolución en efectivo
    n.registrar_movimiento(caja, EMP, tid, "ingreso", 5000, "Sencillo traído del banco", respaldo="vale 12", clave=k())
    n.registrar_movimiento(caja, EMP, tid, "egreso", 3000, "Compra de hielo", respaldo="boleta 991", clave=k())
    retiro = n.registrar_movimiento(caja, EMP, tid, "retiro", 10000, "Retiro para depósito", custodio_receptor="Enrique",
                                    respaldo="sobre 7", clave=k())
    assert eventos(c, "RetiroEfectivoRegistrado", retiro["movimiento_id"]) == 1
    # 20.000 + 12.000 + 4.000 - 4.000 + 5.000 - 3.000 - 10.000
    esperado = n.estado(caja, EMP, sucursal)["turno"]["totales"]["efectivo_esperado_clp"]
    assert esperado == 24000
    arqueo = {"20000": 1, "2000": 1, "1000": 1, "500": 1}  # 23.500: faltan $500
    assert total_arqueo(arqueo) == 23500
    with pytest.raises(DatoInvalido):
        n.cerrar_turno(caja, EMP, tid, arqueo, declarado={"tarjeta": 4000})
    with pytest.raises(DatoInvalido):
        n.cerrar_turno(caja, EMP, tid, arqueo, declarado={"tarjeta": 4000}, justificacion="corto")
    retiro_cierre = {"monto_clp": 20000, "custodio_receptor": "Enrique", "respaldo": "sobre 8"}
    cerrado = n.cerrar_turno(caja, EMP, tid, arqueo, declarado={"tarjeta": 4000}, justificacion="Faltan $500, se revisa cámara",
                             retiro_al_cierre=retiro_cierre, clave=k())
    assert cerrado["estado"] == "cerrado" and cerrado["cerrado_por"] == "u-caja"
    assert cerrado["efectivo_esperado_clp"] == 24000 and cerrado["efectivo_contado_clp"] == 23500
    assert cerrado["diferencia_clp"] == -500 and cerrado["requiere_revision"] is True
    assert cerrado["cuadratura"]["tarjeta"]["diferencia_clp"] == 0 and cerrado["cuadratura"]["sin_declarar"] == []
    assert cerrado["entrega_siguiente_clp"] == 3500 and cerrado["cuadratura"]["retiro_al_cierre_clp"] == 20000
    custodios = [(m["custodio_emisor"], m["custodio_receptor"]) for m in cerrado["movimientos"] if m["tipo"] == "retiro"]
    assert custodios == [("u-caja", "Enrique"), ("u-caja", "Enrique")]
    assert eventos(c, "TurnoCajaCerrado", tid) == 1
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'cerrar_turno' AND entidad_id = %s",
                     (tid,)).fetchone()[0] == 1
    # El turno cerrado no cambia ni recibe movimientos; un cobro posterior queda para el siguiente turno.
    with pytest.raises(TransicionInvalida):
        n.registrar_movimiento(caja, EMP, tid, "ingreso", 1000, "tarde", clave=k())
    with pytest.raises(TransicionInvalida):
        n.cerrar_turno(caja, EMP, tid, arqueo, justificacion="otra vez cerrando")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE caja_turnos SET diferencia_clp = 0 WHERE empresa_id = %s AND id = %s", (EMP, tid))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM caja_movimientos WHERE empresa_id = %s AND turno_id = %s", (EMP, tid))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("INSERT INTO caja_movimientos (empresa_id, id, sucursal_id, turno_id, tipo, medio, monto_clp, motivo, actor) "
                  "VALUES (%s, 'MOV-x', %s, %s, 'ingreso', 'efectivo', 1, 'x', 'x')", (EMP, sucursal, tid))
    # Relevo: el siguiente recibe los $3.500; recibir otro monto exige explicarlo.
    with pytest.raises(DatoInvalido):
        n.abrir_turno(actor(c, "u-caja2"), EMP, sucursal, 3000)
    siguiente = n.abrir_turno(actor(c, "u-caja2"), EMP, sucursal, 3000, nota="Faltaban $500 en el sobre de sencillo", clave=k())
    assert siguiente["recibido_de_turno_id"] == tid and siguiente["diferencia_recepcion_clp"] == -500
    # Resumen del día: el cierre con su diferencia y el turno nuevo abierto.
    dia = n.resumen_dia(actor(c, "u-ger"), EMP, sucursal, lotes.hoy())
    assert dia["turnos_abiertos"] == 1 and dia["diferencia_efectivo_clp"] == -500 and dia["turnos_en_revision"] == 1
    assert dia["ventas_por_medio_clp"] == {"efectivo": 12000, "tarjeta": 4000, "transferencia": 0}
    assert p1["liquidada"] is True
    # Cada movimiento de caja tiene su auditoría: quién, cuándo y en qué sucursal (RF-061).
    sin_auditoria = c.execute(
        "SELECT count(*) FROM caja_movimientos m WHERE m.empresa_id = %s AND m.sucursal_id = %s AND NOT EXISTS ("
        "SELECT 1 FROM auditoria_operaciones a WHERE a.empresa_id = m.empresa_id AND a.entidad = 'caja_movimiento' "
        "AND a.entidad_id = m.id AND a.actor = m.actor AND a.sucursal_id = m.sucursal_id)", (EMP, sucursal)).fetchone()[0]
    assert sin_auditoria == 0
    assert c.execute("SELECT count(*) FROM caja_movimientos WHERE empresa_id = %s AND sucursal_id = %s",
                     (EMP, sucursal)).fetchone()[0] == 8


@pytest.mark.rf("RF-040")
def test_cierre_cuadrado_sin_justificacion_y_tarjeta_no_declarada_queda_marcada(n, c, sucursal):
    caja = actor(c, "u-caja")
    turno = n.abrir_turno(caja, EMP, sucursal, 10000, clave=k())
    cuenta = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}])
    cobrar(n, c, cuenta, "tarjeta", 4000)
    cerrado = n.cerrar_turno(caja, EMP, turno["turno_id"], {"10000": 1}, clave=k())
    assert cerrado["diferencia_clp"] == 0 and cerrado["requiere_revision"] is False
    assert cerrado["cuadratura"]["sin_declarar"] == ["tarjeta"]
    assert cerrado["entrega_siguiente_clp"] == 10000


# ------------------------------------------------------------------ permisos y validaciones
@pytest.mark.rf("RF-040", "RF-060")
def test_solo_quien_abrio_o_administracion_cierra_el_turno(n, c, sucursal):
    turno = n.abrir_turno(actor(c, "u-caja"), EMP, sucursal, 0, clave=k())
    with pytest.raises(Denegado):
        n.cerrar_turno(actor(c, "u-caja2"), EMP, turno["turno_id"], {"10": 0})
    with pytest.raises(Denegado):
        n.cerrar_turno(actor(c, "u-fin"), EMP, turno["turno_id"], {"10": 0})
    cerrado = n.cerrar_turno(actor(c, "u-admin"), EMP, turno["turno_id"], {"10": 0}, clave=k())
    assert cerrado["cerrado_por"] == "u-admin" and cerrado["abierto_por"] == "u-caja"


@pytest.mark.rf("RF-040")
def test_validaciones_de_montos_retiro_y_arqueo(n, c, sucursal):
    caja = actor(c, "u-caja")
    tid = n.abrir_turno(caja, EMP, sucursal, 5000, clave=k())["turno_id"]
    with pytest.raises(TransicionInvalida):
        n.registrar_movimiento(caja, EMP, tid, "retiro", 6000, "Depósito", custodio_receptor="Enrique")
    with pytest.raises(DatoInvalido):
        n.registrar_movimiento(caja, EMP, tid, "retiro", 1000, "Depósito")  # sin quien recibe
    with pytest.raises(DatoInvalido):
        n.registrar_movimiento(caja, EMP, tid, "egreso", 0, "Nada")
    with pytest.raises(DatoInvalido):
        n.registrar_movimiento(caja, EMP, tid, "regalo", 100, "Nada")
    with pytest.raises(DatoInvalido):
        n.abrir_turno(caja, EMP, sucursal, -1)
    for malo in ({"3000": 1}, {"diez": 1}, {"1000": -1}, {"1000": True}, {}):
        with pytest.raises(DatoInvalido):
            n.cerrar_turno(caja, EMP, tid, malo)
    with pytest.raises(DatoInvalido):
        n.cerrar_turno(caja, EMP, tid, {"5000": 1}, declarado={"cheque": 1})
    with pytest.raises(DatoInvalido):
        n.cerrar_turno(caja, EMP, tid, {"5000": 1}, retiro_al_cierre={"monto_clp": 6000, "custodio_receptor": "Enrique"})


@pytest.mark.rf("RF-040", "RF-021")
def test_un_pago_entra_una_sola_vez_a_la_caja(n, c, sucursal):
    from servicio.cafeteria import asientos_caja

    n.abrir_turno(actor(c, "u-caja"), EMP, sucursal, 0, clave=k())
    cuenta = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}])
    pago = cobrar(n, c, cuenta, "efectivo", 4000)
    with c.transaction():
        asientos_caja.asentar_cobro(c, EMP, sucursal, pago["pago_id"], "efectivo", 4000, "u-caja")
    assert c.execute("SELECT count(*) FROM caja_movimientos WHERE empresa_id = %s AND pago_id = %s AND tipo = 'cobro'",
                     (EMP, pago["pago_id"])).fetchone()[0] == 1


@pytest.mark.rf("RF-040")
def test_migracion_0108_se_revierte_y_se_vuelve_a_aplicar():
    """La reversión documentada deja la base como antes de 0108 y la migración se puede aplicar de nuevo."""
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        carpeta = Path(DIRECTORIO_MIGRACIONES) / "reversiones"
        reversion = (carpeta / "0108_cafeteria_caja.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            # Las reversiones van en orden inverso: primero conciliación (0135) y custodia (0113), que dependen de caja.
            c.execute((carpeta / "0135_custodia_conciliacion.sql").read_text(encoding="utf-8"))
            c.execute((carpeta / "0113_cafeteria_custodia_depositos.sql").read_text(encoding="utf-8"))
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('caja_turnos'), to_regclass('caja_movimientos')").fetchone() == (None, None)
            assert c.execute("SELECT count(*) FROM ajustes_plataforma WHERE clave = 'caja_tolerancia_revision_clp'").fetchone()[0] == 0
            assert c.execute("SELECT to_regclass('pagos')").fetchone()[0] == "pagos"
        assert aplicar_migraciones(_url(nombre)) == [
            "0108_cafeteria_caja", "0113_cafeteria_custodia_depositos", "0135_custodia_conciliacion",
        ]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-040", "CP-02.03")
def test_cobro_simultaneo_con_el_cierre_queda_en_un_solo_lugar(url, n, c, sucursal):
    """Un cobro que llega mientras se cierra el turno entra al cierre o queda para el turno siguiente, nunca en ambos ni en ninguno."""
    def recibir():  # fondo = lo que entregó el turno anterior, para no exigir nota en cada vuelta
        return (n.estado(actor(c, "u-caja"), EMP, sucursal)["entrega_pendiente"] or {}).get("monto_clp", 0)

    for _ in range(5):
        tid = n.abrir_turno(actor(c, "u-caja"), EMP, sucursal, recibir(), clave=k())["turno_id"]
        cuenta = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}])
        barrera = threading.Barrier(2)
        errores = []

        def cobrar_en_paralelo():
            with psycopg.connect(url, autocommit=True) as conexion:
                barrera.wait()
                try:
                    cobrar(Caja(conexion), conexion, cuenta, "efectivo", 4000)
                except Exception as error:  # noqa: BLE001 - se reporta abajo
                    errores.append(error)

        def cerrar_en_paralelo():
            with psycopg.connect(url, autocommit=True) as conexion:
                barrera.wait()
                try:
                    Caja(conexion).cerrar_turno(cargar_actor(conexion, "u-caja"), EMP, tid, {"10": 0},
                                                justificacion="Cierre de prueba concurrente", clave=k())
                except Exception as error:  # noqa: BLE001 - se reporta abajo
                    errores.append(error)

        hilos = [threading.Thread(target=cobrar_en_paralelo), threading.Thread(target=cerrar_en_paralelo)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        assert errores == []
        turno_del_cobro = c.execute("SELECT m.turno_id FROM caja_movimientos m JOIN pagos p ON p.empresa_id = m.empresa_id "
                                    "AND p.id = m.pago_id WHERE p.cuenta_id = %s AND m.tipo = 'cobro'", (cuenta,)).fetchall()
        assert len(turno_del_cobro) == 1
        cerrado = n.detalle_turno(actor(c, "u-caja"), EMP, tid)
        incluido = cerrado["cuadratura"]["totales"]["por_medio_clp"]["efectivo"]
        fondo = cerrado["fondo_inicial_clp"]
        if turno_del_cobro[0][0] == tid:
            assert incluido == 4000 and cerrado["efectivo_esperado_clp"] == fondo + 4000
        else:
            assert turno_del_cobro[0][0] is None and incluido == 0
            # Lo absorbe el turno siguiente.
            siguiente = n.abrir_turno(actor(c, "u-caja"), EMP, sucursal, recibir(), clave=k())
            assert siguiente["totales"]["recibido_sin_turno_clp"] == 4000
            n.cerrar_turno(actor(c, "u-caja"), EMP, siguiente["turno_id"], {"1000": 4}, clave=k())


# ------------------------------------------------------------------ cierre diario y reapertura autorizada
@pytest.mark.rf("RF-040", "RF-060", "CP-02.03")
def test_cierre_diario_congela_el_dia_y_solo_gerencia_lo_reabre_con_motivo(n, c, sucursal):
    caja, adm, ger = actor(c, "u-caja"), actor(c, "u-admin"), actor(c, "u-ger")
    hoy = lotes.hoy()
    turno = n.abrir_turno(caja, EMP, sucursal, 10000, clave=k())
    cuenta = cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 1}])
    cobrar(n, c, cuenta, "efectivo", 4000)
    with pytest.raises(TransicionInvalida):  # con un turno abierto no se cierra el día
        n.cerrar_dia(adm, EMP, sucursal, hoy, clave=k())
    n.cerrar_turno(caja, EMP, turno["turno_id"], {"10000": 1, "2000": 2}, clave=k())
    with pytest.raises(Denegado):  # la caja no cierra el día
        n.cerrar_dia(caja, EMP, sucursal, hoy, clave=k())
    with pytest.raises(DatoInvalido):  # un día futuro no se cierra
        n.cerrar_dia(adm, EMP, sucursal, hoy + timedelta(days=1))
    clave = k()
    cierre = n.cerrar_dia(adm, EMP, sucursal, hoy, clave=clave)
    assert n.cerrar_dia(adm, EMP, sucursal, hoy, clave=clave) == cierre  # reintento: no duplica
    assert cierre["estado"] == "cerrado" and cierre["version"] == 1 and cierre["total_ventas_clp"] == 4000
    assert cierre["pendientes"] == []
    with pytest.raises(TransicionInvalida):
        n.cerrar_dia(adm, EMP, sucursal, hoy, clave=k())
    # Con el día cerrado no se abre otro turno (servicio y base).
    assert n.estado(caja, EMP, sucursal)["dia_cerrado"] is True
    with pytest.raises(TransicionInvalida):
        n.abrir_turno(caja, EMP, sucursal, 0, clave=k())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("INSERT INTO caja_turnos (empresa_id, id, sucursal_id, fecha_negocio, abierto_por, fondo_inicial_clp) "
                  "VALUES (%s, 'TUR-X', %s, %s, 'u-caja', 0)", (EMP, sucursal, hoy))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # el historial no se reescribe
        c.execute("UPDATE caja_dias SET motivo = 'x' WHERE empresa_id = %s AND sucursal_id = %s", (EMP, sucursal))
    # Reapertura: Administración no puede; Gerencia sí, con motivo.
    with pytest.raises(Denegado):
        n.reabrir_dia(adm, EMP, sucursal, hoy, "Faltó registrar un cobro de la tarde", clave=k())
    with pytest.raises(DatoInvalido):
        n.reabrir_dia(ger, EMP, sucursal, hoy, "corto", clave=k())
    reabierto = n.reabrir_dia(ger, EMP, sucursal, hoy, "Faltó registrar un cobro de la tarde", clave=k())
    assert reabierto == {"sucursal_id": sucursal, "fecha": hoy.isoformat(), "estado": "reabierto", "version": 2}
    with pytest.raises(TransicionInvalida):
        n.reabrir_dia(ger, EMP, sucursal, hoy, "Otra vez, por las dudas", clave=k())
    # Se opera de nuevo y se vuelve a cerrar: el historial guarda las dos fotos.
    otro = n.abrir_turno(caja, EMP, sucursal, 14000, clave=k())
    cobrar(n, c, cuenta_con(n, c, sucursal, [{"producto_id": "sandwich", "cantidad": 1}], mesa="M2"), "tarjeta", 6000)
    n.cerrar_turno(caja, EMP, otro["turno_id"], {"10000": 1, "2000": 2}, clave=k())
    segundo = n.cerrar_dia(adm, EMP, sucursal, hoy, clave=k())
    assert segundo["version"] == 3 and segundo["total_ventas_clp"] == 10000
    resumen = n.resumen_dia(actor(c, "u-audit"), EMP, sucursal, hoy)
    assert resumen["cierre"]["estado"] == "cerrado" and resumen["cierre"]["version"] == 3
    assert [(h["tipo"], h["total_ventas_clp"]) for h in resumen["historial_cierre"]] == \
        [("cierre", 4000), ("reapertura", None), ("cierre", 10000)]
    assert resumen["historial_cierre"][1]["motivo"] == "Faltó registrar un cobro de la tarde"
    avisos = c.execute("SELECT tipo, agregado_id FROM outbox_eventos WHERE empresa_id = %s AND correlacion = %s ORDER BY id",
                       (EMP, f"{sucursal}:{hoy.isoformat()}")).fetchall()
    assert avisos == [("DiaCajaCerrado", f"{sucursal}:{hoy.isoformat()}:v1"), ("DiaCajaReabierto", f"{sucursal}:{hoy.isoformat()}:v2"),
                      ("DiaCajaCerrado", f"{sucursal}:{hoy.isoformat()}:v3")]


@pytest.mark.rf("RF-040", "CP-02.03")
def test_cierre_diario_con_pendientes_exige_observacion(n, c, sucursal):
    adm = actor(c, "u-admin")
    hoy = lotes.hoy()
    # Un cobro sin turno y una cuenta con saldo: el cierre pide explicarlo.
    cobrar(n, c, cuenta_con(n, c, sucursal, [{"producto_id": "cafe", "cantidad": 2}]), "efectivo", 4000)
    with pytest.raises(DatoInvalido) as error:
        n.cerrar_dia(adm, EMP, sucursal, hoy, clave=k())
    assert "cobros sin turno" in str(error.value) and "saldo pendiente" in str(error.value)
    cierre = n.cerrar_dia(adm, EMP, sucursal, hoy, observacion="Mesa 1 paga mañana; la caja no se abrió", clave=k())
    assert len(cierre["pendientes"]) == 3  # sin turnos, cobro sin turno y cuenta con saldo


@pytest.mark.rf("RF-040")
def test_migracion_0112_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        reversion = (Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0112_cafeteria_cierre_diario.sql").read_text(encoding="utf-8")
        with psycopg.connect(_url(nombre)) as c:
            c.execute(reversion)
            c.commit()
            assert c.execute("SELECT to_regclass('caja_dias')").fetchone()[0] is None
            assert c.execute("SELECT count(*) FROM pg_trigger WHERE tgname = 'caja_turnos_dia_abierto'").fetchone()[0] == 0
        assert aplicar_migraciones(_url(nombre)) == ["0112_cafeteria_cierre_diario"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
