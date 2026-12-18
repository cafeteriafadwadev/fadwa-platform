"""RF-076 (D-07, D-08, CP-C01.03) · encargos de compra versionados. Datos sintéticos. Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import psycopg
import pytest

from servicio.cafeteria.encargos import Encargos
from servicio.cafeteria.operacion import ConflictoVersion, TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, proveedor, rut_nuevo, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def enc(c):  # noqa: F811
    return Encargos(c)


def _lineas(encargo):
    return {l["insumo_id"]: l["cantidad"] for l in encargo["lineas"]}


@pytest.mark.rf("RF-076", "CP-C01.03")
def test_cp_c01_03_encargos_vinculados_cambio_de_cantidad_y_proveedor_versionado(enc, c, sucursal):  # noqa: F811
    adm, compras, bod = actor(c, "u-admin"), actor(c, "u-compras"), actor(c, "u-bodega")
    pasteleria, verduleria = proveedor(enc, c, rut_nuevo()), proveedor(enc, c, rut_nuevo())
    enc.configurar_reposicion(adm, EMP, sucursal, "leche", minimo=5000, objetivo=12000, canal="compras", factor_compra=1000)
    enc.configurar_reposicion(adm, EMP, sucursal, "pan", minimo=0, objetivo=50, canal="compras")
    enc.configurar_reposicion(adm, EMP, sucursal, "torta", minimo=15, objetivo=30, canal="directo", proveedor_id=pasteleria,
                              factor_compra=10)
    # Una solicitud mixta genera encargos vinculados: la orden a la pastelería y el pedido para Enrique.
    r = enc.autorizar_sugerencia(adm, EMP, sucursal, [{"insumo_id": "leche", "cantidad": 10}, {"insumo_id": "pan", "cantidad": 20},
                                                       {"insumo_id": "torta", "cantidad": 2, "precio_unitario_clp": 18000}])
    pedido, orden = r["solicitud_id"], r["ordenes"][0]["orden_id"]
    grupo = r["autorizacion_id"]
    assert {e["autorizacion_id"] for e in enc.encargos(adm, EMP, sucursal)} == {grupo}
    # Enrique ve su pedido en su perfil.
    assert [(p["pedido_id"], p["version"]) for p in enc.pedidos_a_compras(compras, EMP) if p["pedido_id"] == pedido] == [(pedido, 1)]
    nuevo = [{"insumo_id": "leche", "cantidad": 12}, {"insumo_id": "pan", "cantidad": 20, "proveedor_id": verduleria}]
    # Un usuario sin permiso no puede editarlo (bodega, ni el mismo Enrique).
    for quien in (bod, compras):
        with pytest.raises(Denegado):
            enc.revisar(quien, EMP, "pedido", pedido, nuevo, "llegan más clientes", version_esperada=1, clave=k())
    with pytest.raises(TransicionInvalida):  # sin motivo
        enc.revisar(adm, EMP, "pedido", pedido, nuevo, "", version_esperada=1, clave=k())
    with pytest.raises(TransicionInvalida):  # agregar un insumo no es un cambio de cantidad ni de proveedor
        enc.revisar(adm, EMP, "pedido", pedido, nuevo + [{"insumo_id": "torta", "cantidad": 1}], "agrego torta",
                    version_esperada=1, clave=k())
    # En la cafetería: la leche pasa de 10 a 12 y el pan se compra a la verdulería. Un reintento no duplica nada.
    clave = k()
    hecho = enc.revisar(adm, EMP, "pedido", pedido, nuevo, "llegan más clientes el fin de semana", version_esperada=1, clave=clave)
    assert enc.revisar(adm, EMP, "pedido", pedido, nuevo, "llegan más clientes el fin de semana", version_esperada=1,
                       clave=clave) == hecho
    pedido_v2 = next(e for e in hecho["encargos"] if e["tipo"] == "pedido")
    orden_pan = next(e for e in hecho["encargos"] if e["tipo"] == "orden")
    assert (pedido_v2["version"], pedido_v2["reemplaza_a"]) == (2, pedido)
    assert (orden_pan["version"], orden_pan["destino"], orden_pan["reemplaza_a"]) == (1, verduleria, None)
    assert {(x["insumo_id"], tuple(x.get("cantidad", ())), tuple(x.get("destino", ()))) for x in hecho["cambios"]} == {
        ("leche", ("10", "12"), ()), ("pan", (), ("Encargado de compras", "Panadería Sintética"))}
    assert c.execute("SELECT count(*) FROM encargo_revisiones WHERE revision = %s", (hecho["revision"],)).fetchone()[0] == 2
    # La versión anterior ya no se cambia; la nueva exige su número de versión.
    with pytest.raises(TransicionInvalida):
        enc.revisar(adm, EMP, "pedido", pedido, nuevo, "otra vez", version_esperada=1, clave=k())
    with pytest.raises(ConflictoVersion):
        enc.revisar(adm, EMP, "pedido", pedido_v2["id"], [{"insumo_id": "leche", "cantidad": 11}], "ajuste", version_esperada=1,
                    clave=k())
    # Enrique recibe la revisión: ve solo la versión 2, con la leche en 12, y le llega un aviso.
    bandeja = {p["pedido_id"]: p for p in enc.pedidos_a_compras(compras, EMP)}
    assert pedido not in bandeja and bandeja[pedido_v2["id"]]["version"] == 2
    assert [(x["insumo"], x["cantidad"]) for x in bandeja[pedido_v2["id"]]["detalle"]] == [("Leche", 12)]
    assert c.execute("SELECT count(*) FROM notificaciones WHERE destinatario_rol = 'compras' AND sucursal_id = %s "
                     "AND titulo = 'Pedido de compras cambiado'", (sucursal,)).fetchone()[0] == 1
    # El proveedor recibe la orden nueva por la bandeja de salida (el correo espera a D-11).
    evento = c.execute("SELECT carga FROM outbox_eventos WHERE tipo = 'orden_revisada' AND agregado_id = %s",
                       (orden_pan["id"],)).fetchone()[0]
    assert "D-11" in evento["envio_proveedor"]
    # Ahora la torta también se la compra a la verdulería: la orden de la pastelería queda sin líneas (cancelada,
    # con su motivo) y la de la verdulería pasa a la versión 2 con pan y torta, con el precio de la torta sin copiar.
    otra = enc.revisar(adm, EMP, "orden", orden, [{"insumo_id": "torta", "cantidad": 2, "proveedor_id": verduleria}],
                       "la pastelería no tiene stock", version_esperada=1, clave=k())
    assert {(e["tipo"], e["id"] is None, e["version"]) for e in otra["encargos"]} == {("orden", True, 2), ("orden", False, 2)}
    assert c.execute("SELECT estado, motivo_cancelacion FROM ordenes_compra WHERE id = %s", (orden,)).fetchone()[0] == "cancelada"
    vigentes = {e["destino"]: e for e in enc.encargos(adm, EMP, sucursal)}
    assert set(vigentes) == {"Encargado de compras", "Panadería Sintética"}
    assert _lineas(vigentes["Panadería Sintética"]) == {"pan": 20, "torta": 2}
    assert all(l["precio_unitario_clp"] is None for l in vigentes["Panadería Sintética"]["lineas"])
    assert len(vigentes["Encargado de compras"]["revisiones"]) == 1
    # El pedido reemplazado ya no se puede recibir; la versión vigente sí.
    prv = proveedor(enc, c, rut_nuevo())
    una = [{"insumo_id": "leche", "recibida": 12, "factor": 1000}]
    with pytest.raises(NoEncontrado):
        enc.registrar_recepcion(bod, EMP, sucursal, prv, una, pedido_id=pedido)
    enc.registrar_recepcion(bod, EMP, sucursal, prv, una, pedido_id=pedido_v2["id"])
    with pytest.raises(TransicionInvalida):  # ya empezó a llegar: cualquier cambio sigue el flujo vigente
        enc.revisar(adm, EMP, "pedido", pedido_v2["id"], [{"insumo_id": "leche", "cantidad": 13}], "faltó", version_esperada=2,
                    clave=k())
    # Auditoría de cada cambio.
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion = 'revisar_encargo' AND sucursal_id = %s",
                     (sucursal,)).fetchone()[0] == 2


@pytest.mark.rf("RF-076")
def test_migracion_0123_se_revierte_y_se_vuelve_a_aplicar():
    import uuid
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev23_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0123_cafeteria_encargos_versionados.sql")
                             .read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT to_regclass('encargo_revisiones')").fetchone() == (None,)
        assert aplicar_migraciones(_url(nombre)) == ["0123_cafeteria_encargos_versionados"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')


@pytest.mark.rf("RF-076")
def test_cada_proveedor_directo_guarda_como_se_le_pide_por_web_o_whatsapp(enc, c, sucursal):  # noqa: F811
    """ADR-0022: página del proveedor o WhatsApp. Solo se guarda el destino; nada se envía solo. Número sintético."""
    adm, bod = actor(c, "u-admin"), actor(c, "u-bodega")
    web, wsp = proveedor(enc, c, rut_nuevo()), proveedor(enc, c, rut_nuevo())
    with pytest.raises(Denegado):
        enc.configurar_pedido_proveedor(bod, EMP, web, "web", sitio="https://proveedor.example/pedidos")
    for canal, datos in (("web", {"sitio": "http://proveedor.example"}), ("web", {}), ("whatsapp", {"whatsapp": "123"}),
                         ("correo", {})):
        with pytest.raises(TransicionInvalida):
            enc.configurar_pedido_proveedor(adm, EMP, web, canal, **datos)
    with pytest.raises(NoEncontrado):
        enc.configurar_pedido_proveedor(adm, EMP, "PRV-no-existe", "web", sitio="https://proveedor.example")
    enc.configurar_pedido_proveedor(adm, EMP, web, "web", sitio=" https://proveedor.example/pedidos ", whatsapp="+56 9 0000 0000")
    r = enc.configurar_pedido_proveedor(adm, EMP, wsp, "whatsapp", whatsapp="9 0000 0001")  # celular sin +56
    assert r["whatsapp_pedido"] == "56900000001"
    lista = {p["proveedor_id"]: p for p in enc.proveedores(adm, EMP, sucursal)}
    assert (lista[web]["canal_pedido"], lista[web]["sitio_pedido"], lista[web]["whatsapp_pedido"]) == (
        "web", "https://proveedor.example/pedidos", None)  # el número no se guarda si el canal es la página
    assert lista[wsp]["sitio_pedido"] is None
    # El encargo directo lleva cómo se le pide; el del encargado de compras no.
    enc.configurar_reposicion(adm, EMP, sucursal, "torta", minimo=15, objetivo=30, canal="directo", proveedor_id=wsp, factor_compra=10)
    enc.configurar_reposicion(adm, EMP, sucursal, "pan", minimo=0, objetivo=50, canal="compras")
    enc.autorizar_sugerencia(adm, EMP, sucursal, [{"insumo_id": "torta", "cantidad": 2}, {"insumo_id": "pan", "cantidad": 5}])
    por = {e["tipo"]: e["pedido_por"] for e in enc.encargos(adm, EMP, sucursal)}
    assert por == {"orden": {"canal": "whatsapp", "sitio": None, "whatsapp": "56900000001"}, "pedido": None}
    enc.configurar_pedido_proveedor(adm, EMP, wsp, None)
    assert {p["proveedor_id"]: p["canal_pedido"] for p in enc.proveedores(adm, EMP, sucursal)}[wsp] is None
    with pytest.raises(psycopg.errors.CheckViolation):
        with c.transaction():
            c.execute("UPDATE proveedores SET canal_pedido = 'web', sitio_pedido = NULL WHERE empresa_id = %s AND id = %s", (EMP, web))
    acciones = c.execute("SELECT datos FROM auditoria_operaciones WHERE empresa_id = %s AND accion = 'configurar_pedido_proveedor' "
                         "AND entidad_id = %s", (EMP, wsp)).fetchall()
    assert len(acciones) == 2 and all("5690" not in str(d) for (d,) in acciones)  # el número no queda en la auditoría


def test_migracion_0125_se_revierte_y_se_vuelve_a_aplicar():
    import uuid
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev24_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0125_cafeteria_proveedor_canal_pedido.sql")
                             .read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'proveedores' "
                                    "AND column_name = 'canal_pedido'").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0125_cafeteria_proveedor_canal_pedido"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
