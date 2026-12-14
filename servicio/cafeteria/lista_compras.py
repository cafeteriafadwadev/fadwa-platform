"""Lista de compras semanal (RF-030, RF-072, ADR-0014).

Muestra lo agotado y lo que está en su mínimo, con lo ya pedido y lo que falta descontar de las cuentas abiertas.
Sale del inventario total (kardex), que suma bodega y cocina; si un insumo falta en la
cocina pero queda en la bodega, recomienda traerlo en vez de comprarlo (INV, ADR-0015). Los lunes, con la caja
anterior cerrada, Administración la deja guardada. Solo informa: pedir se autoriza en la compra sugerida (ADR-0009)
y nada aquí bloquea ventas (RF-073 retirado).
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from psycopg.types.json import Json

from ..core.permisos import Actor
from . import lotes
from .abastecimiento import Abastecimiento
from .caja import _iso
from .operacion import TransicionInvalida


def lunes(dia: date) -> date:
    return dia - timedelta(days=dia.weekday())


class ListaCompras(Abastecimiento):
    def calcular(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        config = {r["insumo_id"]: r for r in self.reposicion(actor, empresa_id, sucursal_id)}
        sugerido = {s["insumo_id"]: s["sugerido"] for s in self.sugerencia_compra(actor, empresa_id, sucursal_id)}
        en_camino = self._en_camino(empresa_id, sucursal_id)
        usados = {i for (i,) in self.c.execute("SELECT DISTINCT insumo_id FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s",
                                               (empresa_id, sucursal_id)).fetchall()}
        # Pedido en cuentas abiertas que todavía no salió del inventario (lo ya entregado ya se descontó, CP-03.04).
        pendiente = ("FROM cuentas c JOIN unidades_consumo u ON u.empresa_id = c.empresa_id AND u.sucursal_id = c.sucursal_id "
                     "AND u.cuenta_id = c.id AND u.estado NOT IN ('cancelada', 'baja') ")
        donde = ("WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.estado = 'abierta' AND NOT EXISTS (SELECT 1 FROM salidas_inventario s "
                 "WHERE s.empresa_id = u.empresa_id AND s.sucursal_id = u.sucursal_id AND s.unidad_id = u.id)")
        en_cuentas = dict(self.c.execute(
            f"SELECT r.insumo_id, sum(r.cantidad) {pendiente} JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "JOIN receta_lineas r ON r.empresa_id = l.empresa_id AND r.producto_id = l.producto_id AND r.version = l.producto_version "
            f"{donde} GROUP BY r.insumo_id", (empresa_id, sucursal_id)).fetchall())
        (cuentas,) = self.c.execute(f"SELECT count(DISTINCT c.id) {pendiente} {donde}", (empresa_id, sucursal_id)).fetchone()
        consumo = self._consumo_semanal(empresa_id, sucursal_id)
        envase = dict(self.c.execute(
            "SELECT DISTINCT ON (insumo_id) insumo_id, factor_conversion FROM lotes WHERE empresa_id = %s AND sucursal_id = %s "
            "ORDER BY insumo_id, creado_en DESC", (empresa_id, sucursal_id)).fetchall())
        lineas, traslados = [], []
        for e in self.existencias(actor, empresa_id, sucursal_id):
            i = e["insumo_id"]
            r = config.get(i)
            if r is None and i not in usados:
                continue  # nunca se ha tenido en este local
            disponible = Decimal(e["saldo"]) - Decimal(e["no_apto"])
            reservado = Decimal(en_cuentas.get(i) or 0)
            semana = consumo.get(i, Decimal(0))
            lugar = {t: sum((u["disponible"] for u in e["ubicaciones"] if u["tipo"] == t), Decimal(0)) for t in ("almacen", "operativa")}
            piso = (r and r["minimo_operativa"]) or Decimal(0)
            queda = lugar["operativa"] - reservado
            if lugar["almacen"] > 0 and queda <= piso:  # falta en la cocina y hay guardado: se trae, no se compra
                trae = (r and r["factor_compra"]) or envase.get(i) or Decimal(1)
                envases = max((max(piso - queda, Decimal(0)) / trae).to_integral_value(rounding=ROUND_CEILING), 1)
                traslados.append({"insumo_id": i, "nombre": e["nombre"], "unidad": e["unidad"], "en_bodega": lugar["almacen"],
                                  "en_cocina": lugar["operativa"], "cantidad": min(envases * trae, lugar["almacen"])})
            if disponible <= 0:
                estado = "agotado"
            elif r and disponible <= r["minimo"]:
                estado = "bajo_minimo"
            elif r and disponible - reservado <= r["minimo"]:
                estado = "justo"  # quedará en su mínimo al cerrar las cuentas abiertas
            elif r and disponible - semana <= r["minimo"]:
                estado = "semana"  # con lo que se usa en una semana llegará a su mínimo
            else:
                continue
            lineas.append({"insumo_id": i, "nombre": e["nombre"], "unidad": e["unidad"], "estado": estado, "disponible": disponible,
                           "en_bodega": lugar["almacen"], "en_cocina": lugar["operativa"], "consumo_semanal": round(semana, 2),
                           "en_cuentas_abiertas": reservado, "minimo": r and r["minimo"], "objetivo": r and r["objetivo"],
                           "en_camino": Decimal(en_camino.get(i) or 0), "sugerido": sugerido.get(i),
                           "canal": r and r["canal"], "proveedor": r and r["proveedor"]})
        # RF-075: junto a lo que hay que comprar, el precio más bajo de la localidad y si hay que actualizarlo antes de comprar.
        from .precios import Precios
        mercado = Precios(self.c)._comparar(empresa_id, sucursal_id)
        for l in lineas:
            m = (mercado.get(l["insumo_id"]) or {}).get("mercado")
            l["mercado"] = m and {k: m[k] for k in ("neto_por_unidad", "comercio", "producto", "fecha_consulta", "por_actualizar")}
        orden = ("agotado", "bajo_minimo", "justo", "semana")
        lineas.sort(key=lambda l: (orden.index(l["estado"]), l["nombre"]))
        return {"lineas": lineas, "traslados": traslados, "cuentas_abiertas": cuentas}

    def _guardada(self, empresa_id: str, sucursal_id: str, semana: date) -> dict | None:
        fila = self.c.execute("SELECT l.contenido, l.creado_en, u.nombre FROM listas_compra_semanales l LEFT JOIN usuarios u ON u.id = l.actor "
                              "WHERE l.empresa_id = %s AND l.sucursal_id = %s AND l.semana = %s",
                              (empresa_id, sucursal_id, semana)).fetchone()
        return fila and {**fila[0], "preparada_en": _iso(fila[1]), "preparada_por": fila[2]}

    def _falta_cierre(self, empresa_id: str, sucursal_id: str) -> str | None:
        """La lista se prepara los lunes con el último día cerrado. El día de hoy, si la caja sigue abierta, no cuenta."""
        fila = self.c.execute(
            "SELECT t.fecha_negocio, (SELECT d.tipo FROM caja_dias d WHERE d.empresa_id = t.empresa_id AND d.sucursal_id = t.sucursal_id "
            "AND d.fecha = t.fecha_negocio ORDER BY d.version DESC LIMIT 1) FROM caja_turnos t "
            "WHERE t.empresa_id = %s AND t.sucursal_id = %s AND (t.fecha_negocio < %s OR EXISTS (SELECT 1 FROM caja_dias h "
            "WHERE h.empresa_id = t.empresa_id AND h.sucursal_id = t.sucursal_id AND h.fecha = t.fecha_negocio AND h.tipo = 'cierre')) "
            "ORDER BY t.fecha_negocio DESC LIMIT 1", (empresa_id, sucursal_id, lotes.hoy())).fetchone()
        if fila is None:
            return "todavía no hay un cierre de caja en este local"
        return None if fila[1] == "cierre" else f"falta cerrar la caja del día {fila[0].strftime('%d-%m-%Y')}"

    def estado(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        actor.exigir("ver", empresa_id, sucursal_id)
        semana = lunes(lotes.hoy())
        with self.c.transaction():
            guardada = self._guardada(empresa_id, sucursal_id, semana)
            return {"semana": semana.isoformat(), "guardada": guardada, "ahora": self.calcular(actor, empresa_id, sucursal_id),
                    "impedimento": None if guardada else self._falta_cierre(empresa_id, sucursal_id)}

    def preparar(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        actor.exigir("autorizar_reposicion", empresa_id, sucursal_id)
        semana = lunes(lotes.hoy())
        with self.c.transaction():
            falta = self._falta_cierre(empresa_id, sucursal_id)
            if falta:
                raise TransicionInvalida(falta)
            foto = self.calcular(actor, empresa_id, sucursal_id)
            fila = self.c.execute(
                "INSERT INTO listas_compra_semanales (empresa_id, sucursal_id, semana, contenido, actor) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT DO NOTHING RETURNING semana",
                (empresa_id, sucursal_id, semana, Json(foto, dumps=lambda o: json.dumps(o, default=str)), actor.usuario_id)).fetchone()
            if fila is None:
                raise TransicionInvalida("la lista de esta semana ya está preparada")
            clave = f"{sucursal_id}:{semana.isoformat()}"
            self._auditar(actor, empresa_id, sucursal_id, "preparar_lista_semanal", "lista_compra", clave,
                          datos={"insumos": len(foto["lineas"]), "cuentas_abiertas": foto["cuentas_abiertas"]})
            self._evento(empresa_id, "ListaSemanalPreparada", clave, sucursal_id, {"semana": semana.isoformat(), "sucursal": sucursal_id})
            return self._guardada(empresa_id, sucursal_id, semana)
