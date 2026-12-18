"""API del documento de venta simulado (RF-042, SDD-02), prefijo `/cafeteria/documentos-venta`.

La emisión tributaria real está bloqueada hasta VT-01: `EMISION_DTE_REAL_APROBADA=1` solo registra que existe evidencia; aun así
no hay emisor real conectado. Todo documento es simulado y no válido tributariamente.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from .documentos_venta import DocumentosVenta
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/documentos-venta")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Emision(_Estricto):
    modo: str = Field(default="simulado", pattern="^(simulado|real)$")
    resultado_emisor: str = Field(default="emitido", pattern="^(emitido|incierto)$")


class Conciliacion(_Estricto):
    resultado: str = Field(pattern="^(emitido|rechazado)$")


def _evidencia_vt01() -> bool:
    return os.environ.get("EMISION_DTE_REAL_APROBADA") == "1"


@router.post("/pagos/{pago_id}")
def emitir(pago_id: str, datos: Emision | None = None, idempotency_key: str | None = Header(default=None),
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    datos = datos or Emision()
    with _nucleo(sesion, conexion, DocumentosVenta) as (a, actor, empresa):
        return a.emitir(actor, empresa, pago_id, modo=datos.modo, resultado_emisor=datos.resultado_emisor,
                        protocolo_aprobado=_evidencia_vt01(), clave=idempotency_key)


@router.post("/{documento_id}/conciliacion")
def conciliar(documento_id: str, datos: Conciliacion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, DocumentosVenta) as (a, actor, empresa):
        return a.conciliar(actor, empresa, documento_id, datos.resultado)


@router.get("/cuentas/{cuenta_id}")
def de_cuenta(cuenta_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, DocumentosVenta) as (a, actor, empresa):
        return a.de_cuenta(actor, empresa, cuenta_id)
