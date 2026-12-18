"""Proyección pública de la carta operativa vigente.

Lee solo la última revisión publicada (catalogo_revision_items) + producto_versiones + productos_venta
(+ categorías comerciales y variantes congeladas en la revisión). Sin join a recetas, costos, kardex ni PII.
Contrato 0.5.0: categoryId es categoría comercial; estacion de preparación sale como `station`.
"""
from __future__ import annotations

import hashlib
from collections import OrderedDict, defaultdict

# Columnas explícitas: no SELECT *. Solo la última revisión publicada (catalogo_revisiones, RF-010);
# la disponibilidad es la señal viva de carta_sucursal, sin cantidades.
_SQL_REVISION = """
SELECT COALESCE(max(revision), 0) FROM catalogo_revisiones WHERE empresa_id = %s AND sucursal_id = %s
"""

_SQL_CARTA = """
SELECT p.id, p.nombre, v.version, v.precio_clp, v.estacion, COALESCE(c.disponible, false),
       COALESCE(p.descripcion, ''), COALESCE(p.nota, ''), COALESCE(p.orden, 0),
       COALESCE(p.categoria_comercial_id, v.estacion),
       cat.title, COALESCE(cat.subtitle, ''), COALESCE(cat.note, ''), COALESCE(cat.extra, ''),
       COALESCE(cat.position, 2147483647)
FROM catalogo_revision_items i
JOIN productos_venta p ON p.empresa_id = i.empresa_id AND p.id = i.producto_id
JOIN producto_versiones v
  ON v.empresa_id = i.empresa_id AND v.producto_id = i.producto_id AND v.version = i.version
LEFT JOIN carta_sucursal c
  ON c.empresa_id = i.empresa_id AND c.sucursal_id = i.sucursal_id AND c.producto_id = i.producto_id
LEFT JOIN carta_categorias cat
  ON cat.empresa_id = p.empresa_id AND cat.id = p.categoria_comercial_id
WHERE i.empresa_id = %s AND i.sucursal_id = %s AND i.revision = %s
ORDER BY COALESCE(cat.position, 2147483647), COALESCE(p.orden, 0), p.nombre
"""

_SQL_VARIANTES = """
SELECT producto_id, variante_id, name, precio_clp, orden
FROM catalogo_revision_variantes
WHERE empresa_id = %s AND sucursal_id = %s AND revision = %s
ORDER BY producto_id, orden, variante_id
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


def leer_variantes(conexion, empresa_id: str, sucursal_id: str, revision: int) -> dict[str, list[dict]]:
    if revision == 0:
        return {}
    por_producto: dict[str, list[dict]] = defaultdict(list)
    for producto_id, variante_id, name, precio_clp, orden in conexion.execute(
        _SQL_VARIANTES, (empresa_id, sucursal_id, revision)
    ):
        por_producto[producto_id].append({
            "id": variante_id,
            "name": name,
            "price": int(precio_clp),
        })
    return dict(por_producto)


def etag_de_filas(revision: int, filas: list[tuple], variantes: dict[str, list[dict]] | None = None) -> str:
    """Hash estable de revisión publicada + (producto, versión, disponible) + variantes."""
    variantes = variantes or {}
    partes = []
    for f in filas:
        producto_id, _nombre, version, _precio, _estacion, disponible = f[0], f[1], f[2], f[3], f[4], f[5]
        vars_mat = ",".join(f"{v['id']}:{v['price']}" for v in variantes.get(producto_id, []))
        partes.append(f"{producto_id}:{version}:{int(bool(disponible))}:{vars_mat}")
    material = f"r{revision}|" + "|".join(partes)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def coincide_etag(cabecera: str | None, etag: str) -> bool:
    """If-None-Match (comparación débil, RFC 9110): acepta lista, W/ y comodín."""
    if not cabecera:
        return False
    candidatos = [c.strip() for c in cabecera.split(",")]
    return any(c == "*" or c.removeprefix("W/") == etag for c in candidatos)


def _item_publico(fila: tuple, variantes: list[dict]) -> dict:
    (
        producto_id, nombre, version, precio_clp, estacion, disponible,
        descripcion, nota, _orden, categoria_id,
        _cat_title, _cat_sub, _cat_note, _cat_extra, _cat_pos,
    ) = fila
    item = {
        "id": producto_id,
        "title": nombre,
        "description": descripcion or "",
        "price": int(precio_clp),
        "currency": "CLP",
        "revision": int(version),
        "categoryId": categoria_id,
        "station": estacion,
        "active": bool(disponible),
        "note": nota or "",
        "variants": variantes,
    }
    return item


def catalogo(filas: list[tuple], sucursal_id: str, revision: int = 0,
             variantes: dict[str, list[dict]] | None = None) -> dict:
    variantes = variantes or {}
    grupos: OrderedDict[str, dict] = OrderedDict()
    for fila in filas:
        categoria_id = fila[9]
        cat_title = fila[10] or _titulo_estacion(categoria_id)
        if categoria_id not in grupos:
            grupos[categoria_id] = {
                "id": categoria_id,
                "title": cat_title,
                "subtitle": fila[11] or "",
                "note": fila[12] or "",
                "extra": fila[13] or "",
                "position": int(fila[14]) if fila[14] is not None else 0,
                "items": [],
            }
        grupos[categoria_id]["items"].append(_item_publico(fila, variantes.get(fila[0], [])))
    return {
        "categories": list(grupos.values()),
        "sucursalId": sucursal_id,
        "catalogRevision": revision,
        "contractVersion": "0.5.0",
    }


def categorias(filas: list[tuple]) -> dict:
    vistas: OrderedDict[str, dict] = OrderedDict()
    for fila in filas:
        categoria_id = fila[9]
        if categoria_id in vistas:
            continue
        vistas[categoria_id] = {
            "id": categoria_id,
            "title": fila[10] or _titulo_estacion(categoria_id),
            "subtitle": fila[11] or "",
            "note": fila[12] or "",
            "extra": fila[13] or "",
            "position": int(fila[14]) if fila[14] is not None else 0,
        }
    return {"categories": list(vistas.values()), "contractVersion": "0.5.0"}


def disponibilidad(conexion, empresa_id: str, sucursal_id: str, revision: int, filas: list[tuple] | None = None) -> dict:
    if filas is None:
        filas = leer_filas_carta(conexion, empresa_id, sucursal_id, revision)
    items = []
    for fila in filas:
        producto_id, disponible = fila[0], fila[5]
        items.append({
            "id": producto_id,
            "status": "disponible" if disponible else "agotado",
        })
    for (producto_id,) in conexion.execute(_SQL_NO_PUBLICADOS, (empresa_id, sucursal_id, revision)).fetchall():
        items.append({"id": producto_id, "status": "no_publicado"})
    return {
        "items": items,
        "sucursalId": sucursal_id,
        "catalogRevision": revision,
        "contractVersion": "0.5.0",
    }
