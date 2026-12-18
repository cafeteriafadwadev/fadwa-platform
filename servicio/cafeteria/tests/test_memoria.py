"""RF-084 · SDD-14 (CA-14.09) · memoria y aprendizaje comercial sobre PostgreSQL. Datos sintéticos.
Corre solo con DATABASE_URL_TEST."""
from __future__ import annotations

import uuid

import psycopg
import pytest

from servicio.cafeteria.memoria import Memoria
from servicio.cafeteria.operacion import TransicionInvalida
from servicio.cafeteria.tests.test_abastecimiento import (  # noqa: F401 - fixtures compartidas
    EMP, URL_SERVIDOR, _url, actor, c, k, sucursal, url)
from servicio.core.permisos import Denegado, NoEncontrado
from servicio.migracion import aplicar_migraciones

pytestmark = [pytest.mark.postgres,
              pytest.mark.skipif(not URL_SERVIDOR, reason="define DATABASE_URL_TEST (servidor PostgreSQL)")]


@pytest.fixture
def mem(c):  # noqa: F811
    return Memoria(c)


def exp(mem, c, suc, *, resultado="fracaso", uid="u-admin", **extra):  # noqa: F811
    datos = dict(tipo="campana", referencia=f"CAMP-{k()[:6]}", hipotesis="Un combo de desayuno sube el ticket promedio",
                 decision_humana="Gerencia aprobó probar dos semanas", resultado=resultado, leccion="El combo canibalizó el café solo",
                 evidencia="Ventas por hora antes y después, ticket promedio -3%", sucursal_id=suc, version_modelo="regla-combos v1",
                 referencias=["informe-semanal-12", "https://interno.local/analisis/7"])
    datos.update(extra)
    return mem.registrar_experiencia(actor(c, uid), EMP, **datos)


def registrar_dos(mem, c, nombre=None):  # noqa: F811
    nombre = nombre or f"regla-{k()[:6]}"
    adm = actor(c, "u-admin")
    base = mem.registrar_version(adm, EMP, nombre, "v1", "Regla vigente de combos")
    nueva = mem.registrar_version(adm, EMP, nombre, "v2", "Regla con piso de margen")
    return nombre, base["version_id"], nueva["version_id"]


