"""Descubrimiento de competidores y otras tiendas con datos abiertos (RF-076, RF-077, SDD-14).

Busca negocios por categoría y zona en OpenStreetMap (Overpass, datos abiertos ODbL) sin límite de país ni región: la zona es
cualquier nombre de lugar (barrio, comuna, ciudad, región o país). Registra cada negocio como competidor y, si publica sitio web,
una fuente `web_publica` PENDIENTE de aprobación por otra persona (misma gobernanza que el resto). Solo negocios con nombre
comercial: no se leen ni guardan personas, teléfonos ni correos.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from typing import Any, Callable

from ..core.permisos import Actor
from .inteligencia_mercado import InteligenciaMercado
from .operacion import TransicionInvalida

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
TIMEOUT_SEGUNDOS = 30.0
MAX_BYTES = 2 * 1024 * 1024
LIMITE_MAXIMO = 200
USER_AGENT = "FadwaMarketDiscovery/1.0 (+https://cafeteriafadwa.com; open-data-only)"

# categoría de Fadwa -> filtros OSM. Cualquier otra categoría se interpreta como clave=valor, p. ej. `shop=bakery`.
CATEGORIAS_OSM = {
    "cafeteria": ["amenity=cafe"],
    "restaurante": ["amenity=restaurant"],
    "comida_rapida": ["amenity=fast_food"],
    "panaderia": ["shop=bakery"],
    "pasteleria": ["shop=pastry"],
    "heladeria": ["amenity=ice_cream"],
    "bar": ["amenity=bar", "amenity=pub"],
    "supermercado": ["shop=supermarket"],
    "minimarket": ["shop=convenience"],
    "tienda_cafe": ["shop=coffee"],
}


def _filtros(categoria: str) -> list[str]:
    cat = (categoria or "").strip().lower()
    if cat in CATEGORIAS_OSM:
        return CATEGORIAS_OSM[cat]
    if "=" in cat and all(p.replace("_", "").replace(":", "").isalnum() for p in cat.split("=", 1)):
        return [cat]
    raise TransicionInvalida(
        "categoría desconocida: usa " + ", ".join(sorted(CATEGORIAS_OSM)) + " o un filtro OSM clave=valor"
    )


def construir_consulta(zona: str, categoria: str, limite: int) -> str:
    """Consulta Overpass QL para negocios de la categoría dentro del área con ese nombre."""
    z = (zona or "").strip()
    if not z or len(z) > 80 or any(c in z for c in '"\\\n;'):
        raise TransicionInvalida("zona inválida: indica un nombre de lugar (barrio, ciudad, región o país)")
    partes = "".join(f'nwr["{f.split("=")[0]}"="{f.split("=")[1]}"]["name"](area.a);' for f in _filtros(categoria))
    return f'[out:json][timeout:25];area["name"="{z}"]->.a;({partes});out tags center {int(limite)};'


def parsear_overpass(payload: Any) -> list[dict[str, Any]]:
    """Extrae solo datos comerciales: nombre, sitio web, categoría y comuna/ciudad."""
    negocios: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return negocios
    for el in payload.get("elements") or []:
        tags = el.get("tags") or {}
        nombre = str(tags.get("name") or "").strip()
        if not nombre or not el.get("id"):
            continue
        web = str(tags.get("website") or tags.get("contact:website") or "").strip()
        if web and not web.lower().startswith(("http://", "https://")):
            web = "https://" + web
        negocios.append({
            "osm_id": f"{el.get('type', 'n')[0]}{el['id']}",
            "nombre": nombre[:120],
            "sitio_web": web[:300] or None,
            "ciudad": str(tags.get("addr:city") or "").strip()[:80] or None,
        })
    return negocios


def _fetch_overpass(consulta: str) -> tuple[int, Any]:
    cuerpo = urllib.parse.urlencode({"data": consulta}).encode()
    req = urllib.request.Request(OVERPASS_URL, data=cuerpo, method="POST",
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEGUNDOS) as resp:
            raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise TransicionInvalida("la respuesta del descubrimiento supera el máximo permitido")
            return resp.status, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as err:
        return int(err.code), None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise TransicionInvalida(f"no se pudo consultar el descubrimiento abierto: {type(exc).__name__}") from exc


def descubrir_competidores(
    mi: InteligenciaMercado, actor: Actor, empresa_id: str, zona: str, categoria: str, *,
    limite: int = 50, fetcher: Callable[[str], tuple[int, Any]] | None = None,
) -> dict:
    """Descubre negocios en la zona y los registra como competidores (y su sitio web como fuente por aprobar)."""
    actor.exigir("gestionar_fuentes_mercado", empresa_id, None)
    lim = max(1, min(int(limite), LIMITE_MAXIMO))
    consulta = construir_consulta(zona, categoria, lim)
    estado, payload = (fetcher or _fetch_overpass)(consulta)
    if estado == 429 or estado == 504:
        return {"estado": "diferida", "http_status": estado, "encontrados": 0, "competidores_nuevos": 0,
                "duplicados": 0, "fuentes_pendientes": 0}
    if estado >= 400:
        raise TransicionInvalida(f"el descubrimiento abierto respondió HTTP {estado}")
    negocios = parsear_overpass(payload)
    nuevos = duplicados = fuentes = 0
    vigencia = date.today() + timedelta(days=365)
    for n in negocios:
        zona_n = n["ciudad"] or zona
        existe = mi.c.execute(
            "SELECT 1 FROM mi_competidores WHERE empresa_id = %s AND lower(nombre) = lower(%s) AND lower(zona) = lower(%s)",
            (empresa_id, n["nombre"], zona_n),
        ).fetchone()
        if existe:
            duplicados += 1
            continue
        comp = mi.registrar_competidor(
            actor, empresa_id, n["nombre"], categoria, zona_n,
            url_publica=n["sitio_web"], clave=f"desc-{n['osm_id']}",
        )
        nuevos += 1
        if n["sitio_web"] and n["sitio_web"].lower().startswith("https://"):
            try:
                mi.registrar_fuente(
                    actor, empresa_id, comp["competidor_id"], n["sitio_web"], "web_publica",
                    "Inteligencia de negocio", "Sitio comercial público; robots.txt respetado; aprobación humana pendiente",
                    uso_comercial=True, vigencia_hasta=vigencia, clave=f"desc-f-{n['osm_id']}",
                )
                fuentes += 1
            except TransicionInvalida:
                pass
    return {"estado": "ejecutada", "http_status": estado, "zona": zona, "categoria": categoria,
            "encontrados": len(negocios), "competidores_nuevos": nuevos, "duplicados": duplicados,
            "fuentes_pendientes": fuentes}
