"""API del inventario por ubicación (INV, ADR-0015), prefijo `/cafeteria/inventario`.

Los costos y valores solo se entregan a administración, finanzas y gerencia.
"""
from __future__ import annotations

import csv
import io
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ..rutas import comun
from . import lotes
from .rutas import _nucleo
from .rutas_abastecimiento import BOM, FIN_LINEA, _celda, _dia, _ve_costos
from .ubicaciones import Inventario

router = APIRouter(prefix="/cafeteria/inventario")
TOPE = Decimal(100_000_000)


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Traslado(_Estricto):
    insumo_id: str = Field(min_length=1, max_length=80)
    cantidad: Decimal = Field(gt=0, le=TOPE)
    origen_id: str | None = Field(default=None, max_length=80)
    destino_id: str | None = Field(default=None, max_length=80)
    en_envases: StrictBool = False
    nota: str | None = Field(default=None, max_length=300)
    excepcional: StrictBool = False


class Motivo(_Estricto):
    motivo: str = Field(min_length=1, max_length=300)


class BajaInsumo(_Estricto):
    ubicacion_id: str = Field(min_length=1, max_length=80)
    insumo_id: str = Field(min_length=1, max_length=80)
    cantidad: Decimal = Field(gt=0, le=TOPE)
    tipo: str = Field(pattern="^(vencido|danado)$")
    motivo: str = Field(min_length=1, max_length=300)


class Guardado(_Estricto):
    guardado: StrictBool


def _sin_costos(filas: list[dict], *campos: str) -> None:
    for f in filas:
        for campo in campos:
            f.pop(campo, None)


def _inventario(a: Inventario, actor, empresa, sucursal_id) -> dict:
    r = a.inventario(actor, empresa, sucursal_id)
    if not _ve_costos(actor, empresa):
        r.pop("valor")
        for p in r["productos"]:
            _sin_costos([p, *p["ubicaciones"]], "precio_clp", "valor_clp")
    return r


def _movimientos(a: Inventario, actor, empresa, sucursal_id, desde, hasta, **filtros) -> list[dict]:
    fin = _dia(hasta) if hasta else lotes.hoy()
    filas = a.movimientos(actor, empresa, sucursal_id, _dia(desde) if desde else fin - timedelta(days=30), fin, **filtros)
    if not _ve_costos(actor, empresa):
        _sin_costos(filas, "costo_unitario_clp")
    return filas


def _diferencias(a: Inventario, actor, empresa, sucursal_id, anio, mes) -> dict:
    r = a.diferencias(actor, empresa, sucursal_id, anio, mes)
    if not _ve_costos(actor, empresa):
        _sin_costos([r, *r["filas"]], "total_clp", "sin_precio", "valor_clp", "costo_gerencial_clp")
    return r


