"""RF-073 · SDD-10 (CA-10.01) · ciclo de vida del catálogo y discontinuación sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest

from servicio.cafeteria.ciclo_vida_catalogo import CicloVidaCatalogo
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, sucursal, url,
)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]


@pytest.fixture
def cv(c):  # noqa: F811
    return CicloVidaCatalogo(c)


@pytest.mark.rf("RF-073", "SDD-10", "CA-10.01")
def test_producto_con_venta_en_ventana_o_insumo_con_receta_vigente_no_se_archivan(cv, c, sucursal):  # noqa: F811
    ger, adm, comp, caja = actor(c, "u-ger"), actor(c, "u-admin"), actor(c, "u-compras"), actor(c, "u-caja")
    ins = f"ins-rec-{sucursal}"
    prod = f"prod-rec-{sucursal}"
    c.execute("INSERT INTO insumos (empresa_id, id, nombre, unidad) VALUES (%s, %s, 'Insumo receta', 'g')", (EMP, ins))
    cv.publicar_producto(ger, EMP, prod, "Té Chai", 3500, "barra", {ins: 10}, [sucursal])

    # Venta reciente sobre prod (sin compras registradas para el insumo).
    cuenta = cv.abrir_cuenta(caja, EMP, sucursal, "ordinaria", mesa_id="M1", clave=k())["cuenta_id"]
    cv.agregar_lineas(caja, EMP, cuenta, [{"producto_id": prod, "cantidad": 1}], clave=k())

    rep = cv.evaluar_candidatos(comp, EMP, ventana_dias=90)
    assert rep["ventana_dias"] == 90 and rep["politica_ventana_aprobada"] is False
    por_id = {(i["tipo_item"], i["item_id"]): i for i in rep["items"]}
    # Producto sin compras pero con venta en ventana: no es candidato ni se archiva automáticamente.
    assert por_id[("producto", prod)]["candidato_inactividad"] is False
    assert por_id[("producto", prod)]["archivo_automatico"] is False
    assert "ventas_en_ventana" in por_id[("producto", prod)]["bloqueos"]
    # Insumo referenciado por receta vigente: bloqueado por receta_vigente.
    assert "receta_vigente" in por_id[("insumo", ins)]["bloqueos"]
    assert por_id[("insumo", ins)]["recetas_activas"][0]["producto_id"] == prod

    # Compras propone archivar ambos; Administración no puede aprobar ninguno mientras sigan bloqueados.
    prop_prod = cv.proponer_archivo(comp, EMP, "producto", prod, "discontinuado", "Revisión trimestral de carta", clave=k())
    with pytest.raises(TransicionInvalida, match="ventas dentro de la ventana"):
        cv.decidir_archivo(adm, EMP, prop_prod["propuesta_id"], True, "Intento de archivo con ventas")

    prop_ins = cv.proponer_archivo(comp, EMP, "insumo", ins, "discontinuado", "Sin compras registradas", clave=k())
    with pytest.raises(TransicionInvalida, match="receta vigente"):
        cv.decidir_archivo(adm, EMP, prop_ins["propuesta_id"], True, "Intento de archivo con receta")

    # Compras no puede aprobar ni reactivar (solo proponer).
    with pytest.raises(Denegado):
        cv.decidir_archivo(comp, EMP, prop_ins["propuesta_id"], False, "No tiene permiso")
    # Rechazar propuesta deja constancia en historial.
    rech = cv.decidir_archivo(adm, EMP, prop_ins["propuesta_id"], False, "Se mantiene por receta vigente")
    assert rech["estado"] == "rechazada"


@pytest.mark.rf("RF-073", "SDD-10", "CA-10.01")
def test_archivo_logico_sku_sin_dependencias_conserva_historia_impide_venta_y_reactiva(cv, c, sucursal):  # noqa: F811
    ger, adm, caja = actor(c, "u-ger"), actor(c, "u-admin"), actor(c, "u-caja")
    prod = f"prod-ant-{sucursal}"
    cv.publicar_producto(ger, EMP, prod, "Kuchen antiguo", 4200, "vitrina", {}, [sucursal])

    # Venta histórica hace 120 días (fuera de ventana de 90 días).
    cuenta = cv.abrir_cuenta(caja, EMP, sucursal, "ordinaria", mesa_id="M1", clave=k())["cuenta_id"]
    cv.agregar_lineas(caja, EMP, cuenta, [{"producto_id": prod, "cantidad": 1}], clave=k())
    cv.registrar_pago(caja, EMP, cuenta, "efectivo", 4200, f"ef-{k()}", clave=k())
    hace_120 = datetime.now(timezone.utc) - timedelta(days=120)
    c.execute("UPDATE lineas_cuenta SET creado_en = %s WHERE empresa_id = %s AND producto_id = %s", (hace_120, EMP, prod))

    rep = cv.evaluar_candidatos(adm, EMP, ventana_dias=90, tipo_item="producto")
    assert any(i["item_id"] == prod for i in rep["candidatos"])

    # Propuesta idempotente + aprobación de archivo lógico como SKU temporal.
    clave = k()
    p1 = cv.proponer_archivo(adm, EMP, "producto", prod, "temporal", "Fuera de temporada de invierno", clave=clave)
    p2 = cv.proponer_archivo(adm, EMP, "producto", prod, "temporal", "Fuera de temporada de invierno", clave=clave)
    assert p1 == p2
    arch = cv.decidir_archivo(adm, EMP, p1["propuesta_id"], True, "Aprobado archivo temporal de temporada")
    assert arch["estado"] == "archivado" and arch["clasificacion"] == "temporal" and arch["activo"] is False

    # Historia conservada (nunca se borra el producto ni sus ventas pasadas).
    assert c.execute("SELECT activo, clasificacion FROM productos_venta WHERE empresa_id = %s AND id = %s", (EMP, prod)).fetchone() == (False, "temporal")
    assert c.execute("SELECT count(*) FROM lineas_cuenta WHERE empresa_id = %s AND producto_id = %s", (EMP, prod)).fetchone()[0] == 1

    # Nueva venta queda bloqueada.
    cuenta2 = cv.abrir_cuenta(caja, EMP, sucursal, "ordinaria", mesa_id="M1", clave=k())["cuenta_id"]
    with pytest.raises(TransicionInvalida, match="no disponible"):
        cv.agregar_lineas(caja, EMP, cuenta2, [{"producto_id": prod, "cantidad": 1}], clave=k())

    # Reactivación autorizada restaura venta; caja no puede reactivar.
    with pytest.raises(Denegado):
        cv.reactivar(caja, EMP, "producto", prod, "Intento sin permiso")
    reac = cv.reactivar(adm, EMP, "producto", prod, "Vuelve carta de temporada", sucursales=[sucursal], clave=k())
    assert reac["activo"] is True and reac["clasificacion"] == "vigente"
    agregado = cv.agregar_lineas(caja, EMP, cuenta2, [{"producto_id": prod, "cantidad": 1}], clave=k())
    assert len(agregado["unidades"]) == 1

    # Historial es inmutable (solo inserción).
    hist = cv.historial(adm, EMP, tipo_item="producto", item_id=prod)
    assert [e["evento"] for e in hist["eventos"]] == ["reactivado", "archivado", "propuesta"]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE catalogo_ciclo_vida_eventos SET motivo = 'alterado' WHERE empresa_id = %s", (EMP,))


@pytest.mark.rf("RF-073", "SDD-10", "CA-10.01")
def test_insumo_con_orden_abierta_bloquea_archivo_y_archivado_impide_compra_conservando_facturas(cv, c, sucursal):  # noqa: F811
    adm = actor(c, "u-admin")
    ins = f"ins-disc-{sucursal}"
    c.execute("INSERT INTO insumos (empresa_id, id, nombre, unidad) VALUES (%s, %s, 'Insumo discontinuable', 'u')", (EMP, ins))
    prv = proveedor(cv, c, rut_nuevo())
    # Factura histórica (debe conservarse tras archivar).
    cv.registrar_factura(adm, EMP, prv, 33, f"FAC-{k()[:8]}", [{"insumo_id": ins, "cantidad": 2, "precio_unitario_clp": 500}], clave=k())
    # Orden abierta bloquea el archivo.
    oc = cv.crear_orden(adm, EMP, sucursal, prv, [{"insumo_id": ins, "cantidad": 5, "precio_unitario_clp": 500}], clave=k())["orden_id"]
    p = cv.proponer_archivo(adm, EMP, "insumo", ins, "discontinuado", "Proveedor dejó de fabricarlo", clave=k())
    assert p["ordenes_abiertas"][0]["orden_id"] == oc
    with pytest.raises(TransicionInvalida, match="órdenes de compra abiertas"):
        cv.decidir_archivo(adm, EMP, p["propuesta_id"], True, "No debe pasar con orden abierta")

    # Al cancelar la orden abierta, el archivo lógico se aprueba y bloquea nuevas compras conservando facturas históricas.
    cv.cancelar_orden(adm, EMP, oc, "Se cancela por discontinuación del proveedor")
    arch = cv.decidir_archivo(adm, EMP, p["propuesta_id"], True, "Sin dependencias, se discontinua")
    assert arch["estado"] == "archivado" and arch["clasificacion"] == "discontinuado"
    assert c.execute("SELECT count(*) FROM factura_lineas WHERE empresa_id = %s AND insumo_id = %s", (EMP, ins)).fetchone()[0] == 1
    with pytest.raises(TransicionInvalida, match="archivado o discontinuado"):
        cv.crear_orden(adm, EMP, sucursal, prv, [{"insumo_id": ins, "cantidad": 1, "precio_unitario_clp": 500}], clave=k())

    # Otra empresa no accede a la propuesta.
    c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES ('EMP-SB', '76000005-4', 'SB Inversiones') ON CONFLICT DO NOTHING")
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-sb', 'EMP-SB', 'u-sb', 'caja', 'x') ON CONFLICT DO NOTHING")
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-sb', 'EMP-SB', NULL, 'administracion') ON CONFLICT DO NOTHING")
    with pytest.raises(NoEncontrado):
        cv.decidir_archivo(actor(c, "u-sb"), "EMP-SB", p["propuesta_id"], True, "Otra sociedad")


@pytest.mark.rf("RF-073", "SDD-10")
def test_migracion_0133_se_revierte_y_se_vuelve_a_aplicar():
    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev33_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0133_ciclo_vida_catalogo.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute(
                "SELECT to_regclass('catalogo_ciclo_vida_propuestas'), to_regclass('catalogo_ciclo_vida_eventos')"
            ).fetchone() == (None, None)
        assert aplicar_migraciones(_url(nombre)) == ["0133_ciclo_vida_catalogo"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
