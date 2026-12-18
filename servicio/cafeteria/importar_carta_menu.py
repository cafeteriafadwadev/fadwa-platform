"""Importador idempotente de la carta pública real (snapshot www.cafeteriafadwa.com/api/menu).

Carga categorías comerciales, productos (descripcion/nota/orden) y variantes con IDs estables.
NO publica la revisión pública: deja la carta operativa pendiente de publicación (RF-010 / SDD).
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import psycopg

SNAPSHOT_DEFAULT = (
    Path(__file__).resolve().parents[2]
    / "database" / "seeds" / "carta" / "fadwa-menu-snapshot-2026-12-18.json"
)

# Estación de preparación por categoría comercial (cocina/KDS intactos).
ESTACION_POR_CATEGORIA = {
    "salado": "cocina",
    "sandwiches": "cocina",
    "fajitas": "cocina",
    "dulces": "vitrina",
    "frios": "barra",
    "calientes": "barra",
    "para-llevar": "vitrina",
}

AUTOR_IMPORT = "import:carta-menu"
CIFRAS_REFERENCIA = {
    "as_is_historico": 138,
    "adenda_objetivo": 130,
    "snapshot_activos": 137,
    "categorias": 7,
    "items_con_variantes": 8,
    "filas_variante": 11,
}

_UUID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


@dataclass
class InformeCotejo:
    snapshot: str
    categorias: int
    items_activos: int
    items_con_descripcion: int
    items_con_nota: int
    items_con_variantes: int
    filas_variante: int
    uuids_por_categoria: dict[str, list[str]]
    uuids_frios_con_variantes: list[str]
    cotejo: dict[str, Any]
    creados: dict[str, int] = field(default_factory=dict)
    actualizados: dict[str, int] = field(default_factory=dict)
    sin_cambio: dict[str, int] = field(default_factory=dict)
    publicado: bool = False
    nota_gobernanza: str = (
        "Importación en borrador operativo (carta_sucursal). "
        "NO se llamó publicar_catalogo_publico: requiere aprobación humana (RF-010)."
    )

    def a_dict(self) -> dict:
        return asdict(self)


def leer_snapshot(ruta: Path | str | None = None) -> dict:
    path = Path(ruta) if ruta else SNAPSHOT_DEFAULT
    datos = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or "categories" not in datos:
        raise ValueError("snapshot inválido: falta categories")
    return datos


def id_variante_estable(producto_id: str, orden: int, name: str) -> str:
    """ID estable y reproducible: producto + índice de variante en el snapshot."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "var"
    return f"{producto_id}::v{orden}:{slug}"


def _analizar(snapshot: dict, ruta: str) -> InformeCotejo:
    cats = snapshot["categories"]
    items = [i for c in cats for i in c.get("items", []) if i.get("active", True)]
    con_var = [i for i in items if i.get("variants")]
    filas = sum(len(i.get("variants") or []) for i in con_var)
    uuids: dict[str, list[str]] = {}
    for c in cats:
        ids = [i["id"] for i in c.get("items", []) if _UUID.match(str(i.get("id", "")))]
        if ids:
            uuids[c["id"]] = ids
    frios_uuid_var = [
        i["id"] for i in items
        if i.get("categoryId") == "frios" and _UUID.match(i["id"]) and i.get("variants")
    ]
    return InformeCotejo(
        snapshot=ruta,
        categorias=len(cats),
        items_activos=len(items),
        items_con_descripcion=sum(1 for i in items if (i.get("description") or "").strip()),
        items_con_nota=sum(1 for i in items if (i.get("note") or "").strip()),
        items_con_variantes=len(con_var),
        filas_variante=filas,
        uuids_por_categoria=uuids,
        uuids_frios_con_variantes=frios_uuid_var,
        cotejo={
            "referencia": CIFRAS_REFERENCIA,
            "delta_vs_as_is": len(items) - CIFRAS_REFERENCIA["as_is_historico"],
            "delta_vs_adenda": len(items) - CIFRAS_REFERENCIA["adenda_objetivo"],
            "explicacion": (
                f"Snapshot activo={len(items)}; AS-IS histórico={CIFRAS_REFERENCIA['as_is_historico']} "
                f"(delta {len(items) - CIFRAS_REFERENCIA['as_is_historico']}); "
                f"adenda objetivo={CIFRAS_REFERENCIA['adenda_objetivo']} "
                f"(delta {len(items) - CIFRAS_REFERENCIA['adenda_objetivo']}). "
                "Los 2 ítems UUID de frios con variantes son "
                + ", ".join(frios_uuid_var)
                + "."
            ),
        },
    )


