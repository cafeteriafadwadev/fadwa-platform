"""Pantallas estáticas de administración (HTML, JS y CSS propios; sin plantillas ni scripts en línea).

`/admin/fidelizacion/` sirve la pantalla de reglas del programa de puntos. Solo se sirven archivos de
la carpeta `static/fidelizacion` con nombres de una lista segura (sin rutas relativas ni archivos ocultos).
La CSP no permite scripts ni estilos en línea ni recursos de otros orígenes. La pantalla habla con la API
con la sesión por cookie: sin sesión, la API responde 401 y la pantalla muestra el ingreso.
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

router = APIRouter()

RAIZ = (Path(__file__).resolve().parents[1] / "static" / "fidelizacion").resolve()
_NOMBRE = re.compile(r"^(fuentes/)?[A-Za-z0-9][A-Za-z0-9._-]*$")
_TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".png": "image/png", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def _archivo(nombre: str):
    if not _NOMBRE.match(nombre):
        return None
    ruta = (RAIZ / nombre).resolve()
    if RAIZ not in ruta.parents or not ruta.is_file() or ruta.suffix not in _TIPOS:
        return None
    return ruta


@router.get("/admin/fidelizacion", include_in_schema=False)
def sin_barra() -> Response:
    return Response(status_code=308, headers={"Location": "/admin/fidelizacion/"})


@router.get("/admin/fidelizacion/", include_in_schema=False)
def pantalla() -> Response:
    return _responder(RAIZ / "index.html")


@router.get("/admin/fidelizacion/{nombre:path}", include_in_schema=False)
def recurso(nombre: str) -> Response:
    ruta = _archivo(nombre)
    return _responder(ruta) if ruta else Response(status_code=404)


def _responder(ruta: Path) -> Response:
    es_recurso_estable = ruta.suffix in (".woff2", ".png")
    return FileResponse(
        ruta,
        media_type=_TIPOS[ruta.suffix],
        headers={"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                 "Cache-Control": "public, max-age=86400" if es_recurso_estable else "no-cache"},
    )
