"""Registro de bodega: qué entra y qué se saca de los insumos envasados (pedido de Gerencia, ADR-0012).

Aparte del inventario (kardex): sacar algo de bodega lo mueve a la cocina, no lo consume. El consumo se
descuenta al vender, según la receta; por eso nada de este módulo escribe en `movimientos_kardex`.
Una salida es un hecho físico: nunca se rechaza por falta de saldo. Si el saldo queda negativo, se avisa
(faltó anotar un ingreso) y se corrige con un conteo.
"""
from __future__ import annotations

from decimal import Decimal

from ..core.permisos import Actor, NoEncontrado
from .abastecimiento import _dec
from .operacion import Nucleo, TransicionInvalida

MINIMO = Decimal("0.000001")


class Bodega(Nucleo):
    def _guardado(self, empresa_id: str, insumo_id: str) -> None:
        fila = self.c.execute("SELECT se_guarda_en_bodega FROM insumos WHERE empresa_id = %s AND id = %s",
                              (empresa_id, insumo_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        if not fila[0]:
            raise TransicionInvalida("ese insumo no se guarda en bodega")

    def _saldo(self, empresa_id: str, sucursal_id: str, insumo_id: str) -> Decimal:
        return self.c.execute("SELECT COALESCE(sum(cantidad), 0) FROM bodega_movimientos WHERE empresa_id = %s "
                              "AND sucursal_id = %s AND insumo_id = %s", (empresa_id, sucursal_id, insumo_id)).fetchone()[0]

    def _bloquear(self, empresa_id: str, sucursal_id: str, insumo_id: str) -> None:
        self.c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"bodega:{empresa_id}:{sucursal_id}:{insumo_id}",))

    def _contenidos(self, empresa_id: str, sucursal_id: str) -> dict[str, Decimal]:
        """Cuánto trae un envase de cada insumo: lo configurado para pedirlo o, si no, lo de su última recepción."""
        return dict(self.c.execute(
            "SELECT i.id, COALESCE(r.factor_compra, (SELECT l.factor_conversion FROM lotes l WHERE l.empresa_id = i.empresa_id "
            " AND l.sucursal_id = %s AND l.insumo_id = i.id ORDER BY l.creado_en DESC LIMIT 1), 1) FROM insumos i "
            "LEFT JOIN cafeteria_reposicion r ON r.empresa_id = i.empresa_id AND r.sucursal_id = %s AND r.insumo_id = i.id "
            "WHERE i.empresa_id = %s", (sucursal_id, sucursal_id, empresa_id)).fetchall())

    def resumen(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        actor.exigir("ver", empresa_id, sucursal_id)
        contenidos = self._contenidos(empresa_id, sucursal_id)
        insumos = self.c.execute(
            "SELECT i.id, i.nombre, i.unidad, i.se_guarda_en_bodega, COALESCE((SELECT sum(b.cantidad) FROM bodega_movimientos b "
            " WHERE b.empresa_id = i.empresa_id AND b.sucursal_id = %s AND b.insumo_id = i.id), 0) "
            "FROM insumos i WHERE i.empresa_id = %s AND COALESCE(i.activo, true) ORDER BY i.nombre",
            (sucursal_id, empresa_id)).fetchall()
        movimientos = self.c.execute(
            "SELECT b.id, b.creado_en, b.tipo, b.insumo_id, i.nombre, i.unidad, b.cantidad, b.nota, u.nombre "
            "FROM bodega_movimientos b JOIN insumos i ON i.empresa_id = b.empresa_id AND i.id = b.insumo_id "
            "LEFT JOIN usuarios u ON u.id = b.actor WHERE b.empresa_id = %s AND b.sucursal_id = %s "
            "ORDER BY b.id DESC LIMIT 200", (empresa_id, sucursal_id)).fetchall()
        return {
            "insumos": [{"insumo_id": i, "nombre": n, "unidad": u, "guardado": g, "saldo": s, "contenido_envase": contenidos[i]}
                        for i, n, u, g, s in insumos],
            "movimientos": [{"id": i, "creado_en": c, "tipo": t, "insumo_id": x, "nombre": n, "unidad": u, "cantidad": q,
                             "nota": nota, "usuario": quien} for i, c, t, x, n, u, q, nota, quien in movimientos],
        }

    def sacar(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str, cantidad, *, en_envases: bool = False,
              nota: str | None = None, clave: str | None = None) -> dict:
        """Cualquier trabajador anota lo que saca para usar, en la unidad del insumo o en envases."""
        actor.exigir("sacar_de_bodega", empresa_id, sucursal_id)
        pedido = _dec(cantidad, "cantidad", MINIMO)
        nota = (nota or "").strip() or None

        def operacion():
            self._guardado(empresa_id, insumo_id)
            self._bloquear(empresa_id, sucursal_id, insumo_id)
            total = pedido * self._contenidos(empresa_id, sucursal_id)[insumo_id] if en_envases else pedido
            (mov,) = self.c.execute(
                "INSERT INTO bodega_movimientos (empresa_id, sucursal_id, insumo_id, tipo, cantidad, envases, nota, actor) "
                "VALUES (%s, %s, %s, 'salida', %s, %s, %s, %s) RETURNING id",
                (empresa_id, sucursal_id, insumo_id, -total, pedido if en_envases else None, nota, actor.usuario_id)).fetchone()
            self._auditar(actor, empresa_id, sucursal_id, "sacar_de_bodega", "bodega_movimiento", str(mov), nota or "",
                          datos={"insumo": insumo_id, "cantidad": str(total)})
            return {"movimiento_id": mov, "cantidad": str(total), "saldo": str(self._saldo(empresa_id, sucursal_id, insumo_id))}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "sacar_de_bodega",
                                  {"sucursal": sucursal_id, "insumo": insumo_id, "cantidad": str(pedido),
                                   "envases": en_envases, "nota": nota}, operacion)

    def contar(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str, hay, nota: str, *,
               clave: str | None = None) -> dict:
        """Deja el saldo en lo que realmente hay: carga inicial o corrección. No toca el inventario."""
        actor.exigir("contar_bodega", empresa_id, sucursal_id)
        real = _dec(hay, "lo que hay")
        nota = (nota or "").strip()
        if not nota:
            raise TransicionInvalida("escribe el motivo del conteo")

        def operacion():
            self._guardado(empresa_id, insumo_id)
            self._bloquear(empresa_id, sucursal_id, insumo_id)
            diferencia = real - self._saldo(empresa_id, sucursal_id, insumo_id)
            if diferencia:
                (mov,) = self.c.execute(
                    "INSERT INTO bodega_movimientos (empresa_id, sucursal_id, insumo_id, tipo, cantidad, nota, actor) "
                    "VALUES (%s, %s, %s, 'conteo', %s, %s, %s) RETURNING id",
                    (empresa_id, sucursal_id, insumo_id, diferencia, nota, actor.usuario_id)).fetchone()
                self._auditar(actor, empresa_id, sucursal_id, "contar_bodega", "bodega_movimiento", str(mov), nota,
                              datos={"insumo": insumo_id, "diferencia": str(diferencia)})
            return {"saldo": str(real), "diferencia": str(diferencia)}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "contar_bodega",
                                  {"sucursal": sucursal_id, "insumo": insumo_id, "hay": str(real), "nota": nota}, operacion)

    def configurar(self, actor: Actor, empresa_id: str, insumo_id: str, guardado: bool) -> dict:
        """Qué insumos se guardan en bodega (las frutas, verduras y masas no). Vale para toda la empresa."""
        actor.exigir("configurar_reposicion", empresa_id, None)
        with self.c.transaction():
            if not self.c.execute("UPDATE insumos SET se_guarda_en_bodega = %s WHERE empresa_id = %s AND id = %s RETURNING 1",
                                  (guardado, empresa_id, insumo_id)).fetchone():
                raise NoEncontrado("recurso no encontrado")
            self._auditar(actor, empresa_id, None, "configurar_bodega", "insumo", insumo_id, datos={"guardado": guardado})
        return {"insumo_id": insumo_id, "guardado": guardado}
