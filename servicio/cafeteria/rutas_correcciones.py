"""API de correcciones de supervisor (RF-071, ADR-0016), prefijo `/cafeteria/correcciones`."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from . import lotes
from .correcciones import Correcciones
from .rutas import _nucleo
from .rutas_abastecimiento import _dia
from .rutas_inventario import _num, _planilla

router = APIRouter(prefix="/cafeteria/correcciones")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CorreccionCantidad(_Estricto):
    nueva: Decimal = Field(ge=0, le=Decimal(100_000_000))
    motivo: str = Field(min_length=1, max_length=300)


class CorreccionImporte(_Estricto):
    nuevo_clp: int = Field(ge=0, le=10_000_000_000)
    motivo: str = Field(min_length=1, max_length=300)


@router.get("/{sucursal_id}")
def por_corregir(sucursal_id: str, dias: int = Query(default=30, ge=1, le=180), sesion=Depends(comun.requerir_sesion),
                 conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Correcciones) as (a, actor, empresa):
        return a.por_corregir(actor, empresa, sucursal_id, dias=dias)


def _historial(a, actor, empresa, sucursal_id, desde, hasta):
    fin = _dia(hasta) if hasta else lotes.hoy()
    return a.historial(actor, empresa, sucursal_id, _dia(desde) if desde else fin - timedelta(days=30), fin)


@router.get("/{sucursal_id}/historial")
def historial(sucursal_id: str, desde: str | None = Query(default=None), hasta: str | None = Query(default=None),
              sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion, Correcciones) as (a, actor, empresa):
        return _historial(a, actor, empresa, sucursal_id, desde, hasta)


@router.post("/recepciones/{recepcion_id}/lineas/{linea}")
def corregir_recepcion(recepcion_id: str, linea: int, datos: CorreccionCantidad, idempotency_key: str | None = Header(default=None),
                       sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Correcciones) as (a, actor, empresa):
        return a.corregir_recepcion(actor, empresa, recepcion_id, linea, datos.nueva, datos.motivo, clave=clave)


@router.post("/facturas/{factura_id}")
def corregir_importe(factura_id: str, datos: CorreccionImporte, idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Correcciones) as (a, actor, empresa):
        return a.corregir_importe(actor, empresa, factura_id, datos.nuevo_clp, datos.motivo, clave=clave)


@router.get("/{sucursal_id}/historial.csv")
def planilla(sucursal_id: str, desde: str | None = Query(default=None), hasta: str | None = Query(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> Response:
    with _nucleo(sesion, conexion, Correcciones) as (a, actor, empresa):
        filas = _historial(a, actor, empresa, sucursal_id, desde, hasta)
    cuerpo = []
    for f in reversed(filas):
        hora = f["creado_en"].astimezone(lotes.ZONA)
        if f["tipo"] == "cantidad":
            que, ref = f"Cantidad recibida de {f['nombre']} ({f['unidad']} por envase según la recepción)", f["referencia"]
        else:
            que, ref = f"Importe reconocido de la factura {f['folio']} (documento ${f['documento_clp']})", f["referencia"]
        cuerpo.append([f["correccion_id"], hora.strftime("%d-%m-%Y"), hora.strftime("%H:%M"), que, f["proveedor"], ref,
                       _num(f["anterior"]), _num(f["nueva"]), _num(f["movimiento"]), f["motivo"], f["usuario"]])
    return _planilla("correcciones", ["N°", "Fecha", "Hora", "Qué se corrigió", "Proveedor", "Recepción o factura", "Antes",
                                      "Después", "Movimiento compensatorio", "Motivo", "Usuario"], cuerpo)
