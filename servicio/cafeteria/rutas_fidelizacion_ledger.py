"""API del ledger de fidelización y campañas (RF-051, SDD-13 CA-13.01), prefijo `/cafeteria/fidelizacion`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..rutas import comun
from .fidelizacion_ledger import FidelizacionLedger
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/fidelizacion")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SocioNuevo(_Estricto):
    identificador: str = Field(min_length=2, max_length=120)
    nombre: str = Field(min_length=1, max_length=120)
    nivel: str = Field(default="bronce", min_length=2, max_length=30)
    opt_out_campanas: StrictBool = False


class OptOut(_Estricto):
    opt_out_campanas: StrictBool


class Acumulacion(_Estricto):
    puntos: StrictInt = Field(gt=0, le=1_000_000)
    referencia_venta: str = Field(min_length=1, max_length=120)
    version_reglas: StrictInt | None = Field(default=None, ge=1)
    motivo: str = Field(default="acumulación por compra", max_length=200)


class Reversa(_Estricto):
    referencia_venta: str = Field(min_length=1, max_length=120)
    motivo: str = Field(min_length=5, max_length=200)


class Canje(_Estricto):
    puntos: StrictInt = Field(gt=0, le=1_000_000)
    recompensa: str = Field(min_length=1, max_length=120)


class RegistroMigracion(_Estricto):
    identificador: str = Field(min_length=2, max_length=120)
    nombre: str = Field(min_length=1, max_length=120)
    saldo_puntos: StrictInt = Field(ge=0, le=10_000_000)
    opt_out_campanas: StrictBool = False


class EnsayoMigracion(_Estricto):
    origen: str = Field(min_length=1, max_length=120)
    registros: list[RegistroMigracion] = Field(min_length=1, max_length=5000)
    puntos_esperados_total: StrictInt = Field(ge=0)


@router.get("/socios")
def listar_socios(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return {"socios": fl.listar_socios(actor, empresa)}


@router.post("/socios")
def registrar_socio(datos: SocioNuevo, idempotency_key: str | None = Header(default=None),
                    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.registrar_socio(actor, empresa, datos.identificador, datos.nombre,
                                  nivel=datos.nivel, opt_out_campanas=datos.opt_out_campanas, clave=clave)


@router.post("/socios/{socio_id}/opt-out")
def configurar_opt_out(socio_id: str, datos: OptOut,
                       sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.configurar_opt_out(actor, empresa, socio_id, datos.opt_out_campanas)


@router.post("/socios/{socio_id}/acumulaciones")
def acumular(socio_id: str, datos: Acumulacion, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.acumular(actor, empresa, socio_id, datos.puntos, datos.referencia_venta,
                           version_reglas=datos.version_reglas, motivo=datos.motivo, clave=clave)


@router.post("/socios/{socio_id}/reversas")
def revertir(socio_id: str, datos: Reversa, idempotency_key: str | None = Header(default=None),
             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.revertir_venta(actor, empresa, socio_id, datos.referencia_venta, datos.motivo, clave=clave)


@router.post("/socios/{socio_id}/canjes")
def canjear(socio_id: str, datos: Canje, idempotency_key: str | None = Header(default=None),
            sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.canjear(actor, empresa, socio_id, datos.puntos, datos.recompensa, clave=clave)


@router.get("/campanas/elegibles")
def elegibles(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return {"elegibles": fl.elegibles_campana(actor, empresa)}


@router.post("/migraciones/ensayo")
def ensayar_migracion(datos: EnsayoMigracion, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.ensayar_migracion(actor, empresa, datos.origen, [r.model_dump() for r in datos.registros],
                                    puntos_esperados_total=datos.puntos_esperados_total)


@router.post("/migraciones/{migracion_id}/activar")
def activar_migracion(migracion_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, FidelizacionLedger) as (fl, actor, empresa):
        return fl.activar_migracion(actor, empresa, migracion_id)
