"""Promociones y merma (RF-082, SDD-14, CA-14.07).

Una propuesta de descuento o combo se calcula sobre stock APTO: lote disponible, con fecha límite conocida y no vencida. Un lote
vencido, en cuarentena o bloqueado, o sin fecha límite (trazabilidad incompleta), nunca se ofrece. Se estima el costo incremental,
la canibalización (ventas que se habrían hecho a precio completo) y la merma evitable (unidades que sin la promoción se perderían).
Un combo cuyo margen queda bajo el piso aprobado por Gerencia queda BLOQUEADO y no se puede aprobar. Las campañas se aprueban antes
de activar, y quien propone no aprueba. Aprobar o activar NO cambia la carta ni los precios: la publicación real es otro flujo (RF-010).
Montos en CLP enteros; el costo del combo usa el costo del primer lote apto por FEFO de cada insumo (sin costo no hay margen).
"""
from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .abastecimiento import Abastecimiento, _dec
from .operacion import TransicionInvalida

MAX_ITEMS = 5
MAX_CANTIDAD = 20
MIN_MOTIVO = 10
CENT = Decimal("0.01")


def _entero(valor, nombre: str, *, minimo: int = 1, maximo: int | None = None) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < minimo or (maximo is not None and valor > maximo):
        raise TransicionInvalida(f"{nombre} inválido")
    return valor


