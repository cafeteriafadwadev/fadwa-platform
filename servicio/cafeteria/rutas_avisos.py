"""API de avisos dentro de la aplicación (Incremento 3, D-12), prefijo `/cafeteria/avisos`."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..rutas import comun
from .avisos import Avisos
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/avisos")


@router.get("")
def mis_avisos(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Avisos) as (a, actor, empresa):
        return a.mis_avisos(actor, empresa)


@router.post("/{aviso_id}/leido")
def marcar_leido(aviso_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Avisos) as (a, actor, empresa):
        return a.marcar_leido(actor, empresa, aviso_id)
