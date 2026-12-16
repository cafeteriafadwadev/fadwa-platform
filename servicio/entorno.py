"""Cargador del .env universal del workspace Fadwa (stdlib, sin imprimir valores).

Un solo `.env` en la raiz del workspace sirve a fadwa-platform y fadwa-landing. Orden de prioridad:
  1. variables reales del proceso (Railway, Vercel, CI, la terminal): nunca se pisan;
  2. el `.env` mas cercano al codigo (el del repo, si existe);
  3. los `.env` de carpetas superiores, hasta la raiz del workspace.
Se busca hacia arriba como maximo `NIVELES` carpetas. `FADWA_ENV_FILE` fija un archivo concreto.

No carga nada si hay `RAILWAY_ENVIRONMENT`, `CI` o `FADWA_SIN_ENV=1`: en un despliegue la configuracion
sale solo de las variables del servicio. Esta misma logica esta duplicada en
fadwa-landing/backend/entorno.py (mismo contenido); si se cambia una, cambiar la otra.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, MutableMapping

NIVELES = 6
_APAGADORES = ("RAILWAY_ENVIRONMENT", "CI")


def candidatos(desde: Path, nombre: str = ".env", niveles: int = NIVELES) -> list[Path]:
    """`.env` existentes de la carpeta `desde` hacia arriba, el mas cercano primero."""
    encontrados: list[Path] = []
    actual = desde.resolve()
    for _ in range(niveles + 1):
        archivo = actual / nombre
        if archivo.is_file() and archivo not in encontrados:
            encontrados.append(archivo)
        if actual.parent == actual:
            break
        actual = actual.parent
    return encontrados


def parsear(texto: str) -> dict[str, str]:
    """KEY=VALUE por linea. Admite `export`, comillas, BOM y comentarios `#` (en valores sin comillas, tras un espacio)."""
    datos: dict[str, str] = {}
    for linea in texto.lstrip("\ufeff").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        if linea.startswith("export "):
            linea = linea[7:].lstrip()
        clave, valor = linea.split("=", 1)
        clave, valor = clave.strip(), valor.strip()
        if not clave or not (clave[0].isalpha() or clave[0] == "_") or not all(c.isalnum() or c == "_" for c in clave):
            continue
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        elif " #" in valor:
            valor = valor.split(" #", 1)[0].rstrip()
        datos[clave] = valor
    return datos


def cargar(
    desde: Path | None = None,
    *,
    solo: Iterable[str] | None = None,
    entorno: MutableMapping[str, str] | None = None,
) -> list[str]:
    """Completa `entorno` (os.environ) con las claves que falten. Devuelve los NOMBRES cargados, nunca los valores."""
    entorno = os.environ if entorno is None else entorno
    if entorno.get("FADWA_SIN_ENV") == "1" or any(entorno.get(a) for a in _APAGADORES):
        return []
    explicito = (entorno.get("FADWA_ENV_FILE") or "").strip()
    archivos = [Path(explicito)] if explicito else candidatos(desde or Path(__file__).parent)
    permitidas = set(solo) if solo is not None else None
    cargadas: list[str] = []
    for archivo in archivos:
        try:
            datos = parsear(archivo.read_text(encoding="utf-8"))
        except OSError:
            continue
        for clave, valor in datos.items():
            if permitidas is not None and clave not in permitidas:
                continue
            if clave not in entorno:
                entorno[clave] = valor
                cargadas.append(clave)
    return cargadas


def url_pruebas(desde: Path | None = None, entorno: MutableMapping[str, str] | None = None) -> str | None:
    """Servidor PostgreSQL desechable para pruebas: DATABASE_URL_TEST o, en local, DEMO_PG del .env universal.

    Solo carga esas dos claves: el resto del .env (p. ej. DATABASE_URL de la demo) no entra al entorno de pruebas.
    """
    entorno = os.environ if entorno is None else entorno
    cargar(desde, solo=("DATABASE_URL_TEST", "DEMO_PG"), entorno=entorno)
    return entorno.get("DATABASE_URL_TEST") or entorno.get("DEMO_PG")
