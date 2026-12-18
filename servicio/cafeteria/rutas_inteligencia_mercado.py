"""API de inteligencia de mercado y gobernanza (RF-076..080 y RF-085, SDD-14), prefijo `/cafeteria/mercado`."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from ..rutas import comun
from . import colector_mercado, descubrimiento_mercado
from .inteligencia_mercado import InteligenciaMercado
from .rutas import _nucleo

router = APIRouter(prefix="/cafeteria/mercado")


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DescubrimientoDatos(_Estricto):
    zona: str = Field(min_length=1, max_length=80)
    categoria: str = Field(min_length=1, max_length=80)
    limite: StrictInt = Field(default=50, ge=1, le=200)


class CompetidorNuevo(_Estricto):
    nombre: str = Field(min_length=1, max_length=120)
    categoria: str = Field(min_length=1, max_length=80)
    zona: str = Field(min_length=1, max_length=80)
    url_publica: str | None = Field(default=None, max_length=300)
    cuenta_profesional: str | None = Field(default=None, max_length=120)
    es_perfil_personal: StrictBool = False


class FuenteNueva(_Estricto):
    competidor_id: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=300)
    metodo: str = Field(pattern="^(api_oficial|manual|osintgram_experimental)$")
    responsable: str = Field(min_length=1, max_length=120)
    licencia: str = Field(min_length=1, max_length=120)
    uso_comercial: StrictBool = True
    retencion_dias: StrictInt = Field(default=90, ge=1, le=3650)
    cuota_diaria_items: StrictInt = Field(default=100, ge=1, le=100_000)
    presupuesto_mensual_clp: StrictInt = Field(default=0, ge=0, le=100_000_000)
    campos_permitidos: list[str] = Field(default_factory=list, max_length=30)
    vigencia_hasta: date
    es_perfil_personal: StrictBool = False


class Motivo(_Estricto):
    motivo: str = Field(min_length=5, max_length=300)


class RecoleccionEjecutar(_Estricto):
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    http_status: StrictInt = Field(default=200, ge=100, le=599)
    cursor_entrada: str | None = Field(default=None, max_length=120)
    cursor_salida: str | None = Field(default=None, max_length=120)
    costo_clp: StrictInt = Field(default=0, ge=0, le=10_000_000)
    backoff_segundos: StrictInt = Field(default=900, ge=60, le=86400)


class SenalNueva(_Estricto):
    observacion_id: str = Field(min_length=1, max_length=80)
    salida_ia: dict[str, Any]


class DecisionBooleana(_Estricto):
    aprobar: StrictBool
    motivo: str = Field(default="revisión humana", min_length=5, max_length=300)


class EventoLocalNuevo(_Estricto):
    titulo: str = Field(min_length=1, max_length=150)
    organizador: str = Field(min_length=1, max_length=120)
    fecha_inicio: datetime
    fecha_fin: datetime | None = None
    url: str | None = Field(default=None, max_length=300)
    vigencia_hasta: date | None = None
    capacidad_publicada: StrictInt | None = Field(default=None, ge=1, le=1_000_000)


class PropuestaEventoNueva(_Estricto):
    titulo_actividad: str = Field(min_length=1, max_length=150)
    aforo: StrictInt = Field(ge=1, le=100_000)
    costo_fijo_clp: StrictInt = Field(ge=0, le=100_000_000)
    contribucion_unitaria_clp: StrictInt = Field(ge=1, le=10_000_000)
    turnos_requeridos: StrictInt = Field(default=1, ge=1, le=50)
    stock_apto_verificado: StrictBool = True


@router.get("/fuentes")
def listar_fuentes(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.listar_fuentes_y_competidores(actor, empresa)


@router.get("/observaciones")
def listar_observaciones(
    fuente_id: str | None = Query(default=None, max_length=80),
    limite: int = Query(default=50, ge=1, le=200),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return {"observaciones": mi.listar_observaciones(actor, empresa, fuente_id=fuente_id, limite=limite)}


@router.get("/senales")
def listar_senales(
    estado: str | None = Query(default=None, max_length=40),
    limite: int = Query(default=50, ge=1, le=200),
    sesion=Depends(comun.requerir_sesion),
    conexion=Depends(comun.conexion),
) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return {"senales": mi.listar_senales(actor, empresa, estado=estado, limite=limite)}


@router.get("/sucursales/{sucursal_id}/eventos")
def listar_eventos(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.listar_eventos_locales(actor, empresa, sucursal_id)


@router.post("/competidores")
def registrar_competidor(datos: CompetidorNuevo, idempotency_key: str | None = Header(default=None),
                         sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.registrar_competidor(
            actor, empresa, datos.nombre, datos.categoria, datos.zona,
            url_publica=datos.url_publica, cuenta_profesional=datos.cuenta_profesional,
            es_perfil_personal=datos.es_perfil_personal, clave=clave,
        )


@router.post("/fuentes")
def registrar_fuente(datos: FuenteNueva, idempotency_key: str | None = Header(default=None),
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.registrar_fuente(
            actor, empresa, datos.competidor_id, datos.url, datos.metodo, datos.responsable, datos.licencia,
            uso_comercial=datos.uso_comercial, retencion_dias=datos.retencion_dias,
            cuota_diaria_items=datos.cuota_diaria_items, presupuesto_mensual_clp=datos.presupuesto_mensual_clp,
            campos_permitidos=datos.campos_permitidos, vigencia_hasta=datos.vigencia_hasta,
            es_perfil_personal=datos.es_perfil_personal, clave=clave,
        )


@router.post("/fuentes/{fuente_id}/aprobar")
def aprobar_fuente(fuente_id: str, datos: Motivo,
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.aprobar_fuente(actor, empresa, fuente_id, datos.motivo)


@router.post("/fuentes/{fuente_id}/revocar")
def revocar_fuente(fuente_id: str, datos: Motivo,
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.revocar_fuente(actor, empresa, fuente_id, datos.motivo)


@router.post("/fuentes/{fuente_id}/recolectar")
def recolectar(fuente_id: str, datos: RecoleccionEjecutar,
               sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.ejecutar_recoleccion(
            actor, empresa, fuente_id, items=datos.items, http_status=datos.http_status,
            cursor_entrada=datos.cursor_entrada, cursor_salida=datos.cursor_salida,
            costo_clp=datos.costo_clp, backoff_segundos=datos.backoff_segundos,
        )


@router.post("/fuentes/{fuente_id}/sincronizar")
def sincronizar_fuente(fuente_id: str,
                       sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """Sincroniza una fuente `api_oficial` aprobada vía HTTPS público (bloquea OSINTgram por RF-085)."""
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return colector_mercado.sincronizar_fuente_oficial(mi, actor, empresa, fuente_id)


@router.post("/descubrir")
def descubrir(datos: DescubrimientoDatos,
              sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """Descubre competidores y otras tiendas por categoría y zona (cualquier país) con datos abiertos."""
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return descubrimiento_mercado.descubrir_competidores(
            mi, actor, empresa, datos.zona, datos.categoria, limite=datos.limite)


@router.post("/senales")
def registrar_senal(datos: SenalNueva, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.registrar_senal(actor, empresa, datos.observacion_id, datos.salida_ia)


@router.post("/senales/{senal_id}/revision")
def revisar_senal(senal_id: str, datos: DecisionBooleana,
                  sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.revisar_senal(actor, empresa, senal_id, datos.aprobar)


@router.get("/sucursales/{sucursal_id}/tendencias")
def tendencias(sucursal_id: str, desde: date | None = Query(default=None), hasta: date | None = Query(default=None),
               categoria: str | None = Query(default=None, max_length=80),
               sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.analizar_tendencias(actor, empresa, sucursal_id, desde=desde, hasta=hasta, categoria=categoria)


@router.post("/sucursales/{sucursal_id}/eventos")
def registrar_evento(sucursal_id: str, datos: EventoLocalNuevo,
                     sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.registrar_evento_local(
            actor, empresa, sucursal_id, datos.titulo, datos.organizador, datos.fecha_inicio,
            fecha_fin=datos.fecha_fin, url=datos.url, vigencia_hasta=datos.vigencia_hasta,
            capacidad_publicada=datos.capacidad_publicada,
        )


@router.post("/eventos/{evento_id}/propuestas")
def proponer_actividad(evento_id: str, datos: PropuestaEventoNueva, idempotency_key: str | None = Header(default=None),
                       sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.proponer_actividad_evento(
            actor, empresa, evento_id, datos.titulo_actividad, aforo=datos.aforo,
            costo_fijo_clp=datos.costo_fijo_clp, contribucion_unitaria_clp=datos.contribucion_unitaria_clp,
            turnos_requeridos=datos.turnos_requeridos, stock_apto_verificado=datos.stock_apto_verificado, clave=clave,
        )


@router.post("/propuestas-evento/{propuesta_id}/decision")
def decidir_propuesta_evento(propuesta_id: str, datos: DecisionBooleana,
                             sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.decidir_propuesta_evento(actor, empresa, propuesta_id, datos.aprobar, datos.motivo)


@router.post("/eventos/{evento_id}/cancelar")
def cancelar_evento(evento_id: str, datos: Motivo,
                    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion, InteligenciaMercado) as (mi, actor, empresa):
        return mi.cancelar_evento_local(actor, empresa, evento_id, datos.motivo)
