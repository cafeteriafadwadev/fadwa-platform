"""Utilidad de respaldo y restauración verificada sobre PostgreSQL (RF-062, CP-06.05, CA-19.07).

Usa `pg_dump` y `psql` (herramientas estándar de PostgreSQL) para generar un respaldo lógico consistente
en un punto de control y restaurarlo sobre una base limpia, verificando la integridad exacta de ventas,
pagos, kardex, lotes, turnos y cierres diarios.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

import psycopg

# pg_dump 17+ emite `SET transaction_timeout = 0;` (y variantes). PostgreSQL 16 no reconoce ese
# parámetro y `psql -v ON_ERROR_STOP=1` aborta. Sanitizamos en dump y en restore.
_SET_TRANSACTION_TIMEOUT = re.compile(
    r"^\s*SET\s+(?:SESSION\s+)?transaction_timeout\s*=",
    re.IGNORECASE,
)


def sanitizar_sql_compatible_pg16(sql: str) -> str:
    """Quita SETs solo válidos en PostgreSQL 17+ para poder restaurar en 16 y 17+."""
    return "".join(
        linea for linea in sql.splitlines(keepends=True)
        if not _SET_TRANSACTION_TIMEOUT.match(linea)
    )


def fotografiar_estado(database_url: str) -> dict:
    """Resumen verificable de ventas, pagos, inventario (kardex/lotes), turnos y cierres diarios."""
    with psycopg.connect(database_url) as c:
        cuentas = c.execute(
            "SELECT count(*), COALESCE(sum(total_clp), 0), COALESCE(sum(pagado_clp), 0) FROM cuentas"
        ).fetchone()
        pagos = c.execute(
            "SELECT count(*), COALESCE(sum(aplicado_clp), 0) FROM pagos WHERE estado = 'confirmado'"
        ).fetchone()
        salidas = c.execute("SELECT count(*) FROM salidas_inventario").fetchone()[0]
        kardex = c.execute(
            "SELECT count(*), COALESCE(sum(cantidad), 0) FROM movimientos_kardex"
        ).fetchone()
        turnos = c.execute(
            "SELECT count(*), COALESCE(sum(fondo_inicial_clp), 0) FROM caja_turnos"
        ).fetchone()
        cierres = c.execute(
            "SELECT count(*) FROM caja_dias WHERE tipo = 'cierre'"
        ).fetchone()[0]
        auditoria = c.execute("SELECT count(*) FROM auditoria").fetchone()[0]
    return {
        "cuentas_count": int(cuentas[0]),
        "cuentas_total_clp": int(cuentas[1]),
        "cuentas_pagado_clp": int(cuentas[2]),
        "pagos_confirmados_count": int(pagos[0]),
        "pagos_aplicado_clp": int(pagos[1]),
        "salidas_count": int(salidas),
        "kardex_count": int(kardex[0]),
        "kardex_suma": str(kardex[1]),
        "turnos_count": int(turnos[0]),
        "turnos_fondo_clp": int(turnos[1]),
        "cierres_diarios_count": int(cierres),
        "auditoria_count": int(auditoria),
    }


def respaldar_sql(database_url: str, destino: Path) -> dict:
    """Genera un respaldo SQL consistente mediante `pg_dump` y devuelve su SHA-256 y tamaño."""
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        raise RuntimeError("pg_dump no está disponible en el PATH")
    destino.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [pg_dump, "--no-owner", "--no-privileges", "--format=plain", f"--file={destino}", database_url],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pg_dump falló ({proc.returncode}): {proc.stderr.strip()}")
    datos = sanitizar_sql_compatible_pg16(destino.read_text(encoding="utf-8")).encode("utf-8")
    destino.write_bytes(datos)
    return {
        "archivo": str(destino),
        "bytes": len(datos),
        "sha256": hashlib.sha256(datos).hexdigest(),
    }


def restaurar_sql(database_url_destino: str, origen: Path) -> None:
    """Restaura un respaldo SQL en una base de destino limpia mediante `psql` con ON_ERROR_STOP=1.

    Sanitiza de nuevo el SQL por si el dump se generó fuera de `respaldar_sql` (p. ej. pg_dump 17+ a mano).
    """
    psql = shutil.which("psql")
    if not psql:
        raise RuntimeError("psql no está disponible en el PATH")
    sql = sanitizar_sql_compatible_pg16(origen.read_text(encoding="utf-8"))
    proc = subprocess.run(
        [psql, "-v", "ON_ERROR_STOP=1", "-q", "-f", "-", database_url_destino],
        input=sql,
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"psql falló ({proc.returncode}): {proc.stderr.strip()}")
