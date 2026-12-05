"""Dependencias y auxiliares compartidos de las rutas HTTP (ARC-A01).

Extraídos de las closures de `aplicacion.py`: las dependencias FastAPI
reciben `Request` y leen el estado de la app desde `request.app.state`, así
los módulos de rutas no necesitan capturar la fábrica.
"""
from __future__ import annotations

import logging
import os
import dataclasses
import re
from typing import Iterator

import psycopg
from fastapi import Depends, HTTPException, Request, Response

from .. import roles, seguridad

NOMBRE_COOKIE_SESION = "sid"
# SEC-A05 (#330): transacción OAuth atada al navegador que inició el login.
NOMBRE_COOKIE_OAUTH_TX = "oauth_tx"
NOMBRE_COOKIE_MFA_TX = "mfa_tx"
DETALLE_SESION_EMPRESA_AJENA = "sesion_empresa_ajena"
_log = logging.getLogger("servicio.sesion")


def conexion(request: Request) -> Iterator[psycopg.Connection]:
    # Sin DATABASE_URL en el arranque no hay `app.state.database_url`: se
    # responde 503 «no configurado» (convención de puertos de AGENTS.md) en
    # vez de un 500 por AttributeError (visto en Vercel el 2026-10-30).
    database_url = getattr(request.app.state, "database_url", None)
    if not database_url:
        raise HTTPException(
            status_code=503,
            detail="base de datos no configurada: fija DATABASE_URL en el despliegue",
        )
    with psycopg.connect(database_url) as conn:
        yield conn


# Dueño: lee todo lo que lee la administración del hotel (GET), pero no cambia datos; solo estas
# rutas aceptan escritura (su cuenta y las observaciones a la administración).
RUTAS_DUENO = tuple(re.compile(p) for p in (
    r"^/cuenta(/.*)?$",
    r"^/hotel/observaciones(/.*)?$",
))
_RUTAS_SIN_ELEVAR = re.compile(r"^/(sesion|cuenta)(/.*)?$")

# #362: el rol aseo solo alcanza estas rutas (lista blanca); el resto → 403.
RUTAS_ASEO = tuple(re.compile(p) for p in (
    r"^/sesion$",
    r"^/cuenta(/.*)?$",
    r"^/usuarios/[^/]+/clave$",
    r"^/hotel/aseo$",
    r"^/hotel/habitaciones/[^/]+/limpieza$",
    r"^/hotel/habitaciones/[^/]+/observaciones/[^/]+/atendida$",
    # Corte 1 (#415, #416): incidencias con foto, checklists y «En limpieza» desde el móvil.
    r"^/hotel/habitaciones/[^/]+/en-limpieza$",
    r"^/hotel/incidencias(/[^/]+(/(actualizacion|cierre|evidencias(/[^/]+)?))?)?$",
    r"^/hotel/tareas(/[^/]+/(cierre|subtareas/[^/]+/marcado))?$",
    r"^/hotel/checklists/plantillas$",
    # Comunicados (#418): el personal de aseo los lee y confirma lectura.
    r"^/hotel/comunicados(/[^/]+/lectura)?$",
    # Turnos (#418): el personal ve su rol de turnos y pide cambios.
    r"^/hotel/turnos(/[^/]+/cambio)?$",
    # Biblioteca y sugerencias (#418): el personal lee los documentos de su rol y envía sugerencias.
    r"^/hotel/(biblioteca|sugerencias)$",
    # Activos y mantención preventiva (#418): aseo consulta y marca mantenciones hechas.
    r"^/hotel/activos$",
    r"^/hotel/mantenciones(/[^/]+/realizada)?$",
))


def _exige_enrolado(rol: str) -> bool:
    """El súper administrador nunca opera sin segundo factor. El resto de los roles que lo exigen
    (administración y dueño) lo hacen con MFA_ESTRICTO=1: se activa cuando ya enrolaron su TOTP,
    para no dejar sin acceso a quien aún no lo hizo (#461)."""
    if rol == roles.SUPER_ADMIN:
        return True
    return os.environ.get("MFA_ESTRICTO") == "1" and roles.exige_doble_factor(rol)


