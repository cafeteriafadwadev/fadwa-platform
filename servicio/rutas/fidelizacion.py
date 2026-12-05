"""Rutas del programa de fidelización: la plataforma define las reglas, el club y el POS las consumen.

- Administración (sesión): ver activa, editar borrador, simular, publicar, historial.
- Servicio a servicio: `GET /servicio/fidelizacion/reglas` con `X-Servicio-Token`
  (variable FIDELIZACION_TOKEN_SERVICIO, mínimo 32 caracteres); soporta ETag.
"""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from .. import fidelizacion, idempotencia, seguridad
from . import comun

router = APIRouter()

ROLES_ESCRITURA = frozenset({"super_admin", "administrador", "admin_plataforma"})
# Las lecturas del dueño llegan con el rol elevado a `admin_hotel` (comun.requerir_sesion, heredado del hotel).
ROLES_LECTURA = ROLES_ESCRITURA | {"dueno", "admin_hotel", "caja"}


def _version_json(v: fidelizacion.Version) -> dict:
    return {"version": v.version, "estado": v.estado, "huella": v.huella, "nota": v.nota,
            "publicado_por": v.publicado_por, "publicado_en": v.publicado_en.isoformat() if v.publicado_en else None,
            "reglas": v.reglas}


@router.get("/fidelizacion/reglas")
def reglas_activas(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    comun.exigir_rol(sesion, ROLES_LECTURA)
    activa = fidelizacion.obtener_activa(conexion, sesion.empresa_id)
    if activa is None:
        raise HTTPException(status_code=404, detail="el programa aún no tiene reglas publicadas")
    return _version_json(activa)


@router.get("/fidelizacion/borrador")
def ver_borrador(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    borrador = fidelizacion.obtener_borrador(conexion, sesion.empresa_id, sesion.nombre)
    conexion.commit()
    return _version_json(borrador)


@router.put("/fidelizacion/borrador")
def guardar_borrador(
    reglas=Body(...), sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)
) -> dict:
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    try:
        borrador = fidelizacion.guardar_borrador(conexion, sesion.empresa_id, reglas, sesion.nombre)
    except fidelizacion.ReglasInvalidas as error:
        conexion.rollback()
        raise HTTPException(status_code=422, detail=error.errores)
    seguridad.auditar(conexion, sesion.nombre, "fidelizacion_borrador", f"v{borrador.version}", "ok")
    conexion.commit()
    return _version_json(borrador)


@router.post("/fidelizacion/borrador/publicar")
def publicar(
    nota: str | None = Body(default=None, embed=True),
    idempotency_key: str | None = Header(default=None),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> JSONResponse:
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    clave = comun.clave_idempotencia_o_400(idempotency_key)

    def operacion() -> tuple[int, dict]:
        try:
            publicada = fidelizacion.publicar(conexion, sesion.empresa_id, sesion.nombre, nota)
        except fidelizacion.ReglasInvalidas as error:
            return 422, {"detail": error.errores}
        except fidelizacion.ConflictoDeVersion as error:
            return 409, {"detail": str(error)}
        seguridad.auditar(conexion, sesion.nombre, "fidelizacion_publicar",
                          f"v{publicada.version} {publicada.huella[:12]}", "ok")
        return 201, _version_json(publicada)

    try:
        codigo, cuerpo = idempotencia.ejecutar(conexion, sesion.empresa_id, clave,
                                               {"operacion": "fidelizacion_publicar", "nota": nota}, operacion)
    except idempotencia.ConflictoIdempotencia as error:
        raise HTTPException(status_code=409, detail=str(error))
    conexion.commit()
    return JSONResponse(status_code=codigo, content=cuerpo)


@router.get("/fidelizacion/versiones")
def versiones(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    comun.exigir_rol(sesion, ROLES_LECTURA)
    return {"versiones": fidelizacion.listar_versiones(conexion, sesion.empresa_id)}


@router.post("/fidelizacion/simular")
def simular(
    monto: int = Body(..., embed=True),
    nivel: str = Body(..., embed=True),
    fecha: datetime | None = Body(default=None, embed=True),
    usar_borrador: bool = Body(default=False, embed=True),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> dict:
    """Cuántos puntos daría una compra con las reglas publicadas o con el borrador, sin registrar nada."""
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    if usar_borrador:
        version = fidelizacion.obtener_borrador(conexion, sesion.empresa_id, sesion.nombre)
        conexion.commit()
    else:
        version = fidelizacion.obtener_activa(conexion, sesion.empresa_id)
        if version is None:
            raise HTTPException(status_code=404, detail="el programa aún no tiene reglas publicadas")
    cuando = fecha or datetime.now(timezone.utc)
    if cuando.tzinfo is None:
        cuando = cuando.replace(tzinfo=timezone.utc)
    try:
        calculo = fidelizacion.calcular_puntos_compra(version.reglas, monto, nivel, cuando)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    return {"version": version.version, "estado": version.estado, **calculo}


@router.get("/servicio/fidelizacion/reglas")
def reglas_para_servicios(
    request: Request,
    x_servicio_token: str | None = Header(default=None),
    if_none_match: str | None = Header(default=None),
    conexion=Depends(comun.conexion),
):
    """Reglas publicadas para el club y el POS. Sin token configurado en la plataforma, 503."""
    esperado = os.environ.get("FIDELIZACION_TOKEN_SERVICIO", "")
    if len(esperado) < 32:
        raise HTTPException(status_code=503, detail="el acceso de servicio a fidelización no está configurado")
    if not x_servicio_token or not hmac.compare_digest(x_servicio_token.encode(), esperado.encode()):
        raise HTTPException(status_code=403, detail="acceso denegado")
    empresa_id = request.app.state.aplicacion.nucleo.empresa.id
    activa = fidelizacion.obtener_activa(conexion, empresa_id)
    if activa is None:
        raise HTTPException(status_code=404, detail="el programa aún no tiene reglas publicadas")
    etag = f'"{activa.huella}"'
    if if_none_match == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return JSONResponse(content=_version_json(activa), headers={"ETag": etag, "Cache-Control": "no-cache"})
