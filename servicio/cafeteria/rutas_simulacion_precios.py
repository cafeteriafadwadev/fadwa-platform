"""API de simulación de precios (RF-081, SDD-14), prefijo `/cafeteria/simulacion-precios`.

Simular y decidir NO cambian la carta ni los precios (RF-010 es el flujo para eso). El benchmark es solo contexto.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .rutas import _nucleo
from .simulacion_precios import SimulacionPrecios

router = APIRouter(prefix="/cafeteria/simulacion-precios")
TOPE = 100_000_000


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Escenario(_Estricto):
    nombre: str | None = Field(default=None, max_length=60)
    precio_neto_clp: StrictInt = Field(ge=1, le=TOPE)
    unidades: StrictInt | None = Field(default=None, ge=0, le=TOPE)


class Simulacion(_Estricto):
    escenarios: list[Escenario] = Field(min_length=1, max_length=10)
    costo_variable_neto_clp: StrictInt | None = Field(default=None, ge=0, le=TOPE)
    elasticidad: Decimal | None = Field(default=None, ge=Decimal(-10), le=Decimal(0))
    benchmark_neto_clp: StrictInt | None = Field(default=None, ge=1, le=TOPE)
    vigencia_dias: StrictInt = Field(default=14, ge=1, le=90)


class Decision(_Estricto):
    decision: str = Field(pattern="^(aprobada|rechazada)$")
    motivo: str = Field(min_length=1, max_length=300)


@router.post("/{sucursal_id}/productos/{producto_id}")
def simular(sucursal_id: str, producto_id: str, datos: Simulacion, idempotency_key: str | None = Header(default=None),
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, SimulacionPrecios) as (a, actor, empresa):
        return a.simular(actor, empresa, sucursal_id, producto_id, [e.model_dump() for e in datos.escenarios],
                         costo_variable_neto_clp=datos.costo_variable_neto_clp, elasticidad=datos.elasticidad,
                         benchmark_neto_clp=datos.benchmark_neto_clp, vigencia_dias=datos.vigencia_dias, clave=clave)


@router.get("/{sucursal_id}/productos/{producto_id}")
def listar(sucursal_id: str, producto_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, SimulacionPrecios) as (a, actor, empresa):
        return {"simulaciones": a.listar(actor, empresa, sucursal_id, producto_id)}


@router.get("/{simulacion_id}")
def ver(simulacion_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, SimulacionPrecios) as (a, actor, empresa):
        return a.ver(actor, empresa, simulacion_id)


@router.post("/{simulacion_id}/decision")
def decidir(simulacion_id: str, datos: Decision, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, SimulacionPrecios) as (a, actor, empresa):
        return a.decidir(actor, empresa, simulacion_id, datos.decision, datos.motivo)
