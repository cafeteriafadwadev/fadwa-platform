"""Colector autorizado de inteligencia de mercado para fuentes comerciales (RF-077, RF-085, SDD-14).

Reglas estrictas de cumplimiento y seguridad:
- Solo sincroniza fuentes en estado `aprobada`, con `uso_comercial = true`, vigentes y con método `api_oficial`.
- `web_publica`: páginas comerciales abiertas (carta, promociones, catálogo) por HTTPS, respetando robots.txt; extrae
  líneas con precio y descarta todo dato de personas.
- `osintgram_experimental` solo corre con OSINTGRAM_EXPERIMENTAL_HABILITADO=1 y HIKERAPI_KEY, sobre fuentes aprobadas
  con licencia comercial, vía proveedor HTTPS (HikerAPI) y solo métricas agregadas de la publicación (texto, enlace,
  interacciones, fecha). Nunca ubicaciones, listas de personas ni seguimiento de individuos (RF-085 / CA-14.10).
- Protección SSRF: exige HTTPS, bloquea hosts locales/privados/link-local, acota tamaño (512 KB) y timeout (8 s).
- Normaliza respuestas JSON de APIs oficiales (p. ej. Meta/Instagram Graph API comercial `data[]` o catálogos públicos
  `categories[].items[]`) y delega siempre en `InteligenciaMercado.ejecutar_recoleccion` (cuotas, deduplicación SHA-256,
  manejo 429/401/403 y detección de prompt injection).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.request
import urllib.robotparser
from html import unescape
from typing import Any, Callable
from urllib.parse import urlparse

from ..core.permisos import Actor, NoEncontrado
from .inteligencia_mercado import InteligenciaMercado
from .operacion import TransicionInvalida

MAX_BYTES = 512 * 1024
TIMEOUT_SEGUNDOS = 8.0
USER_AGENT = "FadwaMarketCollector/1.0 (+https://cafeteriafadwa.com; commercial-api-only)"


def validar_url_publica_https(url: str) -> str:
    """Valida que la URL sea HTTPS pública y no apunte a direcciones privadas o loopback (anti-SSRF)."""
    limpia = (url or "").strip()
    parsed = urlparse(limpia)
    if parsed.scheme != "https" or not parsed.hostname:
        raise TransicionInvalida("el colector oficial solo admite URLs https:// públicas")
    host = parsed.hostname.lower().rstrip(".")
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
        raise TransicionInvalida("host local o interno no permitido en el colector de mercado")
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise TransicionInvalida("dirección IP no pública bloqueada por política SSRF")
        return limpia
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        # Si el DNS no resuelve en entorno sin red, se rechaza al intentar fetch
        return limpia
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise TransicionInvalida("el dominio resuelve a una IP no pública (bloqueado por política SSRF)")
    return limpia


def parsear_payload_oficial(url_base: str, payload: Any) -> list[dict[str, Any]]:
    """Convierte respuestas JSON de APIs oficiales comerciales al formato de ítems de `ejecutar_recoleccion`."""
    items: list[dict[str, Any]] = []
    if isinstance(payload, str):
        return parsear_html_publico(url_base, payload)
    if not isinstance(payload, dict):
        return items

    # 1. Formato Meta / Instagram Graph API oficial (cuentas comerciales): {"data": [{id, caption, permalink, ...}]}
    if isinstance(payload.get("data"), list):
        for entry in payload["data"][:100]:
            if not isinstance(entry, dict):
                continue
            texto = (entry.get("caption") or entry.get("message") or entry.get("text") or "").strip()
            enlace = (entry.get("permalink") or entry.get("permalink_url") or url_base).strip()
            likes = int(entry.get("like_count") or 0)
            comments = int(entry.get("comments_count") or 0)
            if not texto and not entry.get("id"):
                continue
            items.append({
                "referencia_externa": str(entry.get("id") or "")[:120],
                "enlace": enlace[:300],
                "texto": (texto or f"publicación comercial {entry.get('id')}")[:500],
                "interacciones_proxy": max(0, likes + comments),
                "fecha_publicacion": entry.get("timestamp") or entry.get("created_time"),
            })
        return items

    # 2. Formato catálogo JSON comercial público: {"categories": [{"title": ..., "items": [{title, price, description}]}]}
    if isinstance(payload.get("categories"), list):
        for cat in payload["categories"]:
            if not isinstance(cat, dict):
                continue
            cat_title = str(cat.get("title") or cat.get("id") or "carta").strip()
            for prod in (cat.get("items") or [])[:100]:
                if not isinstance(prod, dict):
                    continue
                titulo = str(prod.get("title") or prod.get("name") or "").strip()
                if not titulo:
                    continue
                precio = prod.get("price")
                desc = str(prod.get("description") or "").strip()
                resumen = f"[{cat_title}] {titulo}"
                if isinstance(precio, int) and precio > 0:
                    resumen += f" · ${precio} CLP"
                if desc:
                    resumen += f" — {desc}"
                pid = str(prod.get("id") or titulo).strip()
                items.append({
                    "referencia_externa": pid[:120],
                    "enlace": f"{url_base.rstrip('/')}#{pid}"[:300],
                    "texto": resumen[:500],
                    "interacciones_proxy": 0,
                })
        return items

    # 3. Formato lista plana de ítems comerciales: {"items": [{enlace/url, texto/title, ...}]}
    if isinstance(payload.get("items"), list):
        for entry in payload["items"][:100]:
            if not isinstance(entry, dict):
                continue
            texto = str(entry.get("texto_minimo") or entry.get("texto") or entry.get("title") or "").strip()
            if not texto:
                continue
            items.append({
                "referencia_externa": str(entry.get("referencia_externa") or entry.get("id") or "")[:120],
                "enlace": str(entry.get("enlace") or entry.get("url") or url_base).strip()[:300],
                "texto": texto[:500],
                "interacciones_proxy": max(0, int(entry.get("interacciones_proxy") or entry.get("interaccion_proxy") or 0)),
            })
    return items


PRECIO_CLP = re.compile(r"\$\s?\d{1,3}(?:\.\d{3})+|\$\s?\d{3,6}")
BLOQUES_IGNORADOS = re.compile(r"<(script|style|noscript|svg|head)\b.*?</\1>", re.S | re.I)
ETIQUETA_CORTE = re.compile(r"</?(?:p|div|li|tr|td|h[1-6]|br|section|article|ul|ol|table)\b[^>]*>", re.I)
ETIQUETA = re.compile(r"<[^>]+>")


def robots_permite(texto_robots: str, url: str, agente: str = USER_AGENT) -> bool:
    """True si robots.txt permite consultar la URL con este agente. Un robots vacío permite todo."""
    rp = urllib.robotparser.RobotFileParser()
    rp.parse((texto_robots or "").splitlines())
    return rp.can_fetch(agente.split("/")[0], url)


def parsear_html_publico(url_base: str, html: str) -> list[dict[str, Any]]:
    """Extrae líneas de texto con precio de una página comercial abierta (carta, promoción, catálogo)."""
    limpio = BLOQUES_IGNORADOS.sub(" ", html or "")
    limpio = ETIQUETA_CORTE.sub("\n", limpio)
    limpio = unescape(ETIQUETA.sub(" ", limpio))
    vistos: set[str] = set()
    items: list[dict[str, Any]] = []
    for linea in limpio.splitlines():
        texto = " ".join(linea.split())
        if len(texto) < 4 or not PRECIO_CLP.search(texto) or texto in vistos:
            continue
        vistos.add(texto)
        items.append({
            "referencia_externa": f"web-{len(items) + 1}",
            "enlace": url_base[:300],
            "texto": texto[:500],
            "interacciones_proxy": 0,
        })
        if len(items) >= 100:
            break
    return items


def _fetch_https_texto(url: str, bearer: str | None = None) -> tuple[int, Any]:
    """Descarga una página HTML pública si robots.txt lo permite. Devuelve (status, texto)."""
    p = urlparse(url)
    ok, robots = _leer_bytes(f"{p.scheme}://{p.netloc}/robots.txt")
    if ok == 200 and not robots_permite(robots.decode("utf-8", "replace"), url):
        raise TransicionInvalida("robots.txt de la fuente no permite la consulta automática")
    estado, cuerpo = _leer_bytes(url)
    return estado, (cuerpo.decode("utf-8", "replace") if estado < 400 else None)


def _leer_bytes(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"Accept": "text/html,*/*", "User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEGUNDOS) as resp:
            raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise TransicionInvalida("la página de la fuente supera el máximo permitido (512 KB)")
            return resp.status, raw
    except urllib.error.HTTPError as err:
        return int(err.code), b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TransicionInvalida(f"no se pudo conectar con la fuente: {type(exc).__name__}") from exc


def _fetch_https_json(url: str, bearer: str | None = None, cabecera: str = "Authorization") -> tuple[int, Any]:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if bearer:
        headers[cabecera] = f"Bearer {bearer}" if cabecera == "Authorization" else bearer
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEGUNDOS) as resp:
            raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise TransicionInvalida("la respuesta de la fuente comercial supera el máximo permitido (512 KB)")
            try:
                return resp.status, json.loads(raw.decode("utf-8"))
            except ValueError as exc:
                raise TransicionInvalida("la fuente api_oficial no devolvió JSON válido") from exc
    except urllib.error.HTTPError as err:
        return int(err.code), None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TransicionInvalida(f"no se pudo conectar con la fuente oficial: {type(exc).__name__}") from exc


def sincronizar_fuente_oficial(
    mi: InteligenciaMercado,
    actor: Actor,
    empresa_id: str,
    fuente_id: str,
    *,
    bearer: str | None = None,
    fetcher: Callable[[str, str | None], tuple[int, Any]] | None = None,
) -> dict:
    """Sincroniza una fuente `api_oficial` aprobada aplicando todas las reglas RF-077 y RF-085."""
    actor.exigir("ejecutar_recoleccion_mercado", empresa_id, None)
    fila = mi.c.execute(
        "SELECT url, metodo, estado, uso_comercial FROM mi_fuentes WHERE empresa_id = %s AND id = %s",
        (empresa_id, fuente_id),
    ).fetchone()
    if fila is None:
        raise NoEncontrado("recurso no encontrado")
    url, metodo, estado, uso_comercial = fila
    experimental = metodo == "osintgram_experimental"
    if experimental:
        if os.environ.get("OSINTGRAM_EXPERIMENTAL_HABILITADO") != "1":
            raise TransicionInvalida(
                "osintgram_experimental está bloqueado: requiere OSINTGRAM_EXPERIMENTAL_HABILITADO=1 (RF-085)"
            )
        bearer = bearer or os.environ.get("HIKERAPI_KEY")
        if not bearer:
            raise TransicionInvalida("osintgram_experimental requiere HIKERAPI_KEY en el entorno")
    elif metodo not in ("api_oficial", "web_publica"):
        raise TransicionInvalida(f"la sincronización automática no aplica al método '{metodo}'")
    if estado != "aprobada" or not uso_comercial:
        raise TransicionInvalida("la fuente debe estar aprobada y contar con licencia de uso comercial")

    url_segura = validar_url_publica_https(url)
    if fetcher is not None:
        llamar = fetcher
    elif metodo == "web_publica":
        llamar = _fetch_https_texto
    elif experimental:
        llamar = lambda u, b: _fetch_https_json(u, b, "x-access-key")  # noqa: E731 - HikerAPI usa x-access-key
    else:
        llamar = _fetch_https_json
    status, payload = llamar(url_segura, bearer)
    if status in (401, 403, 429):
        return mi.ejecutar_recoleccion(actor, empresa_id, fuente_id, items=[], http_status=status)
    if status >= 400:
        raise TransicionInvalida(f"la fuente oficial respondió HTTP {status}")
    items = parsear_payload_oficial(url_segura, payload)
    res = mi.ejecutar_recoleccion(actor, empresa_id, fuente_id, items=items, http_status=status)
    return {**res, "adaptador_ejecutado": metodo, "items_recibidos": len(items)}
