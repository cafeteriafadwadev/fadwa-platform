"""API de custodia del efectivo y depósitos (Incremento 3, RF-078 / D-12, SDD-11), prefijo `/cafeteria/custodia`.

La empresa sale de la sesión y el ámbito de las membresías decide qué se ve. Las altas exigen
`Idempotency-Key` y los cuerpos se validan con esquemas estrictos (dato malo = 422).
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from ..rutas import comun
from .caja import DatoInvalido
from .custodia import Custodia
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/custodia")

MAXIMO_CLP = 1_000_000_000


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Recepcion(_Estricto):
    monto_recibido_clp: StrictInt = Field(ge=0, le=MAXIMO_CLP)
    nota: str | None = Field(default=None, max_length=500)


class Aplicacion(_Estricto):
    movimiento_id: str = Field(min_length=1, max_length=80)
    monto_clp: StrictInt = Field(gt=0, le=MAXIMO_CLP)


class Deposito(_Estricto):
    fecha: date
    banco: str = Field(min_length=2, max_length=80)
    comprobante: str = Field(min_length=3, max_length=80)
    aplicaciones: list[Aplicacion] = Field(min_length=1, max_length=100)
    nota: str | None = Field(default=None, max_length=500)


class ConciliacionDeposito(_Estricto):
    monto_banco_clp: StrictInt = Field(ge=0, le=MAXIMO_CLP)
    referencia_bancaria: str = Field(min_length=3, max_length=120)
    nota: str | None = Field(default=None, max_length=500)


@contextmanager
def _custodia(sesion, conexion):
    try:
        with _nucleo(sesion, conexion, Custodia) as contexto:
            yield contexto
    except DatoInvalido as error:
        raise HTTPException(status_code=422, detail=str(error))


@router.get("")
def custodia(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _custodia(sesion, conexion) as (c, actor, empresa):
        return c.custodia(actor, empresa)


@router.post("/retiros/{movimiento_id}/recepcion")
def recibir_retiro(movimiento_id: str, datos: Recepcion, idempotency_key: str | None = Header(default=None),
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _custodia(sesion, conexion) as (c, actor, empresa):
        return c.recibir_retiro(actor, empresa, movimiento_id, datos.monto_recibido_clp, nota=datos.nota, clave=clave)


@router.post("/depositos")
def registrar_deposito(datos: Deposito, idempotency_key: str | None = Header(default=None),
                       sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _custodia(sesion, conexion) as (c, actor, empresa):
        return c.registrar_deposito(actor, empresa, fecha=datos.fecha, banco=datos.banco, comprobante=datos.comprobante,
                                    aplicaciones=[a.model_dump() for a in datos.aplicaciones], nota=datos.nota, clave=clave)


@router.post("/depositos/{deposito_id}/conciliar")
def conciliar_deposito(deposito_id: str, datos: ConciliacionDeposito, idempotency_key: str | None = Header(default=None),
                       sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _custodia(sesion, conexion) as (c, actor, empresa):
        return c.conciliar_deposito(
            actor, empresa, deposito_id, monto_banco_clp=datos.monto_banco_clp,
            referencia_bancaria=datos.referencia_bancaria, nota=datos.nota, clave=clave,
        )
