"""Rutas GET /api/v1/public/catalog|categories|availability."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request, Response

from .. import idempotencia
from ..cafeteria.operacion import TransicionInvalida
from ..core.permisos import NoEncontrado
from ..rutas import comun
from . import mesa_qr, pedidos, proyeccion
from .auth import exigir_bearer_publico

router = APIRouter(prefix="/api/v1/public", dependencies=[Depends(exigir_bearer_publico)])


def _ambito(request: Request, conexion=None, branch: str | None = None) -> tuple[str, str]:
    config = request.app.state.configuracion
    empresa_id = (getattr(config, "empresa_id", None) or "").strip()
    if not empresa_id:
        raise HTTPException(status_code=503, detail="EMPRESA_ID no configurada para la API pública")
    if branch is not None:
        suc = branch.strip()
        if not suc or len(suc) > 80:
            raise HTTPException(status_code=422, detail="sucursal inválida")
        if conexion is not None:
            existe = conexion.execute(
                "SELECT 1 FROM sucursales WHERE empresa_id = %s AND id = %s AND pos_habilitado",
                (empresa_id, suc),
            ).fetchone()
            if existe is None:
                raise HTTPException(status_code=404, detail="sucursal no encontrada")
        return empresa_id, suc
    sucursal_id = (getattr(config, "public_sucursal_id", None) or "CENTRO").strip() or "CENTRO"
    return empresa_id, sucursal_id


@router.get("/catalog")
def catalog(
    request: Request,
    response: Response,
    branch: str | None = None,
    conexion=Depends(comun.conexion),
    if_none_match: str | None = Header(default=None),
):
    empresa_id, sucursal_id = _ambito(request, conexion, branch)
    revision = proyeccion.revision_vigente(conexion, empresa_id, sucursal_id)
    filas = proyeccion.leer_filas_carta(conexion, empresa_id, sucursal_id, revision)
    variantes = proyeccion.leer_variantes(conexion, empresa_id, sucursal_id, revision)
    etag = f'"{proyeccion.etag_de_filas(revision, filas, variantes)}"'
    if proyeccion.coincide_etag(if_none_match, etag):
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return proyeccion.catalogo(filas, sucursal_id, revision, variantes)


@router.get("/categories")
def categories(request: Request, branch: str | None = None, conexion=Depends(comun.conexion)) -> dict:
    empresa_id, sucursal_id = _ambito(request, conexion, branch)
    revision = proyeccion.revision_vigente(conexion, empresa_id, sucursal_id)
    filas = proyeccion.leer_filas_carta(conexion, empresa_id, sucursal_id, revision)
    return proyeccion.categorias(filas)


@router.get("/availability")
def availability(request: Request, branch: str | None = None, conexion=Depends(comun.conexion)) -> dict:
    empresa_id, sucursal_id = _ambito(request, conexion, branch)
    revision = proyeccion.revision_vigente(conexion, empresa_id, sucursal_id)
    return proyeccion.disponibilidad(conexion, empresa_id, sucursal_id, revision)


def _servicio_pedidos(conexion):
    conexion.commit()
    conexion.autocommit = True
    return pedidos.PedidosPublicos(conexion)


@router.post("/orders", status_code=202)
def crear_pedido(request: Request, datos: dict = Body(...), branch: str | None = None,
                 idempotency_key: str | None = Header(default=None),
                 conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    if len(clave) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key demasiado larga")
    empresa_id, sucursal_id = _ambito(request, conexion, branch)
    try:
        secreto = getattr(request.app.state.configuracion, "mesa_qr_secret", None)
        return _servicio_pedidos(conexion).recibir(empresa_id, sucursal_id, datos, clave, secreto)
    except idempotencia.ConflictoIdempotencia as error:
        raise HTTPException(status_code=409, detail={"codigo": "clave_reutilizada", "detalle": str(error)})
    except mesa_qr.ErrorPublico as error:
        raise HTTPException(status_code=error.estado, detail={"codigo": error.codigo, "detalle": error.mensaje})
    except TransicionInvalida as error:
        raise HTTPException(status_code=422, detail={"codigo": "pedido_invalido", "detalle": str(error)})


@router.get("/orders/{token}")
def ver_pedido(token: str, request: Request, conexion=Depends(comun.conexion)) -> dict:
    empresa_id, _ = _ambito(request)
    try:
        return _servicio_pedidos(conexion).ver(empresa_id, token)
    except NoEncontrado:
        raise HTTPException(status_code=404, detail="no_encontrado")
