"""Envío de avisos por WhatsApp Business Platform (Cloud API de Meta) · Incremento 3, RF-078 / D-12, ADR-0011.

Los avisos nacen en `notificaciones` dentro de la transacción del negocio (p. ej. el retiro de caja). Este
despachador los envía después, con una plantilla aprobada por Meta, y deja cada intento en
`notificacion_envios` (solo inserción). Un aviso enviado no se vuelve a enviar; uno fallido se reintenta hasta
`MAX_INTENTOS`. Los teléfonos de destino NO se guardan en la base ni en el repositorio: se leen por rol desde la
configuración del servidor (AVISO_WHATSAPP_DESTINO_COMPRAS). La clave de Meta tampoco: WHATSAPP_ACCESS_TOKEN.
Sin configuración completa el despachador no arranca y los avisos quedan pendientes.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass

import httpx
import psycopg

URL_GRAPH = "https://graph.facebook.com/v21.0"
MAX_INTENTOS = 5
_log = logging.getLogger("fadwa.avisos_whatsapp")


def normalizar_telefono(numero: str | None) -> str | None:
    """+56 9 8479 0533 -> 56984790533 (formato que pide la Cloud API). None si no parece un número válido."""
    if not numero:
        return None
    digitos = re.sub(r"[\s\-().]", "", numero.strip()).lstrip("+")
    return digitos if re.fullmatch(r"[1-9]\d{7,14}", digitos) else None


@dataclass(frozen=True)
class ConfigWhatsApp:
    access_token: str
    phone_number_id: str
    plantilla: str
    idioma: str
    destinos: dict[str, str]  # rol -> teléfono normalizado

    @classmethod
    def desde(cls, configuracion) -> "ConfigWhatsApp | None":
        """Solo con todo lo necesario; si falta algo, None (canal apagado, sin llamadas externas)."""
        if configuracion is None:
            return None
        destino = normalizar_telefono(getattr(configuracion, "aviso_whatsapp_destino_compras", None))
        token = getattr(configuracion, "whatsapp_access_token", None)
        numero_id = getattr(configuracion, "whatsapp_phone_number_id", None)
        plantilla = getattr(configuracion, "aviso_whatsapp_plantilla_retiro", None)
        if not (destino and token and numero_id and plantilla):
            return None
        return cls(token, numero_id, plantilla, getattr(configuracion, "aviso_whatsapp_idioma", None) or "es",
                   {"compras": destino})


class ErrorEnvio(Exception):
    pass


class ClienteWhatsApp:
    def __init__(self, config: ConfigWhatsApp, transporte: httpx.BaseTransport | None = None):
        self.config = config
        self._http = httpx.Client(transport=transporte, timeout=15)

    def enviar_plantilla(self, destino: str, parametros: list[str]) -> str:
        """Envía la plantilla con sus parámetros en orden ({{1}}, {{2}}, ...). Devuelve el id del mensaje de Meta."""
        cuerpo = {
            "messaging_product": "whatsapp", "to": destino, "type": "template",
            "template": {"name": self.config.plantilla, "language": {"code": self.config.idioma},
                         "components": [{"type": "body", "parameters": [{"type": "text", "text": str(p)} for p in parametros]}]},
        }
        try:
            r = self._http.post(f"{URL_GRAPH}/{self.config.phone_number_id}/messages", json=cuerpo,
                                headers={"Authorization": f"Bearer {self.config.access_token}"})
        except httpx.HTTPError as error:
            raise ErrorEnvio(f"sin conexión con WhatsApp: {type(error).__name__}") from None
        if r.status_code != 200:
            try:
                detalle = r.json().get("error", {}).get("message") or ""
            except ValueError:
                detalle = ""
            raise ErrorEnvio(f"WhatsApp respondió {r.status_code}: {detalle[:200]}")
        try:
            return r.json()["messages"][0]["id"]
        except (ValueError, KeyError, IndexError):
            raise ErrorEnvio("respuesta de WhatsApp sin id de mensaje") from None


def despachar(conexion: psycopg.Connection, cliente: ClienteWhatsApp, limite: int = 50) -> dict:
    """Envía los avisos pendientes (sin envío exitoso y con menos de MAX_INTENTOS fallidos). Cada aviso en su
    propia transacción, con FOR UPDATE SKIP LOCKED para que dos despachadores no envíen el mismo."""
    resultado = {"enviados": 0, "fallidos": 0, "sin_destino": 0}
    for _ in range(limite):
        with conexion.transaction():
            fila = conexion.execute(
                "SELECT n.empresa_id, n.id, n.destinatario_rol, n.parametros, "
                " (SELECT count(*) FROM notificacion_envios e WHERE e.empresa_id = n.empresa_id AND e.notificacion_id = n.id) "
                "FROM notificaciones n WHERE n.canal = 'whatsapp' AND n.destinatario_rol = ANY(%s) "
                " AND NOT EXISTS (SELECT 1 FROM notificacion_envios e WHERE e.empresa_id = n.empresa_id "
                "  AND e.notificacion_id = n.id AND e.estado = 'enviado') "
                " AND (SELECT count(*) FROM notificacion_envios e WHERE e.empresa_id = n.empresa_id AND e.notificacion_id = n.id) < %s "
                "ORDER BY n.creado_en LIMIT 1 FOR UPDATE OF n SKIP LOCKED",
                (list(cliente.config.destinos), MAX_INTENTOS)).fetchone()
            if fila is None:
                break
            empresa_id, nid, rol, parametros, intentos = fila
            destino = cliente.config.destinos.get(rol)
            try:
                mensaje_id = cliente.enviar_plantilla(destino, parametros)
                estado, detalle = "enviado", None
                resultado["enviados"] += 1
            except ErrorEnvio as error:
                mensaje_id, estado, detalle = None, "fallido", str(error)
                resultado["fallidos"] += 1
                _log.warning("aviso WhatsApp %s falló (intento %s): %s", nid, intentos + 1, detalle)
            conexion.execute(
                "INSERT INTO notificacion_envios (empresa_id, notificacion_id, intento, estado, mensaje_id, detalle) "
                "VALUES (%s, %s, %s, %s, %s, %s)", (empresa_id, nid, intentos + 1, estado, mensaje_id, detalle))
            if estado == "fallido":
                break  # se reintenta en la próxima vuelta; no insistir ahora contra un servicio caído
    return resultado


def iniciar_hilo(database_url: str, config: ConfigWhatsApp, intervalo_segundos: int) -> threading.Thread | None:
    """Hilo de fondo que despacha cada `intervalo_segundos`. Solo lo enciende el arranque real del servidor."""
    if intervalo_segundos <= 0:
        return None
    parar = threading.Event()

    def bucle():
        cliente = ClienteWhatsApp(config)
        while not parar.wait(intervalo_segundos):
            try:
                with psycopg.connect(database_url, autocommit=True) as conexion:
                    despachar(conexion, cliente)
            except Exception:  # noqa: BLE001 — el hilo no debe morir; el siguiente ciclo reintenta
                _log.exception("despachador de avisos WhatsApp")

    hilo = threading.Thread(target=bucle, name="avisos-whatsapp", daemon=True)
    hilo.parar = parar  # type: ignore[attr-defined]
    hilo.start()
    return hilo
