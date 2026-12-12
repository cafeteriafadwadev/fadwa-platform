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

from ..core.permisos import NoEncontrado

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


# ------------------------------------------------------------------ ubicaciones (INV, ADR-0015)
def ubicacion_principal(c, empresa_id, sucursal_id, tipo: str = "operativa") -> str:
    """Dónde se vende (`operativa`) o dónde se guarda lo comprado (`almacen`) en este local."""
    fila = c.execute("SELECT id FROM ubicaciones WHERE empresa_id = %s AND sucursal_id = %s AND tipo = %s AND principal",
                     (empresa_id, sucursal_id, tipo)).fetchone()
    if fila is None:
        raise NoEncontrado("recurso no encontrado")
    return fila[0]


def ubicacion_valida(c, empresa_id, sucursal_id, ubicacion_id, tipo: str = "operativa") -> str:
    """La pedida, si existe y está activa; sin pedido, la principal de ese tipo."""
    if not ubicacion_id:
        return ubicacion_principal(c, empresa_id, sucursal_id, tipo)
    if not c.execute("SELECT 1 FROM ubicaciones WHERE empresa_id = %s AND sucursal_id = %s AND id = %s AND activa",
                     (empresa_id, sucursal_id, ubicacion_id)).fetchone():
        raise NoEncontrado("recurso no encontrado")
    return ubicacion_id


def bloquear(c, empresa_id, sucursal_id, insumo_id) -> None:
    """Lotes del insumo en orden fijo (id): dos salidas simultáneas no reparten el mismo saldo."""
    c.execute("SELECT id FROM lotes WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = %s ORDER BY id FOR UPDATE",
              (empresa_id, sucursal_id, insumo_id))


def con_saldo(c, empresa_id, sucursal_id, insumo_id, ubicacion_id, *, aptos: bool = True, fecha: date | None = None) -> list[tuple]:
    """[(lote_id, costo, saldo)] con saldo en la ubicación, lo primero en vencer primero. `aptos=False`: lo vencido o bloqueado."""
    filas = c.execute(
        "SELECT l.id, l.costo_unitario_clp, (SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k "
        "  WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id AND k.ubicacion_id = %s) "
        "FROM lotes l WHERE l.empresa_id = %s AND l.sucursal_id = %s AND l.insumo_id = %s "
        f"AND ((l.fecha_limite IS NULL OR l.fecha_limite >= %s) AND {ESTADO_LOTE} = 'disponible') = %s "
        "ORDER BY l.fecha_limite NULLS LAST, l.fecha_recepcion, l.id",
        (ubicacion_id, empresa_id, sucursal_id, insumo_id, hoy() if fecha is None else fecha, aptos)).fetchall()
    return [f for f in filas if f[2] > 0]


def disponible_en(c, empresa_id, sucursal_id, insumo_id, ubicacion_id) -> Decimal:
    """Lo que se puede usar o trasladar desde esa ubicación: su saldo sin lo vencido ni lo bloqueado."""
    (saldo,) = c.execute("SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s "
                         "AND insumo_id = %s AND ubicacion_id = %s", (empresa_id, sucursal_id, insumo_id, ubicacion_id)).fetchone()
    return saldo - sum((s for _, _, s in con_saldo(c, empresa_id, sucursal_id, insumo_id, ubicacion_id, aptos=False)), Decimal(0))


def regularizar(c, empresa_id, sucursal_id, insumo_id, ubicacion_id, actor_id) -> None:
    """Lo que se vendió antes de anotar el traslado quedó sin lote: se imputa a los lotes que llegaron. El saldo no cambia."""
    (debe,) = c.execute("SELECT COALESCE(-sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s "
                        "AND insumo_id = %s AND ubicacion_id = %s AND sin_lote",
                        (empresa_id, sucursal_id, insumo_id, ubicacion_id)).fetchone()
    for lote_id, costo, saldo in con_saldo(c, empresa_id, sucursal_id, insumo_id, ubicacion_id):
        if debe <= 0:
            return
        toma = min(saldo, debe)
        debe -= toma
        for cantidad, lote in ((-toma, lote_id), (toma, None)):
            c.execute("INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, causa, lote_id, "
                      "sin_lote, costo_unitario_clp, actor) VALUES (%s, %s, %s, %s, %s, 'regularizacion', %s, %s, %s, %s)",
                      (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, lote, lote is None, costo, actor_id))


