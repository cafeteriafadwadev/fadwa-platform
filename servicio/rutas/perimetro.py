"""Rutas del perímetro empresarial (RF-001). Ver servicio/perimetro.py y servicio/core_perimetro.py."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Depends, HTTPException

from .. import core_perimetro, perimetro, seguridad
from . import comun

router = APIRouter()

ROLES_ESCRITURA = frozenset({"super_admin", "administrador", "admin_plataforma"})
# Las lecturas del dueño llegan con el rol elevado a `admin_hotel` (comun.requerir_sesion, heredado del hotel):
# hasta que los roles de Fadwa se redefinan, ese rol efectivo también cuenta como dueño.
ROLES_GRUPO = ROLES_ESCRITURA | {"dueno", "admin_hotel"}  # ven todo el perímetro
ROLES_LECTURA = ROLES_GRUPO | {"caja"}  # el resto solo ve su sociedad


def _errores(funcion):
    try:
        return funcion()
    except perimetro.PerimetroInvalido as e:
        raise HTTPException(status_code=422, detail=str(e))
    except perimetro.PerimetroConflicto as e:
        raise HTTPException(status_code=409, detail=str(e))
    except perimetro.NoEncontrada:
        raise HTTPException(status_code=404, detail="sociedad no encontrada")
    except core_perimetro.CoreNoConfigurado as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.get("/perimetro/estado")
def estado_del_perimetro(sesion=Depends(comun.requerir_sesion)) -> dict:
    comun.exigir_rol(sesion, ROLES_LECTURA)
    return core_perimetro.estado()


@router.get("/perimetro")
def ver_perimetro(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """Todo el perímetro para administración y dueño; el resto solo ve la sociedad de su sesión."""
    comun.exigir_rol(sesion, ROLES_LECTURA)
    if core_perimetro.modo() == core_perimetro.MODO_CORE:
        raise HTTPException(status_code=503, detail=core_perimetro.estado()["detalle"])
    solo = None if sesion.rol in ROLES_GRUPO else sesion.empresa_id
    return {**core_perimetro.estado(), "sociedades": perimetro.arbol(conexion, solo)}


@router.post("/perimetro/simulador/sembrar")
def sembrar(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    resultado = _errores(lambda: core_perimetro.sembrar_simulador(conexion))
    seguridad.auditar(conexion, sesion.nombre, "perimetro_sembrar_simulador", "simulador", "ok")
    conexion.commit()
    return resultado


@router.post("/perimetro/sociedades", status_code=201)
def crear_sociedad(
    id: str = Body(..., embed=True), rut: str = Body(..., embed=True), razon_social: str = Body(..., embed=True),
    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion),
) -> dict:
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    def crear():
        core_perimetro.exigir_simulado()
        return perimetro.crear_sociedad(conexion, id, rut, razon_social, "simulador")
    creada = _errores(crear)
    seguridad.auditar(conexion, sesion.nombre, "perimetro_sociedad_alta", creada["id"], "ok")
    conexion.commit()
    return creada


@router.post("/perimetro/sociedades/{sociedad_id}/unidades", status_code=201)
def crear_unidad(
    sociedad_id: str, nombre: str = Body(..., embed=True), tiene_pos: bool = Body(..., embed=True),
    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion),
) -> dict:
    comun.exigir_rol(sesion, ROLES_ESCRITURA)
    def crear():
        core_perimetro.exigir_simulado()
        return perimetro.crear_unidad(conexion, f"UNI-{uuid.uuid4().hex[:12].upper()}", sociedad_id, nombre, tiene_pos, "simulador")
    creada = _errores(crear)
    seguridad.auditar(conexion, sesion.nombre, "perimetro_unidad_alta", creada["id"], "ok")
    conexion.commit()
    return creada
