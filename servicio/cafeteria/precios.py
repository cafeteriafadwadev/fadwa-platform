"""Precio pagado contra precio de mercado y cotizaciones por proveedor (RF-075, D-06, CP-C01.02, ADR-0017).

Cada local compara con su localidad (Chillán). Lo pagado sale de las recepciones (costo por unidad del insumo, neto);
las referencias de mercado y las cotizaciones se guardan aparte y no cambian costos ni precios de venta. Antes de
comparar todo se lleva a la unidad del insumo y sin IVA. Un precio desconocido no se inventa: queda vacío.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .abastecimiento import Abastecimiento, _dec
from .operacion import TransicionInvalida

IVA = Decimal("1.19")
TIPOS_PRECIO = ("vigente", "oferta", "regular")
# Unidad de la referencia → (unidad del insumo, cuántas trae una).
_UNIDADES = {"l": ("ml", 1000), "lt": ("ml", 1000), "litro": ("ml", 1000), "ml": ("ml", 1), "cc": ("ml", 1),
             "kg": ("g", 1000), "g": ("g", 1), "gr": ("g", 1), "un": ("u", 1), "u": ("u", 1), "unidad": ("u", 1)}


def factor_unidad(unidad_referencia: str, unidad_insumo: str) -> Decimal:
    """Cuántas unidades del insumo trae una unidad de la referencia (1 L = 1000 ml; «bandeja 30 un» = 30 u)."""
    texto = (unidad_referencia or "").strip().lower()
    cantidad = Decimal(1)
    m = re.match(r"^(?:\D*?)(\d+(?:[.,]\d+)?)\s*(\D+)$", texto)  # «bandeja 30 un», «malla 2 kg»
    if m:
        cantidad, texto = Decimal(m.group(1).replace(",", ".")), m.group(2).strip()
    destino = _UNIDADES.get(texto)
    if destino is None or destino[0] != unidad_insumo:
        raise TransicionInvalida(f"no se puede llevar «{unidad_referencia}» a {unidad_insumo}")
    return cantidad * destino[1]


def _neto_por_unidad(precio, contenido, incluye_iva: bool) -> Decimal:
    return Decimal(precio) / Decimal(contenido) / (IVA if incluye_iva else 1)


def _tipo(texto: str) -> str:
    tipo = (texto or "").strip().lower().split(" ")[0]
    if tipo not in TIPOS_PRECIO:
        raise TransicionInvalida("el tipo de precio debe ser vigente, oferta o regular")
    return tipo


def _fecha(valor) -> date:
    try:
        return valor if isinstance(valor, date) else date.fromisoformat(str(valor))
    except ValueError:
        raise TransicionInvalida("fecha inválida (use AAAA-MM-DD)") from None


class Precios(Abastecimiento):
    def _localidad(self, empresa_id: str, sucursal_id: str) -> str:
        fila = self.c.execute("SELECT localidad FROM sucursales WHERE empresa_id = %s AND id = %s", (empresa_id, sucursal_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila[0]

    def _unidad(self, empresa_id: str, insumo_id: str) -> str:
        fila = self.c.execute("SELECT unidad FROM insumos WHERE empresa_id = %s AND id = %s", (empresa_id, insumo_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila[0]

    # ------------------------------------------------------------------ registro
    def registrar_referencia(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str, *, comercio: str,
                             producto: str, precio_clp, contenido, tipo_precio: str, fecha_consulta, incluye_iva: bool = True,
                             fuente: str | None = None, clave: str | None = None) -> dict:
        """Un precio visto en un comercio de la localidad del local. `contenido`: cuánto trae, en la unidad del insumo."""
        actor.exigir("registrar_precio_mercado", empresa_id, sucursal_id)
        comercio, producto = (comercio or "").strip(), (producto or "").strip()
        if not comercio or not producto:
            raise TransicionInvalida("indica el comercio y el producto")
        precio, cont = _dec(precio_clp, "precio", Decimal("0.01")), _dec(contenido, "contenido", Decimal("0.000001"))
        tipo, fecha = _tipo(tipo_precio), _fecha(fecha_consulta)
        if fecha > lotes.hoy():
            raise TransicionInvalida("la fecha de consulta no puede ser futura")
        with self.c.transaction():
            localidad = self._localidad(empresa_id, sucursal_id)
            self._unidad(empresa_id, insumo_id)

            def operacion():
                ref = lotes.nuevo_id("PMR")
                self.c.execute(
                    "INSERT INTO precios_mercado (empresa_id, id, insumo_id, localidad, comercio, producto, precio_clp, contenido, "
                    "incluye_iva, tipo_precio, fecha_consulta, fuente, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, ref, insumo_id, localidad, comercio, producto, precio, cont, incluye_iva, tipo, fecha,
                     (fuente or "").strip() or None, actor.usuario_id))
                self._auditar(actor, empresa_id, sucursal_id, "registrar_precio_mercado", "insumo", insumo_id,
                              datos={"comercio": comercio, "precio": str(precio), "contenido": str(cont), "fecha": fecha.isoformat()})
                return {"referencia_id": ref, "insumo_id": insumo_id, "localidad": localidad,
                        "neto_por_unidad": str(round(_neto_por_unidad(precio, cont, incluye_iva), 4))}

            return self._ejecutar(empresa_id, clave, "registrar_precio_mercado",
                                  {"sucursal": sucursal_id, "insumo": insumo_id, "comercio": comercio, "producto": producto,
                                   "precio": str(precio), "contenido": str(cont), "fecha": fecha.isoformat()}, operacion)

    def importar_referencias(self, actor: Actor, empresa_id: str, sucursal_id: str, filas: list[dict]) -> dict:
        """Carga un estudio de mercado (como `specs/referencias/precios-mercado-chillan-*.csv`). Cada fila trae el insumo ya
        elegido, el precio, la unidad de la referencia y el precio por esa unidad; de ahí sale el contenido. Lo que no se
        puede llevar a la unidad del insumo se informa y no se carga. Repetir la carga no duplica."""
        actor.exigir("registrar_precio_mercado", empresa_id, sucursal_id)
        if len(filas) > 1000:
            raise TransicionInvalida("son demasiadas filas: carga hasta 1000 por vez")
        cargadas, omitidas = 0, []
        with self.c.transaction():
            localidad = self._localidad(empresa_id, sucursal_id)
            for n, f in enumerate(filas, start=1):
                try:
                    with self.c.transaction():
                        unidad = self._unidad(empresa_id, f.get("insumo_id") or "")
                        precio = _dec(f.get("precio_clp"), "precio", Decimal("0.01"))
                        por_unidad = _dec(f.get("precio_por_unidad_clp") or f.get("precio_clp"), "precio por unidad", Decimal("0.01"))
                        contenido = precio / por_unidad * factor_unidad(f.get("unidad") or "", unidad)
                        tipo, fecha = _tipo(f.get("tipo_precio") or ""), _fecha(f.get("fecha_consulta"))
                        comercio, producto = (f.get("comercio") or "").strip(), (f.get("producto") or "").strip()
                        if not comercio or not producto:
                            raise TransicionInvalida("falta el comercio o el producto")
                        if fecha > lotes.hoy():
                            raise TransicionInvalida("la fecha de consulta es futura")
                        if self.c.execute(
                                "SELECT 1 FROM precios_mercado WHERE empresa_id = %s AND insumo_id = %s AND localidad = %s AND comercio = %s "
                                "AND producto = %s AND fecha_consulta = %s AND precio_clp = %s",
                                (empresa_id, f["insumo_id"], localidad, comercio, producto, fecha, precio)).fetchone():
                            omitidas.append({"fila": n, "motivo": "ya estaba cargada"})
                            continue
                        self.c.execute(
                            "INSERT INTO precios_mercado (empresa_id, id, insumo_id, localidad, comercio, producto, precio_clp, contenido, "
                            "incluye_iva, tipo_precio, fecha_consulta, fuente, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, true, %s, %s, %s, %s)",
                            (empresa_id, lotes.nuevo_id("PMR"), f["insumo_id"], localidad, comercio, producto, precio,
                             round(contenido, 6), tipo, fecha, (f.get("fuente") or "").strip() or None, actor.usuario_id))
                        cargadas += 1
                except (TransicionInvalida, NoEncontrado, InvalidOperation, ZeroDivisionError) as e:
                    omitidas.append({"fila": n, "motivo": str(e) if not isinstance(e, NoEncontrado) else "sin insumo elegido"})
            self._auditar(actor, empresa_id, sucursal_id, "importar_precios_mercado", "sucursal", sucursal_id,
                          datos={"cargadas": cargadas, "omitidas": len(omitidas)})
        return {"cargadas": cargadas, "omitidas": omitidas, "localidad": localidad}

    def registrar_cotizacion(self, actor: Actor, empresa_id: str, sucursal_id: str, proveedor_id: str, insumo_id: str, *, precio_clp, contenido,
                             fecha, incluye_iva: bool = False, vigente_hasta=None, nota: str | None = None,
                             clave: str | None = None) -> dict:
        """Precio ofrecido por un proveedor. Se guarda aparte de lo pagado y no cambia costos."""
        actor.exigir("registrar_cotizacion", empresa_id, sucursal_id)
        precio, cont = _dec(precio_clp, "precio", Decimal("0.01")), _dec(contenido, "contenido", Decimal("0.000001"))
        dia = _fecha(fecha)
        hasta = None if vigente_hasta in (None, "") else _fecha(vigente_hasta)
        if hasta and hasta < dia:
            raise TransicionInvalida("la vigencia termina antes de la fecha de la cotización")
        with self.c.transaction():
            self._unidad(empresa_id, insumo_id)
            if not self.c.execute("SELECT 1 FROM proveedores WHERE empresa_id = %s AND id = %s", (empresa_id, proveedor_id)).fetchone():
                raise NoEncontrado("recurso no encontrado")

            def operacion():
                cot = lotes.nuevo_id("COT")
                self.c.execute(
                    "INSERT INTO cotizaciones_proveedor (empresa_id, id, proveedor_id, insumo_id, precio_clp, contenido, incluye_iva, fecha, "
                    "vigente_hasta, nota, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, cot, proveedor_id, insumo_id, precio, cont, incluye_iva, dia, hasta, (nota or "").strip() or None,
                     actor.usuario_id))
                self._auditar(actor, empresa_id, sucursal_id, "registrar_cotizacion", "insumo", insumo_id,
                              datos={"proveedor": proveedor_id, "precio": str(precio), "contenido": str(cont)})
                return {"cotizacion_id": cot, "neto_por_unidad": str(round(_neto_por_unidad(precio, cont, incluye_iva), 4))}

            return self._ejecutar(empresa_id, clave, "registrar_cotizacion",
                                  {"proveedor": proveedor_id, "insumo": insumo_id, "precio": str(precio), "contenido": str(cont),
                                   "fecha": dia.isoformat()}, operacion)

    # ------------------------------------------------------------------ consulta
    def _comparar(self, empresa_id: str, sucursal_id: str) -> dict[str, dict]:
        """Por insumo: el último precio pagado y la referencia de mercado más baja de la localidad del local."""
        localidad = self._localidad(empresa_id, sucursal_id)
        pagados = {i: {"neto_por_unidad": costo, "proveedor": prov, "fecha": cuando.astimezone(lotes.ZONA).date().isoformat(),
                       "origen": origen}
                   for i, costo, prov, cuando, origen in self.c.execute(
                       "SELECT DISTINCT ON (pc.insumo_id) pc.insumo_id, pc.costo_unitario_clp, p.razon_social, pc.vigente_desde, pc.origen "
                       "FROM precios_compra pc LEFT JOIN proveedores p ON p.empresa_id = pc.empresa_id AND p.id = pc.proveedor_id "
                       "WHERE pc.empresa_id = %s AND pc.origen = 'recepcion' ORDER BY pc.insumo_id, pc.vigente_desde DESC, pc.id DESC",
                       (empresa_id,)).fetchall()}
        mercado: dict[str, dict] = {}
        for i, comercio, producto, precio, cont, iva, tipo, fecha in self.c.execute(
                "SELECT DISTINCT ON (insumo_id, comercio) insumo_id, comercio, producto, precio_clp, contenido, incluye_iva, tipo_precio, "
                "fecha_consulta FROM precios_mercado WHERE empresa_id = %s AND localidad = %s "
                "ORDER BY insumo_id, comercio, fecha_consulta DESC, creado_en DESC", (empresa_id, localidad)).fetchall():
            neto = _neto_por_unidad(precio, cont, iva)
            actual = mercado.setdefault(i, {"referencias": 0})
            actual["referencias"] += 1
            actual["ultima_consulta"] = max(actual.get("ultima_consulta", fecha), fecha)
            if "neto_por_unidad" not in actual or neto < actual["neto_por_unidad"]:
                actual.update(neto_por_unidad=round(neto, 4), comercio=comercio, producto=producto, precio_clp=precio, contenido=cont,
                              incluye_iva=iva, tipo_precio=tipo, fecha_consulta=fecha.isoformat())
        # Gerencia (2026-12-14): los precios de mercado se actualizan cada vez que se va a comprar. Las compras se preparan
        # cada semana (lista del lunes): una referencia consultada antes del lunes de esta semana está por actualizar.
        semana = lotes.hoy() - timedelta(days=lotes.hoy().weekday())
        for m in mercado.values():
            m["por_actualizar"] = m["ultima_consulta"] < semana
            m["ultima_consulta"] = m["ultima_consulta"].isoformat()
        resultado = {}
        for i in set(pagados) | set(mercado):
            p, m = pagados.get(i), mercado.get(i)
            dif = pct = None
            if p and m:
                dif = round(Decimal(p["neto_por_unidad"]) - m["neto_por_unidad"], 4)
                pct = round(dif / m["neto_por_unidad"] * 100, 1) if m["neto_por_unidad"] else None
            resultado[i] = {"pagado": p, "mercado": m, "diferencia_por_unidad": dif, "diferencia_pct": pct, "localidad": localidad}
        return resultado

    def comparacion(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver_precios", empresa_id, sucursal_id)
        with self.c.transaction():
            datos = self._comparar(empresa_id, sucursal_id)
            insumos = self.c.execute("SELECT id, nombre, unidad FROM insumos WHERE empresa_id = %s ORDER BY nombre", (empresa_id,)).fetchall()
        return [{"insumo_id": i, "nombre": n, "unidad": u, **datos.get(i, {"pagado": None, "mercado": None, "diferencia_por_unidad": None,
                                                                          "diferencia_pct": None})}
                for i, n, u in insumos]

    def referencias(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str) -> list[dict]:
        """Todas las referencias de mercado del insumo en la localidad del local, la más nueva primero."""
        actor.exigir("ver_precios", empresa_id, sucursal_id)
        localidad = self._localidad(empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT id, comercio, producto, precio_clp, contenido, incluye_iva, tipo_precio, fecha_consulta, fuente FROM precios_mercado "
            "WHERE empresa_id = %s AND insumo_id = %s AND localidad = %s ORDER BY fecha_consulta DESC, creado_en DESC LIMIT 200",
            (empresa_id, insumo_id, localidad)).fetchall()
        return [{"referencia_id": r, "comercio": c, "producto": p, "precio_clp": pr, "contenido": co, "incluye_iva": iva,
                 "tipo_precio": t, "fecha_consulta": f.isoformat(), "fuente": fu, "neto_por_unidad": round(_neto_por_unidad(pr, co, iva), 4)}
                for r, c, p, pr, co, iva, t, f, fu in filas]

    def cotizaciones(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str) -> list[dict]:
        """Cotizaciones del insumo por proveedor, la más nueva primero, con la variación contra la anterior del mismo proveedor."""
        actor.exigir("ver_precios", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT c.id, c.proveedor_id, p.razon_social, c.precio_clp, c.contenido, c.incluye_iva, c.fecha, c.vigente_hasta, c.nota "
            "FROM cotizaciones_proveedor c JOIN proveedores p ON p.empresa_id = c.empresa_id AND p.id = c.proveedor_id "
            "WHERE c.empresa_id = %s AND c.insumo_id = %s ORDER BY c.fecha DESC, c.creado_en DESC LIMIT 200",
            (empresa_id, insumo_id)).fetchall()
        salida, ultimo = [], {}
        for cid, pid, razon, precio, cont, iva, fecha, hasta, nota in reversed(filas):
            neto = round(_neto_por_unidad(precio, cont, iva), 4)
            anterior = ultimo.get(pid)
            salida.append({"cotizacion_id": cid, "proveedor_id": pid, "proveedor": razon, "precio_clp": precio, "contenido": cont,
                           "incluye_iva": iva, "fecha": fecha.isoformat(), "vigente_hasta": hasta and hasta.isoformat(), "nota": nota,
                           "neto_por_unidad": neto, "anterior_neto_por_unidad": anterior,
                           "variacion_pct": None if not anterior else round((neto - anterior) / anterior * 100, 1)})
            ultimo[pid] = neto
        return list(reversed(salida))