def consumir(c, empresa_id, sucursal_id, insumo_id, cantidad: Decimal, causa: str, actor_id: str, *,
             salida_id=None, ajuste_id=None, baja_id=None, ubicacion_id: str | None = None, aptos: bool = True,
             fecha: date | None = None) -> list[dict]:
    """Descuenta `cantidad` por FEFO de la ubicación (por defecto, donde se vende). Devuelve el reparto
    [{lote_id, cantidad, costo}]. `aptos=False` descuenta de lo vencido o bloqueado (bajas)."""
    ubicacion_id = ubicacion_id or ubicacion_principal(c, empresa_id, sucursal_id)
    bloquear(c, empresa_id, sucursal_id, insumo_id)
    lotes = con_saldo(c, empresa_id, sucursal_id, insumo_id, ubicacion_id, aptos=aptos, fecha=fecha)
    restante, reparto = Decimal(cantidad), []
    for lote_id, costo, saldo in lotes:
        if restante <= 0:
            break
        toma = min(saldo, restante)
        reparto.append({"lote_id": lote_id, "cantidad": toma, "costo": costo})
        restante -= toma
    if restante > 0:
        reparto.append({"lote_id": None, "cantidad": restante, "costo": costo_vigente(c, empresa_id, insumo_id)})
    for parte in reparto:
        c.execute(
            "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id, cantidad, causa, salida_id, "
            "ajuste_id, baja_id, lote_id, sin_lote, costo_unitario_clp, actor) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, sucursal_id, insumo_id, ubicacion_id, -parte["cantidad"], causa, salida_id, ajuste_id, baja_id,
             parte["lote_id"], parte["lote_id"] is None, parte["costo"], actor_id),
        )
    if aptos:  # dar de baja lo vencido no quita nada disponible
        _avisar_si_falta(c, empresa_id, sucursal_id, insumo_id, Decimal(cantidad), ubicacion_id)
    return reparto


def _avisar_si_falta(c, empresa_id, sucursal_id, insumo_id, consumido: Decimal, ubicacion_id: str) -> None:
    """D-03 y D-09 (RF-072): aviso dentro de la aplicación cuando un consumo deja el insumo en su mínimo o en cero.
    Solo al cruzar: no se repite hasta que vuelva a subir. Informa; la venta sigue (RF-073 retirado).
    Cuenta bodega y cocina juntas; si falta en la cocina y queda en la bodega, el aviso es traerlo, no comprar (INV)."""
    (disponible,) = c.execute(
        "SELECT COALESCE((SELECT sum(k.cantidad) FROM movimientos_kardex k WHERE k.empresa_id = %(e)s AND k.sucursal_id = %(s)s "
        "AND k.insumo_id = %(i)s), 0) - COALESCE((SELECT sum(GREATEST(x.saldo, 0)) FROM (SELECT (SELECT COALESCE(sum(k.cantidad), 0) "
        "FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id) AS saldo FROM lotes l "
        "WHERE l.empresa_id = %(e)s AND l.sucursal_id = %(s)s AND l.insumo_id = %(i)s "
        f"AND (l.fecha_limite < %(hoy)s OR {ESTADO_LOTE} <> 'disponible')) x), 0)",
        {"e": empresa_id, "s": sucursal_id, "i": insumo_id, "hoy": hoy()}).fetchone()
    antes = disponible + consumido
    insumo, unidad, local, minimo, piso_cocina, ubicacion, tipo_ubicacion = c.execute(
        "SELECT i.nombre, i.unidad, s.nombre, r.minimo, COALESCE(r.minimo_operativa, 0), ub.nombre, ub.tipo FROM insumos i JOIN sucursales s ON s.empresa_id = i.empresa_id AND s.id = %s "
        "JOIN ubicaciones ub ON ub.empresa_id = s.empresa_id AND ub.sucursal_id = s.id AND ub.id = %s "
        "LEFT JOIN cafeteria_reposicion r ON r.empresa_id = i.empresa_id AND r.sucursal_id = s.id AND r.insumo_id = i.id "
        "WHERE i.empresa_id = %s AND i.id = %s", (sucursal_id, ubicacion_id, empresa_id, insumo_id)).fetchone()
    if tipo_ubicacion == "operativa":
        aqui = disponible_en(c, empresa_id, sucursal_id, insumo_id, ubicacion_id)
        fuera = disponible - aqui
        if aqui + consumido > piso_cocina >= aqui and fuera > 0:
            queda = format(fuera.normalize(), "f").replace(".", ",")
            notificar(c, empresa_id, sucursal_id, ("administracion", "bodega"), "traer", f"Trae de bodega: {insumo}",
                      f"{local}: en {ubicacion.lower()} queda poco o nada de {insumo}, pero hay {queda} {unidad} guardados. "
                      "No hace falta comprar.")
    if antes > 0 >= disponible:
        tipo, titulo, detalle = "agotado", f"Se agotó: {insumo}", f"no queda {insumo} en el inventario"
    elif minimo is not None and antes > minimo >= disponible > 0:
        queda, piso = (format(v.normalize(), "f").replace(".", ",") for v in (disponible, minimo))
        tipo, titulo, detalle = "minimo", f"Queda poco: {insumo}", f"quedan {queda} {unidad} de {insumo} y el mínimo es {piso}"
    else:
        return
    notificar(c, empresa_id, sucursal_id, ("administracion", "compras"), tipo, titulo,
              f"{local}: {detalle}. Revisa si hay que comprar antes de la lista del lunes.")


def notificar(c, empresa_id, sucursal_id, roles, tipo, titulo, texto) -> None:
    for rol in roles:
        aviso = nuevo_id("NOT")
        c.execute("INSERT INTO notificaciones (empresa_id, id, canal, destinatario_rol, sucursal_id, referencia, titulo, texto, enlace) "
                  "VALUES (%s, %s, 'app', %s, %s, %s, %s, %s, '/bodega')",
                  (empresa_id, aviso, rol, sucursal_id, f"{tipo}:{aviso}", titulo, texto))
