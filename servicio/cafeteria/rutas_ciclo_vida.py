"""API de ciclo de vida del catálogo y discontinuación (RF-073, SDD-10), prefijo `/cafeteria/catalogo/ciclo-vida`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..rutas import comun
from .ciclo_vida_catalogo import CicloVidaCatalogo, VENTANA_INICIAL_DIAS
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/catalogo/ciclo-vida")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PropuestaArchivo(_Estricto):
    tipo_item: str = Field(pattern="^(producto|insumo)$")
    item_id: str = Field(min_length=1, max_length=80)
    clasificacion: str = Field(pattern="^(temporal|discontinuado)$")
    justificacion: str = Field(min_length=5, max_length=300)
    ventana_dias: StrictInt = Field(default=VENTANA_INICIAL_DIAS, ge=1, le=3650)
    alcance_bloqueo: str | None = Field(default=None, pattern="^(ventas|compras|ambos)$")


class DecisionArchivo(_Estricto):
    aprobar: StrictBool
    motivo: str = Field(min_length=5, max_length=300)


class Reactivacion(_Estricto):
    tipo_item: str = Field(pattern="^(producto|insumo)$")
    item_id: str = Field(min_length=1, max_length=80)
    motivo: str = Field(min_length=5, max_length=300)
    sucursales: list[str] | None = Field(default=None, max_length=50)


@router.get("/candidatos")
def candidatos(ventana_dias: int = Query(default=VENTANA_INICIAL_DIAS, ge=1, le=3650),
               tipo_item: str | None = Query(default=None, pattern="^(producto|insumo)$"),
               sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, CicloVidaCatalogo) as (cv, actor, empresa):
        return cv.evaluar_candidatos(actor, empresa, ventana_dias=ventana_dias, tipo_item=tipo_item)


@router.post("/propuestas")
def proponer(datos: PropuestaArchivo, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, CicloVidaCatalogo) as (cv, actor, empresa):
        return cv.proponer_archivo(
            actor, empresa, datos.tipo_item, datos.item_id, datos.clasificacion, datos.justificacion,
            ventana_dias=datos.ventana_dias, alcance_bloqueo=datos.alcance_bloqueo, clave=clave,
        )


@router.post("/propuestas/{propuesta_id}/decision")
def decidir(propuesta_id: str, datos: DecisionArchivo,
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, CicloVidaCatalogo) as (cv, actor, empresa):
        return cv.decidir_archivo(actor, empresa, propuesta_id, datos.aprobar, datos.motivo)


@router.post("/reactivaciones")
def reactivar(datos: Reactivacion, idempotency_key: str | None = Header(default=None),
              sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, CicloVidaCatalogo) as (cv, actor, empresa):
        return cv.reactivar(actor, empresa, datos.tipo_item, datos.item_id, datos.motivo,
                            sucursales=datos.sucursales, clave=clave)


@router.get("/historial")
def historial(tipo_item: str | None = Query(default=None, pattern="^(producto|insumo)$"),
              item_id: str | None = Query(default=None, max_length=80),
              sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, CicloVidaCatalogo) as (cv, actor, empresa):
        return cv.historial(actor, empresa, tipo_item=tipo_item, item_id=item_id)
