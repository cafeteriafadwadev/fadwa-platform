"""API de Cafetería Fadwa (Incremento 1): cuentas, líneas, comandas, entregas, pagos, guías y bajas.

La empresa sale de la sesión y el ámbito de las membresías del usuario (RF-002): el
cliente nunca elige la empresa. Las mutaciones exigen `Idempotency-Key` (RF-004).
Errores: 404 inexistente o ajeno, 403 sin permiso, 409 transición inválida, versión
o clave reutilizada con otro contenido.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request

from .. import idempotencia
from ..core.permisos import Denegado, NoEncontrado, SegundoFactorRequerido, cargar_actor, exigir_segundo_factor
from ..rutas import comun
from ..public import mesa_qr
from ..totp_qr import uri_a_svg
from .operacion import ConflictoVersion, Nucleo, TransicionInvalida

router = APIRouter(prefix="/cafeteria")


@contextmanager
def _nucleo(sesion, conexion, clase=Nucleo):
    conexion.commit()  # cierra la transacción de la validación de sesión
    conexion.autocommit = True
    actor = cargar_actor(conexion, sesion.usuario_id)
    try:
        exigir_segundo_factor(conexion, actor)
    except SegundoFactorRequerido as error:
        raise HTTPException(status_code=403, detail={"codigo": "segundo_factor_requerido", "detalle": str(error)})
    try:
        yield clase(conexion), actor, sesion.empresa_id
    except NoEncontrado:
        raise HTTPException(status_code=404, detail="no_encontrado")
    except Denegado as error:
        raise HTTPException(status_code=403, detail=str(error))
    except ConflictoVersion as error:
        raise HTTPException(status_code=409, detail={"codigo": "conflicto_version", "detalle": str(error)})
    except idempotencia.ConflictoIdempotencia as error:
        raise HTTPException(status_code=409, detail={"codigo": "clave_reutilizada", "detalle": str(error)})
    except TransicionInvalida as error:
        raise HTTPException(status_code=409, detail={"codigo": "transicion_invalida", "detalle": str(error)})


@router.post("/catalogo/publicar")
def publicar_catalogo_publico(datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                              sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.publicar_catalogo_publico(actor, empresa, datos.get("sucursal_id", ""), datos.get("motivo", ""), clave=clave)


@router.post("/mesas/{mesa_id}/qr")
def gestionar_qr_mesa(mesa_id: str, request: Request, datos: dict = Body(...),
                      sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """ADR-0020. `emitir` (administración, gerencia) rota el QR y devuelve token y PIN una sola vez; no es idempotente a
    propósito (guardar la respuesta dejaría el PIN en claro). `cerrar` y `abrir` (caja, administración, gerencia) sí lo son."""
    secreto = getattr(request.app.state.configuracion, "mesa_qr_secret", None)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        try:
            r = mesa_qr.gestionar(n, secreto, actor, empresa, datos.get("sucursal_id", ""), mesa_id, datos.get("accion", ""))
        except mesa_qr.ErrorPublico as error:
            raise HTTPException(status_code=error.estado, detail={"codigo": error.codigo, "detalle": error.mensaje})
    if "token" in r:
        # Con la landing configurada, el QR listo para imprimir. Se devuelve una sola vez, igual que el PIN.
        landing = (getattr(request.app.state.configuracion, "origen_landing", None) or "").split(",")[0].rstrip("/")
        if landing:
            r["enlace"] = f"{landing}/carta.html?m={r['token']}"
            r["qr_svg"] = "data:image/svg+xml;base64," + base64.b64encode(uri_a_svg(r["enlace"])).decode("ascii")
    return r


@router.post("/sucursales/{sucursal_id}/productos/{producto_id}/precio")
def cambiar_precio(sucursal_id: str, producto_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """Gerencia cambia el precio de un producto en una sucursal. Caja y cocina lo usan ya; el público, al publicar la carta."""
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    precio = datos.get("precio_clp")
    if isinstance(precio, bool) or not isinstance(precio, int):
        raise HTTPException(status_code=422, detail="precio_clp debe ser un entero en pesos")
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.cambiar_precio(actor, empresa, sucursal_id, producto_id, precio, str(datos.get("motivo", "")), clave=clave)


@router.get("/sucursales/{sucursal_id}/carta-publica")
def estado_carta_publica(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.estado_carta_publica(actor, empresa, sucursal_id)


@router.get("/sucursales/{sucursal_id}/mesas-qr")
def estado_qr_mesas(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.estado_qr_mesas(actor, empresa, sucursal_id)


@router.post("/cuentas")
def abrir_cuenta(datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                 sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.abrir_cuenta(actor, empresa, datos.get("sucursal_id", ""), datos.get("modalidad", ""),
                              mesa_id=datos.get("mesa_id"), responsable=datos.get("responsable"),
                              cliente_id=datos.get("cliente_id"), clave=clave)


@router.get("/cuentas/{cuenta_id}")
def ver_cuenta(cuenta_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.ver_cuenta(actor, empresa, cuenta_id)


@router.post("/cuentas/{cuenta_id}/lineas")
def agregar_lineas(cuenta_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.agregar_lineas(actor, empresa, cuenta_id, datos.get("items", []),
                                version_esperada=datos.get("version_esperada"), clave=clave)


@router.post("/cuentas/{cuenta_id}/comandas")
def enviar_comanda(cuenta_id: str, idempotency_key: str | None = Header(default=None),
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.enviar_comanda(actor, empresa, cuenta_id, clave=clave)


@router.post("/cuentas/{cuenta_id}/pagos")
def registrar_pago(cuenta_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    monto = datos.get("monto_clp", 0)
    # Un monto que no es un entero en pesos es un dato mal formado: 422, no 500.
    if isinstance(monto, bool) or not isinstance(monto, int):
        raise HTTPException(status_code=422, detail="monto_clp debe ser un entero en pesos")
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.registrar_pago(actor, empresa, cuenta_id, datos.get("medio", ""), monto,
                                str(datos.get("referencia_externa", "")), datos.get("estado", "confirmado"), clave=clave)


@router.post("/cuentas/{cuenta_id}/guias")
def registrar_guia(cuenta_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                   sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.registrar_guia_emitida(actor, empresa, cuenta_id, str(datos.get("folio", "")), list(datos.get("unidades", [])),
                                        clave=clave)


@router.post("/unidades/{unidad_id}/preparada")
def marcar_preparada(unidad_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.marcar_preparada(actor, empresa, unidad_id)


@router.post("/unidades/{unidad_id}/entrega")
def confirmar_entrega(unidad_id: str, idempotency_key: str | None = Header(default=None),
                      sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.confirmar_entrega(actor, empresa, unidad_id, clave=clave)


@router.post("/unidades/{unidad_id}/cancelacion")
def cancelar_unidad(unidad_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                    sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.cancelar_unidad(actor, empresa, unidad_id, str(datos.get("motivo", "")),
                                 revision_esperada=datos.get("revision_esperada"), clave=clave)


@router.post("/unidades/{unidad_id}/baja")
def dar_de_baja(unidad_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    motivo = str(datos.get("motivo", "")).strip()
    if not motivo:
        raise HTTPException(status_code=422, detail="la baja exige motivo")
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.dar_de_baja_unidad(actor, empresa, unidad_id, motivo, clave=clave)


@router.post("/pagos/{pago_id}/reversa")
def revertir_pago(pago_id: str, datos: dict = Body(...), idempotency_key: str | None = Header(default=None),
                  sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    clave = comun.clave_idempotencia_o_400(idempotency_key)
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.revertir_pago(actor, empresa, pago_id, str(datos.get("motivo", "")), clave=clave)


@router.get("/sucursales/{sucursal_id}/carta")
def carta(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.carta(actor, empresa, sucursal_id)


@router.get("/sucursales/{sucursal_id}/mesas")
def mesas(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.mesas(actor, empresa, sucursal_id)


@router.get("/sucursales/{sucursal_id}/cuentas-abiertas")
def cuentas_abiertas(sucursal_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.cuentas_abiertas(actor, empresa, sucursal_id)


@router.get("/sucursales/{sucursal_id}/estaciones/{estacion}/pendientes")
def pendientes(sucursal_id: str, estacion: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> list:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.pendientes_estacion(actor, empresa, sucursal_id, estacion)


@router.get("/cuentas/{cuenta_id}/detalle")
def detalle(cuenta_id: str, sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        return n.detalle_cuenta(actor, empresa, cuenta_id)


@router.get("/yo")
def yo(sesion=Depends(comun.requerir_sesion), conexion=Depends(comun.conexion)) -> dict:
    """Ámbitos del usuario para que la pantalla ofrezca solo sus sucursales y estaciones."""
    with _nucleo(sesion, conexion) as (n, actor, empresa):
        sucursales = conexion.execute(
            "SELECT id, nombre FROM sucursales WHERE empresa_id = %s AND pos_habilitado ORDER BY nombre", (empresa,)
        ).fetchall()
        visibles = [{"sucursal_id": s, "nombre": nom} for s, nom in sucursales
                    if any(m.empresa_id == empresa and m.sucursal_id in (None, s) for m in actor.membresias)]
        return {"usuario": sesion.nombre, "roles": sorted({m.rol for m in actor.membresias if m.empresa_id == empresa}),
                "sucursales": visibles}
