"""Proyección pública de la carta operativa vigente.

Lee solo la última revisión publicada (catalogo_revision_items) + producto_versiones + productos_venta.
Sin join a recetas, costos, kardex ni PII.
"""
from __future__ import annotations

import hashlib
from collections import OrderedDict

# Columnas explícitas: no SELECT *. Solo la última revisión publicada (catalogo_revisiones, RF-010);
# la disponibilidad es la señal viva de carta_sucursal, sin cantidades.
_SQL_REVISION = """
SELECT COALESCE(max(revision), 0) FROM catalogo_revisiones WHERE empresa_id = %s AND sucursal_id = %s
"""

_SQL_CARTA = """
SELECT p.id, p.nombre, v.version, v.precio_clp, v.estacion, COALESCE(c.disponible, false)
FROM catalogo_revision_items i
JOIN productos_venta p ON p.empresa_id = i.empresa_id AND p.id = i.producto_id
JOIN producto_versiones v
  ON v.empresa_id = i.empresa_id AND v.producto_id = i.producto_id AND v.version = i.version
LEFT JOIN carta_sucursal c
  ON c.empresa_id = i.empresa_id AND c.sucursal_id = i.sucursal_id AND c.producto_id = i.producto_id
WHERE i.empresa_id = %s AND i.sucursal_id = %s AND i.revision = %s
ORDER BY v.estacion, p.nombre
"""

_SQL_NO_PUBLICADOS = """
SELECT p.id
FROM productos_venta p
WHERE p.empresa_id = %s
  AND NOT EXISTS (
    SELECT 1 FROM catalogo_revision_items i
    WHERE i.empresa_id = p.empresa_id AND i.producto_id = p.id AND i.sucursal_id = %s AND i.revision = %s
  )
ORDER BY p.id
"""

_TITULOS_ESTACION = {
    "barra": "Barra",
    "cocina": "Cocina",
    "vitrina": "Vitrina",
}


def _titulo_estacion(estacion: str) -> str:
    return _TITULOS_ESTACION.get(estacion, estacion.replace("_", " ").title())


def revision_vigente(conexion, empresa_id: str, sucursal_id: str) -> int:
    return int(conexion.execute(_SQL_REVISION, (empresa_id, sucursal_id)).fetchone()[0])


def leer_filas_carta(conexion, empresa_id: str, sucursal_id: str, revision: int) -> list[tuple]:
    if revision == 0:
        return []
    return list(conexion.execute(_SQL_CARTA, (empresa_id, sucursal_id, revision)).fetchall())


def etag_de_filas(revision: int, filas: list[tuple]) -> str:
    """Hash estable de revisión publicada + (producto, versión, disponible)."""
    material = f"r{revision}|" + "|".join(f"{f[0]}:{f[2]}:{int(bool(f[5]))}" for f in filas)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def coincide_etag(cabecera: str | None, etag: str) -> bool:
    """If-None-Match (comparación débil, RFC 9110): acepta lista, W/ y comodín."""
    if not cabecera:
        return False
    candidatos = [c.strip() for c in cabecera.split(",")]
    return any(c == "*" or c.removeprefix("W/") == etag for c in candidatos)


def catalogo(filas: list[tuple], sucursal_id: str, revision: int = 0) -> dict:
    grupos: OrderedDict[str, list] = OrderedDict()
    for producto_id, nombre, version, precio_clp, estacion, disponible in filas:
        item = {
            "id": producto_id,
            "title": nombre,
            "price": int(precio_clp),
            "currency": "CLP",
            "revision": int(version),
            "categoryId": estacion,
            "active": bool(disponible),
        }
        grupos.setdefault(estacion, []).append(item)
    categories = [
        {"id": estacion, "title": _titulo_estacion(estacion), "items": items}
        for estacion, items in grupos.items()
    ]
    return {"categories": categories, "sucursalId": sucursal_id, "catalogRevision": revision}


def categorias(filas: list[tuple]) -> dict:
    vistas: OrderedDict[str, None] = OrderedDict()
    for fila in filas:
        vistas.setdefault(fila[4], None)
    return {
        "categories": [
            {"id": estacion, "title": _titulo_estacion(estacion)} for estacion in vistas
        ]
    }


def disponibilidad(conexion, empresa_id: str, sucursal_id: str, revision: int, filas: list[tuple] | None = None) -> dict:
    if filas is None:
        filas = leer_filas_carta(conexion, empresa_id, sucursal_id, revision)
    items = []
    for producto_id, _nombre, _version, _precio, _estacion, disponible in filas:
        items.append({
            "id": producto_id,
            "status": "disponible" if disponible else "agotado",
        })
    for (producto_id,) in conexion.execute(_SQL_NO_PUBLICADOS, (empresa_id, sucursal_id, revision)).fetchall():
        items.append({"id": producto_id, "status": "no_publicado"})
    return {"items": items, "sucursalId": sucursal_id, "catalogRevision": revision}
