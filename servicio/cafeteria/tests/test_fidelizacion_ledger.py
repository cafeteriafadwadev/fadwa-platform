"""RF-051 · SDD-13 (CA-13.01) · ledger de fidelización, canje concurrente sin sobregiro, opt-out y migración reconciliada.
Datos sintéticos. Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

import psycopg
import pytest

from servicio.cafeteria.fidelizacion_ledger import FidelizacionLedger
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, sucursal, url,
)
from servicio.core.permisos import Denegado
from servicio.migracion import aplicar_migraciones

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)"),
]


@pytest.fixture
def fl(c):  # noqa: F811
    return FidelizacionLedger(c)


@pytest.mark.rf("RF-051", "SDD-13", "CA-13.01")
def test_ca_13_01_idempotencia_venta_reversa_opt_out_y_migracion_reconciliada(fl, c, sucursal):  # noqa: F811
    adm, ger, caja = actor(c, "u-admin"), actor(c, "u-ger"), actor(c, "u-caja")
    s1 = fl.registrar_socio(adm, EMP, f"ana-{k()[:6]}@example.invalid", "Ana", clave=k())
    s2 = fl.registrar_socio(adm, EMP, f"luis-{k()[:6]}@example.invalid", "Luis", opt_out_campanas=True, clave=k())
    sid1, sid2 = s1["socio_id"], s2["socio_id"]

    # Venta repetida (con distinta clave de idempotencia pero misma referencia_venta) acumula UNA sola vez.
    ref = f"CTA-{k()[:8]}"
    a1 = fl.acumular(adm, EMP, sid1, 100, ref, version_reglas=1, clave=k())
    a2 = fl.acumular(adm, EMP, sid1, 100, ref, version_reglas=1, clave=k())
    assert a1["saldo_puntos"] == 100 and a1["repetido"] is False
    assert a2["saldo_puntos"] == 100 and a2["repetido"] is True

    # Reversa repetida descuenta UNA sola vez.
    r1 = fl.revertir_venta(adm, EMP, sid1, ref, "Anulación de venta en caja", clave=k())
    r2 = fl.revertir_venta(adm, EMP, sid1, ref, "Anulación de venta en caja", clave=k())
    assert r1["saldo_puntos"] == 0 and r1["repetido"] is False
    assert r2["saldo_puntos"] == 0 and r2["repetido"] is True

    # Opt-out excluye de campañas.
    elegibles = {e["socio_id"] for e in fl.elegibles_campana(ger, EMP)}
    assert sid1 in elegibles and sid2 not in elegibles
    fl.configurar_opt_out(adm, EMP, sid1, True)
    assert sid1 not in {e["socio_id"] for e in fl.elegibles_campana(ger, EMP)}

    # Ensayo de migración: discrepancia bloquea activación; reconciliada permite activar.
    m_mal = fl.ensayar_migracion(
        ger, EMP, "club-legacy-1",
        [{"identificador": f"mig1-{k()[:6]}@example.invalid", "nombre": "M1", "saldo_puntos": 250}],
        puntos_esperados_total=300,
    )
    assert m_mal["estado"] == "bloqueada_discrepancia" and m_mal["discrepancia_puntos"] == -50
    with pytest.raises(TransicionInvalida, match="discrepancia"):
        fl.activar_migracion(ger, EMP, m_mal["migracion_id"])

    m_ok = fl.ensayar_migracion(
        ger, EMP, "club-legacy-2",
        [{"identificador": f"mig2-{k()[:6]}@example.invalid", "nombre": "M2", "saldo_puntos": 400}],
        puntos_esperados_total=400,
    )
    assert m_ok["estado"] == "ensayo_ok"
    assert fl.activar_migracion(ger, EMP, m_ok["migracion_id"])["estado"] == "activada"

    # Permisos e inmutabilidad del ledger.
    with pytest.raises(Denegado):
        fl.acumular(caja, EMP, sid1, 10, f"CTA-{k()[:8]}")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("UPDATE fidelizacion_movimientos SET puntos = 999 WHERE empresa_id = %s", (EMP,))


@pytest.mark.rf("RF-051", "SDD-13", "CA-13.01")
def test_ca_13_01_canjes_concurrentes_nunca_sobregiran(url, c, sucursal):  # noqa: F811
    adm = actor(c, "u-admin")
    fl = FidelizacionLedger(c)
    sid = fl.registrar_socio(adm, EMP, f"conc-{k()[:6]}@example.invalid", "Concurrente", clave=k())["socio_id"]
    fl.acumular(adm, EMP, sid, 100, f"VTA-{k()[:8]}", clave=k())

    barrera = threading.Barrier(2)
    resultados: list[str] = []

    def intentar(idx: int):
        with psycopg.connect(url[0], autocommit=True) as cx:
            barrera.wait()
            try:
                FidelizacionLedger(cx).canjear(adm, EMP, sid, 80, f"cafe-{idx}", clave=k())
                resultados.append("ok")
            except TransicionInvalida:
                resultados.append("rechazado")

    hilos = [threading.Thread(target=intentar, args=(i,)) for i in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert sorted(resultados) == ["ok", "rechazado"]
    saldo = c.execute("SELECT saldo_puntos FROM fidelizacion_socios WHERE empresa_id = %s AND id = %s", (EMP, sid)).fetchone()[0]
    assert saldo == 20


@pytest.mark.rf("RF-051", "SDD-13")
def test_migracion_0136_se_revierte_y_se_vuelve_a_aplicar():
    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev36_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as cx:
            cx.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0136_fidelizacion_ledger.sql").read_text(encoding="utf-8"))
            cx.commit()
            assert cx.execute(
                "SELECT to_regclass('fidelizacion_socios'), to_regclass('fidelizacion_movimientos'), to_regclass('fidelizacion_migraciones')"
            ).fetchone() == (None, None, None)
        assert aplicar_migraciones(_url(nombre)) == ["0136_fidelizacion_ledger"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
