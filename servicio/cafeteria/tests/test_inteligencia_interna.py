"""RF-075 / RF-053 · SDD-12 (CA-12.01) y D-14 · inteligencia comercial interna y estadísticas sobre PostgreSQL.
Datos sintéticos. Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from servicio.cafeteria.abastecimiento import Abastecimiento
from servicio.cafeteria.inteligencia_interna import InteligenciaInterna
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, actor, c, k, proveedor, rut_nuevo, sucursal, url,
)
from servicio.core.permisos import Denegado, NoEncontrado

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]


@pytest.fixture
def intel(c):  # noqa: F811
    return InteligenciaInterna(c)


@pytest.mark.rf("RF-075", "RF-053", "SDD-12", "CA-12.01")
def test_ca_12_01_tres_ventas_una_devolucion_un_quiebre_y_precio_historico_inmutable(intel, c, sucursal):  # noqa: F811
    ger, adm, caja, bod = actor(c, "u-ger"), actor(c, "u-admin"), actor(c, "u-caja"), actor(c, "u-bodega")
    abast = Abastecimiento(c)
    prv = proveedor(abast, c, rut_nuevo())

    # 3 productos:
    # - prod_vendido: receta con 1 unidad de pan (stock recibido a costo $1.000) -> 3 ventas + 1 devolución (baja) = 2 netas.
    # - prod_quiebre: receta con insumo sin stock -> disponibilidad 'quiebre_stock'.
    # - prod_sin_ventas: receta con stock disponible -> disponibilidad 'disponible_sin_ventas'.
    ins_quiebre = f"ins-q-{sucursal}"
    c.execute("INSERT INTO insumos (empresa_id, id, nombre, unidad) VALUES (%s, %s, 'Insumo agotado', 'u')", (EMP, ins_quiebre))
    abast.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 20, "costo_unitario_clp": 1000}])

    prod_vendido = f"caf-vend-{sucursal}"
    prod_quiebre = f"caf-quieb-{sucursal}"
    prod_sin_ventas = f"caf-disp-{sucursal}"
    intel.publicar_producto(ger, EMP, prod_vendido, "Café Vendido", 3000, "barra", {"pan": 1}, [sucursal])
    intel.publicar_producto(ger, EMP, prod_quiebre, "Café Quiebre", 3500, "barra", {ins_quiebre: 1}, [sucursal])
    intel.publicar_producto(ger, EMP, prod_sin_ventas, "Té Disponible", 2500, "barra", {"pan": 1}, [sucursal])

    # Venta de 3 unidades en cuenta ordinaria liquidada; 1 unidad se da de baja (devolución).
    cta = intel.abrir_cuenta(caja, EMP, sucursal, "ordinaria", mesa_id="M1", clave=k())["cuenta_id"]
    ag = intel.agregar_lineas(caja, EMP, cta, [{"producto_id": prod_vendido, "cantidad": 3}], clave=k())
    intel.enviar_comanda(caja, EMP, cta, clave=k())
    intel.registrar_pago(caja, EMP, cta, "efectivo", 9000, f"ef-{k()}", clave=k())
    intel.dar_de_baja_unidad(adm, EMP, ag["unidades"][0], "Devolución por temperatura", clave=k())

    # Cuenta de crédito empresarial con pago diferido: NO debe sumarse como venta ordinaria nueva.
    cli_id = f"CLI-{uuid.uuid4().hex[:8]}"
    c.execute(
        "INSERT INTO clientes_credito (empresa_id, id, rut, razon_social, tipo, credito_autorizado) "
        "VALUES (%s, %s, %s, 'Empresa Crédito SpA', 'empresa', true)",
        (EMP, cli_id, rut_nuevo()),
    )
    cta_cred = intel.abrir_cuenta(adm, EMP, sucursal, "credito", cliente_id=cli_id, clave=k())["cuenta_id"]
    intel.agregar_lineas(adm, EMP, cta_cred, [{"producto_id": prod_vendido, "cantidad": 2}], clave=k())
    intel.registrar_pago(adm, EMP, cta_cred, "transferencia", 6000, f"trf-{k()}", clave=k())

    hoy = date.today()
    rep_antes = intel.reporte_comercial(ger, EMP, sucursal, desde=hoy, hasta=hoy)
    por_id = {r["producto_id"]: r for r in rep_antes["ranking"]}

    # 3 ventas brutas, 1 devolución, 2 netas; costo histórico $1.000 c/u = $2.000; margen $6.000 - $2.000 = $4.000.
    v = por_id[prod_vendido]
    assert (v["unidades_brutas"], v["unidades_devueltas"], v["unidades_netas"]) == (3, 1, 2)
    assert (v["ventas_brutas_clp"], v["devoluciones_clp"], v["ventas_netas_clp"]) == (9000, 3000, 6000)
    assert (v["costo_historico_clp"], v["margen_contribucion_ref_clp"]) == (2000, 4000)
    assert v["disponibilidad"] == "disponible"

    # Distingue quiebre de stock vs producto disponible sin ventas.
    assert por_id[prod_quiebre]["disponibilidad"] == "quiebre_stock"
    assert ins_quiebre in por_id[prod_quiebre]["insumos_sin_stock"]
    assert por_id[prod_sin_ventas]["disponibilidad"] == "disponible_sin_ventas"
    assert por_id[prod_sin_ventas]["unidades_netas"] == 0

    # Cobranza diferida separada y excluida de ventas ordinarias.
    assert rep_antes["separacion"]["cobranza_diferida_clp"] == 6000
    assert rep_antes["separacion"]["cobranza_excluida_de_ventas"] is True
    assert rep_antes["totales"]["ventas_netas_clp"] == 6000

    # Cambio posterior de precio y nuevo lote con costo más alto NO alteran el período histórico.
    intel.cambiar_precio(ger, EMP, sucursal, prod_vendido, 4500, "Alza posterior", clave=k())
    abast.registrar_recepcion(bod, EMP, sucursal, prv, [{"insumo_id": "pan", "recibida": 10, "costo_unitario_clp": 2500}])
    rep_despues = intel.reporte_comercial(ger, EMP, sucursal, desde=hoy, hasta=hoy)
    v2 = {r["producto_id"]: r for r in rep_despues["ranking"]}[prod_vendido]
    assert (v2["ventas_netas_clp"], v2["costo_historico_clp"], v2["margen_contribucion_ref_clp"]) == (6000, 2000, 4000)

    # D-14: estadísticas por día, semana, mes, hora y tipo, SIN descuentos ni devoluciones (3 unidades = $9.000).
    for agr in ("dia", "semana", "mes", "hora", "tipo"):
        est = intel.estadisticas_d14(ger, EMP, sucursal, agrupar_por=agr, desde=hoy, hasta=hoy)
        assert est["regla_d14"] == "sin_descuentos_ni_devoluciones"
        assert est["totales"] == {"unidades": 3, "ventas_clp": 9000}
        assert est["ranking"][0]["producto_id"] == prod_vendido

    # Exportación CSV con cobertura y auditoría; caja no accede; otra sucursal no ve.
    csv_txt = intel.exportar_csv(ger, EMP, sucursal, desde=hoy, hasta=hoy)
    assert "# cobertura_costo_pct,100.00" in csv_txt and prod_vendido in csv_txt and "quiebre_stock" in csv_txt
    with pytest.raises(Denegado):
        intel.reporte_comercial(caja, EMP, sucursal)
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-adm-int-otra', %s, 'AdmOtra', 'caja', 'x') ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-adm-int-otra', %s, %s, 'administracion')", (EMP, otra))
    with pytest.raises(NoEncontrado):
        intel.reporte_comercial(actor(c, "u-adm-int-otra"), EMP, sucursal)
