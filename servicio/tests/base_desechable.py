"""Base de datos desechable por clase de prueba (RF-002 etapa 0).

`DATABASE_URL_TEST` apunta al SERVIDOR (normalmente a la base `postgres`). Estas pruebas truncan tablas y migran, así que
nunca deben correr sobre esa base: cada clase crea la suya (`fadwa_<prefijo>_<hex>_test`) y la borra al terminar.
"""
from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg

URL_SERVIDOR = os.environ.get("DATABASE_URL_TEST")


def url_en(base: str, nombre: str) -> str:
    p = urlsplit(base)
    return urlunsplit((p.scheme, p.netloc, "/" + nombre, "", ""))


class BaseDesechable:
    """Mezcla para `unittest.TestCase`: `cls.url` apunta a una base propia, creada en `crear_base` y borrada en `soltar_base`."""

    nombre_db: str | None = None
    url: str | None = None

    @classmethod
    def crear_base(cls, prefijo: str) -> str:
        cls.nombre_db = f"fadwa_{prefijo}_{uuid.uuid4().hex[:8]}_test"
        with psycopg.connect(url_en(URL_SERVIDOR, "postgres"), autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{cls.nombre_db}"')
        cls.url = url_en(URL_SERVIDOR, cls.nombre_db)
        return cls.url

    @classmethod
    def soltar_base(cls) -> None:
        if cls.nombre_db:
            with psycopg.connect(url_en(URL_SERVIDOR, "postgres"), autocommit=True) as admin:
                admin.execute(f'DROP DATABASE IF EXISTS "{cls.nombre_db}" WITH (FORCE)')
            cls.nombre_db = cls.url = None
