"""Notificaciones en el teléfono con Web Push (RFC 8030, cifrado RFC 8291, VAPID RFC 8292) · ADR-0011.

Web Push es el estándar de los navegadores: cada navegador (Chrome en Android, Safari en iPhone con la app
agregada a la pantalla de inicio, Edge, Firefox) entrega el mensaje con su propio servicio de push, sin
proveedor contratado. El servidor firma con un par de claves VAPID propio (VAPID_PUBLIC_KEY /
VAPID_PRIVATE_KEY, solo en la configuración del servidor) y cifra cada mensaje para el teléfono destino.

Seguridad: el servidor hace POST a la dirección que entrega el navegador; solo se aceptan servicios de push
conocidos (lista `SERVICIOS_PUSH`) para que nadie use el servidor para llamar a otras direcciones.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import struct
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import psycopg
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_log = logging.getLogger("fadwa.push")

# Servicios de push de los navegadores (dominio exacto o subdominio).
SERVICIOS_PUSH = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com",
                  "push.apple.com", "notify.windows.com")


def b64u(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def desde_b64u(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def endpoint_permitido(endpoint: str) -> bool:
    try:
        partes = urlsplit(endpoint)
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    return (partes.scheme == "https" and partes.port in (None, 443) and not partes.username
            and any(host == s or host.endswith("." + s) for s in SERVICIOS_PUSH))


def _hkdf(sal: bytes, ikm: bytes, info: bytes, largo: int) -> bytes:
    prk = hmac.new(sal, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:largo]


def cifrar(mensaje: bytes, p256dh: str, auth: str, *, privada_efimera: ec.EllipticCurvePrivateKey | None = None,
           sal: bytes | None = None) -> bytes:
    """Cuerpo cifrado aes128gcm para un suscriptor (RFC 8291 §3-4), un solo registro."""
    ua_publica = desde_b64u(p256dh)
    secreto_auth = desde_b64u(auth)
    privada = privada_efimera or ec.generate_private_key(ec.SECP256R1())
    as_publica = privada.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    compartido = privada.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_publica))
    ikm = _hkdf(secreto_auth, compartido, b"WebPush: info\x00" + ua_publica + as_publica, 32)
    sal = sal or os.urandom(16)
    cek = _hkdf(sal, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(sal, ikm, b"Content-Encoding: nonce\x00", 12)
    cifrado = AESGCM(cek).encrypt(nonce, mensaje + b"\x02", None)
    return sal + struct.pack(">IB", 4096, len(as_publica)) + as_publica + cifrado


@dataclass(frozen=True)
class ClavesVapid:
    privada: ec.EllipticCurvePrivateKey
    asunto: str

    @classmethod
    def desde_entorno(cls, privada_b64u: str | None, asunto: str | None) -> "ClavesVapid | None":
        if not privada_b64u:
            return None
        valor = int.from_bytes(desde_b64u(privada_b64u), "big")
        return cls(ec.derive_private_key(valor, ec.SECP256R1()), asunto or "mailto:soporte@invalid.example")

    @property
    def publica(self) -> str:
        return b64u(self.privada.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    def cabecera(self, endpoint: str, ahora: float | None = None) -> str:
        p = urlsplit(endpoint)
        encabezado = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        reclamos = b64u(json.dumps({"aud": f"{p.scheme}://{p.netloc}", "exp": int((ahora or time.time()) + 12 * 3600),
                                    "sub": self.asunto}, separators=(",", ":")).encode())
        firmado = f"{encabezado}.{reclamos}".encode()
        r, s = decode_dss_signature(self.privada.sign(firmado, ec.ECDSA(hashes.SHA256())))
        firma = b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={encabezado}.{reclamos}.{firma}, k={self.publica}"


def generar_claves() -> tuple[str, str]:
    """(privada, pública) en base64url, para VAPID_PRIVATE_KEY y VAPID_PUBLIC_KEY."""
    privada = ec.generate_private_key(ec.SECP256R1())
    numero = privada.private_numbers().private_value.to_bytes(32, "big")
    return b64u(numero), ClavesVapid(privada, "").publica


class EmisorPush:
    def __init__(self, claves: ClavesVapid, transporte: httpx.BaseTransport | None = None):
        self.claves = claves
        self._http = httpx.Client(transport=transporte, timeout=15, follow_redirects=False)

    def enviar(self, endpoint: str, p256dh: str, auth: str, carga: dict) -> int:
        """Devuelve el código HTTP del servicio de push (201 = aceptado)."""
        if not endpoint_permitido(endpoint):
            return 400
        cuerpo = cifrar(json.dumps(carga, ensure_ascii=False).encode(), p256dh, auth)
        r = self._http.post(endpoint, content=cuerpo, headers={
            "Authorization": self.claves.cabecera(endpoint), "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "high"})
        return r.status_code


def _destinatarios(conexion, empresa_id: str, rol: str, sucursal_id: str | None) -> list[tuple]:
    return conexion.execute(
        "SELECT DISTINCT s.endpoint, s.p256dh, s.auth FROM push_suscripciones s JOIN membresias m "
        "ON m.usuario_id = s.usuario_id AND m.empresa_id = s.empresa_id WHERE s.empresa_id = %s AND m.rol = %s "
        "AND (m.sucursal_id IS NULL OR %s::text IS NULL OR m.sucursal_id = %s)",
        (empresa_id, rol, sucursal_id, sucursal_id)).fetchall()


def despachar(conexion: psycopg.Connection, emisor: EmisorPush, limite: int = 50) -> dict:
    """Envía al teléfono los avisos aún no procesados. Cada aviso se procesa una sola vez; una suscripción
    vencida (404/410) se borra. Errores de red cuentan como fallidos, sin detener el resto."""
    total = {"avisos": 0, "enviados": 0, "fallidos": 0}
    for _ in range(limite):
        with conexion.transaction():
            fila = conexion.execute(
                "SELECT n.empresa_id, n.id, n.destinatario_rol, n.sucursal_id, n.titulo, n.texto, n.enlace FROM notificaciones n "
                "WHERE n.canal = 'app' AND NOT EXISTS (SELECT 1 FROM notificacion_push p WHERE p.empresa_id = n.empresa_id "
                "AND p.notificacion_id = n.id) ORDER BY n.creado_en LIMIT 1 FOR UPDATE OF n SKIP LOCKED").fetchone()
            if fila is None:
                break
            empresa_id, nid, rol, sucursal_id, titulo, texto, enlace = fila
            enviados = fallidos = 0
            for endpoint, p256dh, auth in _destinatarios(conexion, empresa_id, rol, sucursal_id):
                try:
                    codigo = emisor.enviar(endpoint, p256dh, auth, {"titulo": titulo, "texto": texto, "enlace": enlace, "id": nid})
                except httpx.HTTPError as error:
                    codigo = 0
                    _log.warning("push %s sin conexión: %s", nid, type(error).__name__)
                if 200 <= codigo < 300:
                    enviados += 1
                else:
                    fallidos += 1
                    if codigo in (404, 410):
                        conexion.execute("DELETE FROM push_suscripciones WHERE endpoint = %s", (endpoint,))
            conexion.execute("INSERT INTO notificacion_push (empresa_id, notificacion_id, enviados, fallidos) VALUES (%s, %s, %s, %s)",
                             (empresa_id, nid, enviados, fallidos))
            total["avisos"] += 1
            total["enviados"] += enviados
            total["fallidos"] += fallidos
    return total


def iniciar_hilo(database_url: str, claves: ClavesVapid, intervalo_segundos: int = 15) -> threading.Thread:
    """Hilo de fondo: revisa avisos nuevos cada `intervalo_segundos`. Solo lo enciende el arranque real."""
    def bucle():
        emisor = EmisorPush(claves)
        while True:
            time.sleep(intervalo_segundos)
            try:
                with psycopg.connect(database_url, autocommit=True) as conexion:
                    despachar(conexion, emisor)
            except Exception:  # noqa: BLE001 — el hilo no debe morir; el siguiente ciclo reintenta
                _log.exception("despachador de notificaciones push")

    hilo = threading.Thread(target=bucle, name="avisos-push", daemon=True)
    hilo.start()
    return hilo
