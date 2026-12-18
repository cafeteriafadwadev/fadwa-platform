"""API de exportación contable SIMULADA a Nubox (RF-044, SDD-16), prefijo `/cafeteria/contabilidad`.

Todo es de la sociedad completa (ámbito de empresa). Sin la definición de Nubox (VT-04) solo existe el modo `simulado`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from .contabilidad_simulada import ContabilidadSimulada
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/contabilidad")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Exportar(_Estricto):
    modo: str = Field(default="simulado", pattern="^(simulado|real)$")


class Envio(_Estricto):
    rechazar: list[str] = Field(default_factory=list, max_length=500)
    modo: str = Field(default="simulado", pattern="^(simulado|real)$")


class Reverso(_Estricto):
    motivo: str = Field(min_length=1, max_length=300)


@router.get("/exportaciones")
def listar(periodo: str | None = Query(default=None, max_length=7), sesion=Depends(comun.requerir_sesion),
           conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ContabilidadSimulada) as (a, actor, empresa):
        return {"exportaciones": a.listar(actor, empresa, periodo)}


@router.get("/exportaciones/{lote_id}")
def manifiesto(lote_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ContabilidadSimulada) as (a, actor, empresa):
        return a.manifiesto(actor, empresa, lote_id)


@router.post("/periodos/{periodo}/exportaciones")
def exportar(periodo: str, datos: Exportar, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, ContabilidadSimulada) as (a, actor, empresa):
        return a.exportar(actor, empresa, periodo, modo=datos.modo, clave=clave)


@router.post("/exportaciones/{lote_id}/envio")
def enviar(lote_id: str, datos: Envio, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ContabilidadSimulada) as (a, actor, empresa):
        return a.enviar(actor, empresa, lote_id, rechazar=datos.rechazar, modo=datos.modo)


@router.post("/exportaciones/{lote_id}/reverso")
def revertir(lote_id: str, datos: Reverso, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ContabilidadSimulada) as (a, actor, empresa):
        return a.revertir(actor, empresa, lote_id, datos.motivo)