def requerir_sesion(
    request: Request,
    response: Response,
    conn=Depends(conexion),
) -> seguridad.SesionActiva:
    sid = request.cookies.get(NOMBRE_COOKIE_SESION)
    if not sid:
        raise HTTPException(status_code=401, detail="sin sesión")
    sesion = seguridad.obtener_sesion_activa(conn, sid)
    if sesion is None:
        raise HTTPException(status_code=401, detail="sesión inválida o vencida")
    # SEC-A04 (#329): en V1 de empresa fija, el límite HTTP niega
    # explícitamente una sesión de otra empresa en lugar de confiar en
    # que la base no puede contenerla (auditoría 2026-11-03). Antes de
    # multiempresa el invariante vive aquí, no en cada consulta.
    # Si el sid quedó de otro núcleo (redeploy / titular↔sintético), se
    # limpia la cookie y se responde un detail ESPECÍFICO (no «sesión
    # inválida» genérico): el front y el log monitor deben poder decir
    # qué falló sin adivinar.
    nucleo_id = request.app.state.aplicacion.nucleo.empresa.id
    if sesion.empresa_id != nucleo_id:
        _log.warning(
            "sesion_empresa_ajena actor=%s sid_empresa=%s nucleo=%s path=%s method=%s",
            sesion.nombre,
            sesion.empresa_id,
            nucleo_id,
            request.url.path,
            request.method,
        )
        seguridad.auditar(
            conn,
            sesion.nombre,
            "sesion",
            request.url.path,
            f"empresa_ajena:{sesion.empresa_id}->{nucleo_id}",
        )
        conn.commit()
        if request.url.path.rstrip("/") == "/sesion" and request.method == "GET":
            # Las cabeceras del `response` inyectado se pierden al lanzar
            # HTTPException: el Set-Cookie de borrado debe viajar en la excepción.
            borrado = Response()
            borrar_cookie_sesion(borrado, request)
            raise HTTPException(
                status_code=401,
                detail=DETALLE_SESION_EMPRESA_AJENA,
                headers={"set-cookie": borrado.headers["set-cookie"]},
            )
        raise seguridad.ErrorPermiso("empresa ajena a la del servicio")
    request.state.actor, request.state.rol = sesion.nombre, sesion.rol  # para los logs (nunca la clave ni la cookie)
    if sesion.rol == roles.ASEO and not any(p.match(request.url.path) for p in RUTAS_ASEO):
        raise seguridad.ErrorPermiso("el rol aseo no tiene acceso a esta operación")
    if _exige_enrolado(sesion.rol) and not _RUTAS_SIN_ELEVAR.match(request.url.path):
        # #461: sin segundo factor activo, estos roles solo alcanzan su sesión y su cuenta (para enrolarlo).
        (con_totp,) = conn.execute("SELECT totp_activado FROM usuarios WHERE id = %s", (sesion.usuario_id,)).fetchone()
        if not con_totp:
            raise seguridad.ErrorPermiso("activa el segundo factor en /cuenta antes de operar")
    if sesion.rol == roles.DUENO:
        ruta = request.url.path
        if request.method in ("GET", "HEAD"):
            # Lectura global: se evalúa como administración del hotel, salvo su propia sesión y cuenta.
            if not _RUTAS_SIN_ELEVAR.match(ruta) and not ruta.startswith("/hotel/observaciones"):
                return dataclasses.replace(sesion, rol=roles.ADMIN_HOTEL)
        elif not any(p.match(ruta) for p in RUTAS_DUENO):
            raise seguridad.ErrorPermiso("el rol dueño es de lectura: deja una observación a la administración")
    return sesion