def _clp(valor: Decimal) -> int:
    return int(valor.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _motivo(motivo: str | None) -> str:
    motivo = (motivo or "").strip()
    if len(motivo) < MIN_MOTIVO:
        raise TransicionInvalida(f"escribe el motivo, con al menos {MIN_MOTIVO} letras")
    return motivo


class Promociones(Abastecimiento):
    # ------------------------------------------------------------------ política de margen
    def fijar_politica(self, actor: Actor, empresa_id: str, margen_minimo_pct, ventana_dias) -> dict:
        """Margen mínimo y ventana (días a vencer) que Gerencia aprueba para las promociones. Cada cambio es una fila nueva."""
        actor.exigir("fijar_politica_promocion", empresa_id, None)
        margen = _dec(margen_minimo_pct, "margen mínimo", Decimal(0))
        if margen >= 100:
            raise TransicionInvalida("el margen mínimo debe ser menor que 100 %")
        ventana = _entero(ventana_dias, "ventana en días", maximo=60)
        with self.c.transaction():
            fila = self.c.execute("INSERT INTO promocion_politicas (empresa_id, margen_minimo_pct, ventana_dias, aprobado_por) "
                                  "VALUES (%s, %s, %s, %s) RETURNING id", (empresa_id, margen, ventana, actor.usuario_id)).fetchone()
            self._auditar(actor, empresa_id, None, "fijar_politica_promocion", "politica", str(fila[0]),
                          datos={"margen_minimo_pct": str(margen), "ventana_dias": ventana})
        return {"politica_id": fila[0], "margen_minimo_pct": str(margen), "ventana_dias": ventana}

    def _politica(self, empresa_id: str) -> tuple[Decimal, int]:
        fila = self.c.execute("SELECT margen_minimo_pct, ventana_dias FROM promocion_politicas WHERE empresa_id = %s "
                              "ORDER BY id DESC LIMIT 1", (empresa_id,)).fetchone()
        if fila is None:
            raise TransicionInvalida("no hay margen mínimo aprobado: Gerencia debe fijarlo antes de proponer promociones")
        return fila[0], fila[1]

    # ------------------------------------------------------------------ evaluación de aptitud
    def _lotes_insumo(self, empresa_id: str, sucursal_id: str, insumo_id: str, hoy: date) -> tuple[list[dict], list[str]]:
        """Lotes con saldo del insumo: (aptos en orden FEFO, motivos por los que otros no se ofrecen)."""
        filas = self.c.execute(
            f"SELECT l.id, l.fecha_limite, l.costo_unitario_clp, {lotes.ESTADO_LOTE}, "
            "(SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id) "
            "FROM lotes l WHERE l.empresa_id = %s AND l.sucursal_id = %s AND l.insumo_id = %s "
            "ORDER BY l.fecha_limite NULLS LAST, l.fecha_recepcion, l.id", (empresa_id, sucursal_id, insumo_id)).fetchall()
        aptos, motivos = [], []
        for lote_id, limite, costo, estado, saldo in filas:
            if saldo <= 0:
                continue
            if estado != "disponible":
                motivos.append(f"lote {lote_id} en estado {estado}")
            elif limite is None:
                motivos.append(f"lote {lote_id} sin fecha límite (trazabilidad incompleta)")
            elif limite < hoy:
                motivos.append(f"lote {lote_id} vencido")
            else:
                aptos.append({"lote_id": lote_id, "fecha_limite": limite, "costo": costo, "saldo": saldo})
        return aptos, motivos

    def _evaluar(self, empresa_id: str, sucursal_id: str, items: list, hoy: date) -> dict:
        """Precio base, receta total, lotes aptos, costo y días a vencer. Lanza TransicionInvalida si no se puede ofrecer."""
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
            raise TransicionInvalida(f"la promoción lleva entre 1 y {MAX_ITEMS} productos")
        vistos, detalle, requisitos, base = set(), [], {}, 0
        for item in items:
            if not isinstance(item, dict) or set(item) - {"producto_id", "cantidad"}:
                raise TransicionInvalida("cada producto lleva solo producto_id y cantidad")
            producto, cantidad = item.get("producto_id"), _entero(item.get("cantidad"), "cantidad", maximo=MAX_CANTIDAD)
            if not isinstance(producto, str) or not producto or producto in vistos:
                raise TransicionInvalida("producto inválido o repetido")
            vistos.add(producto)
            fila = self.c.execute(
                "SELECT cs.version, pv.precio_clp FROM carta_sucursal cs JOIN producto_versiones pv ON pv.empresa_id = cs.empresa_id "
                "AND pv.producto_id = cs.producto_id AND pv.version = cs.version WHERE cs.empresa_id = %s AND cs.sucursal_id = %s "
                "AND cs.producto_id = %s AND cs.disponible", (empresa_id, sucursal_id, producto)).fetchone()
            if fila is None:
                raise TransicionInvalida(f"el producto {producto} no está disponible en la carta de la sucursal")
            version, precio = fila
            receta = self.c.execute("SELECT insumo_id, cantidad FROM receta_lineas WHERE empresa_id = %s AND producto_id = %s AND version = %s",
                                    (empresa_id, producto, version)).fetchall()
            if not receta:
                raise TransicionInvalida(f"el producto {producto} no tiene receta: trazabilidad incompleta")
            for insumo, cant in receta:
                requisitos[insumo] = requisitos.get(insumo, Decimal(0)) + cant * cantidad
            base += precio * cantidad
            detalle.append({"producto_id": producto, "version": version, "cantidad": cantidad, "precio_clp": precio})
        stock, costo, dias, usados = None, Decimal(0), None, []
        for insumo, req in sorted(requisitos.items()):
            aptos, motivos = self._lotes_insumo(empresa_id, sucursal_id, insumo, hoy)
            if not aptos:
                causa = "; ".join(motivos) if motivos else "sin existencias"
                raise TransicionInvalida(f"no se ofrece: «{insumo}» no tiene stock apto ({causa})")
            unidades = int((sum(a["saldo"] for a in aptos) / req).to_integral_value(rounding=ROUND_FLOOR))
            if unidades < 1:
                raise TransicionInvalida(f"no se ofrece: el stock apto de «{insumo}» no alcanza para una unidad")
            if aptos[0]["costo"] is None:
                raise TransicionInvalida(f"costo desconocido de «{insumo}»: no se puede calcular el margen")
            stock = unidades if stock is None else min(stock, unidades)
            costo += req * aptos[0]["costo"]
            d = (aptos[0]["fecha_limite"] - hoy).days
            dias = d if dias is None else min(dias, d)
            usados += [{"insumo_id": insumo, **a} for a in aptos]
        return {"items": detalle, "precio_base_clp": base, "costo": costo, "stock_unidades": stock, "dias_a_vencer": dias, "lotes": usados}

    def candidatos(self, actor: Actor, empresa_id: str, sucursal_id: str, *, hoy: date | None = None) -> list[dict]:
        """Productos de la carta con su aptitud: lo ofertable (con días a vencer) y, si no, por qué no se ofrece."""
        actor.exigir("ver_promociones", empresa_id, sucursal_id)
        hoy = hoy or lotes.hoy()
        _, ventana = self._politica(empresa_id)
        filas = self.c.execute("SELECT producto_id FROM carta_sucursal WHERE empresa_id = %s AND sucursal_id = %s AND disponible "
                               "ORDER BY producto_id", (empresa_id, sucursal_id)).fetchall()
        salida = []
        for (producto,) in filas:
            try:
                e = self._evaluar(empresa_id, sucursal_id, [{"producto_id": producto, "cantidad": 1}], hoy)
            except TransicionInvalida as error:
                salida.append({"producto_id": producto, "ofertable": False, "razon": str(error)})
                continue
            proximo = e["dias_a_vencer"] <= ventana
            salida.append({"producto_id": producto, "ofertable": proximo, "dias_a_vencer": e["dias_a_vencer"],
                           "stock_unidades": e["stock_unidades"],
                           "razon": None if proximo else f"ningún lote vence dentro de {ventana} días"})
        return salida

    # ------------------------------------------------------------------ propuesta
    def proponer(self, actor: Actor, empresa_id: str, sucursal_id: str, items: list, descuento_pct, *,
                 demanda_base_diaria=0, incremento_demanda_pct=0, capacidad_diaria=None, clave: str | None = None,
                 hoy: date | None = None) -> dict:
        actor.exigir("proponer_promocion", empresa_id, sucursal_id)
        descuento = _dec(descuento_pct, "descuento", Decimal(0))
        if not Decimal(0) < descuento < Decimal(100):
            raise TransicionInvalida("el descuento debe estar entre 0 y 100 %")
        demanda = _dec(demanda_base_diaria, "demanda diaria", Decimal(0))
        incremento = _dec(incremento_demanda_pct, "incremento de demanda", Decimal(0))
        if incremento > 1000:
            raise TransicionInvalida("incremento de demanda: no puede superar 1000 %")
        capacidad = None if capacidad_diaria is None else _entero(capacidad_diaria, "capacidad diaria", maximo=100_000)
        hoy = hoy or lotes.hoy()

        def operacion() -> dict:
            minimo, ventana = self._politica(empresa_id)
            e = self._evaluar(empresa_id, sucursal_id, items, hoy)
            if e["dias_a_vencer"] > ventana:
                raise TransicionInvalida(f"ningún lote vence dentro de {ventana} días: no hace falta promocionar")
            base, costo = e["precio_base_clp"], e["costo"]
            promo = _clp(Decimal(base) * (Decimal(100) - descuento) / 100)
            if promo < 1:
                raise TransicionInvalida("el precio de la promoción queda en cero")
            margen = ((Decimal(promo) - costo) / Decimal(promo) * 100).quantize(CENT, rounding=ROUND_HALF_UP)
            dias = max(1, e["dias_a_vencer"])
            stock = e["stock_unidades"]
            sin_promo = min(stock, int((demanda * dias).to_integral_value(rounding=ROUND_FLOOR)))
            con_promo = int((demanda * dias * (1 + incremento / 100)).to_integral_value(rounding=ROUND_FLOOR))
            if capacidad is not None:
                con_promo = min(con_promo, capacidad * dias)
            con_promo = min(stock, con_promo)
            canibalizadas = min(sin_promo, con_promo)
            incrementales = con_promo - canibalizadas
            merma_unidades = max(0, con_promo - sin_promo)
            canibalizacion = _clp(Decimal(canibalizadas) * (base - promo))
            costo_incremental = _clp(Decimal(incrementales) * costo)
            merma_clp = _clp(Decimal(merma_unidades) * costo)
            delta = _clp(Decimal(con_promo) * (promo - costo) - Decimal(sin_promo) * (base - costo))
            bloqueo = None
            if margen < minimo:
                bloqueo = f"bajo_piso_margen: margen {margen} % menor que el mínimo aprobado {minimo} %"
            estado = "bloqueada" if bloqueo else "propuesta"
            promocion_id = lotes.nuevo_id("PRM")
            supuestos = {"demanda_base_diaria": str(demanda), "incremento_demanda_pct": str(incremento),
                         "capacidad_diaria": capacidad, "ventana_dias": ventana, "fecha_evaluacion": hoy.isoformat(),
                         "costo_por": "primer lote apto por FEFO de cada insumo"}
            self.c.execute(
                "INSERT INTO promociones (empresa_id, id, sucursal_id, tipo, descuento_pct, precio_base_clp, precio_promo_clp, "
                "costo_unitario_clp, margen_pct, margen_minimo_pct, dias_a_vencer, stock_unidades, unidades_sugeridas, "
                "merma_evitable_unidades, merma_evitable_clp, costo_incremental_clp, canibalizacion_clp, contribucion_delta_clp, "
                "supuestos, estado, motivo_bloqueo, propuesto_por, clave) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, promocion_id, sucursal_id, "combo" if len(e["items"]) > 1 else "descuento", descuento, base, promo,
                 costo.quantize(CENT, rounding=ROUND_HALF_UP), margen, minimo, e["dias_a_vencer"], stock, con_promo, merma_unidades,
                 merma_clp, costo_incremental, canibalizacion, delta, json.dumps(supuestos), estado, bloqueo, actor.usuario_id, clave))
            for it in e["items"]:
                self.c.execute("INSERT INTO promocion_items (empresa_id, promocion_id, producto_id, version, cantidad, precio_clp) "
                               "VALUES (%s, %s, %s, %s, %s, %s)",
                               (empresa_id, promocion_id, it["producto_id"], it["version"], it["cantidad"], it["precio_clp"]))
            for lt in e["lotes"]:
                self.c.execute("INSERT INTO promocion_lotes (empresa_id, promocion_id, insumo_id, lote_id, fecha_limite, saldo, "
                               "costo_unitario_clp) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                               (empresa_id, promocion_id, lt["insumo_id"], lt["lote_id"], lt["fecha_limite"], lt["saldo"], lt["costo"]))
            self._evento_promocion(empresa_id, promocion_id, "bloqueada" if bloqueo else "propuesta", actor, bloqueo)
            self._auditar(actor, empresa_id, sucursal_id, "proponer_promocion", "promocion", promocion_id, bloqueo or "",
                          datos={"estado": estado, "margen_pct": str(margen), "descuento_pct": str(descuento),
                                 "productos": [i["producto_id"] for i in e["items"]]})
            return {"promocion_id": promocion_id, "estado": estado, "tipo": "combo" if len(e["items"]) > 1 else "descuento",
                    "precio_base_clp": base, "precio_promo_clp": promo, "costo_unitario_clp": str(costo.quantize(CENT)),
                    "margen_pct": str(margen), "margen_minimo_pct": str(minimo), "dias_a_vencer": e["dias_a_vencer"],
                    "stock_unidades": stock, "unidades_sugeridas": con_promo, "merma_evitable_unidades": merma_unidades,
                    "merma_evitable_clp": merma_clp, "costo_incremental_clp": costo_incremental, "canibalizacion_clp": canibalizacion,
                    "contribucion_delta_clp": delta, "motivo_bloqueo": bloqueo, "requiere_aprobacion": True,
                    "lotes": sorted({lt["lote_id"] for lt in e["lotes"]})}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "proponer_promocion",
                                  {"sucursal": sucursal_id, "items": items, "descuento": str(descuento), "demanda": str(demanda),
                                   "incremento": str(incremento), "capacidad": capacidad, "hoy": hoy.isoformat()}, operacion)

    def _evento_promocion(self, empresa_id: str, promocion_id: str, evento: str, actor: Actor, motivo: str | None) -> None:
        self.c.execute("INSERT INTO promocion_eventos (empresa_id, promocion_id, evento, actor, motivo) VALUES (%s, %s, %s, %s, %s)",
                       (empresa_id, promocion_id, evento, actor.usuario_id, motivo))

    def _bloquear(self, empresa_id: str, promocion_id: str) -> tuple:
        fila = self.c.execute("SELECT sucursal_id, estado, propuesto_por FROM promociones WHERE empresa_id = %s AND id = %s FOR UPDATE",
                              (empresa_id, promocion_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila

    # ------------------------------------------------------------------ decisión, activación y cierre
    def decidir(self, actor: Actor, empresa_id: str, promocion_id: str, aprobar: bool, motivo: str | None = None) -> dict:
        """Aprueba o rechaza una propuesta. Quien propone no decide; una bloqueada por margen no se puede aprobar."""
        with self.c.transaction():
            sucursal_id, estado, propuesto_por = self._bloquear(empresa_id, promocion_id)
            actor.exigir("aprobar_promocion", empresa_id, sucursal_id)
            if estado == "bloqueada":
                raise TransicionInvalida("la promoción está bloqueada (margen bajo el piso aprobado) y no se puede aprobar")
            if estado != "propuesta":
                raise TransicionInvalida(f"la promoción está {estado}: solo se decide lo que está propuesto")
            if propuesto_por == actor.usuario_id:
                raise TransicionInvalida("quien propone la promoción no la aprueba: lo decide otra persona")
            if not aprobar:
                motivo = _motivo(motivo)
            nuevo = "aprobada" if aprobar else "rechazada"
            self.c.execute("UPDATE promociones SET estado = %s, decidido_por = %s, decidido_en = clock_timestamp(), motivo_decision = %s "
                           "WHERE empresa_id = %s AND id = %s", (nuevo, actor.usuario_id, (motivo or "").strip() or None, empresa_id, promocion_id))
            self._evento_promocion(empresa_id, promocion_id, nuevo, actor, motivo)
            self._auditar(actor, empresa_id, sucursal_id, f"promocion_{nuevo}", "promocion", promocion_id, motivo or "")
        return {"promocion_id": promocion_id, "estado": nuevo}

    def activar(self, actor: Actor, empresa_id: str, promocion_id: str, *, hoy: date | None = None) -> dict:
        """Deja la campaña activa. Exige aprobación y que sus lotes sigan aptos; no modifica la carta ni los precios."""
        hoy = hoy or lotes.hoy()
        motivo_cierre = None
        with self.c.transaction():
            sucursal_id, estado, _ = self._bloquear(empresa_id, promocion_id)
            actor.exigir("activar_promocion", empresa_id, sucursal_id)
            if estado != "aprobada":
                raise TransicionInvalida(f"la promoción está {estado}: sin aprobación no se activa ni se publica")
            malos = self.c.execute(
                f"SELECT pl.lote_id, pl.fecha_limite < %s, {lotes.ESTADO_LOTE}, "
                "(SELECT COALESCE(sum(k.cantidad), 0) FROM movimientos_kardex k WHERE k.empresa_id = l.empresa_id AND k.lote_id = l.id) "
                "FROM promocion_lotes pl JOIN lotes l ON l.empresa_id = pl.empresa_id AND l.id = pl.lote_id "
                "WHERE pl.empresa_id = %s AND pl.promocion_id = %s", (hoy, empresa_id, promocion_id)).fetchall()
            vencidos = [m[0] for m in malos if m[1] or m[2] != "disponible"]
            if vencidos:
                motivo_cierre = f"el lote {vencidos[0]} ya no es apto (vencido o fuera de uso)"
                self.c.execute("UPDATE promociones SET estado = 'cerrada' WHERE empresa_id = %s AND id = %s", (empresa_id, promocion_id))
                self._evento_promocion(empresa_id, promocion_id, "cerrada", actor, motivo_cierre)
                self._auditar(actor, empresa_id, sucursal_id, "promocion_cerrada", "promocion", promocion_id, motivo_cierre)
            else:
                self.c.execute("UPDATE promociones SET estado = 'activa' WHERE empresa_id = %s AND id = %s", (empresa_id, promocion_id))
                self._evento_promocion(empresa_id, promocion_id, "activada", actor, None)
                self._auditar(actor, empresa_id, sucursal_id, "promocion_activada", "promocion", promocion_id)
        if motivo_cierre:
            raise TransicionInvalida(f"la promoción se cerró: {motivo_cierre}")
        return {"promocion_id": promocion_id, "estado": "activa", "modifica_carta": False}

    def cerrar(self, actor: Actor, empresa_id: str, promocion_id: str, motivo: str) -> dict:
        motivo = _motivo(motivo)
        with self.c.transaction():
            sucursal_id, estado, _ = self._bloquear(empresa_id, promocion_id)
            actor.exigir("activar_promocion", empresa_id, sucursal_id)
            if estado not in ("aprobada", "activa"):
                raise TransicionInvalida(f"la promoción está {estado}: solo se cierra lo aprobado o activo")
            self.c.execute("UPDATE promociones SET estado = 'cerrada' WHERE empresa_id = %s AND id = %s", (empresa_id, promocion_id))
            self._evento_promocion(empresa_id, promocion_id, "cerrada", actor, motivo)
            self._auditar(actor, empresa_id, sucursal_id, "promocion_cerrada", "promocion", promocion_id, motivo)
        return {"promocion_id": promocion_id, "estado": "cerrada"}

    # ------------------------------------------------------------------ lectura
    def ver(self, actor: Actor, empresa_id: str, promocion_id: str) -> dict:
        fila = self.c.execute("SELECT sucursal_id FROM promociones WHERE empresa_id = %s AND id = %s", (empresa_id, promocion_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        actor.exigir("ver_promociones", empresa_id, fila[0])
        cabecera = self.c.execute(
            "SELECT estado, tipo, descuento_pct, precio_base_clp, precio_promo_clp, costo_unitario_clp, margen_pct, margen_minimo_pct, "
            "dias_a_vencer, stock_unidades, unidades_sugeridas, merma_evitable_unidades, merma_evitable_clp, costo_incremental_clp, "
            "canibalizacion_clp, contribucion_delta_clp, supuestos, motivo_bloqueo, propuesto_por, decidido_por, motivo_decision "
            "FROM promociones WHERE empresa_id = %s AND id = %s", (empresa_id, promocion_id)).fetchone()
        campos = ("estado", "tipo", "descuento_pct", "precio_base_clp", "precio_promo_clp", "costo_unitario_clp", "margen_pct",
                  "margen_minimo_pct", "dias_a_vencer", "stock_unidades", "unidades_sugeridas", "merma_evitable_unidades",
                  "merma_evitable_clp", "costo_incremental_clp", "canibalizacion_clp", "contribucion_delta_clp", "supuestos",
                  "motivo_bloqueo", "propuesto_por", "decidido_por", "motivo_decision")
        d = {k: (str(v) if isinstance(v, Decimal) else v) for k, v in zip(campos, cabecera)}
        d["promocion_id"], d["sucursal_id"] = promocion_id, fila[0]
        d["items"] = [{"producto_id": p, "version": v, "cantidad": c, "precio_clp": pr} for p, v, c, pr in self.c.execute(
            "SELECT producto_id, version, cantidad, precio_clp FROM promocion_items WHERE empresa_id = %s AND promocion_id = %s "
            "ORDER BY producto_id", (empresa_id, promocion_id)).fetchall()]
        d["lotes"] = [{"insumo_id": i, "lote_id": l, "fecha_limite": f.isoformat(), "saldo": str(s)} for i, l, f, s in self.c.execute(
            "SELECT insumo_id, lote_id, fecha_limite, saldo FROM promocion_lotes WHERE empresa_id = %s AND promocion_id = %s "
            "ORDER BY insumo_id, fecha_limite, lote_id", (empresa_id, promocion_id)).fetchall()]
        d["eventos"] = [{"evento": e, "actor": a, "motivo": m, "creado_en": t.isoformat()} for e, a, m, t in self.c.execute(
            "SELECT evento, actor, motivo, creado_en FROM promocion_eventos WHERE empresa_id = %s AND promocion_id = %s ORDER BY id",
            (empresa_id, promocion_id)).fetchall()]
        return d

    def listar(self, actor: Actor, empresa_id: str, sucursal_id: str, estado: str | None = None) -> list[dict]:
        actor.exigir("ver_promociones", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT id, estado, tipo, precio_promo_clp, margen_pct, unidades_sugeridas, creado_en FROM promociones "
            "WHERE empresa_id = %s AND sucursal_id = %s AND (%s::text IS NULL OR estado = %s) ORDER BY creado_en DESC, id DESC LIMIT 200",
            (empresa_id, sucursal_id, estado, estado)).fetchall()
        return [{"promocion_id": i, "estado": e, "tipo": t, "precio_promo_clp": p, "margen_pct": str(m), "unidades_sugeridas": u,
                 "creado_en": c.isoformat()} for i, e, t, p, m, u, c in filas]
