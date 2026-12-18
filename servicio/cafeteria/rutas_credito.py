"""API de facturación mensual y cobranza del crédito empresarial, SIMULADA (RF-014, RF-043, SDD-04), prefijo `/cafeteria/credito`.

La emisión real queda bloqueada (VT-02): toda factura y documento es simulado y sin validez tributaria.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .credito import Credito
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/credito")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Facturar(_Estricto):
    periodo: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    guias: list[str] | None = Field(default=None, min_length=1, max_length=500)
    plazo_dias: StrictInt = Field(default=30, ge=0, le=120)
    folio: str | None = Field(default=None, min_length=3, max_length=40)
    modo: str = Field(default="simulado", pattern="^(simulado|real)$")


class Abono(_Estricto):
    monto_clp: StrictInt = Field(ge=1, le=10_000_000_000)
    medio: str = Field(pattern="^(transferencia|cheque|efectivo|otro)$")
    referencia: str = Field(min_length=3, max_length=60)


class Anulacion(_Estricto):
    motivo: str = Field(min_length=1, max_length=300)


def _real_aprobado() -> bool:
    return os.environ.get("EMISION_CREDITO_REAL_APROBADA") == "1"


@router.get("/{sucursal_id}/clientes/{cliente_id}/guias-elegibles")
def guias_elegibles(sucursal_id: str, cliente_id: str, periodo: str = Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$"),
                    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.guias_elegibles(actor, empresa, sucursal_id, cliente_id, periodo)


@router.get("/{sucursal_id}/clientes/{cliente_id}/cuenta-corriente")
def cuenta_corriente(sucursal_id: str, cliente_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.cuenta_corriente(actor, empresa, sucursal_id, cliente_id)


@router.post("/{sucursal_id}/clientes/{cliente_id}/facturas")
def facturar(sucursal_id: str, cliente_id: str, datos: Facturar, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.facturar(actor, empresa, sucursal_id, cliente_id, datos.periodo, guias=datos.guias, plazo_dias=datos.plazo_dias,
                          folio=datos.folio, modo=datos.modo, real_habilitado=_real_aprobado(), clave=clave)


@router.post("/facturas/{factura_id}/abonos")
def abonar(factura_id: str, datos: Abono, idempotency_key: str | None = Header(default=None),
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.registrar_abono(actor, empresa, factura_id, datos.monto_clp, datos.medio, datos.referencia, clave=clave)


@router.post("/facturas/{factura_id}/anulacion")
def anular(factura_id: str, datos: Anulacion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.anular_factura(actor, empresa, factura_id, datos.motivo)


@router.get("/facturas/{factura_id}/documento")
def documento_factura(factura_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.documento_factura(actor, empresa, factura_id)


@router.get("/guias/{guia_id}/documento")
def documento_guia(guia_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Credito) as (a, actor, empresa):
        return a.documento_guia(actor, empresa, guia_id)
