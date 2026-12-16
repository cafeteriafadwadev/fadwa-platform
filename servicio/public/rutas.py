"""Rutas GET /api/v1/public/catalog|categories|availability."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Request, Response

from ..rutas import comun
from . import proyeccion
from .auth import exigir_bearer_publico

router = APIRouter(prefix="/api/v1/public", dependencies=[Depends(exigir_bearer_publico)])


def _ambito(request: Request) -> tuple[str, str]:
    config = request.app.state.configuracion
    empresa_id = (getattr(config, "empresa_id", None) or "").strip()
    if not empresa_id:
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail="EMPRESA_ID no configurada para la API pública")
    sucursal_id = (getattr(config, "public_sucursal_id", None) or "CENTRO").strip() or "CENTRO"
    return empresa_id, sucursal_id


@router.get("/catalog")
def catalog(
    request: Request,
    response: Response,
    conexion=Depends(comun.conexion),
    if_none_match: str | None = Header(default=None),
):
    empresa_id, sucursal_id = _ambito(request)
    filas = proyeccion.leer_filas_carta(conexion, empresa_id, sucursal_id)
    etag = f'"{proyeccion.etag_de_filas(filas)}"'
    if proyeccion.coincide_etag(if_none_match, etag):
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return proyeccion.catalogo(filas, sucursal_id)


@router.get("/categories")
def categories(request: Request, conexion=Depends(comun.conexion)) -> dict:
    empresa_id, sucursal_id = _ambito(request)
    filas = proyeccion.leer_filas_carta(conexion, empresa_id, sucursal_id)
    return proyeccion.categorias(filas)


@router.get("/availability")
def availability(request: Request, conexion=Depends(comun.conexion)) -> dict:
    empresa_id, sucursal_id = _ambito(request)
    return proyeccion.disponibilidad(conexion, empresa_id, sucursal_id)
