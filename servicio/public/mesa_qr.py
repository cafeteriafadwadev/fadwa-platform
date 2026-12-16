"""QR de mesa firmado y PIN de presencia (ADR-0020, SDD-17 / RF-050).

El QR no lleva el id de la mesa suelto: lleva un token firmado (empresa, sucursal, mesa, época, expiración).
Además cada mesa tiene un PIN de 4 dígitos (guardado solo como HMAC). Un pedido con mesa exige las dos cosas.
Nada de este módulo imprime ni registra el token, el PIN ni el secreto.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time

from ..core.permisos import NoEncontrado

VIGENCIA_DIAS = 180
MAX_FALLOS = 5
BLOQUEO_SEGUNDOS = 600
SECRETO_MIN = 32
_PIN = re.compile(r"^\d{4}$")


class ErrorPublico(Exception):
    """Error de negocio de la API pública: lleva estado HTTP y código estable (nunca detalle interno)."""

    estado = 422
    codigo = "error"

    def __init__(self, mensaje: str = ""):
        super().__init__(mensaje or self.codigo)
        self.mensaje = mensaje or self.codigo


class QrInvalido(ErrorPublico):
    estado, codigo = 422, "qr_invalido"


class QrCerrado(ErrorPublico):
    estado, codigo = 409, "qr_cerrado"


class PinIncorrecto(ErrorPublico):
    estado, codigo = 422, "pin_incorrecto"


class MesaBloqueada(ErrorPublico):
    estado, codigo = 429, "mesa_bloqueada"


class MesaOcupada(ErrorPublico):
    estado, codigo = 409, "mesa_ocupada"


class QrNoConfigurado(ErrorPublico):
    estado, codigo = 503, "qr_no_configurado"


def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode("ascii")


def _b64d(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _exigir_secreto(secreto: str | None) -> bytes:
    if not secreto or len(secreto) < SECRETO_MIN:
        raise QrNoConfigurado("MESA_QR_SECRET no está configurado (mínimo 32 caracteres)")
    return secreto.encode("utf-8")


def firmar(secreto: str | None, empresa: str, sucursal: str, mesa: str, epoca: int, expira: int) -> str:
    clave = _exigir_secreto(secreto)
    cuerpo = _b64("|".join((empresa, sucursal, mesa, str(epoca), str(expira))).encode("utf-8"))
    firma = _b64(hmac.new(clave, cuerpo.encode("ascii"), hashlib.sha256).digest()[:20])
    return f"{cuerpo}.{firma}"


def leer(secreto: str | None, token: str, ahora: float | None = None) -> tuple[str, str, str, int]:
    """Valida firma y caducidad. Devuelve (empresa, sucursal, mesa, época). Cualquier defecto = QrInvalido."""
    clave = _exigir_secreto(secreto)
    try:
        cuerpo, firma = token.split(".", 1)
        esperada = _b64(hmac.new(clave, cuerpo.encode("ascii"), hashlib.sha256).digest()[:20])
        if not hmac.compare_digest(firma, esperada):
            raise QrInvalido("QR no válido")
        empresa, sucursal, mesa, epoca, expira = _b64d(cuerpo).decode("utf-8").split("|")
        if int(expira) < (ahora if ahora is not None else time.time()):
            raise QrInvalido("QR vencido")
        return empresa, sucursal, mesa, int(epoca)
    except QrInvalido:
        raise
    except (ValueError, UnicodeError):
        raise QrInvalido("QR no válido") from None


def _hash_pin(secreto: str | None, empresa: str, sucursal: str, mesa: str, epoca: int, pin: str) -> str:
    clave = _exigir_secreto(secreto)
    return hmac.new(clave, f"pin|{empresa}|{sucursal}|{mesa}|{epoca}|{pin}".encode("utf-8"), hashlib.sha256).hexdigest()


def emitir(n, secreto, actor, empresa: str, sucursal: str, mesa: str, dias: int = VIGENCIA_DIAS) -> dict:
    """Emite (o rota) el QR de una mesa: sube la época, crea PIN nuevo y devuelve token y PIN UNA vez."""
    actor.exigir("rotar_qr_mesa", empresa, sucursal)
    _exigir_secreto(secreto)
    if n.c.execute("SELECT 1 FROM mesas WHERE empresa_id = %s AND sucursal_id = %s AND id = %s", (empresa, sucursal, mesa)).fetchone() is None:
        raise NoEncontrado("recurso no encontrado")
    pin = f"{secrets.randbelow(10000):04d}"
    with n.c.transaction():
        previa = n.c.execute("SELECT epoca FROM mesas_qr WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s FOR UPDATE",
                             (empresa, sucursal, mesa)).fetchone()
        epoca = (previa[0] + 1) if previa else 1
        valores = (_hash_pin(secreto, empresa, sucursal, mesa, epoca, pin), actor.usuario_id)
        if previa:
            n.c.execute("UPDATE mesas_qr SET epoca = %s, pin_hash = %s, activo = true, fallos = 0, bloqueada_hasta = NULL, "
                        "actualizado_por = %s, actualizado_en = clock_timestamp() WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s",
                        (epoca, valores[0], valores[1], empresa, sucursal, mesa))
        else:
            n.c.execute("INSERT INTO mesas_qr (empresa_id, sucursal_id, mesa_id, epoca, pin_hash, actualizado_por) VALUES (%s, %s, %s, %s, %s, %s)",
                        (empresa, sucursal, mesa, epoca, valores[0], valores[1]))
        n._auditar(actor, empresa, sucursal, "emitir_qr_mesa", "mesa", mesa, datos={"epoca": epoca, "vigencia_dias": dias})
    expira = int(time.time()) + dias * 86400
    return {"mesa_id": mesa, "epoca": epoca, "token": firmar(secreto, empresa, sucursal, mesa, epoca, expira),
            "pin": pin, "expira": expira}


def cambiar_canal(n, actor, empresa: str, sucursal: str, mesa: str, activo: bool) -> dict:
    """Cierra o reabre el canal QR de una mesa (caja, administración, gerencia). Idempotente."""
    actor.exigir("cerrar_canal_qr", empresa, sucursal)
    with n.c.transaction():
        fila = n.c.execute("UPDATE mesas_qr SET activo = %s, actualizado_por = %s, actualizado_en = clock_timestamp() "
                           "WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s RETURNING epoca",
                           (activo, actor.usuario_id, empresa, sucursal, mesa)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        n._auditar(actor, empresa, sucursal, "abrir_canal_qr" if activo else "cerrar_canal_qr", "mesa", mesa)
    return {"mesa_id": mesa, "canal_qr": "abierto" if activo else "cerrado"}


def gestionar(n, secreto, actor, empresa: str, sucursal: str, mesa: str, accion: str) -> dict:
    if accion == "emitir":
        return emitir(n, secreto, actor, empresa, sucursal, mesa)
    if accion in ("cerrar", "abrir"):
        return cambiar_canal(n, actor, empresa, sucursal, mesa, accion == "abrir")
    from ..cafeteria.operacion import TransicionInvalida
    raise TransicionInvalida("acción desconocida: usa emitir, cerrar o abrir")


def verificar(conexion, secreto, empresa: str, sucursal_publica: str, token: str, pin: str) -> str:
    """Comprueba token + PIN de un pedido con mesa y devuelve el id de mesa. Los fallos de PIN se cuentan y persisten."""
    e, s, mesa, epoca = leer(secreto, token)
    if e != empresa or s != sucursal_publica:
        raise QrInvalido("QR de otra sucursal")
    fila = conexion.execute(
        "SELECT epoca, pin_hash, activo, bloqueada_hasta > clock_timestamp() FROM mesas_qr "
        "WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s", (e, s, mesa)).fetchone()
    if fila is None or fila[0] != epoca:
        raise QrInvalido("QR rotado o no emitido")
    if not fila[2]:
        raise QrCerrado("El canal QR de esta mesa está cerrado")
    if fila[3]:
        raise MesaBloqueada("Mesa bloqueada por intentos fallidos")
    if not _PIN.match(pin or "") or not hmac.compare_digest(_hash_pin(secreto, e, s, mesa, epoca, pin), fila[1]):
        # Un UPDATE atómico cuenta el fallo y, al llegar al límite, bloquea (autocommit: persiste aunque se rechace el pedido).
        bloqueada = conexion.execute(
            "UPDATE mesas_qr SET fallos = CASE WHEN fallos + 1 >= %s THEN 0 ELSE fallos + 1 END, "
            "bloqueada_hasta = CASE WHEN fallos + 1 >= %s THEN clock_timestamp() + make_interval(secs => %s) ELSE bloqueada_hasta END "
            "WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s RETURNING bloqueada_hasta > clock_timestamp()",
            (MAX_FALLOS, MAX_FALLOS, BLOQUEO_SEGUNDOS, e, s, mesa)).fetchone()
        if bloqueada and bloqueada[0]:
            raise MesaBloqueada("Mesa bloqueada por intentos fallidos")
        raise PinIncorrecto("PIN incorrecto")
    conexion.execute("UPDATE mesas_qr SET fallos = 0 WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s AND fallos > 0", (e, s, mesa))
    return mesa
