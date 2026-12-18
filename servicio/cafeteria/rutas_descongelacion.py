"""API de caducidad y descongelación (RF-071, SDD-08), prefijo `/cafeteria/descongelacion`.

Sin protocolo sanitario aprobado (`PROTOCOLO_DESCONGELACION_APROBADO=1`, VT-07) solo se acepta el modo `simulado`.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .descongelacion import Descongelacion
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/descongelacion")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condicion(_Estricto):
    condicion: str = Field(pattern="^(ambiente|refrigerado|congelado)$")


class Descongelar(_Estricto):
    porciones: StrictInt = Field(ge=1, le=10_000)
    plazo_horas: StrictInt = Field(ge=1, le=24 * 30)
    modo: str = Field(default="simulado", pattern="^(simulado|real)$")


class Cierre(_Estricto):
    estado: str = Field(pattern="^(usada|descartada)$")
    motivo: str | None = Field(default=None, max_length=300)


def _protocolo_aprobado() -> bool:
    return os.environ.get("PROTOCOLO_DESCONGELACION_APROBADO") == "1"


@router.get("/{sucursal_id}/insumos/{insumo_id}")
def estado(sucursal_id: str, insumo_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Descongelacion) as (a, actor, empresa):
        return {"lotes": a.estado(actor, empresa, sucursal_id, insumo_id)}


@router.get("/{sucursal_id}/insumos/{insumo_id}/propuesta")
def propuesta(sucursal_id: str, insumo_id: str, demanda: int = Query(ge=0, le=100_000), sesion=Depends(comun.requerir_sesion),
              conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Descongelacion) as (a, actor, empresa):
        return a.proponer(actor, empresa, sucursal_id, insumo_id, demanda)


@router.post("/lotes/{lote_id}/condicion")
def definir_condicion(lote_id: str, datos: Condicion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Descongelacion) as (a, actor, empresa):
        return a.definir_condicion(actor, empresa, lote_id, datos.condicion)


@router.post("/{sucursal_id}/lotes/{lote_id}")
def descongelar(sucursal_id: str, lote_id: str, datos: Descongelar, idempotency_key: str | None = Header(default=None),
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Descongelacion) as (a, actor, empresa):
        return a.descongelar(actor, empresa, sucursal_id, lote_id, datos.porciones, datos.plazo_horas, modo=datos.modo,
                             protocolo_aprobado=_protocolo_aprobado(), clave=clave)


@router.post("/{descongelacion_id}/cierre")
def cerrar(descongelacion_id: str, datos: Cierre, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Descongelacion) as (a, actor, empresa):
        return a.cerrar(actor, empresa, descongelacion_id, datos.estado, datos.motivo)
