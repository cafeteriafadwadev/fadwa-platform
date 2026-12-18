"""API de memoria y aprendizaje comercial (RF-084, SDD-14), prefijo `/cafeteria/memoria`.

Las experiencias son de solo inserción; las versiones de modelo o regla se evalúan offline y se promueven solo con aprobación humana.
"""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..rutas import comun
from .memoria import Memoria
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/memoria")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Experiencia(_Estricto):
    tipo: str = Field(pattern="^(campana|experimento|regla|otro)$")
    referencia: str = Field(min_length=1, max_length=200)
    hipotesis: str = Field(min_length=1, max_length=2000)
    decision_humana: str = Field(min_length=1, max_length=2000)
    resultado: str = Field(pattern="^(exito|fracaso|inconcluso)$")
    leccion: str = Field(min_length=1, max_length=2000)
    evidencia: str = Field(min_length=1, max_length=2000)
    sucursal_id: str | None = Field(default=None, max_length=80)
    version_modelo: str | None = Field(default=None, max_length=120)
    referencias: list[str] | None = Field(default=None, max_length=20)


class Correccion(_Estricto):
    leccion: str = Field(min_length=1, max_length=2000)
    evidencia: str = Field(min_length=1, max_length=2000)
    motivo: str = Field(min_length=1, max_length=300)
    resultado: str | None = Field(default=None, pattern="^(exito|fracaso|inconcluso)$")


class Version(_Estricto):
    nombre: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=60)
    descripcion: str = Field(min_length=1, max_length=2000)
    usa_datos_externos: StrictBool = False
    permiso_datos_externos: str | None = Field(default=None, max_length=300)


class Evaluacion(_Estricto):
    linea_base_id: str = Field(min_length=1, max_length=80)
    metrica: str = Field(min_length=1, max_length=120)
    conjunto: str = Field(min_length=1, max_length=300)
    valor_linea_base: Decimal = Field(ge=Decimal("-1e15"), le=Decimal("1e15"))
    valor_version: Decimal = Field(ge=Decimal("-1e15"), le=Decimal("1e15"))
    mayor_es_mejor: StrictBool = True


class Promocion(_Estricto):
    evaluacion_id: str = Field(min_length=1, max_length=80)
    decision: str = Field(pattern="^(aprobada|rechazada)$")
    motivo: str = Field(min_length=1, max_length=300)


@router.post("/experiencias")
def registrar_experiencia(datos: Experiencia, idempotency_key: str | None = Header(default=None),
                          sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.registrar_experiencia(actor, empresa, clave=clave, **datos.model_dump())


@router.get("/experiencias")
def experiencias(sucursal_id: str | None = Query(default=None, max_length=80),
                 resultado: str | None = Query(default=None, pattern="^(exito|fracaso|inconcluso)$"),
                 historial: bool = Query(default=False), sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.experiencias(actor, empresa, sucursal_id, resultado=resultado, solo_vigentes=not historial)


@router.post("/experiencias/{experiencia_id}/correccion")
def corregir(experiencia_id: str, datos: Correccion, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.corregir_experiencia(actor, empresa, experiencia_id, clave=clave, **datos.model_dump())


@router.post("/modelos/versiones")
def registrar_version(datos: Version, idempotency_key: str | None = Header(default=None),
                      sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.registrar_version(actor, empresa, datos.nombre, datos.version, datos.descripcion,
                                   usa_datos_externos=datos.usa_datos_externos, permiso_datos_externos=datos.permiso_datos_externos, clave=clave)


@router.post("/modelos/versiones/{version_id}/evaluacion")
def evaluar(version_id: str, datos: Evaluacion, idempotency_key: str | None = Header(default=None),
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.evaluar(actor, empresa, version_id, datos.linea_base_id, metrica=datos.metrica, conjunto=datos.conjunto,
                         valor_linea_base=datos.valor_linea_base, valor_version=datos.valor_version, mayor_es_mejor=datos.mayor_es_mejor, clave=clave)


@router.post("/modelos/versiones/{version_id}/promocion")
def promover(version_id: str, datos: Promocion, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.promover(actor, empresa, version_id, datos.evaluacion_id, datos.decision, datos.motivo, clave=clave)


@router.get("/modelos/{nombre}")
def modelo(nombre: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Memoria) as (a, actor, empresa):
        return a.modelo(actor, empresa, nombre)
