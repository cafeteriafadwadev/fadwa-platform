"""Notificaciones al teléfono con Web Push (ADR-0011): cifrado RFC 8291, firma VAPID RFC 8292, lista de
servicios permitidos. Sin red: los envíos usan un transporte HTTP falso."""
from __future__ import annotations

import base64
import json
import os

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from servicio.cafeteria import push


def _telefono():
    """Claves que generaría el navegador del teléfono."""
    privada = ec.generate_private_key(ec.SECP256R1())
    publica = privada.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = os.urandom(16)
    return privada, push.b64u(publica), push.b64u(auth)


def _descifrar(cuerpo: bytes, privada, p256dh: str, auth: str) -> bytes:
    """Lo que hace el navegador al recibir (RFC 8291), para comprobar el cifrado de punta a punta."""
    sal, rs, idlen = cuerpo[:16], int.from_bytes(cuerpo[16:20], "big"), cuerpo[20]
    as_publica = cuerpo[21:21 + idlen]
    assert rs == 4096 and idlen == 65
    compartido = privada.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_publica))
    ikm = push._hkdf(push.desde_b64u(auth), compartido, b"WebPush: info\x00" + push.desde_b64u(p256dh) + as_publica, 32)
    cek = push._hkdf(sal, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = push._hkdf(sal, ikm, b"Content-Encoding: nonce\x00", 12)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    plano = AESGCM(cek).decrypt(nonce, cuerpo[21 + idlen:], None)
    assert plano.endswith(b"\x02")
    return plano[:-1]


@pytest.mark.rf("RF-078")
def test_el_mensaje_cifrado_solo_lo_abre_el_telefono_destino():
    privada, p256dh, auth = _telefono()
    cuerpo = push.cifrar("Retiro: $20.000".encode(), p256dh, auth)
    assert b"20.000" not in cuerpo
    assert _descifrar(cuerpo, privada, p256dh, auth) == "Retiro: $20.000".encode()
    otro, _, _ = _telefono()
    with pytest.raises(Exception):
        _descifrar(cuerpo, otro, p256dh, auth)


@pytest.mark.rf("RF-078")
def test_firma_vapid_valida_para_el_servicio_de_push():
    privada_b64, publica_b64 = push.generar_claves()
    claves = push.ClavesVapid.desde_entorno(privada_b64, "mailto:sintetico@invalid.example")
    assert claves.publica == publica_b64 and len(push.desde_b64u(publica_b64)) == 65
    cabecera = claves.cabecera("https://fcm.googleapis.com/fcm/send/abc", ahora=1_000_000)
    token = cabecera.split("t=")[1].split(",")[0]
    assert cabecera.endswith(f"k={publica_b64}")
    h, c, f = token.split(".")
    reclamos = json.loads(push.desde_b64u(c))
    assert reclamos == {"aud": "https://fcm.googleapis.com", "exp": 1_000_000 + 12 * 3600, "sub": "mailto:sintetico@invalid.example"}
    firma = push.desde_b64u(f)
    publica = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.desde_b64u(publica_b64))
    publica.verify(encode_dss_signature(int.from_bytes(firma[:32], "big"), int.from_bytes(firma[32:], "big")),
                   f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))
    assert push.ClavesVapid.desde_entorno(None, None) is None


def test_solo_se_llama_a_servicios_de_push_conocidos():
    assert push.endpoint_permitido("https://fcm.googleapis.com/fcm/send/x")
    assert push.endpoint_permitido("https://web.push.apple.com/QGx")
    assert push.endpoint_permitido("https://updates.push.services.mozilla.com/wpush/v2/x")
    for malo in ("http://fcm.googleapis.com/x", "https://fcm.googleapis.com.evil.example/x", "https://127.0.0.1/x",
                 "https://user@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "https://evilpush.apple.com.example/x",
                 "https://intranet.local/push", "nada"):
        assert not push.endpoint_permitido(malo), malo
