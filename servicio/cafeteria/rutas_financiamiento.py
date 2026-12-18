"""API de financiamiento empresarial (RF-005, SDD-18), prefijo `/cafeteria/financiamiento`.

Simulación interna: ninguna ruta envía solicitudes ni contrata. Ver y gestionar: finanzas y gerencia; decidir: solo gerencia.
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .financiamiento import TOPE_CLP, Financiamiento
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/financiamiento")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Necesidad(_Estricto):
    titulo: str = Field(min_length=1, max_length=120)
    monto_necesario_clp: StrictInt = Field(ge=1, le=TOPE_CLP)
    motivo: str = Field(min_length=1, max_length=300)


class Oferta(_Estricto):
    entidad: str = Field(min_length=1, max_length=80)
    monto_clp: StrictInt = Field(ge=1, le=TOPE_CLP)
    plazo_meses: StrictInt = Field(ge=1, le=600)
    tasa_anual_bps: StrictInt = Field(ge=0, le=20_000)
    vigente_hasta: date
    referencia: str | None = Field(default=None, max_length=80)


class Decision(_Estricto):
    decision: str = Field(pattern="^(aceptar|rechazar)$")
    oferta_id: str | None = Field(default=None, max_length=80)
    motivo: str = Field(min_length=1, max_length=300)
    referencia_contable: str | None = Field(default=None, max_length=80)


@router.get("")
def listar(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return {"financiamientos": a.listar(actor, empresa)}


@router.post("")
def crear(datos: Necesidad, idempotency_key: str | None = Header(default=None), sesion=Depends(comun.requerir_sesion),
          conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return a.crear(actor, empresa, datos.titulo, datos.monto_necesario_clp, datos.motivo, clave=clave)


@router.get("/vencimientos")
def vencimientos(dias: int = Query(default=60, ge=1, le=3650), sesion=Depends(comun.requerir_sesion),
                 conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return {"vencimientos": a.vencimientos(actor, empresa, dias)}


@router.get("/{financiamiento_id}")
def expediente(financiamiento_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return a.expediente(actor, empresa, financiamiento_id)


@router.get("/{financiamiento_id}/comparacion")
def comparar(financiamiento_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return a.comparar(actor, empresa, financiamiento_id)


@router.post("/{financiamiento_id}/ofertas")
def registrar_oferta(financiamiento_id: str, datos: Oferta, idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return a.registrar_oferta(actor, empresa, financiamiento_id, datos.entidad, datos.monto_clp, datos.plazo_meses,
                                  datos.tasa_anual_bps, datos.vigente_hasta, referencia=datos.referencia, clave=clave)


@router.post("/{financiamiento_id}/decision")
def decidir(financiamiento_id: str, datos: Decision, idempotency_key: str | None = Header(default=None),
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Financiamiento) as (a, actor, empresa):
        return a.decidir(actor, empresa, financiamiento_id, datos.decision, datos.motivo, oferta_id=datos.oferta_id,
                         referencia_contable=datos.referencia_contable, clave=clave)
