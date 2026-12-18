"""API de experimentación comercial (RF-083, SDD-14), prefijo `/cafeteria/experimentos`.

El plan exige todos sus campos (hipótesis, KPI, período, base, grupo comparable, exclusiones, mínimo de evidencia y presupuesto).
Nada de aquí escribe en el POS, la carta ni los precios.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..rutas import comun
from .experimentacion import Experimentacion
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/experimentos")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Plan(_Estricto):
    hipotesis: str = Field(min_length=10, max_length=600)
    kpi_primario: str = Field(pattern="^(ventas_netas_clp|unidades|cuentas|margen_clp)$")
    periodo_desde: date
    periodo_hasta: date
    base_desde: date
    base_hasta: date
    grupo_comparable: str = Field(min_length=5, max_length=300)
    exclusiones: list[str] = Field(min_length=1, max_length=20)
    minimo_dias_evidencia: StrictInt = Field(ge=1, le=366)
    presupuesto_clp: StrictInt = Field(ge=0, le=10_000_000_000)


class Exposicion(_Estricto):
    fecha: date
    descripcion: str = Field(min_length=5, max_length=300)
    expuestos: StrictInt = Field(ge=0, le=10_000_000)
    promocion_simultanea: StrictBool = False


class Decision(_Estricto):
    decision: str = Field(min_length=5, max_length=300)
    motivo: str = Field(min_length=10, max_length=300)


class Cancelacion(_Estricto):
    motivo: str = Field(min_length=10, max_length=300)


@router.get("/sucursales/{sucursal_id}")
def listar(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return {"experimentos": a.listar(actor, empresa, sucursal_id)}


@router.post("/sucursales/{sucursal_id}")
def planear(sucursal_id: str, datos: Plan, idempotency_key: str | None = Header(default=None),
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.planear(actor, empresa, sucursal_id, datos.model_dump(), clave=clave)


@router.post("/sucursales/{sucursal_id}/{experimento_id}/plan")
def nueva_version(sucursal_id: str, experimento_id: str, datos: Plan, idempotency_key: str | None = Header(default=None),
                  sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.planear(actor, empresa, sucursal_id, datos.model_dump(), experimento_id=experimento_id, clave=clave)


@router.get("/{experimento_id}")
def ver(experimento_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.ver(actor, empresa, experimento_id)


@router.post("/{experimento_id}/inicio")
def iniciar(experimento_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.iniciar(actor, empresa, experimento_id)


@router.post("/{experimento_id}/exposicion")
def exposicion(experimento_id: str, datos: Exposicion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.registrar_exposicion(actor, empresa, experimento_id, datos.fecha, datos.descripcion, datos.expuestos,
                                      promocion_simultanea=datos.promocion_simultanea)


@router.post("/{experimento_id}/decision")
def decision(experimento_id: str, datos: Decision, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.registrar_decision(actor, empresa, experimento_id, datos.decision, datos.motivo)


@router.post("/{experimento_id}/cancelacion")
def cancelar(experimento_id: str, datos: Cancelacion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.cancelar(actor, empresa, experimento_id, datos.motivo)


@router.post("/{experimento_id}/cierre")
def cerrar(experimento_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Experimentacion) as (a, actor, empresa):
        return a.cerrar(actor, empresa, experimento_id)
