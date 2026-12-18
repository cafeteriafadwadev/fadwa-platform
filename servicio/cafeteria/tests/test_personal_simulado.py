"""RF-045 · SDD-16 (CA-16.02) · turnos efectivos y remuneraciones ESTIMADAS (simulado) sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

import psycopg
import pytest

from servicio.cafeteria import lotes
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.personal_simulado import PersonalSimulado
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, actor, c, k, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def per(c):  # noqa: F811
    return PersonalSimulado(c)


def ahora() -> datetime:
    return datetime.now(lotes.ZONA)


@pytest.mark.rf("RF-045", "SDD-16", "CA-16.02")
def test_cambio_de_turno_conserva_la_historia(per, c, sucursal):  # noqa: F811
    adm = actor(c, "u-admin")
    t0 = ahora() - timedelta(days=2)
    a = per.registrar_turno(adm, EMP, sucursal, "P-101", "manana", inicio=t0)
    assert a["sin_cambio"] is False and a["cierra_turno_id"] is None
    assert per.registrar_turno(adm, EMP, sucursal, "P-101", "manana", inicio=t0 + timedelta(hours=1))["sin_cambio"] is True
    b = per.registrar_turno(adm, EMP, sucursal, "P-101", "tarde", inicio=t0 + timedelta(days=1))
    assert b["cierra_turno_id"] == a["turno_id"]
    historia = per.turnos(adm, EMP, sucursal, "P-101")
    assert [(h["turno"], h["fin"] is None) for h in historia] == [("tarde", True), ("manana", False)]   # el primero queda cerrado, no borrado
    assert historia[1]["fin"] == historia[0]["inicio"]
    with pytest.raises(TransicionInvalida):                       # no se puede empezar antes que lo que se cierra
        per.registrar_turno(adm, EMP, sucursal, "P-101", "noche", inicio=t0)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):     # nada se borra
        c.execute("DELETE FROM personal_turnos WHERE empresa_id = %s AND persona_ref = 'P-101'", (EMP,))
    assert c.execute("SELECT count(*) FROM personal_turnos WHERE persona_ref = 'P-101'").fetchone()[0] == 2
    # Idempotencia por clave y referencias que no sean sintéticas.
    clave = k()
    x = per.registrar_turno(adm, EMP, sucursal, "P-102", "noche", inicio=t0, clave=clave)
    assert per.registrar_turno(adm, EMP, sucursal, "P-102", "noche", inicio=t0, clave=clave) == x
    for malo in ("12345678-9", "12.345.678-K", "Juan Perez", "p-101", "P-1", ""):
        with pytest.raises(TransicionInvalida):
            per.registrar_turno(adm, EMP, sucursal, malo, "manana")
    with pytest.raises(TransicionInvalida):
        per.registrar_turno(adm, EMP, sucursal, "P-103", "madrugada")
    with pytest.raises(TransicionInvalida):                       # hora sin zona horaria
        per.registrar_turno(adm, EMP, sucursal, "P-103", "manana", inicio=datetime(2026, 11, 1, 8, 0))


@pytest.mark.rf("RF-045", "SDD-16", "CA-16.02", "RF-060")
def test_caja_y_el_resto_no_acceden_a_remuneraciones_solo_gerencia(per, c, sucursal):  # noqa: F811
    ger = actor(c, "u-ger")
    per.calcular(ger, EMP, "2026-08", [{"persona_ref": "P-201", "bruto_clp": 912345}, {"persona_ref": "P-202", "bruto_clp": 765432}])
    for uid in ("u-caja", "u-bodega", "u-prod", "u-admin", "u-fin", "u-compras"):
        a = actor(c, uid)
        with pytest.raises((Denegado, NoEncontrado)):
            per.ver(a, EMP, "2026-08")
        with pytest.raises((Denegado, NoEncontrado)):
            per.calcular(a, EMP, "2026-08", [{"persona_ref": "P-203", "bruto_clp": 500000}])
        with pytest.raises((Denegado, NoEncontrado)):
            per.exportar_planilla(a, EMP, "2026-08")
    # Caja no ve ni los turnos; administración sí registra y ve turnos, pero no remuneraciones.
    with pytest.raises(Denegado):
        per.turnos(actor(c, "u-caja"), EMP, sucursal)
    with pytest.raises(Denegado):
        per.registrar_turno(actor(c, "u-caja"), EMP, sucursal, "P-201", "manana")
    per.registrar_turno(actor(c, "u-admin"), EMP, sucursal, "P-201", "manana")
    assert per.turnos(actor(c, "u-admin"), EMP, sucursal)
    # Aislamiento entre sociedades.
    c.execute("INSERT INTO empresas (id, rut, razon_social) VALUES ('EMP-OTRA-PER', '76000098-0', 'Otra Personal SpA') ON CONFLICT DO NOTHING")
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-ger-otra', 'EMP-OTRA-PER', 'Ger otra', 'caja', 'x') ON CONFLICT DO NOTHING")
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-ger-otra', 'EMP-OTRA-PER', NULL, 'gerencia') ON CONFLICT DO NOTHING")
    ajena = actor(c, "u-ger-otra")
    assert per.ver(ajena, "EMP-OTRA-PER", "2026-08")["personas"] == []
    with pytest.raises(NoEncontrado):
        per.ver(ajena, EMP, "2026-08")
    with pytest.raises(NoEncontrado):
        per.exportar_planilla(ajena, "EMP-OTRA-PER", "2026-08")      # sin datos propios no hay nada que exportar


@pytest.mark.rf("RF-045", "SDD-16", "CA-16.02")
def test_remuneraciones_estimadas_planilla_simulada_y_sin_fuga_de_datos(per, c, sucursal, caplog, monkeypatch):  # noqa: F811
    ger = actor(c, "u-ger")
    caplog.set_level(logging.DEBUG)
    r = per.calcular(ger, EMP, "2026-09", [{"persona_ref": "P-301", "bruto_clp": 912345}, {"persona_ref": "P-302", "bruto_clp": 765432}],
                     clave=k())
    assert (r["personas"], r["nuevas"], r["estimado"], r["simulado"]) == (2, 2, True, True) and "sin valor legal" in r["aviso"]
    # Lo mismo otra vez no cambia nada; cambiar un importe no reescribe lo ya estimado.
    mismo = [{"persona_ref": "P-302", "bruto_clp": 765432}, {"persona_ref": "P-301", "bruto_clp": 912345}]
    assert per.calcular(ger, EMP, "2026-09", mismo)["nuevas"] == 0
    with pytest.raises(TransicionInvalida):
        per.calcular(ger, EMP, "2026-09", [{"persona_ref": "P-301", "bruto_clp": 1}])
    for malo in ([], [{"persona_ref": "P-3", "bruto_clp": 100}], [{"persona_ref": "P-304", "bruto_clp": 0}],
                 [{"persona_ref": "P-304", "bruto_clp": 100.5}], [{"persona_ref": "P-304", "bruto_clp": True}],
                 [{"persona_ref": "P-304", "bruto_clp": 100, "nombre": "Ana"}], [{"persona_ref": "P-304", "bruto_clp": 100}] * 2):
        with pytest.raises(TransicionInvalida):
            per.calcular(ger, EMP, "2026-09", malo)
    v = per.ver(ger, EMP, "2026-09")
    assert v["estimado"] is True and v["totales"]["bruto_clp"] == 912345 + 765432
    p1 = next(p for p in v["personas"] if p["persona_ref"] == "P-301")
    assert (p1["pension_est_clp"], p1["salud_est_clp"], p1["liquido_est_clp"]) == (91234, 63864, 912345 - 91234 - 63864)
    pla = per.exportar_planilla(ger, EMP, "2026-09")
    assert (pla["simulado"], pla["estimado"], pla["personas"], len(pla["huella"])) == (True, True, 2, 64) and "no se envió nada" in pla["aviso"]
    with pytest.raises(TransicionInvalida, match="VT-04"):
        per.exportar_planilla(ger, EMP, "2026-09", modo="real")
    monkeypatch.setenv("PREVIRED_INTEGRACION_APROBADA", "1")
    with pytest.raises(TransicionInvalida, match="no está implementada"):
        per.exportar_planilla(ger, EMP, "2026-09", modo="real")
    with pytest.raises(NoEncontrado):
        per.exportar_planilla(ger, EMP, "2030-01")
    assert c.execute("SELECT count(*) FROM planillas_previred_simuladas WHERE periodo = '2026-09'").fetchone()[0] == 1
    # Ni importes ni nombres en la auditoría ni en el log (solo cuántas personas y la huella).
    auditoria = json.dumps(c.execute("SELECT accion, datos FROM auditoria_operaciones WHERE accion IN ('calcular_remuneraciones', "
                                     "'ver_remuneraciones', 'exportar_planilla_previred')").fetchall(), default=str)
    log = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    for secreto in ("912345", "765432", "91234", "63864"):
        assert secreto not in auditoria and secreto not in log
    assert pla["huella"] in auditoria
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute("DELETE FROM remuneraciones_simuladas WHERE periodo = '2026-09'")
    with pytest.raises(psycopg.errors.CheckViolation):             # nunca deja de ser una estimación simulada
        c.execute("UPDATE remuneraciones_simuladas SET estimado = false WHERE periodo = '2026-09'")
