"""RF-014 y RF-043 · SDD-04 (CP-04.01 a CP-04.04) · facturación mensual y cobranza del crédito empresarial, SIMULADAS (VT-02).
Datos sintéticos sobre PostgreSQL. Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.credito import Credito
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_operacion import (  # noqa: F401 - fixtures compartidas
    A, B, EMP, EMP2, URL_SERVIDOR, _url, actor, c, k, n, salidas, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]

PERIODO = lotes.hoy().strftime("%Y-%m")


@pytest.fixture
def cre(c):  # noqa: F811
    return Credito(c)


def cliente_nuevo(c) -> str:  # noqa: F811
    """Un cliente empresa autorizado por prueba: las guías no se mezclan entre casos."""
    cid = f"CLI-{uuid.uuid4().hex[:8]}"
    rut = f"{70_000_000 + uuid.uuid4().int % 9_000_000}-1"
    c.execute("INSERT INTO clientes_credito VALUES (%s, %s, %s, 'Empresa sintética', 'empresa', true)", (EMP, cid, rut))
    return cid


def consumo(n, c, cliente, cantidad=1, producto="sandwich", sucursal=A):  # noqa: F811
    """Un consumo a crédito entregado y su guía simulada (una salida por unidad). Devuelve (guia_id, folio, cuenta, unidades)."""
    adm, fin = actor(c, "u-admin"), actor(c, "u-fin")
    cuenta = n.abrir_cuenta(adm, EMP, sucursal, "credito", cliente_id=cliente)["cuenta_id"]
    unidades = n.agregar_lineas(adm, EMP, cuenta, [{"producto_id": producto, "cantidad": cantidad}])["unidades"]
    n.enviar_comanda(adm, EMP, cuenta)
    for u in unidades:
        n.confirmar_entrega(adm, EMP, u)
    folio = f"SIM-{k()[:8]}"
    n.registrar_guia_emitida(fin, EMP, cuenta, folio, unidades)
    (gid,) = c.execute("SELECT id FROM guias WHERE empresa_id = %s AND folio = %s", (EMP, folio)).fetchone()
    return gid, folio, cuenta, unidades


def conteos(c):  # noqa: F811
    return tuple(c.execute(f"SELECT count(*) FROM {t} WHERE empresa_id = %s", (EMP,)).fetchone()[0]
                 for t in ("guias", "guia_unidades", "salidas_inventario", "movimientos_kardex"))


@pytest.mark.rf("RF-014", "RF-043", "CP-04.02", "CP-04.04")
def test_facturar_y_cobrar_deja_saldo_exacto_sin_tocar_guias_ni_salidas_y_no_factura_dos_veces(cre, n, c):  # noqa: F811
    cli = cliente_nuevo(c)
    g1, f1, _, _ = consumo(n, c, cli, 1)
    g2, f2, _, _ = consumo(n, c, cli, 2)
    fin, adm = actor(c, "u-fin"), actor(c, "u-admin")
    elegibles = cre.guias_elegibles(fin, EMP, A, cli, PERIODO)
    assert {g["guia_id"] for g in elegibles["guias"]} == {g1, g2} and elegibles["total_clp"] == 18000
    antes = conteos(c)
    # Antes de facturar el saldo del cliente es lo de las guías, nada está abonado.
    assert (cre.cuenta_corriente(fin, EMP, A, cli)["saldo_clp"], cre.cuenta_corriente(fin, EMP, A, cli)["sin_facturar_clp"]) == (18000, 18000)
    fac = cre.facturar(fin, EMP, A, cli, PERIODO, clave=k())
    assert (fac["monto_clp"], sorted(fac["guias"]), fac["simulada"], fac["valida_tributariamente"]) == (18000, sorted([g1, g2]), True, False)
    assert fac["folio"].startswith("SIM-FM-") and fac["repetida"] is False
    # Cobrar parte deja el saldo exacto; guías, salidas y kardex no cambian (el movimiento original se conserva).
    a1 = cre.registrar_abono(fin, EMP, fac["factura_id"], 7000, "transferencia", f"TRF-{k()[:8]}", clave=k())
    assert (a1["abonado_clp"], a1["saldo_clp"], a1["pagada"]) == (7000, 11000, False)
    cc = cre.cuenta_corriente(fin, EMP, A, cli)
    assert (cc["cargos_por_guias_clp"], cc["facturado_vigente_clp"], cc["abonado_clp"], cc["saldo_clp"], cc["sin_facturar_clp"]) == (
        18000, 18000, 7000, 11000, 0)
    assert conteos(c) == antes
    # Doble facturación: una guía ya asociada a una factura activa se rechaza y la original sigue enlazada.
    with pytest.raises(TransicionInvalida, match="ya está facturada"):
        cre.facturar(fin, EMP, A, cli, PERIODO, guias=[g1])
    with pytest.raises(TransicionInvalida):
        cre.facturar(fin, EMP, A, cli, PERIODO)  # ya no quedan guías por facturar
    assert c.execute("SELECT count(*) FROM factura_mensual_guias WHERE guia_id = %s AND activa", (g1,)).fetchone()[0] == 1
    assert sorted(cre.documento_factura(fin, EMP, fac["factura_id"])["guias"][i]["guia_id"] for i in (0, 1)) == sorted([g1, g2])
    # Se paga el resto: queda pagada y el abono no se puede pasar del saldo.
    with pytest.raises(TransicionInvalida, match="supera el saldo"):
        cre.registrar_abono(fin, EMP, fac["factura_id"], 11001, "transferencia", f"TRF-{k()[:8]}")
    fin_pago = cre.registrar_abono(adm, EMP, fac["factura_id"], 11000, "cheque", f"CHQ-{k()[:8]}")
    assert (fin_pago["saldo_clp"], fin_pago["pagada"]) == (0, True)
    assert cre.cuenta_corriente(fin, EMP, A, cli)["facturas"][0]["cobranza"] == "pagada"
    assert conteos(c) == antes
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # los abonos no se editan ni se borran
        c.execute("UPDATE abonos_credito SET monto_clp = 1 WHERE factura_id = %s", (fac["factura_id"],))


@pytest.mark.rf("RF-014", "RF-043", "CP-04.03", "RF-004")
def test_recuperar_la_evidencia_del_folio_registra_una_sola_factura(cre, n, c):  # noqa: F811
    cli = cliente_nuevo(c)
    consumo(n, c, cli, 1)
    fin = actor(c, "u-fin")
    uno = cre.facturar(fin, EMP, A, cli, PERIODO, folio="SIM-REC-0001", clave=k())
    dos = cre.facturar(fin, EMP, A, cli, PERIODO, folio="SIM-REC-0001", clave=k())  # el corte hizo repetir con otra clave
    assert dos["repetida"] is True and dos["factura_id"] == uno["factura_id"] and dos["monto_clp"] == uno["monto_clp"]
    assert c.execute("SELECT count(*) FROM facturas_mensuales WHERE folio = 'SIM-REC-0001'").fetchone()[0] == 1
    # Misma clave de idempotencia: la misma respuesta, sin repetir el efecto.
    clave = k()
    cli2 = cliente_nuevo(c)
    consumo(n, c, cli2, 1)
    p, q = cre.facturar(fin, EMP, A, cli2, PERIODO, clave=clave), cre.facturar(fin, EMP, A, cli2, PERIODO, clave=clave)
    assert p == q and c.execute("SELECT count(*) FROM facturas_mensuales WHERE cliente_id = %s", (cli2,)).fetchone()[0] == 1
    # Un folio ajeno (de otro cliente) no se reutiliza.
    with pytest.raises(TransicionInvalida, match="otra factura"):
        cre.facturar(fin, EMP, A, cli2, PERIODO, folio="SIM-REC-0001")


@pytest.mark.rf("RF-014", "RF-043", "CP-04.01", "RF-060")
def test_solo_clientes_autorizados_y_roles_con_permiso_en_su_ambito(cre, n, c):  # noqa: F811
    cli = cliente_nuevo(c)
    consumo(n, c, cli, 1)
    fin = actor(c, "u-fin")
    # Persona natural o empresa sin autorización: la modalidad se rechaza y no se crea nada.
    antes = c.execute("SELECT count(*) FROM facturas_mensuales").fetchone()[0]
    with pytest.raises(Denegado):
        cre.facturar(fin, EMP, A, "CLI-NAT", PERIODO)
    sin = cliente_nuevo(c)
    c.execute("UPDATE clientes_credito SET credito_autorizado = false WHERE empresa_id = %s AND id = %s", (EMP, sin))
    with pytest.raises(Denegado):
        cre.facturar(fin, EMP, A, sin, PERIODO)
    assert c.execute("SELECT count(*) FROM facturas_mensuales").fetchone()[0] == antes
    # Roles sin permiso y otra empresa.
    for uid in ("u-caja-a", "u-prod-a"):
        with pytest.raises(Denegado):
            cre.facturar(actor(c, uid), EMP, A, cli, PERIODO)
    with pytest.raises(Denegado):
        cre.facturar(actor(c, "u-ger"), EMP, A, cli, PERIODO)
    with pytest.raises(Denegado):
        cre.facturar(actor(c, "u-audit"), EMP, A, cli, PERIODO)
    assert cre.cuenta_corriente(actor(c, "u-audit"), EMP, A, cli)["cliente_id"] == cli  # auditoría solo lee
    with pytest.raises(NoEncontrado):
        cre.facturar(actor(c, "u-sb"), EMP, A, cli, PERIODO)
    with pytest.raises(NoEncontrado):
        cre.cuenta_corriente(actor(c, "u-sb"), EMP, A, cli)
    with pytest.raises(NoEncontrado):
        cre.facturar(fin, EMP, A, "CLI-NO-EXISTE", PERIODO)
    fac = cre.facturar(fin, EMP, A, cli, PERIODO)
    with pytest.raises(Denegado):
        cre.registrar_abono(actor(c, "u-caja-a"), EMP, fac["factura_id"], 1000, "efectivo", f"EF-{k()[:8]}")
    with pytest.raises(NoEncontrado):
        cre.registrar_abono(actor(c, "u-sb"), EMP, fac["factura_id"], 1000, "efectivo", f"EF-{k()[:8]}")
    with pytest.raises(Denegado):
        cre.anular_factura(fin, EMP, fac["factura_id"], "intento sin permiso de anular")
    with pytest.raises(NoEncontrado):
        cre.documento_factura(actor(c, "u-sb"), EMP, fac["factura_id"])


@pytest.mark.rf("RF-014", "RF-043", "RF-060")
def test_la_emision_real_esta_bloqueada_y_los_cuerpos_malos_se_rechazan(cre, n, c):  # noqa: F811
    cli = cliente_nuevo(c)
    consumo(n, c, cli, 1)
    fin = actor(c, "u-fin")
    for real_habilitado in (False, True):  # ni con la bandera existe un emisor real: VT-02 sigue abierta
        with pytest.raises(TransicionInvalida, match="no está habilitada|no existe emisor real"):
            cre.facturar(fin, EMP, A, cli, PERIODO, modo="real", real_habilitado=real_habilitado)
    for periodo in ("2026-13", "2026-1", "", None, "hoy"):
        with pytest.raises(TransicionInvalida):
            cre.facturar(fin, EMP, A, cli, periodo)
    for plazo in (-1, 121, True, "30", 2.5):
        with pytest.raises(TransicionInvalida):
            cre.facturar(fin, EMP, A, cli, PERIODO, plazo_dias=plazo)
    with pytest.raises(TransicionInvalida):
        cre.facturar(fin, EMP, A, cli, PERIODO, folio="x")
    with pytest.raises(TransicionInvalida):
        cre.facturar(fin, EMP, A, cli, PERIODO, guias=[])
    with pytest.raises(TransicionInvalida, match="no hay guías"):  # un período sin consumos
        cre.facturar(fin, EMP, A, cliente_nuevo(c), PERIODO)  # un cliente sin guías
    with pytest.raises(TransicionInvalida, match="no hay guías"):
        cre.facturar(fin, EMP, A, cli, "2020-01")  # las guías son de este mes: aún no son elegibles ese período
    assert c.execute("SELECT count(*) FROM facturas_mensuales WHERE cliente_id = %s", (cli,)).fetchone()[0] == 0
    with pytest.raises(psycopg.errors.CheckViolation):  # la base impide una factura que no sea simulada
        c.execute("INSERT INTO facturas_mensuales (empresa_id, id, sucursal_id, cliente_id, periodo, folio, monto_clp, simulada, plazo_dias, "
                  "vence_en, creado_por) VALUES (%s, 'FMC-X', %s, %s, %s, 'REAL-1', 1000, false, 30, now(), 'x')", (EMP, A, cli, PERIODO))


@pytest.mark.rf("RF-014", "CP-04.04")
def test_abonos_idempotentes_vencimiento_y_anulacion_libera_las_guias(cre, n, c):  # noqa: F811
    cli = cliente_nuevo(c)
    g, _, _, _ = consumo(n, c, cli, 1)
    fin, adm = actor(c, "u-fin"), actor(c, "u-admin")
    fac = cre.facturar(fin, EMP, A, cli, PERIODO, plazo_dias=0)
    fid, ref = fac["factura_id"], f"TRF-{k()[:8]}"
    a = cre.registrar_abono(fin, EMP, fid, 2000, "transferencia", ref)
    b = cre.registrar_abono(fin, EMP, fid, 2000, "transferencia", ref)  # el mismo abono dos veces: uno solo
    assert (a["abono_id"], b["abono_id"], b["repetido"], b["abonado_clp"]) == (a["abono_id"], a["abono_id"], True, 2000)
    with pytest.raises(TransicionInvalida, match="otro abono"):
        cre.registrar_abono(fin, EMP, fid, 3000, "transferencia", ref)
    for malo in (0, -5, True, "10", 1.5):
        with pytest.raises(TransicionInvalida):
            cre.registrar_abono(fin, EMP, fid, malo, "transferencia", f"R-{k()[:8]}")
    with pytest.raises(TransicionInvalida):
        cre.registrar_abono(fin, EMP, fid, 100, "bitcoin", f"R-{k()[:8]}")
    with pytest.raises(TransicionInvalida):
        cre.registrar_abono(fin, EMP, fid, 100, "efectivo", "ab")
    # Vencimiento: con el plazo cumplido y saldo, la cobranza queda vencida.
    c.execute("UPDATE facturas_mensuales SET vence_en = current_date - 3 WHERE id = %s", (fid,))
    cc = cre.cuenta_corriente(fin, EMP, A, cli)
    assert cc["vencidas"] == [fid] and cc["facturas"][0]["cobranza"] == "vencida"
    # Con abonos no se anula; sin abonos sí, y la guía queda libre para volver a facturarse.
    with pytest.raises(TransicionInvalida, match="tiene abonos"):
        cre.anular_factura(adm, EMP, fid, "se facturó con el período equivocado")
    cli2 = cliente_nuevo(c)
    g2, _, _, _ = consumo(n, c, cli2, 1)
    f2 = cre.facturar(fin, EMP, A, cli2, PERIODO)
    with pytest.raises(TransicionInvalida):
        cre.anular_factura(adm, EMP, f2["factura_id"], "corto")
    assert cre.anular_factura(adm, EMP, f2["factura_id"], "se facturó con el período equivocado")["estado"] == "anulada"
    with pytest.raises(TransicionInvalida, match="anulada"):
        cre.registrar_abono(fin, EMP, f2["factura_id"], 100, "efectivo", f"R-{k()[:8]}")
    otra = cre.facturar(fin, EMP, A, cli2, PERIODO)
    assert otra["guias"] == [g2] and otra["factura_id"] != f2["factura_id"]
    assert c.execute("SELECT count(*) FROM factura_mensual_guias WHERE guia_id = %s", (g2,)).fetchone()[0] == 2  # historial conservado
    assert c.execute("SELECT count(*) FROM auditoria_operaciones WHERE accion IN ('facturar_credito', 'abonar_credito', "
                     "'anular_factura_credito') AND entidad_id IN (%s, %s)", (fid, f2["factura_id"])).fetchone()[0] >= 3
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM facturas_mensuales WHERE id = %s", (fid,))


@pytest.mark.rf("RF-043", "CP-04.03")
def test_documentos_simulados_con_emisor_receptor_y_lineas_sin_validez_tributaria(cre, n, c):  # noqa: F811
    cli = cliente_nuevo(c)
    g, folio, _, _ = consumo(n, c, cli, 2, producto="sandwich")
    fin = actor(c, "u-fin")
    doc = cre.documento_guia(fin, EMP, g)
    assert (doc["tipo"], doc["folio"], doc["total_clp"], doc["simulado"], doc["valido_tributariamente"]) == ("guia_de_despacho", folio, 12000, True, False)
    assert doc["emisor"]["emisor_simulado"] is True and doc["receptor"]["razon_social"] == "Empresa sintética"
    assert [(l["producto_id"], l["cantidad"], l["subtotal_clp"]) for l in doc["lineas"]] == [("sandwich", 2, 12000)]
    assert "SIMULADO" in doc["leyenda"] and "sin validez tributaria" in doc["leyenda"]
    fac = cre.facturar(fin, EMP, A, cli, PERIODO)
    d2 = cre.documento_factura(fin, EMP, fac["factura_id"])
    assert (d2["tipo"], d2["total_clp"], d2["saldo_clp"], d2["simulado"], d2["valido_tributariamente"]) == ("factura_mensual", 12000, 12000, True, False)
    assert d2["guias"] == [{"guia_id": g, "folio": folio, "monto_clp": 12000}]
    with pytest.raises(NoEncontrado):
        cre.documento_guia(fin, EMP, "GUI-NO-EXISTE")


def test_migracion_0140_se_revierte_y_se_vuelve_a_aplicar():
    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev40_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0140_credito_facturacion_mensual.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name IN "
                                    "('facturas_mensuales', 'factura_mensual_guias', 'abonos_credito')").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0140_credito_facturacion_mensual"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
