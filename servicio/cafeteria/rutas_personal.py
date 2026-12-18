"""API de turnos y remuneraciones estimadas SIMULADAS (RF-045, SDD-16), prefijo `/cafeteria/personal`.

Los turnos son por sucursal. Las remuneraciones son de la sociedad y solo las ve gerencia: caja y el resto no tienen acceso.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .personal_simulado import PersonalSimulado
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/personal")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Turno(_Estricto):
    persona_ref: str = Field(min_length=3, max_length=12)
    turno: str = Field(pattern="^(manana|tarde|noche|partido)$")
    inicio: datetime | None = None


class Persona(_Estricto):
    persona_ref: str = Field(min_length=3, max_length=12)
    bruto_clp: StrictInt = Field(ge=1, le=100_000_000)


class Calculo(_Estricto):
    personas: list[Persona] = Field(min_length=1, max_length=200)


class Planilla(_Estricto):
    modo: str = Field(default="simulado", pattern="^(simulado|real)$")


@router.post("/{sucursal_id}/turnos")
def registrar_turno(sucursal_id: str, datos: Turno, idempotency_key: str | None = Header(default=None),
                    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, PersonalSimulado) as (a, actor, empresa):
        return a.registrar_turno(actor, empresa, sucursal_id, datos.persona_ref, datos.turno, inicio=datos.inicio, clave=clave)


@router.get("/{sucursal_id}/turnos")
def turnos(sucursal_id: str, persona_ref: str | None = Query(default=None, max_length=12), sesion=Depends(comun.requerir_sesion),
           conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, PersonalSimulado) as (a, actor, empresa):
        return {"turnos": a.turnos(actor, empresa, sucursal_id, persona_ref)}


@router.post("/remuneraciones/{periodo}")
def calcular(periodo: str, datos: Calculo, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, PersonalSimulado) as (a, actor, empresa):
        return a.calcular(actor, empresa, periodo, [p.model_dump() for p in datos.personas], clave=clave)


@router.get("/remuneraciones/{periodo}")
def ver(periodo: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, PersonalSimulado) as (a, actor, empresa):
        return a.ver(actor, empresa, periodo)


@router.post("/remuneraciones/{periodo}/planilla")
def planilla(periodo: str, datos: Planilla, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, PersonalSimulado) as (a, actor, empresa):
        return a.exportar_planilla(actor, empresa, periodo, modo=datos.modo)