@pytest.mark.rf("RF-084", "SDD-14", "CA-14.09")
def test_campana_fallida_conserva_su_evidencia_y_no_se_presenta_como_exito(mem, c, sucursal):  # noqa: F811
    r = exp(mem, c, sucursal)
    assert (r["resultado"], r["es_exito"], r["vigente"]) == ("fracaso", False, True)
    assert r["evidencia"].startswith("Ventas por hora") and r["referencias"] == ["informe-semanal-12", "https://interno.local/analisis/7"]
    lista = mem.experiencias(actor(c, "u-ger"), EMP, sucursal)
    assert lista["resumen"] == {"exito": 0, "fracaso": 1, "inconcluso": 0} and not lista["experiencias"][0]["es_exito"]
    # Corregir una lección es un registro NUEVO enlazado: el original no cambia.
    original = c.execute("SELECT leccion, resultado, evidencia FROM experiencias WHERE id = %s", (r["id"],)).fetchone()
    corr = mem.corregir_experiencia(actor(c, "u-admin"), EMP, r["id"], leccion="La canibalización fue solo en la mañana",
                                    evidencia=r["evidencia"], motivo="afinar la lección con los datos de la tarde")
    assert corr["corrige_id"] == r["id"] and corr["resultado"] == "fracaso" and corr["id"] != r["id"]
    assert c.execute("SELECT leccion, resultado, evidencia FROM experiencias WHERE id = %s", (r["id"],)).fetchone() == original
    vigentes = mem.experiencias(actor(c, "u-ger"), EMP, sucursal)["experiencias"]
    assert [e["id"] for e in vigentes] == [corr["id"]]
    historial = mem.experiencias(actor(c, "u-ger"), EMP, sucursal, solo_vigentes=False)["experiencias"]
    assert {e["id"] for e in historial} == {r["id"], corr["id"]} and next(e for e in historial if e["id"] == r["id"])["corregida_por"] == corr["id"]
    # Un fracaso no pasa a éxito con la misma evidencia; con evidencia nueva sí, y el fracaso original sigue en el historial.
    with pytest.raises(TransicionInvalida, match="evidencia nueva"):
        mem.corregir_experiencia(actor(c, "u-admin"), EMP, corr["id"], leccion="ahora fue un éxito", evidencia=r["evidencia"],
                                 motivo="quiero mostrar un éxito", resultado="exito")
    ok = mem.corregir_experiencia(actor(c, "u-admin"), EMP, corr["id"], leccion="Con el nuevo piso de margen sí funcionó",
                                  evidencia="Segunda campaña: ticket +4% con margen sobre el piso", motivo="segunda campaña con la regla v2",
                                  resultado="exito")
    assert ok["es_exito"] and ok["corrige_id"] == corr["id"]
    with pytest.raises(TransicionInvalida, match="ya tiene una corrección"):
        mem.corregir_experiencia(actor(c, "u-admin"), EMP, corr["id"], leccion="otra lección distinta", evidencia="otra evidencia distinta",
                                 motivo="intento de corregir dos veces")
    assert c.execute("SELECT count(*) FROM experiencias WHERE resultado = 'fracaso' AND referencia = %s", (r["referencia"],)).fetchone()[0] == 2
    # Solo inserción: ni editar ni borrar, y todo queda auditado.
    for sentencia in ("UPDATE experiencias SET resultado = 'exito' WHERE id = %s", "DELETE FROM experiencias WHERE id = %s"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute(sentencia, (r["id"],))
    acciones = [a[0] for a in c.execute("SELECT accion FROM auditoria_operaciones WHERE accion IN ('registrar_experiencia', 'corregir_experiencia') "
                                        "AND empresa_id = %s ORDER BY id", (EMP,)).fetchall()]
    assert acciones == ["registrar_experiencia", "corregir_experiencia", "corregir_experiencia"]


@pytest.mark.rf("RF-084", "SDD-14", "CA-14.09")
def test_validaciones_permisos_e_idempotencia_de_experiencias(mem, c, sucursal):  # noqa: F811
    for uid in ("u-caja", "u-fin", "u-bodega"):
        with pytest.raises(Denegado):
            exp(mem, c, sucursal, uid=uid)
    for malo in ({"tipo": "otro-tipo"}, {"resultado": "éxito total"}, {"hipotesis": "corta"}, {"evidencia": ""}, {"leccion": " "},
                 {"referencias": "no es lista"}, {"referencias": ["x"] * 21}, {"decision_humana": ""}):
        with pytest.raises(TransicionInvalida):
            exp(mem, c, sucursal, **malo)
    clave = k()
    a = exp(mem, c, sucursal, referencia="CAMP-IDEM", clave=clave)
    b = exp(mem, c, sucursal, referencia="CAMP-IDEM", clave=clave)
    assert a == b and c.execute("SELECT count(*) FROM experiencias WHERE referencia = 'CAMP-IDEM'").fetchone()[0] == 1


@pytest.mark.rf("RF-084", "RF-002", "SDD-14", "CA-14.09")
def test_se_recupera_solo_el_ambito_autorizado(mem, c, sucursal):  # noqa: F811
    otra = f"SUC-{uuid.uuid4().hex[:6]}"
    c.execute("INSERT INTO sucursales (empresa_id, id, unidad_id, nombre, pos_habilitado) VALUES (%s, %s, 'CAFETERIA', %s, true)", (EMP, otra, otra))
    c.execute("INSERT INTO usuarios (id, empresa_id, nombre, rol, clave_hash) VALUES ('u-adm-local', %s, 'Admin local', 'caja', 'x') ON CONFLICT DO NOTHING", (EMP,))
    c.execute("INSERT INTO membresias (usuario_id, empresa_id, sucursal_id, rol) VALUES ('u-adm-local', %s, %s, 'administracion')", (EMP, sucursal))
    aqui, alla = exp(mem, c, sucursal, referencia="AQUI"), exp(mem, c, otra, referencia="ALLA")
    todas = exp(mem, c, None, referencia="EMPRESA")
    local = actor(c, "u-adm-local")
    vistas = {e["referencia"] for e in mem.experiencias(local, EMP, sucursal)["experiencias"]}
    assert {"AQUI", "EMPRESA"} <= vistas and "ALLA" not in vistas
    with pytest.raises(NoEncontrado):  # otra sucursal responde como si no existiera
        mem.experiencias(local, EMP, otra)
    with pytest.raises(Denegado):  # sin ámbito de empresa no se ve «todo»
        mem.experiencias(local, EMP)
    assert {"AQUI", "ALLA", "EMPRESA"} <= {e["referencia"] for e in mem.experiencias(actor(c, "u-ger"), EMP)["experiencias"]}
    with pytest.raises(NoEncontrado):  # tampoco se corrige lo de otra sucursal
        mem.corregir_experiencia(local, EMP, alla["id"], leccion="cambio ajeno", evidencia="evidencia ajena", motivo="no debería poder")
    with pytest.raises(Denegado):  # ni se registra en toda la empresa con ámbito de sucursal
        exp(mem, c, None, uid="u-adm-local")
    assert aqui["sucursal_id"] == sucursal and todas["sucursal_id"] is None
    solo_fallos = mem.experiencias(actor(c, "u-ger"), EMP, sucursal, resultado="exito")
    assert solo_fallos["experiencias"] == []


@pytest.mark.rf("RF-084", "SDD-14", "CA-14.09")
def test_version_nueva_se_compara_con_la_linea_base_sin_despliegue_automatico(mem, c):  # noqa: F811
    nombre, v1, v2 = registrar_dos(mem, c)
    adm, ger = actor(c, "u-admin"), actor(c, "u-ger")
    ev = mem.evaluar(adm, EMP, v2, v1, metrica="margen_contribucion_clp", conjunto="ventas-sinteticas-2026-11 (offline)",
                     valor_linea_base="180000", valor_version="189000")
    assert (ev["supera"], ev["offline"], ev["despliegue_automatico"], ev["requiere_aprobacion"]) == (True, True, False, True)
    # Evaluar nunca despliega: nada en uso hasta que una persona aprueba.
    assert mem.modelo(ger, EMP, nombre)["en_uso"] is None
    for uid in ("u-admin", "u-caja", "u-fin"):  # solo gerencia aprueba
        with pytest.raises((Denegado, NoEncontrado)):
            mem.promover(actor(c, uid), EMP, v2, ev["evaluacion_id"], "aprobada", "evaluación offline favorable")
    with pytest.raises(TransicionInvalida):
        mem.promover(ger, EMP, v2, ev["evaluacion_id"], "aprobada", "corto")
    p = mem.promover(ger, EMP, v2, ev["evaluacion_id"], "aprobada", "supera la línea base en el conjunto sintético")
    assert p["en_uso"] is True
    m = mem.modelo(ger, EMP, nombre)
    assert m["en_uso"] == v2 and [v["en_uso"] for v in m["versiones"]] == [False, True]
    assert m["versiones"][1]["ultima_evaluacion"]["supera"] is True and m["versiones"][1]["decision"] == "aprobada"
    with pytest.raises(TransicionInvalida, match="ya fue aprobada"):
        mem.promover(ger, EMP, v2, ev["evaluacion_id"], "aprobada", "intento de aprobarla dos veces")
    # Una versión que NO supera a la línea base no se puede aprobar, pero sí rechazar con motivo; menor es mejor se respeta.
    v3 = mem.registrar_version(adm, EMP, nombre, "v3", "Variante agresiva")["version_id"]
    malo = mem.evaluar(adm, EMP, v3, v2, metrica="merma_pct", conjunto="mermas-sinteticas-2026-11 (offline)",
                       valor_linea_base="4.0", valor_version="6.5", mayor_es_mejor=False)
    assert malo["supera"] is False
    with pytest.raises(TransicionInvalida, match="no supera"):
        mem.promover(ger, EMP, v3, malo["evaluacion_id"], "aprobada", "quiero aprobarla igual")
    mem.promover(ger, EMP, v3, malo["evaluacion_id"], "rechazada", "sube la merma de 4,0% a 6,5%")
    assert mem.modelo(ger, EMP, nombre)["en_uso"] == v2
    mejor = mem.evaluar(adm, EMP, v3, v2, metrica="merma_pct", conjunto="mermas-sinteticas-2026-11 (offline)",
                        valor_linea_base="4.0", valor_version="3.1", mayor_es_mejor=False)
    assert mejor["supera"] is True
    # Auditoría de cada paso.
    acciones = {a[0] for a in c.execute("SELECT accion FROM auditoria_operaciones WHERE empresa_id = %s", (EMP,)).fetchall()}
    assert {"registrar_version_modelo", "evaluar_version_modelo", "aprobar_version_modelo", "rechazar_version_modelo"} <= acciones


@pytest.mark.rf("RF-084", "SDD-14", "CA-14.09")
def test_la_linea_base_debe_ser_otra_version_del_mismo_modelo_y_los_valores_validos(mem, c):  # noqa: F811
    nombre, v1, v2 = registrar_dos(mem, c)
    otro = mem.registrar_version(actor(c, "u-admin"), EMP, f"otra-{k()[:6]}", "v1", "Otro modelo distinto")["version_id"]
    adm = actor(c, "u-admin")
    for base in (v2, otro):
        with pytest.raises(TransicionInvalida, match="otra versión del mismo"):
            mem.evaluar(adm, EMP, v2, base, metrica="m", conjunto="conjunto offline", valor_linea_base=1, valor_version=2)
    with pytest.raises(NoEncontrado):
        mem.evaluar(adm, EMP, v2, "VMO-inexistente", metrica="m", conjunto="conjunto offline", valor_linea_base=1, valor_version=2)
    for valor in ("nan", "inf", True, None, "abc"):
        with pytest.raises(TransicionInvalida):
            mem.evaluar(adm, EMP, v2, v1, metrica="m", conjunto="conjunto offline", valor_linea_base=valor, valor_version=2)
    with pytest.raises(TransicionInvalida, match="ya está registrada"):
        mem.registrar_version(adm, EMP, nombre, "v1", "duplicada")
    with pytest.raises(Denegado):
        mem.evaluar(actor(c, "u-caja"), EMP, v2, v1, metrica="m", conjunto="conjunto offline", valor_linea_base=1, valor_version=2)


@pytest.mark.rf("RF-084", "SDD-14", "CA-14.09")
def test_no_se_usan_datos_externos_sin_permiso(mem, c):  # noqa: F811
    adm = actor(c, "u-admin")
    nombre = f"ext-{k()[:6]}"
    with pytest.raises(TransicionInvalida, match="datos externos"):
        mem.registrar_version(adm, EMP, nombre, "v1", "Modelo entrenado con publicaciones de competidores", usa_datos_externos=True)
    with pytest.raises(TransicionInvalida):
        mem.registrar_version(adm, EMP, nombre, "v1", "Modelo con permiso vacío", usa_datos_externos=True, permiso_datos_externos="  ")
    ok = mem.registrar_version(adm, EMP, nombre, "v1", "Modelo con fuente aprobada", usa_datos_externos=True,
                               permiso_datos_externos="Acta de fuentes FUENTE-12 vigente hasta 2027-06")
    assert ok["usa_datos_externos"] is True
    # La base lo respalda aunque alguien se salte la capa de dominio.
    with pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO versiones_modelo (empresa_id, id, nombre, version, descripcion, usa_datos_externos, actor) "
                  "VALUES (%s, 'VMO-x', 'directo', 'v1', 'sin permiso', true, 'u-admin')", (EMP,))


def test_migracion_0132_se_revierte_y_se_vuelve_a_aplicar():
    from pathlib import Path

    from servicio.migracion import DIRECTORIO_MIGRACIONES

    nombre = f"fadwa_rev32_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_url("postgres"), autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{nombre}"')
    try:
        aplicar_migraciones(_url(nombre))
        with psycopg.connect(_url(nombre)) as conexion:
            conexion.execute((Path(DIRECTORIO_MIGRACIONES) / "reversiones" / "0132_memoria_aprendizaje.sql").read_text(encoding="utf-8"))
            conexion.commit()
            assert conexion.execute("SELECT count(*) FROM information_schema.tables WHERE table_name IN "
                                    "('experiencias', 'versiones_modelo', 'evaluaciones_modelo', 'promociones_modelo')").fetchone() == (0,)
        assert aplicar_migraciones(_url(nombre)) == ["0132_memoria_aprendizaje"]
    finally:
        with psycopg.connect(_url("postgres"), autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)')