def _cookie_segura(request: Request) -> bool:
    config = request.app.state.configuracion
    return bool(config and config.cookie_segura)


def fijar_cookie_sesion(response: Response, request: Request, sid: str) -> None:
    """spec-api-v1: en producción (Secure) SameSite=None para Vercel↔Railway;
    en local sin Secure el navegador rechaza SameSite=None: se usa Lax."""
    segura = _cookie_segura(request)
    response.set_cookie(
        NOMBRE_COOKIE_SESION,
        sid,
        httponly=True,
        secure=segura,
        samesite="none" if segura else "lax",
        path="/",
    )


def borrar_cookie_sesion(response: Response, request: Request) -> None:
    # El borrado debe repetir los mismos atributos (Secure/SameSite) o el
    # navegador no elimina la cookie cross-site de producción.
    segura = _cookie_segura(request)
    response.set_cookie(
        NOMBRE_COOKIE_SESION,
        "",
        max_age=0,
        httponly=True,
        secure=segura,
        samesite="none" if segura else "lax",
        path="/",
    )


def borrar_cookie_oauth_tx(response: Response, request: Request) -> None:
    """SEC-A05 (#330): la transacción OAuth se consume con el callback;
    su cookie se elimina en los destinos (mismos atributos que al fijarla)."""
    segura = _cookie_segura(request)
    response.set_cookie(
        NOMBRE_COOKIE_OAUTH_TX,
        "",
        max_age=0,
        httponly=True,
        secure=segura,
        samesite="none" if segura else "lax",
        path="/",
    )


def fijar_cookie_mfa_tx(response: Response, request: Request, tx: str, max_age: int) -> None:
    """C-03: transacción Google→TOTP pendiente (mismos atributos que oauth_tx)."""
    segura = _cookie_segura(request)
    response.set_cookie(
        NOMBRE_COOKIE_MFA_TX, tx, max_age=max_age, httponly=True, secure=segura,
        samesite="none" if segura else "lax", path="/",
    )


def borrar_cookie_mfa_tx(response: Response, request: Request) -> None:
    segura = _cookie_segura(request)
    response.set_cookie(
        NOMBRE_COOKIE_MFA_TX, "", max_age=0, httponly=True, secure=segura,
        samesite="none" if segura else "lax", path="/",
    )


def exigir_admin_hotel(sesion: seguridad.SesionActiva) -> None:
    """Precios, tipos, habitaciones y operación del negocio (servicio/roles.py)."""
    if not roles.es_admin_hotel(sesion.rol):
        raise seguridad.ErrorPermiso("solo administración del hotel")


def exigir_admin_plataforma(sesion: seguridad.SesionActiva) -> None:
    """Usuarios, seguridad y ajustes del sistema (servicio/roles.py)."""
    if not roles.es_admin_plataforma(sesion.rol):
        raise seguridad.ErrorPermiso("solo administración de plataforma")


def exigir_rol(sesion: seguridad.SesionActiva, roles) -> None:
    if sesion.rol not in roles:
        raise seguridad.ErrorPermiso("rol no autorizado")


def clave_idempotencia_o_400(idempotency_key: str | None) -> str:
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="falta la cabecera Idempotency-Key")
    return idempotency_key


def ip_visible(request) -> str:
    """IP del visitante. Sin proxy de confianza se usa el par de la conexión y se
    ignora X-Forwarded-For. Con RAILWAY_ENVIRONMENT o CONFIAR_PROXY=1 se toma el
    último salto, que agrega el proxy."""
    import os
    peer = request.client.host if request.client else "desconocida"
    confiar = bool(os.environ.get("RAILWAY_ENVIRONMENT")) or os.environ.get("CONFIAR_PROXY") == "1"
    if not confiar:
        return peer
    partes = [p.strip() for p in (request.headers.get("x-forwarded-for") or "").split(",") if p.strip()]
    return partes[-1][:64] if partes else peer
