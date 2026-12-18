"""API de abastecimiento (Incremento 2): bodega, compras, lotes, conteos, temperaturas y facturas.

Mismas reglas que la API del núcleo: la empresa sale de la sesión, el ámbito de las
membresías decide qué se ve y qué se puede hacer, y las altas exigen
`Idempotency-Key`. Las decisiones (aprobar, liberar, ajustar) se protegen por estado:
repetirlas responde 409 sin duplicar nada. El costo de los lotes solo se entrega a
administración, finanzas y gerencia (caja y bodega ven cantidades y fechas).
"""
from __future__ import annotations

import base64
import csv
import io
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from ..rutas import comun
from .abastecimiento import Abastecimiento
from .lista_compras import ListaCompras
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/abastecimiento")


def _abast(sesion, conexion):
    return _nucleo(sesion, conexion, Abastecimiento)


VEN_COSTOS = {"administracion", "finanzas", "gerencia"}


def _ve_costos(actor, empresa) -> bool:
    return any(m.empresa_id == empresa and m.rol in VEN_COSTOS for m in actor.membresias)


def _dia(texto: str):
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise HTTPException(status_code=400, detail="fecha inválida (use AAAA-MM-DD)")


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


@router.get("/{sucursal_id}/pedidos-por-recibir")
def pedidos_por_recibir(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.pedidos_por_recibir(actor, empresa, sucursal_id)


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
        filas = a.informe_ajustes(actor, empresa, sucursal_id, anio, mes)
        if not _ve_costos(actor, empresa):
            for f in filas:
                f.pop("costo_gerencial_clp", None)
                f.pop("valor_clp", None)
        return filas


@router.get("/{sucursal_id}/temperaturas")
def historial_temperaturas(sucursal_id: str, desde: str = Query(...), hasta: str = Query(...),
                           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.historial_temperaturas(actor, empresa, sucursal_id, _dia(desde), _dia(hasta))


COLUMNAS_CSV = [("fecha", "Fecha"), ("hora", "Hora"), ("equipo", "Equipo"), ("alimento", "Alimento"),
                ("temporada", "Temporada"), ("temperatura_c", "Temperatura °C"), ("minimo_c", "Mínimo °C"),
                ("maximo_c", "Máximo °C"), ("fuera_de_rango", "Fuera de rango"), ("accion_correctiva", "Acción correctiva"),
                ("responsable", "Responsable"), ("registro_id", "N° registro"), ("corrige_a", "Corrige al registro"),
                ("motivo_correccion", "Motivo de la corrección"), ("corregido_por", "Corregido por el registro")]


INICIO_FORMULA = ("=", "+", "-", "@", chr(9), chr(13))  # celdas de texto que una planilla tomaría como fórmula
FIN_LINEA = chr(13) + chr(10)
BOM = chr(0xFEFF)  # Excel reconoce UTF-8 con esta marca


def _celda(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    texto = str(valor)
    if not isinstance(valor, (int, float, Decimal)) and texto[:1] in INICIO_FORMULA:
        texto = "'" + texto  # evita que una planilla lo interprete como fórmula
    return texto


@router.get("/{sucursal_id}/temperaturas.csv")
def historial_temperaturas_csv(sucursal_id: str, desde: str = Query(...), hasta: str = Query(...),
                               sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> Response:
    """Planilla para fiscalización: separador punto y coma y coma decimal (Excel en Chile), UTF-8 con BOM."""
    with _abast(sesion, conexion) as (a, actor, empresa):
        filas = a.historial_temperaturas(actor, empresa, sucursal_id, _dia(desde), _dia(hasta))
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator=FIN_LINEA)
    w.writerow([f"Registro de temperaturas · sucursal {sucursal_id} · {desde} a {hasta}"])
    w.writerow([t for _, t in COLUMNAS_CSV])
    for f in filas:
        w.writerow([_celda(f[k]).replace(".", ",") if k.endswith("_c") and f[k] is not None else _celda(f[k])
                    for k, _ in COLUMNAS_CSV])
    nombre = f"temperaturas_{sucursal_id}_{desde}_{hasta}.csv".replace("/", "-")
    return Response(content=BOM + salida.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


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
                                     orden_id=datos.get("orden_id"), guia=datos.get("guia"),
                                     pedido_id=datos.get("pedido_id"), clave=clave)


@router.post("/{sucursal_id}/conteos")
def registrar_conteo(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_conteo(actor, empresa, sucursal_id, datos.get("insumo_id", ""), datos.get("cantidad_fisica"),
                                  datos.get("causa", ""), ubicacion_id=datos.get("ubicacion_id"), clave=clave)


@router.post("/{sucursal_id}/temperaturas")
def registrar_temperatura(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                          sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_temperatura(actor, empresa, sucursal_id, datos.get("equipo", ""), datos.get("temperatura_c"),
                                       datos.get("minimo_c"), datos.get("maximo_c"), datos.get("temporada", ""),
                                       alimento=datos.get("alimento"), accion_correctiva=datos.get("accion_correctiva"),
                                       clave=clave)


@router.post("/temperaturas/{registro_id}/correccion")
def corregir_temperatura(registro_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                         sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.corregir_temperatura(actor, empresa, registro_id, datos.get("temperatura_c"), datos.get("motivo", ""),
                                      minimo_c=datos.get("minimo_c"), maximo_c=datos.get("maximo_c"),
                                      accion_correctiva=datos.get("accion_correctiva"), clave=clave)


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


class PedidoProveedor(BaseModel):
    """Cómo se le pide a un proveedor directo: «web» (su página) o «whatsapp» (su número). Sin canal, se borra."""
    model_config = ConfigDict(extra="forbid")
    canal: Literal["web", "whatsapp"] | None = None
    sitio: str | None = Field(default=None, max_length=300)
    whatsapp: str | None = Field(default=None, max_length=30)


@router.post("/proveedores/{proveedor_id}/pedido")
def configurar_pedido_proveedor(proveedor_id: str, datos: PedidoProveedor, sesion=Depends(comun.requerir_sesion),
                                conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):  # fija el estado: repetirlo no cambia nada
        return a.configurar_pedido_proveedor(actor, empresa, proveedor_id, datos.canal, sitio=datos.sitio,
                                             whatsapp=datos.whatsapp)


@router.post("/facturas")
def registrar_factura(datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                      sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_factura(actor, empresa, datos.get("proveedor_id", ""), int(datos.get("tipo_dte", 33)),
                                   str(datos.get("folio", "")), datos.get("lineas", []), orden_id=datos.get("orden_id"),
                                   fecha_emision=datos.get("fecha_emision"), monto_total_clp=datos.get("monto_total_clp"),
                                   fecha_vencimiento=datos.get("fecha_vencimiento"), clave=clave)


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


@router.post("/diferencias/{diferencia_id}/asociacion")
def asociar_item(diferencia_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                 conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.asociar_item(actor, empresa, diferencia_id, datos.get("insumo_id", ""), datos.get("factor", 1))


@router.get("/proveedores/{proveedor_id}/equivalencias")
def equivalencias(proveedor_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.equivalencias(actor, empresa, proveedor_id)


@router.post("/diferencias/{diferencia_id}/aprobacion")
def aprobar_diferencia(diferencia_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.aprobar_diferencia(actor, empresa, diferencia_id)


# ---------------------------------------------------------------- reclamo y nota de crédito (RF-033)
@router.get("/facturas")
def facturas(proveedor_id: str | None = Query(default=None), sesion=Depends(comun.requerir_sesion),
             conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.facturas_con_saldo(actor, empresa, proveedor_id=proveedor_id)


@router.get("/reclamos")
def reclamos(todos: bool = Query(default=False), sesion=Depends(comun.requerir_sesion),
             conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.reclamos(actor, empresa, solo_abiertos=not todos)


@router.post("/facturas/{factura_id}/reclamos")
def abrir_reclamo(factura_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                  sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.abrir_reclamo(actor, empresa, factura_id, datos.get("monto_clp"), datos.get("motivo", ""),
                               diferencia_id=datos.get("diferencia_id") or None, clave=clave)


@router.post("/reclamos/{reclamo_id}/desistimiento")
def desistir_reclamo(reclamo_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                     conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.desistir_reclamo(actor, empresa, reclamo_id, datos.get("motivo", ""))


@router.post("/notas-credito")
def registrar_nota_credito(datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                           sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """Nota de crédito manual; la del XML del SII entra por `/facturas/xml` junto a las facturas."""
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.registrar_nota_credito(actor, empresa, datos.get("proveedor_id", ""), str(datos.get("folio", "")),
                                        datos.get("monto_total_clp"), factura_id=datos.get("factura_id") or None,
                                        reclamo_id=datos.get("reclamo_id") or None, motivo=datos.get("motivo", ""),
                                        fecha_emision=datos.get("fecha_emision") or None, clave=clave)


# ---------------------------------------------------------------- solicitud de compra (RF-031)
@router.get("/{sucursal_id}/solicitudes")
def solicitudes(sucursal_id: str, todas: bool = Query(default=False), sesion=Depends(comun.requerir_sesion),
                conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.solicitudes(actor, empresa, sucursal_id, solo_pendientes=not todas)


@router.post("/{sucursal_id}/solicitudes")
def solicitar_compra(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.solicitar_compra(actor, empresa, sucursal_id, datos.get("lineas", []), datos.get("motivo", ""), clave=clave)


@router.post("/solicitudes/{solicitud_id}/orden")
def convertir_solicitud(solicitud_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                        sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.convertir_solicitud(actor, empresa, solicitud_id, datos.get("proveedor_id", ""), datos.get("lineas") or None,
                                     clave=clave)


@router.post("/solicitudes/{solicitud_id}/rechazo")
def rechazar_solicitud(solicitud_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                       conexion=Depends(comun.conexion)) -> dict:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.rechazar_solicitud(actor, empresa, solicitud_id, datos.get("motivo", ""))


# ---------------------------------------------------------------- reposición sugerida
@router.get("/{sucursal_id}/reposicion")
def reposicion(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.reposicion(actor, empresa, sucursal_id)


@router.post("/{sucursal_id}/reposicion/{insumo_id}")
def configurar_reposicion(sucursal_id: str, insumo_id: str, datos: dict = Body(...), sesion=Depends(comun.requerir_sesion),
                          conexion=Depends(comun.conexion)) -> dict:
    """Configuración (repetirla deja el mismo resultado)."""
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.configurar_reposicion(actor, empresa, sucursal_id, insumo_id, minimo=datos.get("minimo"),
                                       objetivo=datos.get("objetivo"), canal=datos.get("canal", ""),
                                       proveedor_id=datos.get("proveedor_id"), factor_compra=datos.get("factor_compra", 1),
                                       minimo_operativa=datos.get("minimo_operativa"))


@router.get("/{sucursal_id}/sugerencia")
def sugerencia_compra(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.sugerencia_compra(actor, empresa, sucursal_id)


@router.post("/{sucursal_id}/sugerencia/autorizacion")
def autorizar_sugerencia(sucursal_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                         sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = _clave(idempotency_key)
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.autorizar_sugerencia(actor, empresa, sucursal_id, datos.get("lineas", []), clave=clave)


@router.get("/{sucursal_id}/lista-semanal")
def lista_semanal(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ListaCompras) as (a, actor, empresa):
        return a.estado(actor, empresa, sucursal_id)


@router.post("/{sucursal_id}/lista-semanal")
def preparar_lista_semanal(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, ListaCompras) as (a, actor, empresa):
        return a.preparar(actor, empresa, sucursal_id)


ESTADO_LISTA = {"agotado": "Agotado", "bajo_minimo": "En su mínimo o menos", "justo": "Justo con las cuentas abiertas",
                "semana": "No alcanza para la semana"}


@router.get("/{sucursal_id}/lista-compras.csv")
def lista_compras_csv(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> Response:
    """Planilla para Excel: la lista guardada de la semana o, si no hay, lo que falta en este momento."""
    with _nucleo(sesion, conexion, ListaCompras) as (a, actor, empresa):
        e = a.estado(actor, empresa, sucursal_id)
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";", lineterminator=FIN_LINEA)
    w.writerow(["Insumo", "Estado", "Queda en total", "En bodega", "En cocina", "Unidad", "Uso por semana", "En cuentas abiertas", "Mínimo", "Ideal", "Ya pedido", "Pedir", "Camino", "Proveedor"])
    for l in (e["guardada"] or e["ahora"])["lineas"]:
        numeros = {k: None if l.get(k) is None else format(Decimal(str(l[k])).normalize(), "f").replace(".", ",")
                   for k in ("disponible", "en_bodega", "en_cocina", "consumo_semanal", "en_cuentas_abiertas", "minimo", "objetivo", "en_camino", "sugerido")}
        camino = {"directo": "Directo al proveedor", "compras": "Encargado de compras"}.get(l["canal"], "Sin mínimo configurado")
        w.writerow([_celda(x) if isinstance(x, str) and not x.lstrip("-").replace(",", "").isdigit() else x for x in (
            l["nombre"], ESTADO_LISTA[l["estado"]], numeros["disponible"], numeros["en_bodega"], numeros["en_cocina"],
            l["unidad"], numeros["consumo_semanal"], numeros["en_cuentas_abiertas"], numeros["minimo"],
            numeros["objetivo"], numeros["en_camino"], numeros["sugerido"], camino, l["proveedor"])])
    return Response(content=BOM + salida.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="lista_compras_{e["semana"]}.csv"'})


@router.get("/pedidos-contabilidad")
def pedidos_para_contabilidad(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.pedidos_para_contabilidad(actor, empresa)


@router.get("/pedidos-compras")
def pedidos_a_compras(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _abast(sesion, conexion) as (a, actor, empresa):
        return a.pedidos_a_compras(actor, empresa)
