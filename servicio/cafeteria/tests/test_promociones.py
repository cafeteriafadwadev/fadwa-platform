"""RF-082 · SDD-14 (CA-14.07) · promociones y merma sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.promociones import Promociones
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def pro(c):  # noqa: F811
    return Promociones(c)


def recibir(pro, suc, insumo, cantidad, vence_en_dias, costo, *, sin_fecha=False) -> str:
    """Recibe un lote (vence en N días, o sin fecha límite) con su costo y devuelve su id."""
    prv = proveedor(pro, pro.c, rut_nuevo())
    linea = {"insumo_id": insumo, "recibida": cantidad, "costo_unitario_clp": costo}
    if not sin_fecha:
        linea["vencimiento"] = (lotes.hoy() + timedelta(days=vence_en_dias)).isoformat()
    pro.registrar_recepcion(actor(pro.c, "u-bodega"), EMP, suc, prv, [linea])
    return pro.c.execute("SELECT id FROM lotes WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = %s "
                         "ORDER BY creado_en DESC, id DESC LIMIT 1", (EMP, suc, insumo)).fetchone()[0]


def publicar(pro, suc, producto, precio, receta):
    pro.publicar_producto(actor(pro.c, "u-ger"), EMP, producto, producto, precio, "cocina", receta, [suc])


def politica(pro, margen=30, ventana=3):
    pro.fijar_politica(actor(pro.c, "u-ger"), EMP, margen, ventana)


def torta_lista(pro, suc, vence=2, cantidad=10, costo=1000):
    publicar(pro, suc, f"torta-{suc}", 4000, {"torta": 1})
    return f"torta-{suc}", recibir(pro, suc, "torta", cantidad, vence, costo)


def snapshot(c, suc):
    return (c.execute("SELECT producto_id, version, precio_clp FROM producto_versiones ORDER BY 1, 2").fetchall(),
            c.execute("SELECT producto_id, version, disponible FROM carta_sucursal WHERE sucursal_id = %s ORDER BY 1", (suc,)).fetchall())


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_sin_margen_minimo_aprobado_no_se_propone_y_solo_gerencia_lo_fija(pro, c, sucursal):  # noqa: F811
    producto, _ = torta_lista(pro, sucursal)
    if c.execute("SELECT count(*) FROM promocion_politicas").fetchone()[0] == 0:
        with pytest.raises(TransicionInvalida, match="margen mínimo aprobado"):
            pro.proponer(actor(c, "u-admin"), EMP, sucursal, [{"producto_id": producto, "cantidad": 1}], 25)
    for uid in ("u-admin", "u-caja", "u-fin"):
        with pytest.raises(Denegado):
            pro.fijar_politica(actor(c, uid), EMP, 30, 3)
    for malo in (-1, 100, "x"):
        with pytest.raises(TransicionInvalida):
            pro.fijar_politica(actor(c, "u-ger"), EMP, malo, 3)
    for malo in (0, 61, True, 2.5):
        with pytest.raises(TransicionInvalida):
            pro.fijar_politica(actor(c, "u-ger"), EMP, 30, malo)
    assert pro.fijar_politica(actor(c, "u-ger"), EMP, 30, 3)["margen_minimo_pct"] == "30"
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # la política es de solo inserción
        c.execute("UPDATE promocion_politicas SET margen_minimo_pct = 1")


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_lote_proximo_a_vencer_y_apto_da_sugerencia_con_margen_calculado(pro, c, sucursal):  # noqa: F811
    politica(pro)
    producto, lote = torta_lista(pro, sucursal)  # 10 porciones, vencen en 2 días, costo 1.000, precio 4.000
    antes = snapshot(c, sucursal)
    p = pro.proponer(actor(c, "u-admin"), EMP, sucursal, [{"producto_id": producto, "cantidad": 1}], 25,
                     demanda_base_diaria=2, incremento_demanda_pct=100)
    assert p["estado"] == "propuesta" and p["tipo"] == "descuento" and p["requiere_aprobacion"] is True
    # 25 % de descuento: 4.000 → 3.000; margen (3.000 − 1.000) / 3.000 = 66,67 %.
    assert (p["precio_base_clp"], p["precio_promo_clp"], p["costo_unitario_clp"], p["margen_pct"]) == (4000, 3000, "1000.00", "66.67")
    # 2 días a vencer, demanda 2/día: sin promoción se venden 4 (a precio completo); con +100 % de demanda, 8.
    assert (p["dias_a_vencer"], p["stock_unidades"], p["unidades_sugeridas"]) == (2, 10, 8)
    assert p["merma_evitable_unidades"] == 4 and p["merma_evitable_clp"] == 4000          # 4 unidades que se perderían
    assert p["canibalizacion_clp"] == 4000 and p["costo_incremental_clp"] == 4000        # 4 × (4.000 − 3.000); 4 × 1.000
    assert p["contribucion_delta_clp"] == 4000                                              # 8 × 2.000 − 4 × 3.000
    assert p["lotes"] == [lote]
    d = pro.ver(actor(c, "u-admin"), EMP, p["promocion_id"])
    assert (d["estado"], d["margen_minimo_pct"], d["propuesto_por"]) == ("propuesta", "30.00", "u-admin")
    assert d["items"] == [{"producto_id": producto, "version": 1, "cantidad": 1, "precio_clp": 4000}]
    assert [(x["insumo_id"], x["lote_id"]) for x in d["lotes"]] == [("torta", lote)] and d["supuestos"]["ventana_dias"] == 3
    assert [e["evento"] for e in d["eventos"]] == ["propuesta"]
    # Proponer no cambia carta ni precios.
    assert snapshot(c, sucursal) == antes


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_combo_suma_productos_costos_y_toma_el_lote_que_vence_primero(pro, c, sucursal):  # noqa: F811
    politica(pro)
    torta, _ = torta_lista(pro, sucursal)
    publicar(pro, sucursal, f"pan-{sucursal}", 1500, {"pan": 1})
    recibir(pro, sucursal, "pan", 20, 10, 300)
    p = pro.proponer(actor(c, "u-admin"), EMP, sucursal,
                     [{"producto_id": torta, "cantidad": 1}, {"producto_id": f"pan-{sucursal}", "cantidad": 1}], 20,
                     demanda_base_diaria=1, incremento_demanda_pct=50, capacidad_diaria=3)
    assert p["tipo"] == "combo" and p["estado"] == "propuesta"
    assert (p["precio_base_clp"], p["precio_promo_clp"], p["costo_unitario_clp"], p["margen_pct"]) == (5500, 4400, "1300.00", "70.45")
    assert (p["dias_a_vencer"], p["stock_unidades"]) == (2, 10)        # manda el insumo que vence primero; el stock, el que menos rinde
    assert p["unidades_sugeridas"] == 3                                  # demanda 1 × 2 días × 1,5 = 3, dentro de la capacidad (3 × 2)
    assert len(pro.ver(actor(c, "u-admin"), EMP, p["promocion_id"])["items"]) == 2


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_lo_vencido_no_apto_o_sin_trazabilidad_no_se_ofrece(pro, c, sucursal):  # noqa: F811
    politica(pro)
    adm = actor(c, "u-admin")
    producto, lote = torta_lista(pro, sucursal)
    item = [{"producto_id": producto, "cantidad": 1}]
    # Con el reloj adelantado, el lote ya venció: no se ofrece (y no queda propuesta).
    with pytest.raises(TransicionInvalida, match="vencido"):
        pro.proponer(adm, EMP, sucursal, item, 25, hoy=lotes.hoy() + timedelta(days=5))
    # Un lote en cuarentena tampoco.
    c.execute("INSERT INTO lote_eventos (empresa_id, lote_id, estado, motivo, actor) VALUES (%s, %s, 'cuarentena', 'revisión', 'u-admin')", (EMP, lote))
    with pytest.raises(TransicionInvalida, match="cuarentena"):
        pro.proponer(adm, EMP, sucursal, item, 25)
    # Un lote sin fecha límite (trazabilidad incompleta) no se promociona.
    publicar(pro, sucursal, f"pan-{sucursal}", 1500, {"pan": 1})
    recibir(pro, sucursal, "pan", 5, 0, 300, sin_fecha=True)
    with pytest.raises(TransicionInvalida, match="trazabilidad incompleta"):
        pro.proponer(adm, EMP, sucursal, [{"producto_id": f"pan-{sucursal}", "cantidad": 1}], 25)
    # Un producto fuera de carta, sin receta o sin costo conocido no se ofrece.
    with pytest.raises(TransicionInvalida, match="carta"):
        pro.proponer(adm, EMP, sucursal, [{"producto_id": "no-existe", "cantidad": 1}], 25)
    publicar(pro, sucursal, f"leche-{sucursal}", 900, {"leche": 1})
    recibir(pro, sucursal, "leche", 5, 1, None)
    with pytest.raises(TransicionInvalida, match="costo desconocido"):
        pro.proponer(adm, EMP, sucursal, [{"producto_id": f"leche-{sucursal}", "cantidad": 1}], 25)
    assert c.execute("SELECT count(*) FROM promociones WHERE sucursal_id = %s", (sucursal,)).fetchone()[0] == 0
    # Un lote sin fecha junto a otro apto: solo cuenta el apto, y si vence lejos no necesita promoción.
    otra = f"pan-{sucursal}"
    recibir(pro, sucursal, "pan", 8, 40, 200)
    with pytest.raises(TransicionInvalida, match="ningún lote vence dentro de 3 días"):
        pro.proponer(adm, EMP, sucursal, [{"producto_id": otra, "cantidad": 1}], 25)
    cand = {x["producto_id"]: x for x in pro.candidatos(adm, EMP, sucursal)}
    assert cand[producto]["ofertable"] is False and "cuarentena" in cand[producto]["razon"]
    assert cand[otra]["ofertable"] is False and cand[otra]["razon"].startswith("ningún lote vence") and cand[otra]["stock_unidades"] == 8


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_combo_bajo_el_piso_de_margen_se_bloquea_y_no_se_aprueba(pro, c, sucursal):  # noqa: F811
    politica(pro, margen=30)
    producto, _ = torta_lista(pro, sucursal)
    item = [{"producto_id": producto, "cantidad": 1}]
    # 80 % de descuento: 800 < costo 1.000 → margen negativo; 40 %: 2.400 → 58,33 % (sobre el piso); 70 %: 1.200 → 16,67 % (bajo el piso).
    ok = pro.proponer(actor(c, "u-admin"), EMP, sucursal, item, 40, demanda_base_diaria=1)
    assert (ok["estado"], ok["margen_pct"]) == ("propuesta", "58.33")
    for descuento, margen in ((70, "16.67"), (80, "-25.00")):
        b = pro.proponer(actor(c, "u-admin"), EMP, sucursal, item, descuento, demanda_base_diaria=1)
        assert (b["estado"], b["margen_pct"]) == ("bloqueada", margen) and "bajo_piso_margen" in b["motivo_bloqueo"]
        with pytest.raises(TransicionInvalida, match="bloqueada"):
            pro.decidir(actor(c, "u-ger"), EMP, b["promocion_id"], True)
        with pytest.raises(TransicionInvalida):
            pro.activar(actor(c, "u-ger"), EMP, b["promocion_id"])
        assert [e["evento"] for e in pro.ver(actor(c, "u-admin"), EMP, b["promocion_id"])["eventos"]] == ["bloqueada"]
    # Gerencia puede subir el piso y la misma propuesta de antes habría quedado bloqueada.
    politica(pro, margen=60)
    assert pro.proponer(actor(c, "u-admin"), EMP, sucursal, item, 40, demanda_base_diaria=1)["estado"] == "bloqueada"
    politica(pro, margen=30)


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_sin_aprobacion_no_se_publica_y_activar_no_cambia_carta_ni_precios(pro, c, sucursal):  # noqa: F811
    politica(pro)
    producto, lote = torta_lista(pro, sucursal)
    adm, ger = actor(c, "u-admin"), actor(c, "u-ger")
    antes = snapshot(c, sucursal)
    p = pro.proponer(adm, EMP, sucursal, [{"producto_id": producto, "cantidad": 1}], 25, demanda_base_diaria=2, incremento_demanda_pct=100)
    pid = p["promocion_id"]
    with pytest.raises(TransicionInvalida, match="sin aprobación"):
        pro.activar(adm, EMP, pid)
    with pytest.raises(TransicionInvalida, match="quien propone"):
        pro.decidir(adm, EMP, pid, True)                                    # quien propone no aprueba
    for uid in ("u-caja", "u-bodega", "u-fin"):
        with pytest.raises(Denegado):
            pro.decidir(actor(c, uid), EMP, pid, True)
    with pytest.raises(TransicionInvalida, match="motivo"):
        pro.decidir(ger, EMP, pid, False)                                   # rechazar exige motivo
    assert pro.decidir(ger, EMP, pid, True)["estado"] == "aprobada"
    with pytest.raises(TransicionInvalida, match="aprobada"):
        pro.decidir(ger, EMP, pid, True)                                    # no se decide dos veces
    r = pro.activar(adm, EMP, pid)
    assert (r["estado"], r["modifica_carta"]) == ("activa", False)
    d = pro.ver(adm, EMP, pid)
    assert [e["evento"] for e in d["eventos"]] == ["propuesta", "aprobada", "activada"] and d["decidido_por"] == "u-ger"
    assert snapshot(c, sucursal) == antes                                   # ni carta ni precios cambiaron
    assert pro.cerrar(adm, EMP, pid, "terminó la campaña de la semana")["estado"] == "cerrada"
    with pytest.raises(TransicionInvalida):
        pro.cerrar(adm, EMP, pid, "otra vez, sin estado activo")
    # Rechazada con motivo no se activa.
    q = pro.proponer(adm, EMP, sucursal, [{"producto_id": producto, "cantidad": 1}], 20, demanda_base_diaria=1)
    assert pro.decidir(ger, EMP, q["promocion_id"], False, "el margen no compensa la canibalización")["estado"] == "rechazada"
    with pytest.raises(TransicionInvalida):
        pro.activar(adm, EMP, q["promocion_id"])
    # Los eventos no se editan ni se borran.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE promocion_eventos SET actor = 'x' WHERE promocion_id = %s", (pid,))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM promocion_lotes WHERE promocion_id = %s", (pid,))


@pytest.mark.rf("RF-082", "SDD-14", "CA-14.07")
def test_activar_con_el_lote_vencido_cierra_la_promocion(pro, c, sucursal):  # noqa: F811
    politica(pro)
    producto, lote = torta_lista(pro, sucursal)
    adm, ger = actor(c, "u-admin"), actor(c, "u-ger")
    p = pro.proponer(adm, EMP, sucursal, [{"producto_id": producto, "cantidad": 1}], 25, demanda_base_diaria=1)
    pro.decidir(ger, EMP, p["promocion_id"], True)
    with pytest.raises(TransicionInvalida, match="se cerró"):
        pro.activar(adm, EMP, p["promocion_id"], hoy=lotes.hoy() + timedelta(days=5))
    d = pro.ver(adm, EMP, p["promocion_id"])
    assert d["estado"] == "cerrada" and d["eventos"][-1]["evento"] == "cerrada" and lote in d["eventos"][-1]["motivo"]


@pytest.mark.rf("RF-082", "SDD-14", "RF-004")
def test_repetir_la_propuesta_con_la_misma_clave_no_duplica_y_el_ambito_se_respeta(pro, c, sucursal):  # noqa: F811
    politica(pro)
    producto, _ = torta_lista(pro, sucursal)
    item, clave = [{"producto_id": producto, "cantidad": 1}], k()
    a = pro.proponer(actor(c, "u-admin"), EMP, sucursal, item, 25, demanda_base_diaria=2, clave=clave)
    b = pro.proponer(actor(c, "u-admin"), EMP, sucursal, item, 25, demanda_base_diaria=2, clave=clave)
    assert a == b and c.execute("SELECT count(*) FROM promociones WHERE sucursal_id = %s", (sucursal,)).fetchone()[0] == 1
    for malo in ([], [{"producto_id": producto, "cantidad": 0}], [{"producto_id": producto, "cantidad": 1, "x": 1}],
                 [{"producto_id": producto, "cantidad": 1}, {"producto_id": producto, "cantidad": 1}]):
        with pytest.raises(TransicionInvalida):
            pro.proponer(actor(c, "u-admin"), EMP, sucursal, malo, 25)
    for descuento in (0, 100, -5, "x"):
        with pytest.raises(TransicionInvalida):
            pro.proponer(actor(c, "u-admin"), EMP, sucursal, item, descuento)
    for uid in ("u-caja", "u-bodega", "u-prod"):
        with pytest.raises(Denegado):
            pro.proponer(actor(c, uid), EMP, sucursal, item, 25)
    # Finanzas y auditoría leen; un administrador de otra sucursal no ve nada de esta.
    assert pro.listar(actor(c, "u-fin"), EMP, sucursal, "propuesta")
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-adm-otra', %s, 'Admin otra', 'caja', 'x') "
              "ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-adm-otra', %s, %s, 'administracion')", (EMP, otra))
    ajeno = actor(c, "u-adm-otra")
    with pytest.raises(NoEncontrado):
        pro.listar(ajeno, EMP, sucursal)
    with pytest.raises(NoEncontrado):
        pro.ver(ajeno, EMP, a["promocion_id"])
    with pytest.raises(NoEncontrado):
        pro.decidir(ajeno, EMP, a["promocion_id"], True)


def test_migracion_0130_se_revierte_y_se_vuelve_a_aplicar():
    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev30_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0130_promociones_merma.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_name IN ('promociones', 'promocion_politicas', 'promocion_items', 'promocion_lotes', 'promocion_eventos')"
            ).fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0130_promociones_merma"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
