"""API de avisos dentro de la aplicación (Incremento 3, D-12), prefijo `/cafeteria/avisos`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from .avisos import Avisos
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/avisos")


class _Claves(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=80, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    auth: str = Field(min_length=16, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")


class Suscripcion(BaseModel):
    model_config = ConfigDict(extra="ignore")  # el navegador agrega campos como expirationTime
    endpoint: str = Field(min_length=12, max_length=1000)
    keys: _Claves


class Baja(BaseModel):
    model_config = ConfigDict(extra="ignore")
    endpoint: str = Field(min_length=12, max_length=1000)


def _clave_publica(request: Request) -> str | None:
    from .push import ClavesVapid

    config = getattr(request.app.state, "configuracion", None)
    claves = ClavesVapid.desde_entorno(getattr(config, "vapid_private_key", None), getattr(config, "vapid_subject", None))
    return claves.publica if claves else None


@router.get("")
def mis_avisos(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Avisos) as (a, actor, empresa):
        return a.mis_avisos(actor, empresa)


@router.post("/{aviso_id}/leido")
def marcar_leido(aviso_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Avisos) as (a, actor, empresa):
        return a.marcar_leido(actor, empresa, aviso_id)


@router.get("/push/clave")
def clave_push(request: Request, sesion=Depends(comun.requerir_sesion)) -> dict:
    """Clave pública VAPID para que el teléfono se suscriba. 404 si las notificaciones al teléfono están apagadas."""
    publica = _clave_publica(request)
    if not publica:
        raise HTTPException(status_code=404, detail="notificaciones_al_telefono_apagadas")
    return {"clave_publica": publica}


@router.post("/push/suscripcion")
def suscribir(datos: Suscripcion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Avisos) as (a, actor, empresa):
        try:
            return a.suscribir_push(actor, empresa, datos.endpoint, datos.keys.p256dh, datos.keys.auth)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))


@router.post("/push/baja")
def desuscribir(datos: Baja, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Avisos) as (a, actor, empresa):
        return a.desuscribir_push(actor, empresa, datos.endpoint)
