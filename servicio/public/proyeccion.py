"""Proyección pública de la carta operativa vigente.

Lee solo columnas públicas de carta_sucursal + producto_versiones + productos_venta.
Sin join a recetas, costos, kardex ni PII.
"""
from __future__ import annotations

import hashlib
from collections import OrderedDict

# Columnas explícitas: no SELECT *.
_SQL_CARTA = """
SELECT p.id, p.nombre, v.version, v.precio_clp, v.estacion, c.disponible
FROM carta_sucursal c
JOIN productos_venta p ON p.empresa_id = c.empresa_id AND p.id = c.producto_id
JOIN producto_versiones v
  ON v.empresa_id = c.empresa_id AND v.producto_id = c.producto_id AND v.version = c.version
WHERE c.empresa_id = %s AND c.sucursal_id = %s
ORDER BY v.estacion, p.nombre
"""

_SQL_NO_PUBLICADOS = """
SELECT p.id
FROM productos_venta p
WHERE p.empresa_id = %s
  AND NOT EXISTS (
    SELECT 1 FROM carta_sucursal c
    WHERE c.empresa_id = p.empresa_id AND c.producto_id = p.id AND c.sucursal_id = %s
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


def leer_filas_carta(conexion, empresa_id: str, sucursal_id: str) -> list[tuple]:
    return list(conexion.execute(_SQL_CARTA, (empresa_id, sucursal_id)).fetchall())


def etag_de_filas(filas: list[tuple]) -> str:
    """Hash estable de pares producto/versión (índices 0 y 2)."""
    material = "|".join(f"{fila[0]}:{fila[2]}" for fila in filas)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def coincide_etag(cabecera: str | None, etag: str) -> bool:
    """If-None-Match (comparación débil, RFC 9110): acepta lista, W/ y comodín."""
    if not cabecera:
        return False
    candidatos = [c.strip() for c in cabecera.split(",")]
    return any(c == "*" or c.removeprefix("W/") == etag for c in candidatos)


def catalogo(filas: list[tuple], sucursal_id: str) -> dict:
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
    return {"categories": categories, "sucursalId": sucursal_id}


def categorias(filas: list[tuple]) -> dict:
    vistas: OrderedDict[str, None] = OrderedDict()
    for fila in filas:
        vistas.setdefault(fila[4], None)
    return {
        "categories": [
            {"id": estacion, "title": _titulo_estacion(estacion)} for estacion in vistas
        ]
    }


def disponibilidad(conexion, empresa_id: str, sucursal_id: str, filas: list[tuple] | None = None) -> dict:
    if filas is None:
        filas = leer_filas_carta(conexion, empresa_id, sucursal_id)
    items = []
    for producto_id, _nombre, _version, _precio, _estacion, disponible in filas:
        items.append({
            "id": producto_id,
            "status": "disponible" if disponible else "agotado",
        })
    for (producto_id,) in conexion.execute(_SQL_NO_PUBLICADOS, (empresa_id, sucursal_id)).fetchall():
        items.append({"id": producto_id, "status": "no_publicado"})
    return {"items": items, "sucursalId": sucursal_id}
