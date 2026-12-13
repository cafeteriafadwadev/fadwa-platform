"""API de precios de mercado y cotizaciones (RF-075, ADR-0017), prefijo `/cafeteria/precios`."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from .precios import Precios
from .rutas import _nucleo
from .rutas_inventario import _num, _planilla

router = APIRouter(prefix="/cafeteria/precios")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Referencia(_Estricto):
    insumo_id: str = Field(min_length=1, max_length=80)
    comercio: str = Field(min_length=1, max_length=120)
    producto: str = Field(min_length=1, max_length=200)
    precio_clp: Decimal = Field(gt=0, le=Decimal(1_000_000_000))
    contenido: Decimal = Field(gt=0, le=Decimal(100_000_000))
    tipo_precio: str = Field(min_length=1, max_length=20)
    fecha_consulta: date
    incluye_iva: bool = True
    fuente: str | None = Field(default=None, max_length=300)


class Cotizacion(_Estricto):
    proveedor_id: str = Field(min_length=1, max_length=80)
    insumo_id: str = Field(min_length=1, max_length=80)
    precio_clp: Decimal = Field(gt=0, le=Decimal(1_000_000_000))
    contenido: Decimal = Field(gt=0, le=Decimal(100_000_000))
    fecha: date
    incluye_iva: bool = False
    vigente_hasta: date | None = None
    nota: str | None = Field(default=None, max_length=300)


@router.get("/{sucursal_id}")
def comparacion(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion, Precios) as (a, actor, empresa):
        return a.comparacion(actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/insumos/{insumo_id}")
def detalle(sucursal_id: str, insumo_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Precios) as (a, actor, empresa):
        return {"referencias": a.referencias(actor, empresa, sucursal_id, insumo_id),
                "cotizaciones": a.cotizaciones(actor, empresa, sucursal_id, insumo_id)}


@router.post("/{sucursal_id}/referencias")
def registrar_referencia(sucursal_id: str, datos: Referencia, idempotency_key: str | None = Header(default=None),
                         sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Precios) as (a, actor, empresa):
        d = datos.model_dump()
        insumo = d.pop("insumo_id")
        return a.registrar_referencia(actor, empresa, sucursal_id, insumo, clave=clave, **d)


@router.post("/{sucursal_id}/cotizaciones")
def registrar_cotizacion(sucursal_id: str, datos: Cotizacion, idempotency_key: str | None = Header(default=None),
                         sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Precios) as (a, actor, empresa):
        d = datos.model_dump()
        proveedor, insumo = d.pop("proveedor_id"), d.pop("insumo_id")
        return a.registrar_cotizacion(actor, empresa, sucursal_id, proveedor, insumo, clave=clave, **d)


@router.get("/{sucursal_id}/comparacion.csv")
def comparacion_csv(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> Response:
    with _nucleo(sesion, conexion, Precios) as (a, actor, empresa):
        filas = a.comparacion(actor, empresa, sucursal_id)
    filas_csv = []
    for f in filas:
        p, m = f["pagado"] or {}, f["mercado"] or {}
        if p or m:
            filas_csv.append([f["nombre"], f["unidad"], _num(p.get("neto_por_unidad")), p.get("proveedor") or "", p.get("fecha") or "",
                              _num(m.get("neto_por_unidad")), m.get("comercio") or "", m.get("producto") or "",
                              m.get("fecha_consulta") or "", _num(f["diferencia_por_unidad"]), _num(f["diferencia_pct"])])
    return _planilla("precios_mercado", ["Insumo", "Unidad", "Último pagado (sin IVA, por unidad)", "Proveedor", "Fecha de compra",
                                         "Mercado más bajo (sin IVA, por unidad)", "Comercio", "Producto", "Fecha de consulta",
                                         "Diferencia por unidad", "Diferencia %"], filas_csv)
