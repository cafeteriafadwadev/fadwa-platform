"""Perímetro empresarial: sociedades del grupo y sus unidades (RF-001, SDD-19 CA-19.01).

Regla de compras: una unidad con POS compra por el flujo del POS; una sociedad cuyas unidades no tienen
POS (o que no tiene unidades) compra por el módulo Compras. Platform no es el maestro de sociedades:
estas filas son la proyección del CORE y, mientras el contrato no exista, vienen del simulador
(`core_perimetro.py`, origen = 'simulador').
"""
from __future__ import annotations

import re

import psycopg

from . import documento

POS, COMPRAS = "POS", "COMPRAS"
_ID = re.compile(r"^[A-Z][A-Z0-9-]{2,39}$")


class PerimetroInvalido(ValueError):
    """422: los datos no cumplen el formato."""


class PerimetroConflicto(RuntimeError):
    """409: ya existe o viola una regla del perímetro."""


class NoEncontrada(LookupError):
    """404."""


def ruta_de_compras(unidades: list[dict]) -> str:
    """POS si alguna unidad activa tiene POS; si no, Compras."""
    return POS if any(u["activa"] and u["tiene_pos"] for u in unidades) else COMPRAS


def crear_sociedad(conexion: psycopg.Connection, id_: str, rut: str, razon_social: str, origen: str) -> dict:
    if not _ID.match(id_ or ""):
        raise PerimetroInvalido("id: mayúsculas, dígitos o -, de 3 a 40, empieza con letra")
    razon = (razon_social or "").strip()
    if not 2 <= len(razon) <= 120:
        raise PerimetroInvalido("razon_social: de 2 a 120 caracteres")
    try:
        rut_normal = documento.normalizar_rut(rut)
    except documento.DocumentoInvalido as error:
        raise PerimetroInvalido(f"rut: {error}") from None
    try:
        conexion.execute(
            "INSERT INTO sociedades (id, rut, razon_social, origen) VALUES (%s, %s, %s, %s)", (id_, rut_normal, razon, origen)
        )
    except psycopg.errors.UniqueViolation:
        conexion.rollback()
        raise PerimetroConflicto("ya existe una sociedad con ese id o ese RUT") from None
    return {"id": id_, "rut": rut_normal, "razon_social": razon, "origen": origen}


def crear_unidad(conexion: psycopg.Connection, id_: str, sociedad_id: str, nombre: str, tiene_pos: bool, origen: str) -> dict:
    nombre = (nombre or "").strip()
    if not 2 <= len(nombre) <= 80:
        raise PerimetroInvalido("nombre: de 2 a 80 caracteres")
    if not isinstance(tiene_pos, bool):
        raise PerimetroInvalido("tiene_pos: verdadero o falso")
    if conexion.execute("SELECT 1 FROM sociedades WHERE id = %s AND activa", (sociedad_id,)).fetchone() is None:
        raise NoEncontrada(sociedad_id)
    try:
        conexion.execute(
            "INSERT INTO unidades (id, sociedad_id, nombre, tiene_pos, origen) VALUES (%s, %s, %s, %s, %s)",
            (id_, sociedad_id, nombre, tiene_pos, origen),
        )
    except psycopg.errors.UniqueViolation:
        conexion.rollback()
        raise PerimetroConflicto("la sociedad ya tiene una unidad con ese nombre") from None
    return {"id": id_, "sociedad_id": sociedad_id, "nombre": nombre, "tiene_pos": tiene_pos}


def arbol(conexion: psycopg.Connection, solo_sociedad: str | None = None) -> list[dict]:
    """Sociedades activas con sus unidades y la ruta de compras de cada nivel. `solo_sociedad` filtra por empresa."""
    filtro, parametros = ("AND id = %s", (solo_sociedad,)) if solo_sociedad else ("", ())
    sociedades = conexion.execute(
        f"SELECT id, rut, razon_social, origen FROM sociedades WHERE activa {filtro} ORDER BY razon_social", parametros
    ).fetchall()
    salida = []
    for id_, rut, razon, origen in sociedades:
        unidades = [
            {"id": u[0], "nombre": u[1], "tiene_pos": u[2], "activa": u[3]}
            for u in conexion.execute(
                "SELECT id, nombre, tiene_pos, activa FROM unidades WHERE sociedad_id = %s AND activa ORDER BY nombre", (id_,)
            ).fetchall()
        ]
        for u in unidades:
            u["ruta_compras"] = POS if u["tiene_pos"] else COMPRAS
        salida.append({"id": id_, "rut": rut, "razon_social": razon, "origen": origen,
                       "ruta_compras": ruta_de_compras(unidades),
                       "unidades": [{k: v for k, v in u.items() if k != "activa"} for u in unidades]})
    return salida
