"""API de promociones y merma (RF-082, SDD-14), prefijo `/cafeteria/promociones`.

Proponer, decidir (otra persona), activar y cerrar no modifican la carta ni los precios.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..rutas import comun
from .promociones import Promociones
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/promociones")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Politica(_Estricto):
    margen_minimo_pct: Decimal = Field(ge=0, lt=100)
    ventana_dias: StrictInt = Field(ge=1, le=60)


class Item(_Estricto):
    producto_id: str = Field(min_length=1, max_length=80)
    cantidad: StrictInt = Field(ge=1, le=20)


class Propuesta(_Estricto):
    items: list[Item] = Field(min_length=1, max_length=5)
    descuento_pct: Decimal = Field(gt=0, lt=100)
    demanda_base_diaria: Decimal = Field(default=Decimal(0), ge=0, le=100_000)
    incremento_demanda_pct: Decimal = Field(default=Decimal(0), ge=0, le=1000)
    capacidad_diaria: StrictInt | None = Field(default=None, ge=1, le=100_000)


class Decision(_Estricto):
    aprobar: StrictBool
    motivo: str | None = Field(default=None, max_length=300)


class Cierre(_Estricto):
    motivo: str = Field(min_length=1, max_length=300)


@router.post("/politica")
def fijar_politica(datos: Politica, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return a.fijar_politica(actor, empresa, datos.margen_minimo_pct, datos.ventana_dias)


@router.get("/sucursales/{sucursal_id}/candidatos")
def candidatos(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return {"candidatos": a.candidatos(actor, empresa, sucursal_id)}


@router.get("/sucursales/{sucursal_id}")
def listar(sucursal_id: str, estado: str | None = Query(default=None, pattern="^(propuesta|bloqueada|aprobada|rechazada|activa|cerrada)$"),
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return {"promociones": a.listar(actor, empresa, sucursal_id, estado)}


@router.post("/sucursales/{sucursal_id}/propuestas")
def proponer(sucursal_id: str, datos: Propuesta, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return a.proponer(actor, empresa, sucursal_id, [i.model_dump() for i in datos.items], datos.descuento_pct,
                          demanda_base_diaria=datos.demanda_base_diaria, incremento_demanda_pct=datos.incremento_demanda_pct,
                          capacidad_diaria=datos.capacidad_diaria, clave=clave)


@router.get("/{promocion_id}")
def ver(promocion_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return a.ver(actor, empresa, promocion_id)


@router.post("/{promocion_id}/decision")
def decidir(promocion_id: str, datos: Decision, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return a.decidir(actor, empresa, promocion_id, datos.aprobar, datos.motivo)


@router.post("/{promocion_id}/activacion")
def activar(promocion_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return a.activar(actor, empresa, promocion_id)


@router.post("/{promocion_id}/cierre")
def cerrar(promocion_id: str, datos: Cierre, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Promociones) as (a, actor, empresa):
        return a.cerrar(actor, empresa, promocion_id, datos.motivo)
