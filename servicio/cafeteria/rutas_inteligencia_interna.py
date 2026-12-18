"""API de inteligencia comercial interna y estadísticas D-14 (RF-075, RF-053, SDD-12), prefijo `/cafeteria/inteligencia`."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response

from ..rutas import comun
from .inteligencia_interna import InteligenciaInterna
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/inteligencia")


@router.get("/sucursales/{sucursal_id}/comercial")
def reporte_comercial(
    sucursal_id: str,
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    canal: str | None = Query(default=None, pattern="^(pos|qr_publico|virtual|credito)$"),
    hora: int | None = Query(default=None, ge=0, le=23),
    estacion: str | None = Query(default=None, pattern="^(barra|cocina|vitrina)$"),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> dict:
    with _nucleo(sesion, conexion, InteligenciaInterna) as (intel, actor, empresa):
        return intel.reporte_comercial(actor, empresa, sucursal_id, desde=desde, hasta=hasta, canal=canal, hora=hora, estacion=estacion)


@router.get("/sucursales/{sucursal_id}/estadisticas")
def estadisticas_d14(
    sucursal_id: str,
    agrupar_por: str = Query(default="dia", pattern="^(dia|semana|mes|hora|tipo)$"),
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> dict:
    with _nucleo(sesion, conexion, InteligenciaInterna) as (intel, actor, empresa):
        return intel.estadisticas_d14(actor, empresa, sucursal_id, agrupar_por=agrupar_por, desde=desde, hasta=hasta)


@router.get("/sucursales/{sucursal_id}/exportar.csv")
def exportar_csv(
    sucursal_id: str,
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    canal: str | None = Query(default=None, pattern="^(pos|qr_publico|virtual|credito)$"),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> Response:
    with _nucleo(sesion, conexion, InteligenciaInterna) as (intel, actor, empresa):
        contenido = intel.exportar_csv(actor, empresa, sucursal_id, desde=desde, hasta=hasta, canal=canal)
    return Response(content=contenido, media_type="text/csv; charset=utf-8")
