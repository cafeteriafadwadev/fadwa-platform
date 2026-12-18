"""API de conciliación Getnet (RF-041, SDD-02, SDD-11), prefijo `/cafeteria/conciliacion-getnet`. SIMULADA hasta VT-03.

El modo `real` queda bloqueado mientras `GETNET_REAL_HABILITADO` no sea `1` (cuando haya muestras y evidencia de VT-03).
"""
from __future__ import annotations

import os
from datetime import date

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .conciliacion_getnet import ConciliacionGetnet
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/conciliacion-getnet")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Linea(_Estricto):
    referencia: str = Field(min_length=1, max_length=80)
    tipo: str = Field(default="venta", pattern="^(venta|reversa)$")
    monto_clp: StrictInt = Field(ge=1, le=2_000_000_000)
    comision_clp: StrictInt = Field(default=0, ge=0, le=2_000_000_000)
    estado: str = Field(default="aprobada", pattern="^(aprobada|incierta)$")


class Lote(_Estricto):
    fecha_liquidacion: str = Field(min_length=10, max_length=10)
    lineas: list[Linea] = Field(min_length=1, max_length=2000)
    origen: str = Field(default="simulado", pattern="^(simulado|real)$")


class Decision(_Estricto):
    tipo: str = Field(pattern="^(venta|reversa)$")
    decision: str = Field(pattern="^(aceptar_diferencia|rechazar)$")
    motivo: str = Field(min_length=1, max_length=300)


def _real_habilitado() -> bool:
    return os.environ.get("GETNET_REAL_HABILITADO") == "1"


@router.post("/{sucursal_id}/lotes")
def importar(sucursal_id: str, datos: Lote, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, ConciliacionGetnet) as (a, actor, empresa):
        payload = {"fecha_liquidacion": datos.fecha_liquidacion, "lineas": [l.model_dump() for l in datos.lineas]}
        return a.importar(actor, empresa, sucursal_id, payload, origen=datos.origen, real_habilitado=_real_habilitado(), clave=clave)


@router.get("/{sucursal_id}")
def estado(sucursal_id: str, todas: bool = Query(default=False), sesion=Depends(comun.requerir_sesion),
           conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ConciliacionGetnet) as (a, actor, empresa):
        return a.estado(actor, empresa, sucursal_id, solo_pendientes=not todas)


@router.get("/{sucursal_id}/pagos-sin-liquidar")
def pagos_sin_liquidar(sucursal_id: str, desde: date = Query(), hasta: date = Query(), sesion=Depends(comun.requerir_sesion),
                       conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ConciliacionGetnet) as (a, actor, empresa):
        return {"pagos": a.pagos_sin_liquidar(actor, empresa, sucursal_id, desde, hasta)}


@router.get("/turnos/{turno_id}/subtotal")
def subtotal_turno(turno_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ConciliacionGetnet) as (a, actor, empresa):
        return a.subtotal_turno(actor, empresa, turno_id)


@router.post("/transacciones/{referencia}/decision")
def decidir(referencia: str, datos: Decision, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ConciliacionGetnet) as (a, actor, empresa):
        return a.decidir(actor, empresa, referencia, datos.tipo, datos.decision, datos.motivo)


@router.post("/transacciones/{referencia}/confirmar-pago")
def confirmar_pago(referencia: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ConciliacionGetnet) as (a, actor, empresa):
        return a.confirmar_pago_pendiente(actor, empresa, referencia)
