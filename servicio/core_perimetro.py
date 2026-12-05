"""Puerto del perímetro del CORE y su simulador (ADR-002, DA-03).

Fadwa no crea un segundo maestro de sociedades ni lee las tablas del hotel. El puerto tiene dos
implementaciones: el contrato real del CORE (todavía no existe → 503 «no configurado», regla de
AGENTS.md) y un simulador con datos SINTÉTICOS para desarrollo. Mientras el simulador esté activo, el
estado lo declara `simulado`; un simulador en verde no cierra VT-04, VT-05 ni DA-03.

`PERIMETRO_MODO=simulado` (por defecto) | `core`.
"""
from __future__ import annotations

import os

import psycopg

from . import documento, perimetro

MODO_SIMULADO, MODO_CORE = "simulado", "core"


class CoreNoConfigurado(RuntimeError):
    """503: no hay contrato firmado ni ambiente de prueba autorizado del CORE."""


def modo() -> str:
    valor = os.environ.get("PERIMETRO_MODO", MODO_SIMULADO).strip().lower()
    return valor if valor in (MODO_SIMULADO, MODO_CORE) else MODO_SIMULADO


def estado() -> dict:
    m = modo()
    return {"modo": m, "integrado": False,
            "detalle": "datos sintéticos de desarrollo; no hay integración con el CORE" if m == MODO_SIMULADO
            else "contrato del CORE sin firmar (DA-03): no configurado"}


def exigir_simulado() -> None:
    """Crear o sembrar solo existe contra el simulador; con el CORE real el maestro es el CORE."""
    if modo() == MODO_CORE:
        raise CoreNoConfigurado("el perímetro lo gobierna el CORE y su integración no está configurada (ADR-002, DA-03)")


def _rut_sintetico(cuerpo: int) -> str:
    return f"{cuerpo}-{documento.digito_verificador(cuerpo)}"


# (id de la sociedad, cuerpo del RUT sintético, razón social, [(id de unidad, nombre, tiene_pos)])
SOCIEDADES_SIMULADAS = [
    ("EMP-SIM-HERENCIA", 77100001, "Herencia (simulada) SpA", [
        ("UNI-SIM-HERENCIA-HOTEL", "Hotel (simulado)", True), ("UNI-SIM-HERENCIA-CAFE", "Cafetería (simulada)", True)]),
    ("EMP-SIM-FADWA", 77100002, "Fadwa (simulada) SpA", [("UNI-SIM-FADWA-CAFE", "Cafetería Fadwa (simulada)", True)]),
    ("EMP-SIM-INMOBILIARIA", 77100003, "Inmobiliaria (simulada) SpA", [("UNI-SIM-INMOB-ADM", "Administración (simulada)", False)]),
    ("EMP-SIM-CONSTRUCTORA", 77100004, "Constructora (simulada) SpA", [("UNI-SIM-CONSTR-OBRA", "Obra (simulada)", False)]),
    ("EMP-SIM-HOLDING", 77100005, "Holding (simulado) SpA", []),
]


def sembrar_simulador(conexion: psycopg.Connection) -> dict:
    """Crea las 5 sociedades y 3 unidades con POS/sin POS del escenario simulado. Idempotente."""
    exigir_simulado()
    nuevas_s = nuevas_u = 0
    for id_, cuerpo, razon, unidades in SOCIEDADES_SIMULADAS:
        if conexion.execute("SELECT 1 FROM sociedades WHERE id = %s", (id_,)).fetchone() is None:
            perimetro.crear_sociedad(conexion, id_, _rut_sintetico(cuerpo), razon, "simulador")
            nuevas_s += 1
        for uid, nombre, pos in unidades:
            if conexion.execute("SELECT 1 FROM unidades WHERE id = %s", (uid,)).fetchone() is None:
                perimetro.crear_unidad(conexion, uid, id_, nombre, pos, "simulador")
                nuevas_u += 1
    return {"sociedades_nuevas": nuevas_s, "unidades_nuevas": nuevas_u}
