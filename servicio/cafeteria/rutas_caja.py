"""API de caja y custodia (Incremento 3, RF-040), prefijo `/cafeteria/caja`.

Mismas reglas que el resto de `/cafeteria`: la empresa sale de la sesión, el ámbito
de las membresías decide qué se ve y qué se hace, y las altas exigen
`Idempotency-Key`. Los cuerpos se validan con esquemas: un monto que no es un
entero en pesos, una denominación inexistente o un campo de más responden 422,
nunca 500. Repetir un cierre responde 409 (o la respuesta original con la misma clave).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .caja import Caja, DatoInvalido
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/caja")

MAXIMO_CLP = 1_000_000_000


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AperturaTurno(_Estricto):
    fondo_inicial_clp: StrictInt = Field(ge=0, le=MAXIMO_CLP)
    nota: str | None = Field(default=None, max_length=500)
    caja: str = Field(default="principal", min_length=1, max_length=40)


class MovimientoCaja(_Estricto):
    tipo: Literal["ingreso", "egreso", "retiro"]
    monto_clp: StrictInt = Field(gt=0, le=MAXIMO_CLP)
    motivo: str = Field(min_length=3, max_length=500)
    respaldo: str | None = Field(default=None, max_length=120)
    custodio_receptor: str | None = Field(default=None, max_length=120)


class Declarado(_Estricto):
    tarjeta: StrictInt | None = Field(default=None, ge=0, le=MAXIMO_CLP)
    transferencia: StrictInt | None = Field(default=None, ge=0, le=MAXIMO_CLP)


class RetiroCierre(_Estricto):
    monto_clp: StrictInt = Field(default=0, ge=0, le=MAXIMO_CLP)
    custodio_receptor: str | None = Field(default=None, max_length=120)
    respaldo: str | None = Field(default=None, max_length=120)


class CierreTurno(_Estricto):
    arqueo: dict[str, StrictInt] = Field(min_length=1)
    declarado: Declarado = Field(default_factory=Declarado)
    justificacion: str | None = Field(default=None, max_length=1000)
    retiro_al_cierre: RetiroCierre | None = None



class CierreDia(_Estricto):
    fecha: date
    observacion: str | None = Field(default=None, max_length=1000)


class ReaperturaDia(_Estricto):
    fecha: date
    motivo: str = Field(min_length=10, max_length=1000)


@contextmanager
def _caja(sesion, conexion):
    try:
        with _nucleo(sesion, conexion, Caja) as contexto:
            yield contexto
    except DatoInvalido as error:
        raise HTTPException(status_code=422, detail=str(error))


def _dia(texto: str | None, por_defecto: date | None = None) -> date:
    if not texto:
        if por_defecto is None:
            raise HTTPException(status_code=422, detail="falta la fecha (AAAA-MM-DD)")
        return por_defecto
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise HTTPException(status_code=422, detail="fecha inválida (use AAAA-MM-DD)")


# ---------------------------------------------------------------- consultas
@router.get("/{sucursal_id}/estado")
def estado(sucursal_id: str, caja: str = Query(default="principal", max_length=40),
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.estado(actor, empresa, sucursal_id, caja)


@router.get("/{sucursal_id}/turnos")
def turnos(sucursal_id: str, desde: str | None = None, hasta: str | None = None,
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    from .lotes import hoy

    fin = _dia(hasta, hoy())
    inicio = _dia(desde, fin)
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.turnos(actor, empresa, sucursal_id, inicio, fin)


@router.get("/{sucursal_id}/dia")
def resumen_dia(sucursal_id: str, fecha: str | None = None,
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    from .lotes import hoy

    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.resumen_dia(actor, empresa, sucursal_id, _dia(fecha, hoy()))


@router.get("/turnos/{turno_id}")
def detalle_turno(turno_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.detalle_turno(actor, empresa, turno_id)


# ---------------------------------------------------------------- comandos
@router.post("/{sucursal_id}/turnos")
def abrir_turno(sucursal_id: str, datos: AperturaTurno, idempotency_key: str | None = Header(default=None),
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.abrir_turno(actor, empresa, sucursal_id, datos.fondo_inicial_clp, nota=datos.nota, caja=datos.caja, clave=clave)


@router.post("/turnos/{turno_id}/movimientos")
def registrar_movimiento(turno_id: str, datos: MovimientoCaja, idempotency_key: str | None = Header(default=None),
                         sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.registrar_movimiento(actor, empresa, turno_id, datos.tipo, datos.monto_clp, datos.motivo,
                                      respaldo=datos.respaldo, custodio_receptor=datos.custodio_receptor, clave=clave)


@router.post("/turnos/{turno_id}/cierre")
def cerrar_turno(turno_id: str, datos: CierreTurno, idempotency_key: str | None = Header(default=None),
                 sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    declarado = {k: v for k, v in datos.declarado.model_dump().items() if v is not None}
    retiro = datos.retiro_al_cierre.model_dump() if datos.retiro_al_cierre else None
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.cerrar_turno(actor, empresa, turno_id, datos.arqueo, declarado=declarado,
                              justificacion=datos.justificacion, retiro_al_cierre=retiro, clave=clave)


@router.post("/{sucursal_id}/dia/cierre")
def cerrar_dia(sucursal_id: str, datos: CierreDia, idempotency_key: str | None = Header(default=None),
               sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.cerrar_dia(actor, empresa, sucursal_id, datos.fecha, observacion=datos.observacion, clave=clave)


@router.post("/{sucursal_id}/dia/reapertura")
def reabrir_dia(sucursal_id: str, datos: ReaperturaDia, idempotency_key: str | None = Header(default=None),
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _caja(sesion, conexion) as (c, actor, empresa):
        return c.reabrir_dia(actor, empresa, sucursal_id, datos.fecha, datos.motivo, clave=clave)
