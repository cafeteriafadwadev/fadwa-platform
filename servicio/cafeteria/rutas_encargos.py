"""API de encargos de compra versionados (RF-076, ADR-0021), prefijo `/cafeteria/encargos`."""
from __future__ import annotations

from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from .encargos import Encargos
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/encargos")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LineaRevisada(_Estricto):
    insumo_id: str = Field(min_length=1, max_length=80)
    cantidad: Decimal = Field(gt=0, le=Decimal(100_000_000))
    proveedor_id: str | None = Field(default=None, max_length=80)  # vacío: la compra el encargado de compras


class Revision(_Estricto):
    lineas: list[LineaRevisada] = Field(min_length=1, max_length=200)
    motivo: str = Field(min_length=1, max_length=300)
    version_esperada: int = Field(ge=1)


@router.get("/{sucursal_id}")
def encargos(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion, Encargos) as (a, actor, empresa):
        return a.encargos(actor, empresa, sucursal_id)


@router.post("/{tipo}/{encargo_id}/revision")
def revisar(tipo: Literal["orden", "pedido"], encargo_id: str, datos: Revision, idempotency_key: str | None = Header(default=None),
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Encargos) as (a, actor, empresa):
        lineas = [{**l.model_dump(), "cantidad": str(l.cantidad)} for l in datos.lineas]
        return a.revisar(actor, empresa, tipo, encargo_id, lineas, datos.motivo, version_esperada=datos.version_esperada, clave=clave)
