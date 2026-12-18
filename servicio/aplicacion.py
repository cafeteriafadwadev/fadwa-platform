"""Composición de la aplicación de Fadwa (base tomada de la plataforma de Herencia).

Solo monta lo reutilizable: acceso (sesión, 2FA TOTP, Google), roles, productos y
stock, y facturas de proveedor. La empresa se define por variables de entorno
(EMPRESA_ID, EMPRESA_NOMBRE); sin ellas arranca con la empresa sintética de las
pruebas. No hay datos ni identidad de otra empresa en este árbol.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]
for _ruta in (_RAIZ, _RAIZ / "core" / "incremento1"):
    if (_s := str(_ruta)) not in sys.path:
        sys.path.insert(0, _s)

import psycopg  # noqa: E402
from fastapi import FastAPI, HTTPException, Request, Response  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from nucleo.empresa import Empresa  # noqa: E402
from nucleo.servicio import Nucleo  # noqa: E402

from . import core_perimetro, google_oidc, idempotencia, observabilidad, seguridad  # noqa: E402
from .configuracion import Configuracion, cargar_desde_entorno  # noqa: E402
from .migracion import aplicar_migraciones, migraciones_pendientes  # noqa: E402

NOMBRE_COOKIE_SESION = "sid"


class ErrorArranque(Exception):
    """El proceso no arranca (regla de plataforma incumplida)."""


@dataclass
class Aplicacion:
    nucleo: Nucleo


def empresa_desde_config(config: Configuracion | None) -> Empresa:
    """Empresa del núcleo desde el entorno; sin configuración, la sintética de pruebas."""
    if config is None or not (config.empresa_id and config.empresa_nombre):
        return Nucleo().empresa
    return Empresa(
        id=config.empresa_id.strip(),
        nombre=config.empresa_nombre.strip(),
        es_sintetico=bool(config.empresa_es_sintetica) if config.empresa_es_sintetica is not None else False,
    )


def construir_aplicacion(nucleo: Nucleo | None = None) -> Aplicacion:
    return Aplicacion(nucleo=nucleo or Nucleo())


def _preparar_base_de_datos(config: Configuracion, aplicacion: Aplicacion) -> None:
    """Migra (con advisory lock) y asegura los usuarios iniciales; nada destructivo."""
    assert config.database_url is not None
    try:
        if config.migrar_al_arrancar:
            aplicar_migraciones(config.database_url)
        else:
            pendientes = migraciones_pendientes(config.database_url)
            if pendientes:
                raise ErrorArranque(
                    "hay migraciones pendientes y MIGRAR_AL_ARRANCAR=0: ejecutar "
                    "`python -m servicio.migrar` antes de desplegar (" + ", ".join(pendientes) + ")"
                )
        with psycopg.connect(config.database_url) as conexion:
            seguridad.asegurar_admin_inicial(
                conexion,
                empresa_id=aplicacion.nucleo.empresa.id,
                admin_usuario=config.admin_usuario,
                admin_clave=config.admin_clave,
            )
            seguridad.asegurar_super_admin_inicial(
                conexion, aplicacion.nucleo.empresa.id, config.super_admin_usuario, config.super_admin_email
            )
            if config.admin_email and config.admin_usuario:
                seguridad.vincular_email(conexion, config.admin_usuario, config.admin_email)
            conexion.commit()
    except RuntimeError as error:
        raise ErrorArranque(str(error))
    except psycopg.OperationalError as error:
        raise ErrorArranque(f"no se pudo conectar a la base de datos: {error}")


from .rutas import acceso  # noqa: E402
from .rutas import facturas_proveedor as rutas_facturas  # noqa: E402
from .rutas import estaticos as rutas_estaticos  # noqa: E402
from .rutas import fidelizacion as rutas_fidelizacion  # noqa: E402
from .cafeteria import rutas as rutas_cafeteria  # noqa: E402
from .cafeteria import rutas_abastecimiento  # noqa: E402
from .cafeteria import rutas_caja  # noqa: E402
from .cafeteria import rutas_custodia  # noqa: E402
from .cafeteria import rutas_avisos  # noqa: E402
from .cafeteria import rutas_inventario  # noqa: E402
from .cafeteria import rutas_ciclo_vida  # noqa: E402
from .cafeteria import rutas_inteligencia_interna  # noqa: E402
from .cafeteria import rutas_inteligencia_mercado  # noqa: E402
from .cafeteria import rutas_correcciones  # noqa: E402
from .cafeteria import rutas_financiamiento  # noqa: E402
from .cafeteria import rutas_fidelizacion_ledger  # noqa: E402
from .cafeteria import rutas_conciliacion_getnet  # noqa: E402
from .cafeteria import rutas_descongelacion  # noqa: E402
from .cafeteria import rutas_contabilidad, rutas_personal  # noqa: E402
from .cafeteria import rutas_credito  # noqa: E402
from .cafeteria import rutas_memoria  # noqa: E402
from .cafeteria import rutas_documentos_venta  # noqa: E402
from .cafeteria import rutas_experimentacion  # noqa: E402
from .cafeteria import rutas_operabilidad  # noqa: E402
from .cafeteria import rutas_promociones  # noqa: E402
from .cafeteria import rutas_simulacion_precios  # noqa: E402
from .cafeteria import rutas_precios  # noqa: E402
from .cafeteria import rutas_encargos  # noqa: E402
from .cafeteria import rutas_pagos_proveedores  # noqa: E402
from .rutas import perimetro as rutas_perimetro  # noqa: E402
from .rutas import productos as rutas_productos  # noqa: E402
from .public import rutas as rutas_public  # noqa: E402


def _json(status: int, contenido: dict) -> Response:
    return Response(content=json.dumps(contenido, ensure_ascii=False), status_code=status, media_type="application/json")


def crear_app(aplicacion: Aplicacion | None = None, configuracion: Configuracion | None = None) -> FastAPI:
    if aplicacion is None:
        aplicacion = construir_aplicacion(nucleo=Nucleo(empresa=empresa_desde_config(configuracion)))
    observabilidad.configurar_logging()
    exponer_docs = not (configuracion and configuracion.cookie_segura)
    app = FastAPI(
        title="fadwa-plataforma-api",
        version="0.1.0",
        docs_url="/docs" if exponer_docs else None,
        redoc_url="/redoc" if exponer_docs else None,
        openapi_url="/openapi.json" if exponer_docs else None,
    )
    app.state.aplicacion = aplicacion
    app.state.configuracion = configuracion
    if configuracion is not None and configuracion.database_url:
        _preparar_base_de_datos(configuracion, aplicacion)
        app.state.database_url = configuracion.database_url
        if configuracion.tareas_de_fondo and configuracion.vapid_private_key:
            from .cafeteria import push
            claves_push = push.ClavesVapid.desde_entorno(configuracion.vapid_private_key, configuracion.vapid_subject)
            app.state.hilo_push = push.iniciar_hilo(configuracion.database_url, claves_push)
    logging.getLogger("servicio.sesion").info(
        "nucleo_empresa id=%s nombre=%s sintetica=%s",
        aplicacion.nucleo.empresa.id, aplicacion.nucleo.empresa.nombre, aplicacion.nucleo.empresa.es_sintetico,
    )
    app.state.freno_logins = seguridad.FrenoDeLogins()
    app.state.estados_oauth = google_oidc.EstadosOAuth()
    app.state.pendientes_mfa = google_oidc.PendientesMfa()
    from .public import limite as limite_publico
    app.state.limite_publico = limite_publico.LimitadorPublico(
        max_pedidos_min=getattr(configuracion, "public_orders_rate_max", limite_publico.DEFAULT_ORDERS_RATE_MAX),
        max_lecturas_min=getattr(configuracion, "public_read_rate_max", limite_publico.DEFAULT_READ_RATE_MAX),
    )
    app.state.monitor_abuso_publico = limite_publico.MonitorAbusoPublico(
        umbral=getattr(configuracion, "public_abuse_alert_umbral", limite_publico.DEFAULT_ABUSE_ALERT_UMBRAL),
    )

    if configuracion is not None and (configuracion.origen_front or configuracion.origen_landing):
        from fastapi.middleware.cors import CORSMiddleware

        origenes_cors = []
        if configuracion.origen_front:
            origenes_cors.extend(o.strip() for o in configuracion.origen_front.split(",") if o.strip())
        if configuracion.origen_landing:
            origenes_cors.extend(o.strip() for o in configuracion.origen_landing.split(",") if o.strip())
        # Deduplicar preservando orden
        vistos: set[str] = set()
        origenes = [o for o in origenes_cors if not (o in vistos or vistos.add(o))]
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origenes,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        locales = ("127.0.0.1", "localhost", "::1")
        if configuracion.origen_front:
            origenes_front = [o.strip() for o in configuracion.origen_front.split(",") if o.strip()]
            if not configuracion.cookie_segura and any(not any(l in o for l in locales) for o in origenes_front):
                raise ErrorArranque("ORIGEN_FRONT ajeno exige COOKIE_SEGURA=1 (cookie SameSite=None requiere Secure)")

    @app.middleware("http")
    async def origin_de_mutaciones(request, call_next):
        config = app.state.configuracion
        if config is not None and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            permitidos: set[str] = set()
            if config.origen_front:
                permitidos.update(o.strip() for o in config.origen_front.split(",") if o.strip())
            if config.origen_landing:
                permitidos.update(o.strip() for o in config.origen_landing.split(",") if o.strip())
            if permitidos:
                origin = request.headers.get("origin")
                if origin and origin not in permitidos:
                    return JSONResponse(status_code=403, content={"detail": "acceso denegado"})
        return await call_next(request)

    @app.middleware("http")
    async def hora_sin_conexion(request, call_next):
        """RF-062 (ADR-0018): una acción de caja hecha sin internet llega con la hora en que se hizo."""
        from .cafeteria import sin_conexion

        texto = request.headers.get(sin_conexion.CABECERA)
        if not texto or request.method != "POST":
            return await call_next(request)
        try:
            cuando = sin_conexion.leer(texto)
        except sin_conexion.HoraInvalida as error:
            return JSONResponse(status_code=422, content={"detail": {"codigo": "hora_sin_conexion", "detalle": str(error)}})
        marca = sin_conexion.OCURRIDO.set(cuando)
        try:
            return await call_next(request)
        finally:
            sin_conexion.OCURRIDO.reset(marca)

    @app.middleware("http")
    async def cabeceras_seguras(request, call_next):
        respuesta = await call_next(request)
        respuesta.headers["X-Content-Type-Options"] = "nosniff"
        respuesta.headers["X-Frame-Options"] = "DENY"
        respuesta.headers["Referrer-Policy"] = "no-referrer"
        if "cache-control" not in respuesta.headers:
            respuesta.headers["Cache-Control"] = "no-store"
        config = app.state.configuracion
        if config is not None and config.cookie_segura:
            respuesta.headers["Strict-Transport-Security"] = "max-age=31536000"
        return respuesta

    @app.get("/salud")
    def salud() -> dict:
        return {"estado": "ok"}

    @app.get("/readiness")
    def readiness() -> dict:
        """Consulta real a la base y a las migraciones; 503 si no responde."""
        database_url = getattr(app.state, "database_url", None)
        if not database_url:
            raise HTTPException(status_code=503, detail="base de datos no configurada")
        try:
            with psycopg.connect(database_url, connect_timeout=5) as conexion:
                conexion.execute("SELECT 1")
                (n,) = conexion.execute("SELECT count(*) FROM schema_migrations").fetchone()
        except psycopg.Error:
            raise HTTPException(status_code=503, detail="la base de datos no responde")
        return {"estado": "listo", "migraciones": n, "perimetro": core_perimetro.estado()["modo"]}

    app.include_router(acceso.router)
    app.include_router(rutas_facturas.router)
    app.include_router(rutas_productos.router)
    app.include_router(rutas_fidelizacion.router)
    app.include_router(rutas_cafeteria.router)
    app.include_router(rutas_abastecimiento.router)
    app.include_router(rutas_caja.router)
    app.include_router(rutas_custodia.router)
    app.include_router(rutas_avisos.router)
    app.include_router(rutas_inventario.router)
    app.include_router(rutas_ciclo_vida.router)
    app.include_router(rutas_inteligencia_interna.router)
    app.include_router(rutas_inteligencia_mercado.router)
    app.include_router(rutas_correcciones.router)
    app.include_router(rutas_financiamiento.router)
    app.include_router(rutas_fidelizacion_ledger.router)
    app.include_router(rutas_descongelacion.router)
    app.include_router(rutas_contabilidad.router)
    app.include_router(rutas_personal.router)
    app.include_router(rutas_conciliacion_getnet.router)
    app.include_router(rutas_experimentacion.router)
    app.include_router(rutas_operabilidad.router)
    app.include_router(rutas_promociones.router)
    app.include_router(rutas_simulacion_precios.router)
    app.include_router(rutas_memoria.router)
    app.include_router(rutas_credito.router)
    app.include_router(rutas_documentos_venta.router)
    app.include_router(rutas_precios.router)
    app.include_router(rutas_encargos.router)
    app.include_router(rutas_pagos_proveedores.router)
    app.include_router(rutas_estaticos.router)
    app.include_router(rutas_perimetro.router)
    app.include_router(rutas_public.router)

    @app.exception_handler(RequestValidationError)
    async def manejar_validacion(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errores = [{"type": e.get("type"), "loc": list(e.get("loc", ())), "msg": e.get("msg")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errores})

    @app.exception_handler(psycopg.IntegrityError)
    async def manejar_integridad(_request: Request, _exc: psycopg.IntegrityError) -> Response:
        return _json(409, {"detail": "conflicto de integridad"})

    @app.exception_handler(idempotencia.ConflictoIdempotencia)
    async def manejar_conflicto_idempotencia(_request: Request, exc: idempotencia.ConflictoIdempotencia) -> Response:
        return _json(409, {"detail": str(exc)})

    @app.exception_handler(seguridad.ErrorPermiso)
    async def manejar_permiso(_request: Request, _exc: seguridad.ErrorPermiso) -> Response:
        return _json(403, {"detail": "acceso denegado"})

    observabilidad.instalar(app)
    return app


def main(configuracion: Configuracion | None = None) -> None:
    import uvicorn

    from . import entorno

    entorno.cargar()  # .env universal del workspace; no pisa variables reales ni carga en Railway/CI
    configuracion = configuracion or cargar_desde_entorno()
    try:
        app = crear_app(configuracion=configuracion)
    except ErrorArranque as error:
        raise SystemExit(f"el proceso no arranca: {error}")
    uvicorn.run(app, host=configuracion.host, port=configuracion.puerto)
