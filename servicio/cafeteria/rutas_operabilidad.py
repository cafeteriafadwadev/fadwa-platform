"""API de operabilidad de integraciones (RF-063, SDD-19), prefijo `/cafeteria/operabilidad`.

Lista los fallos de integración del ámbito (sin carga ni mensaje de error) y permite reintentar uno en revisión.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ..core import operabilidad
from ..rutas import comun
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/operabilidad")


@router.get("/fallos")
def fallos(sucursal_id: str | None = Query(default=None, max_length=80), todos: bool = Query(default=False),
           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return {"fallos": operabilidad.listar(n.c, actor, empresa, sucursal_id, solo_abiertos=not todos)}


@router.post("/fallos/{fallo_id}/reintento")
def reintentar(fallo_id: int, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return operabilidad.reintentar(n.c, actor, empresa, fallo_id)