@router.get("/{sucursal_id}")
def inventario(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return _inventario(a, actor, empresa, sucursal_id)


@router.get("/{sucursal_id}/movimientos")
def movimientos(sucursal_id: str, desde: str | None = Query(default=None), hasta: str | None = Query(default=None),
                ubicacion: str | None = Query(default=None), insumo: str | None = Query(default=None),
                tipo: str | None = Query(default=None), sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return _movimientos(a, actor, empresa, sucursal_id, desde, hasta, ubicacion_id=ubicacion, insumo_id=insumo, tipo=tipo, limite=500)


@router.get("/{sucursal_id}/diferencias/{anio}/{mes}")
def diferencias(sucursal_id: str, anio: int, mes: int, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return _diferencias(a, actor, empresa, sucursal_id, anio, mes)


@router.post("/{sucursal_id}/traslados")
def trasladar(sucursal_id: str, datos: Traslado, idempotency_key: str | None = Header(default=None),
              sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return a.trasladar(actor, empresa, sucursal_id, datos.insumo_id, datos.cantidad, origen_id=datos.origen_id,
                           destino_id=datos.destino_id, en_envases=datos.en_envases, nota=datos.nota,
                           excepcional=datos.excepcional, clave=clave)


@router.post("/traslados/{traslado_id}/anulacion")
def anular_traslado(traslado_id: str, datos: Motivo, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return a.anular_traslado(actor, empresa, traslado_id, datos.motivo)


@router.post("/{sucursal_id}/bajas")
def dar_de_baja(sucursal_id: str, datos: BajaInsumo, idempotency_key: str | None = Header(default=None),
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return a.dar_de_baja(actor, empresa, sucursal_id, datos.ubicacion_id, datos.insumo_id, datos.cantidad, datos.tipo,
                             datos.motivo, clave=clave)


@router.post("/insumos/{insumo_id}/guardado")
def configurar_guardado(insumo_id: str, datos: Guardado, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        return a.configurar_guardado(actor, empresa, insumo_id, datos.guardado)


# ---------------------------------------------------------------- planillas para Excel (INV §9)
NOMBRE_CAUSA = {"inventario_inicial": "Inventario inicial", "recepcion": "Compra recibida", "liberacion_cuarentena": "Cuarentena liberada",
                "traslado": "Traslado", "venta": "Venta", "entrega_virtual": "Entrega a cuenta virtual",
                "guia_emitida": "Guía de crédito", "merma": "Merma o baja", "ajuste": "Ajuste por conteo", "reclamo": "Reclamo",
                "correccion": "Corrección de lo recibido"}


def _num(v) -> str | None:
    return None if v is None else format(Decimal(v).normalize(), "f").replace(".", ",")


def _planilla(nombre: str, encabezado: list[str], filas: list[list]) -> Response:
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator=FIN_LINEA)
    w.writerow(encabezado)
    for f in filas:
        w.writerow([_celda(x) if isinstance(x, str) and not x.lstrip("-").replace(",", "").isdigit() else x for x in f])
    return Response(content=BOM + salida.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}.csv"'})


@router.get("/{sucursal_id}/reportes/inventario.csv")
def planilla_inventario(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> Response:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        r = _inventario(a, actor, empresa, sucursal_id)
    costos = "valor" in r
    nombres = [u["nombre"] for u in r["ubicaciones"]]
    encabezado = ["Código", "Producto", "Unidad", *nombres, "Total", "No apto (vencido o bloqueado)", "Mínimo", "Contenido del envase",
                  "Última recepción", "Próximo vencimiento"]
    if costos:
        encabezado += ["Último precio", *(f"Valor {n}" for n in nombres), "Valor total"]
    filas = []
    for p in r["productos"]:
        fila = [p["insumo_id"], p["nombre"], p["unidad"], *(_num(u["saldo"]) for u in p["ubicaciones"]), _num(p["saldo"]), _num(p["no_apto"]),
                _num(p["minimo"]), _num(p["contenido_envase"]), p["ultima_recepcion"], p["proximo_vencimiento"]]
        if costos:
            fila += [_num(p["precio_clp"]), *(_num(u["valor_clp"]) for u in p["ubicaciones"]), _num(p["valor_clp"])]
        filas.append(fila)
    return _planilla(f"inventario_{lotes.hoy()}", encabezado, filas)


@router.get("/{sucursal_id}/reportes/movimientos.csv")
def planilla_movimientos(sucursal_id: str, desde: str | None = Query(default=None), hasta: str | None = Query(default=None),
                         ubicacion: str | None = Query(default=None), insumo: str | None = Query(default=None),
                         tipo: str | None = Query(default=None), sesion=Depends(comun.requerir_sesion),
                         conexion=Depends(comun.conexion)) -> Response:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        filas = _movimientos(a, actor, empresa, sucursal_id, desde, hasta, ubicacion_id=ubicacion, insumo_id=insumo, tipo=tipo, limite=50001)
    if len(filas) > 50000:
        raise HTTPException(status_code=422, detail="son demasiados movimientos: elige un período más corto")
    costos = bool(filas) and "costo_unitario_clp" in filas[0]
    cuerpo = []
    for m in reversed(filas):  # en orden de ocurrencia
        hora = m["creado_en"].astimezone(lotes.ZONA)
        cuerpo.append([m["id"], hora.strftime("%d-%m-%Y"), hora.strftime("%H:%M"), m["nombre"], m["ubicacion"],
                       NOMBRE_CAUSA.get(m["causa"], m["causa"]), _num(m["cantidad"]), m["unidad"], _num(m["saldo"]), m["origen"], m["destino"],
                       m["motivo"], m["usuario"], m["traslado_id"], m["lote_id"], *([_num(m["costo_unitario_clp"])] if costos else [])])
    return _planilla(f"movimientos_{tipo or 'todos'}", ["N°", "Fecha", "Hora", "Producto", "Ubicación", "Movimiento", "Cantidad", "Unidad",
                     "Saldo en la ubicación", "Origen", "Destino", "Motivo o documento", "Usuario", "Traslado", "Lote",
                     *(["Costo unitario"] if costos else [])], cuerpo)


@router.get("/{sucursal_id}/reportes/diferencias/{anio}/{mes}.csv")
def planilla_diferencias(sucursal_id: str, anio: int, mes: int, sesion=Depends(comun.requerir_sesion),
                         conexion=Depends(comun.conexion)) -> Response:
    with _nucleo(sesion, conexion, Inventario) as (a, actor, empresa):
        r = _diferencias(a, actor, empresa, sucursal_id, anio, mes)
    costos = "total_clp" in r
    estado = {"aprobado": "Ajuste autorizado", "rechazado": "No se ajustó", None: "Pendiente"}
    return _planilla(f"diferencias_{anio}_{mes:02d}", ["Fecha", "Producto", "Ubicación", "Sistema", "Contado", "Diferencia", "Unidad",
                     "Motivo del conteo", "Contó", "Estado", "Autorizó", "Motivo de la decisión", *(["Valor"] if costos else [])],
                     [[f["creado_en"].astimezone(lotes.ZONA).strftime("%d-%m-%Y"), f["nombre"], f["ubicacion"], _num(f["sistema"]),
                       _num(f["contado"]), _num(f["diferencia"]), f["unidad"], f["causa"], f["contado_por"], estado[f["decision"]],
                       f["autorizado_por"], f["motivo_autorizacion"], *([_num(f["valor_clp"])] if costos else [])] for f in r["filas"]])
