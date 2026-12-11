"""Lotes y consumo por vencimiento (FEFO: primero vence, primero sale).

Funciones de bajo nivel que se ejecutan dentro de la transacción de quien llama.
El saldo de un lote es la suma de sus movimientos de kardex. Un lote vencido
(fecha límite anterior a hoy en Chile), en cuarentena o bloqueado no se consume.
Lo que falte se registra igual, marcado `sin_lote`, para que la venta nunca se
bloquee (D-04) y la diferencia quede visible (DA-02). Un costo desconocido queda NULL.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from decimal import Decimal

ZONA = ZoneInfo("America/Santiago")


def hoy() -> date:
    """Fecha de negocio en Chile (no la del servidor ni la de la base)."""
    return datetime.now(ZONA).date()


ESTADO_LOTE = ("COALESCE((SELECT e.estado FROM lote_eventos e WHERE e.empresa_id = l.empresa_id AND e.lote_id = l.id "
               "ORDER BY e.id DESC LIMIT 1), 'disponible')")


def nuevo_id(prefijo: str) -> str:
    return f"{prefijo}-{uuid.uuid4().hex[:16]}"


def fecha_limite(fecha_recepcion: date, vencimiento_proveedor: date | None, plazo_interno_dias: int | None) -> date | None:
    """La más restrictiva entre el vencimiento del proveedor y el plazo interno (RF-023)."""
    candidatas = [f for f in (vencimiento_proveedor,
                              fecha_recepcion + timedelta(days=plazo_interno_dias) if plazo_interno_dias else None) if f]
    return min(candidatas) if candidatas else None


def costo_vigente(c, empresa_id: str, insumo_id: str) -> Decimal | None:
    """Último precio de compra comparable (RF-025); si no hay, el de referencia; si no, NULL."""
    fila = c.execute(
        "SELECT costo_unitario_clp FROM precios_compra WHERE empresa_id = %s AND insumo_id = %s "
        "ORDER BY vigente_desde DESC, id DESC LIMIT 1", (empresa_id, insumo_id)).fetchone()
    if fila:
        return fila[0]
    fila = c.execute("SELECT costo_referencia_clp FROM insumos WHERE empresa_id = %s AND id = %s",
                     (empresa_id, insumo_id)).fetchone()
    return fila[0] if fila else None


def crear_lote(c, empresa_id, sucursal_id, insumo_id, *, fecha_recepcion: date, recepcion_id=None, lote_proveedor=None,
               elaboracion=None, vencimiento=None, plazo_interno_dias=None, unidades_compra=None,
               factor=Decimal(1), costo_unitario=None) -> tuple[str, date | None]:
    lote_id = nuevo_id("LOT")
    limite = fecha_limite(fecha_recepcion, vencimiento, plazo_interno_dias)
    c.execute(
        "INSERT INTO lotes (empresa_id, id, sucursal_id, insumo_id, recepcion_id, lote_proveedor, fecha_recepcion, "
        "elaboracion_proveedor, vencimiento_proveedor, fecha_limite, unidades_compra, factor_conversion, costo_unitario_clp) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (empresa_id, lote_id, sucursal_id, insumo_id, recepcion_id, lote_proveedor, fecha_recepcion, elaboracion,
         vencimiento, limite, unidades_compra, factor, costo_unitario),
    )
    return lote_id, limite


def estado_lote(c, empresa_id, lote_id, estado, motivo, actor_id) -> None:
    c.execute("INSERT INTO lote_eventos (empresa_id, lote_id, estado, motivo, actor) VALUES (%s, %s, %s, %s, %s)",
              (empresa_id, lote_id, estado, motivo, actor_id))


def saldo_lote(c, empresa_id, lote_id) -> Decimal:
    return c.execute("SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND lote_id = %s",
                     (empresa_id, lote_id)).fetchone()[0]


def consumir(c, empresa_id, sucursal_id, insumo_id, cantidad: Decimal, causa: str, actor_id: str, *,
             salida_id=None, ajuste_id=None, fecha: date | None = None) -> list[dict]:
    """Descuenta `cantidad` por FEFO. Devuelve el reparto [{lote_id, cantidad, costo}]."""
    # Bloqueo de los lotes del insumo en orden fijo (id): dos consumos simultáneos no reparten el mismo saldo.
    c.execute("SELECT id FROM lotes WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = %s ORDER BY id FOR UPDATE",
              (empresa_id, sucursal_id, insumo_id))
    lotes = c.execute(
        "SELECT l.id, l.costo_unitario_clp, "
        "  (SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id) "
        f"FROM lotes l WHERE l.empresa_id = %s AND l.sucursal_id = %s AND l.insumo_id = %s "
        f"AND (l.fecha_limite IS NULL OR l.fecha_limite >= %s) AND {ESTADO_LOTE} = 'disponible' "
        "ORDER BY l.fecha_limite NULLS LAST, l.fecha_recepcion, l.id",
        (empresa_id, sucursal_id, insumo_id, hoy() if fecha is None else fecha),
    ).fetchall()
    restante, reparto = Decimal(cantidad), []
    for lote_id, costo, saldo in lotes:
        if restante <= 0:
            break
        if saldo <= 0:
            continue
        toma = min(saldo, restante)
        reparto.append({"lote_id": lote_id, "cantidad": toma, "costo": costo})
        restante -= toma
    if restante > 0:
        reparto.append({"lote_id": None, "cantidad": restante, "costo": costo_vigente(c, empresa_id, insumo_id)})
    for parte in reparto:
        c.execute(
            "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, salida_id, ajuste_id, "
            "lote_id, sin_lote, costo_unitario_clp, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, sucursal_id, insumo_id, -parte["cantidad"], causa, salida_id, ajuste_id, parte["lote_id"],
             parte["lote_id"] is None, parte["costo"], actor_id),
        )
    _avisar_si_falta(c, empresa_id, sucursal_id, insumo_id, Decimal(cantidad))
    return reparto


def _avisar_si_falta(c, empresa_id, sucursal_id, insumo_id, consumido: Decimal) -> None:
    """D-03 y D-09 (RF-072): aviso dentro de la aplicación cuando un consumo deja el insumo en su mínimo o en cero.
    Solo al cruzar: no se repite hasta que vuelva a subir. Informa; la venta sigue (RF-073 retirado)."""
    (disponible,) = c.execute(
        "SELECT COALESCE((SELECT sum(k.cantidad) FROM movimientos_kardex k WHERE k.empresa_id = %(e)s AND k.sucursal_id = %(s)s "
        "AND k.insumo_id = %(i)s), 0) - COALESCE((SELECT sum(GREATEST(x.saldo, 0)) FROM (SELECT (SELECT COALESCE(sum(k.cantidad), 0) "
        "FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id) AS saldo FROM lotes l "
        "WHERE l.empresa_id = %(e)s AND l.sucursal_id = %(s)s AND l.insumo_id = %(i)s AND l.fecha_limite < %(hoy)s "
        f"AND {ESTADO_LOTE} = 'disponible') x), 0)",
        {"e": empresa_id, "s": sucursal_id, "i": insumo_id, "hoy": hoy()}).fetchone()
    antes = disponible + consumido
    insumo, unidad, local, minimo = c.execute(
        "SELECT i.nombre, i.unidad, s.nombre, r.minimo FROM insumos i JOIN sucursales s ON s.empresa_id = i.empresa_id AND s.id = %s "
        "LEFT JOIN cafeteria_reposicion r ON r.empresa_id = i.empresa_id AND r.sucursal_id = s.id AND r.insumo_id = i.id "
        "WHERE i.empresa_id = %s AND i.id = %s", (sucursal_id, empresa_id, insumo_id)).fetchone()
    if antes > 0 >= disponible:
        tipo, titulo, detalle = "agotado", f"Se agotó: {insumo}", f"no queda {insumo} en el inventario"
    elif minimo is not None and antes > minimo >= disponible > 0:
        queda, piso = (format(v.normalize(), "f").replace(".", ",") for v in (disponible, minimo))
        tipo, titulo, detalle = "minimo", f"Queda poco: {insumo}", f"quedan {queda} {unidad} de {insumo} y el mínimo es {piso}"
    else:
        return
    for rol in ("administracion", "compras"):
        aviso = nuevo_id("NOT")
        c.execute("INSERT INTO notificaciones (empresa_id, id, canal, destinatario_rol, sucursal_id, referencia, titulo, texto, enlace) "
                  "VALUES (%s, %s, 'app', %s, %s, %s, %s, %s, '/bodega')",
                  (empresa_id, aviso, rol, sucursal_id, f"{tipo}:{aviso}", titulo,
                   f"{local}: {detalle}. Revisa si hay que comprar antes de la lista del lunes."))
