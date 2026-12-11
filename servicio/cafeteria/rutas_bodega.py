"""API del registro de bodega (ADR-0012), prefijo `/cafeteria/bodega`."""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..rutas import comun
from .bodega import Bodega
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/bodega")
TOPE = Decimal(100_000_000)


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Salida(_Estricto):
    insumo_id: str = Field(min_length=1, max_length=80)
    cantidad: Decimal = Field(gt=0, le=TOPE)
    en_envases: StrictBool = False
    nota: str | None = Field(default=None, max_length=300)


class Conteo(_Estricto):
    insumo_id: str = Field(min_length=1, max_length=80)
    hay: Decimal = Field(ge=0, le=TOPE)
    nota: str = Field(min_length=1, max_length=300)


class Guardado(_Estricto):
    guardado: StrictBool


@router.get("/{sucursal_id}")
def resumen(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Bodega) as (b, actor, empresa):
        return b.resumen(actor, empresa, sucursal_id)


@router.post("/{sucursal_id}/salidas")
def sacar(sucursal_id: str, datos: Salida, idempotency_key: str | None = Header(default=None),
          sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Bodega) as (b, actor, empresa):
        return b.sacar(actor, empresa, sucursal_id, datos.insumo_id, datos.cantidad, en_envases=datos.en_envases,
                       nota=datos.nota, clave=clave)


@router.post("/{sucursal_id}/conteos")
def contar(sucursal_id: str, datos: Conteo, idempotency_key: str | None = Header(default=None),
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Bodega) as (b, actor, empresa):
        return b.contar(actor, empresa, sucursal_id, datos.insumo_id, datos.hay, datos.nota, clave=clave)


@router.post("/insumos/{insumo_id}/guardado")
def configurar(insumo_id: str, datos: Guardado, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Bodega) as (b, actor, empresa):
        return b.configurar(actor, empresa, insumo_id, datos.guardado)
