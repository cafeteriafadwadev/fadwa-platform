"""QR de mesa con token opaco y PIN de presencia (ADR-0020, SDD-17 / RF-050).

El QR no lleva el id de la mesa ni nada legible: lleva un token aleatorio de 256 bits. Platform guarda solo su HMAC y
resuelve la mesa por esa huella. Además cada mesa tiene un PIN de 4 dígitos (guardado solo como HMAC). Un pedido con
mesa exige las dos cosas. Nada de este módulo imprime ni registra el token, el PIN ni el secreto.
"""
from __future__ import annotations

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


def _exigir_secreto(secreto: str | None) -> bytes:
    if not secreto or len(secreto) < SECRETO_MIN:
        raise QrNoConfigurado("MESA_QR_SECRET no está configurado (mínimo 32 caracteres)")
    return secreto.encode("utf-8")


def nuevo_token() -> str:
    """Token de QR: 256 bits aleatorios, sin contenido legible (no revela empresa, sucursal ni mesa)."""
    return secrets.token_urlsafe(32)


def hash_token(secreto: str | None, token: str) -> str:
    """Huella del token. En la base solo se guarda esto: una filtración de la tabla no entrega QR válidos."""
    return hmac.new(_exigir_secreto(secreto), f"tok|{token}".encode("utf-8"), hashlib.sha256).hexdigest()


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
    token = nuevo_token()
    huella = hash_token(secreto, token)
    expira = int(time.time()) + dias * 86400
    with n.c.transaction():
        previa = n.c.execute("SELECT epoca FROM mesas_qr WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s FOR UPDATE",
                             (empresa, sucursal, mesa)).fetchone()
        epoca = (previa[0] + 1) if previa else 1
        pin_hash = _hash_pin(secreto, empresa, sucursal, mesa, epoca, pin)
        if previa:
            n.c.execute("UPDATE mesas_qr SET epoca = %s, pin_hash = %s, token_hash = %s, expira_en = to_timestamp(%s), activo = true, "
                        "fallos = 0, bloqueada_hasta = NULL, actualizado_por = %s, actualizado_en = clock_timestamp() "
                        "WHERE empresa_id = %s AND sucursal_id = %s AND mesa_id = %s",
                        (epoca, pin_hash, huella, expira, actor.usuario_id, empresa, sucursal, mesa))
        else:
            n.c.execute("INSERT INTO mesas_qr (empresa_id, sucursal_id, mesa_id, epoca, pin_hash, token_hash, expira_en, actualizado_por) "
                        "VALUES (%s, %s, %s, %s, %s, %s, to_timestamp(%s), %s)",
                        (empresa, sucursal, mesa, epoca, pin_hash, huella, expira, actor.usuario_id))
        n._auditar(actor, empresa, sucursal, "emitir_qr_mesa", "mesa", mesa, datos={"epoca": epoca, "vigencia_dias": dias})
    return {"mesa_id": mesa, "epoca": epoca, "token": token, "pin": pin, "expira": expira}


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
    fila = conexion.execute(
        "SELECT empresa_id, sucursal_id, mesa_id, epoca, pin_hash, activo, bloqueada_hasta > clock_timestamp(), "
        "expira_en < clock_timestamp() FROM mesas_qr WHERE token_hash = %s", (hash_token(secreto, token),)).fetchone()
    if fila is None:  # token inventado, rotado o nunca emitido: mismo error para no dar pistas
        raise QrInvalido("QR no válido")
    e, s, mesa, epoca = fila[0], fila[1], fila[2], fila[3]
    if e != empresa or s != sucursal_publica:
        raise QrInvalido("QR no válido")
    if fila[7]:
        raise QrInvalido("QR vencido")
    if not fila[5]:
        raise QrCerrado("El canal QR de esta mesa está cerrado")
    if fila[6]:
        raise MesaBloqueada("Mesa bloqueada por intentos fallidos")
    if not _PIN.match(pin or "") or not hmac.compare_digest(_hash_pin(secreto, e, s, mesa, epoca, pin), fila[4]):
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