def importar_carta_menu(
    conexion: psycopg.Connection,
    empresa_id: str,
    sucursal_id: str,
    *,
    ruta_snapshot: Path | str | None = None,
    publicar: bool = False,
) -> InformeCotejo:
    """Upsert idempotente de categorías, productos y variantes. Por defecto NO publica."""
    if publicar:
        raise ValueError(
            "publicar=True está bloqueado en el importador: la publicación requiere "
            "aprobación explícita vía publicar_catalogo_publico (RF-010)"
        )
    path = Path(ruta_snapshot) if ruta_snapshot else SNAPSHOT_DEFAULT
    snapshot = leer_snapshot(path)
    informe = _analizar(snapshot, str(path))
    creados = {"categorias": 0, "productos": 0, "variantes": 0}
    actualizados = {"categorias": 0, "productos": 0, "variantes": 0}
    sin_cambio = {"categorias": 0, "productos": 0, "variantes": 0}

    with conexion.transaction():
        for cat in sorted(snapshot["categories"], key=lambda c: c.get("position", 0)):
            cat_id = cat["id"]
            title = cat.get("title") or cat_id
            subtitle = cat.get("subtitle") or ""
            note = cat.get("note") or ""
            extra = cat.get("extra") or ""
            position = int(cat.get("position") or 0)
            menu = cat.get("menu") or "carta"
            prev = conexion.execute(
                "SELECT title, subtitle, note, extra, position, menu FROM carta_categorias "
                "WHERE empresa_id = %s AND id = %s",
                (empresa_id, cat_id),
            ).fetchone()
            conexion.execute(
                "INSERT INTO carta_categorias (empresa_id, id, title, subtitle, note, extra, position, menu) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (empresa_id, id) DO UPDATE SET "
                "title = EXCLUDED.title, subtitle = EXCLUDED.subtitle, note = EXCLUDED.note, "
                "extra = EXCLUDED.extra, position = EXCLUDED.position, menu = EXCLUDED.menu",
                (empresa_id, cat_id, title, subtitle, note, extra, position, menu),
            )
            if prev is None:
                creados["categorias"] += 1
            elif tuple(prev) == (title, subtitle, note, extra, position, menu):
                sin_cambio["categorias"] += 1
            else:
                actualizados["categorias"] += 1

            estacion = ESTACION_POR_CATEGORIA.get(cat_id, "barra")
            for orden, item in enumerate(cat.get("items") or []):
                if not item.get("active", True):
                    continue
                producto_id = item["id"]
                nombre = item.get("title") or producto_id
                descripcion = item.get("description") or ""
                nota = item.get("note") or ""
                precio = int(item["price"])
                if precio <= 0:
                    raise ValueError(f"precio inválido en {producto_id}")

                prev_p = conexion.execute(
                    "SELECT nombre, descripcion, nota, orden, categoria_comercial_id, externo_id "
                    "FROM productos_venta WHERE empresa_id = %s AND id = %s",
                    (empresa_id, producto_id),
                ).fetchone()
                conexion.execute(
                    "INSERT INTO productos_venta "
                    "(empresa_id, id, nombre, descripcion, nota, orden, categoria_comercial_id, externo_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                    "ON CONFLICT (empresa_id, id) DO UPDATE SET "
                    "nombre = EXCLUDED.nombre, descripcion = EXCLUDED.descripcion, nota = EXCLUDED.nota, "
                    "orden = EXCLUDED.orden, categoria_comercial_id = EXCLUDED.categoria_comercial_id, "
                    "externo_id = EXCLUDED.externo_id",
                    (empresa_id, producto_id, nombre, descripcion, nota, orden, cat_id, producto_id),
                )
                if prev_p is None:
                    creados["productos"] += 1
                elif tuple(prev_p) == (nombre, descripcion, nota, orden, cat_id, producto_id):
                    sin_cambio["productos"] += 1
                else:
                    actualizados["productos"] += 1

                vigente = conexion.execute(
                    "SELECT version, precio_clp, estacion FROM producto_versiones "
                    "WHERE empresa_id = %s AND producto_id = %s ORDER BY version DESC LIMIT 1",
                    (empresa_id, producto_id),
                ).fetchone()
                if vigente is None or vigente[1] != precio or vigente[2] != estacion:
                    version = (vigente[0] + 1) if vigente else 1
                    conexion.execute(
                        "INSERT INTO producto_versiones "
                        "(empresa_id, producto_id, version, precio_clp, estacion, creado_por) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (empresa_id, producto_id, version, precio, estacion, AUTOR_IMPORT),
                    )
                else:
                    version = vigente[0]

                conexion.execute(
                    "INSERT INTO carta_sucursal (empresa_id, sucursal_id, producto_id, version, disponible) "
                    "VALUES (%s, %s, %s, %s, true) "
                    "ON CONFLICT (empresa_id, sucursal_id, producto_id) DO UPDATE SET "
                    "version = EXCLUDED.version, disponible = true",
                    (empresa_id, sucursal_id, producto_id, version),
                )

                vistos: set[str] = set()
                for vorden, var in enumerate(item.get("variants") or []):
                    vname = var.get("name") or f"variante-{vorden}"
                    vprecio = int(var["price"])
                    vid = id_variante_estable(producto_id, vorden, vname)
                    vistos.add(vid)
                    prev_v = conexion.execute(
                        "SELECT name, precio_clp, orden, activo FROM producto_variantes "
                        "WHERE empresa_id = %s AND producto_id = %s AND id = %s",
                        (empresa_id, producto_id, vid),
                    ).fetchone()
                    conexion.execute(
                        "INSERT INTO producto_variantes "
                        "(empresa_id, producto_id, id, name, precio_clp, orden, activo) "
                        "VALUES (%s, %s, %s, %s, %s, %s, true) "
                        "ON CONFLICT (empresa_id, producto_id, id) DO UPDATE SET "
                        "name = EXCLUDED.name, precio_clp = EXCLUDED.precio_clp, "
                        "orden = EXCLUDED.orden, activo = true",
                        (empresa_id, producto_id, vid, vname, vprecio, vorden),
                    )
                    if prev_v is None:
                        creados["variantes"] += 1
                    elif tuple(prev_v) == (vname, vprecio, vorden, True):
                        sin_cambio["variantes"] += 1
                    else:
                        actualizados["variantes"] += 1

                # Desactiva variantes que ya no vienen en el snapshot (sin borrar historial).
                for (vid_old,) in conexion.execute(
                    "SELECT id FROM producto_variantes WHERE empresa_id = %s AND producto_id = %s AND activo",
                    (empresa_id, producto_id),
                ):
                    if vid_old not in vistos:
                        conexion.execute(
                            "UPDATE producto_variantes SET activo = false "
                            "WHERE empresa_id = %s AND producto_id = %s AND id = %s",
                            (empresa_id, producto_id, vid_old),
                        )
                        actualizados["variantes"] += 1

        conexion.execute(
            "INSERT INTO auditoria_operaciones "
            "(empresa_id, sucursal_id, actor, accion, entidad, entidad_id, motivo, datos) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)",
            (
                empresa_id, sucursal_id, AUTOR_IMPORT, "importar_carta_menu", "carta", sucursal_id,
                "importación snapshot carta real (borrador, sin publicar)",
                json.dumps({
                    "categorias": informe.categorias,
                    "items": informe.items_activos,
                    "variantes": informe.filas_variante,
                    "publicado": False,
                }, ensure_ascii=False),
            ),
        )

    informe.creados = creados
    informe.actualizados = actualizados
    informe.sin_cambio = sin_cambio
    informe.publicado = False
    return informe
