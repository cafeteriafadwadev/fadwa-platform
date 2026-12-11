"""API de cuentas por pagar y pagos a proveedores (RF-034, ADR-0013), prefijo `/cafeteria/pagos-proveedores`."""
from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .caja import DatoInvalido
from .pagos_proveedores import CuentasPorPagar
from .rutas import _nucleo
from .rutas_abastecimiento import BOM, FIN_LINEA, _celda

router = APIRouter(prefix="/cafeteria/pagos-proveedores")
MAXIMO_CLP = 1_000_000_000
COLUMNAS = (("fecha", "Fecha"), ("rut", "RUT"), ("proveedor", "Proveedor"), ("tipo", "Documento"), ("documento", "Folio o comprobante"),
            ("vence", "Vence"), ("cargo_clp", "Cargo"), ("abono_clp", "Abono"), ("observacion", "Observación"))


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Aplicacion(_Estricto):
    factura_id: str = Field(min_length=1, max_length=80)
    monto_clp: StrictInt = Field(gt=0, le=MAXIMO_CLP)


class Pago(_Estricto):
    proveedor_id: str = Field(min_length=1, max_length=80)
    fecha: date
    medio: Literal["transferencia", "cheque", "efectivo", "tarjeta"]
    comprobante: str = Field(min_length=3, max_length=80)
    monto_clp: StrictInt = Field(gt=0, le=MAXIMO_CLP)
    aplicaciones: list[Aplicacion] = Field(default_factory=list, max_length=100)
    nota: str | None = Field(default=None, max_length=500)


class Aplicaciones(_Estricto):
    aplicaciones: list[Aplicacion] = Field(min_length=1, max_length=100)


class Anulacion(_Estricto):
    motivo: str = Field(min_length=10, max_length=500)


class DatosFactura(_Estricto):
    fecha_vencimiento: date | None = None
    monto_total_clp: StrictInt | None = Field(default=None, gt=0, le=MAXIMO_CLP)


@contextmanager
def _pagos(sesion, conexion):
    try:
        with _nucleo(sesion, conexion, CuentasPorPagar) as contexto:
            yield contexto
    except DatoInvalido as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.get("")
def resumen(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _pagos(sesion, conexion) as (p, actor, empresa):
        return p.resumen(actor, empresa)


@router.get("/movimientos.csv")
def movimientos_csv(desde: date = Query(...), hasta: date = Query(...), sesion=Depends(comun.requerir_sesion),
                    conexion=Depends(comun.conexion)) -> Response:
    """Planilla para contabilidad: punto y coma, UTF-8 con BOM (Excel en Chile)."""
    with _pagos(sesion, conexion) as (p, actor, empresa):
        filas = p.movimientos(actor, empresa, desde, hasta)
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator=FIN_LINEA)
    w.writerow([t for _, t in COLUMNAS])
    for f in filas:
        w.writerow([_celda(f[k]) for k, _ in COLUMNAS])
    return Response(content=BOM + salida.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="proveedores_{desde}_{hasta}.csv"'})


@router.post("")
def registrar_pago(datos: Pago, idempotency_key: str | None = Header(default=None), sesion=Depends(comun.requerir_sesion),
                   conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _pagos(sesion, conexion) as (p, actor, empresa):
        return p.registrar_pago(actor, empresa, datos.proveedor_id, fecha=datos.fecha, medio=datos.medio,
                                comprobante=datos.comprobante, monto_clp=datos.monto_clp,
                                aplicaciones=[a.model_dump() for a in datos.aplicaciones], nota=datos.nota, clave=clave)


@router.post("/{pago_id}/aplicaciones")
def aplicar_anticipo(pago_id: str, datos: Aplicaciones, idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _pagos(sesion, conexion) as (p, actor, empresa):
        return p.aplicar_anticipo(actor, empresa, pago_id, [a.model_dump() for a in datos.aplicaciones], clave=clave)


@router.post("/{pago_id}/anulacion")
def anular_pago(pago_id: str, datos: Anulacion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _pagos(sesion, conexion) as (p, actor, empresa):
        return p.anular_pago(actor, empresa, pago_id, datos.motivo)


@router.post("/facturas/{factura_id}/datos")
def completar_factura(factura_id: str, datos: DatosFactura, sesion=Depends(comun.requerir_sesion),
                      conexion=Depends(comun.conexion)) -> dict:
    with _pagos(sesion, conexion) as (p, actor, empresa):
        return p.completar_factura(actor, empresa, factura_id, fecha_vencimiento=datos.fecha_vencimiento,
                                   monto_total_clp=datos.monto_total_clp)
