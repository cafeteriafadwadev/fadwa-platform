"""API de abastecimiento (Incremento 2): bodega, compras, lotes, conteos, temperaturas y facturas.

Mismas reglas que la API del núcleo: la empresa sale de la sesión, el ámbito de las
membresías decide qué se ve y qué se puede hacer, y las altas exigen
`Idempotency-Key`. Las decisiones (aprobar, liberar, ajustar) se protegen por estado:
repetirlas responde 409 sin duplicar nada. El costo de los lotes solo se entrega a
administración, finanzas y gerencia (caja y bodega ven cantidades y fechas).
"""
from __future__ import annotations

import base64

from fastapi import APIRouter, Body, Depends, Header, HTTPException

from ..rutas import comun
from .abastecimiento import Abastecimiento
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/abastecimiento")


def _abast(sesion, conexion):
    return _nucleo(sesion, conexion, Abastecimiento)


VEN_COSTOS = {"administracion", "finanzas", "gerencia"}


def _ve_costos(actor, empresa) -> bool:
    return any(m.empresa_id == empresa and m.rol in VEN_COSTOS for m in actor.membresias)


def _clave(idempotency_key):
    return comun.clave_idempotencia_o_400(idempotency_key)


# ---------------------------------------------------------------- consultas
@router.get("/{sucursal_id}/existencias")
def existencias(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.existencias(actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/proveedores")
def proveedores(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.proveedores(actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/ordenes")
def ordenes(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.ordenes_abiertas(actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/cuarentena")
def cuarentena(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.lotes_en_cuarentena(actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/conteos")
def conteos(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.conteos_pendientes(actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/insumos/{insumo_id}/lotes")
def lotes(sucursal_id: str, insumo_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        filas = a.lotes_insumo(actor, empresa, sucursal_id, insumo_id)
        if not _ve_costos(actor, empresa):
            for f in filas:
                f.pop("costo_unitario_clp", None)
        return filas


@router.get("/{sucursal_id}/ajustes/{anio}/{mes}")
def informe_ajustes(sucursal_id: str, anio: int, mes: int, sesion=Depends(comun.requerir_sesion),
                    conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.informe_ajustes(actor, empresa, sucursal_id, anio, mes)


@router.get("/diferencias")
def diferencias(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.diferencias_abiertas(actor, empresa)


# ---------------------------------------------------------------- altas (con Idempotency-Key)
@router.post("/{sucursal_id}/recepciones")
def registrar_recepcion(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                        sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_recepcion(actor, empresa, sucursal_id, datos.get("proveedor_id", ""), datos.get("lineas", []),
                                     orden_id=datos.get("orden_id"), guia=datos.get("guia"), clave=clave)


@router.post("/{sucursal_id}/conteos")
def registrar_conteo(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_conteo(actor, empresa, sucursal_id, datos.get("insumo_id", ""), datos.get("cantidad_fisica"),
                                  datos.get("causa", ""), clave=clave)


@router.post("/{sucursal_id}/temperaturas")
def registrar_temperatura(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                          sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_temperatura(actor, empresa, sucursal_id, datos.get("equipo", ""), datos.get("temperatura_c"),
                                       datos.get("minimo_c"), datos.get("maximo_c"), datos.get("temporada", ""),
                                       alimento=datos.get("alimento"), accion_correctiva=datos.get("accion_correctiva"),
                                       clave=clave)


@router.post("/{sucursal_id}/ordenes")
def crear_orden(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.crear_orden(actor, empresa, sucursal_id, datos.get("proveedor_id", ""), datos.get("lineas", []), clave=clave)


@router.post("/proveedores")
def registrar_proveedor(datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                        conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):  # alta por RUT: repetirla no duplica
        return a.registrar_proveedor(actor, empresa, datos.get("rut", ""), datos.get("razon_social", ""))


@router.post("/facturas")
def registrar_factura(datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                      sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_factura(actor, empresa, datos.get("proveedor_id", ""), int(datos.get("tipo_dte", 33)),
                                   str(datos.get("folio", "")), datos.get("lineas", []), orden_id=datos.get("orden_id"),
                                   fecha_emision=datos.get("fecha_emision"), monto_total_clp=datos.get("monto_total_clp"),
                                   clave=clave)


@router.post("/facturas/xml")
def registrar_factura_xml(datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                          conexion=Depends(comun.conexion)) -> list:
    """`contenido_base64`: el XML del SII; `equivalencias`: ítem del proveedor → insumo.
    Una factura repetida (mismo proveedor, tipo y folio) no se duplica."""
    try:
        contenido = base64.b64decode(datos.get("contenido_base64", ""), validate=True)
    except ValueError:
        raise HTTPException(status_code=400, detail="contenido_base64 inválido")
    if len(contenido) > 2_000_000:
        raise HTTPException(status_code=413, detail="archivo demasiado grande")
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_factura_xml(actor, empresa, contenido, datos.get("equivalencias", {}),
                                       orden_id=datos.get("orden_id"))


# ---------------------------------------------------------------- decisiones (protegidas por estado)
@router.post("/ordenes/{orden_id}/aprobacion")
def aprobar_orden(orden_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.aprobar_orden(actor, empresa, orden_id)


@router.post("/ordenes/{orden_id}/cancelacion")
def cancelar_orden(orden_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                   conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.cancelar_orden(actor, empresa, orden_id, datos.get("motivo", ""))


@router.post("/lotes/{lote_id}/cuarentena")
def resolver_cuarentena(lote_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                        conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.resolver_cuarentena(actor, empresa, lote_id, datos.get("decision", ""), datos.get("motivo", ""))


@router.post("/lotes/{lote_id}/bloqueo")
def bloquear_lote(lote_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                  conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.bloquear_lote(actor, empresa, lote_id, datos.get("motivo", ""))


@router.post("/conteos/{conteo_id}/resolucion")
def resolver_conteo(conteo_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                    conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.resolver_conteo(actor, empresa, conteo_id, datos.get("decision", ""), datos.get("motivo", ""))


@router.post("/diferencias/{diferencia_id}/aprobacion")
def aprobar_diferencia(diferencia_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.aprobar_diferencia(actor, empresa, diferencia_id)
