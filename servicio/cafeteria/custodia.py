"""Incremento 3 · custodia del efectivo retirado y depósitos bancarios (RF-040, RF-078 / D-12, SDD-11).

Cada retiro de caja es una tarea para el encargado de compras: ir por el efectivo (con aviso dentro de la
aplicación), confirmar lo que recibió y depositarlo en el banco con su comprobante. La conciliación
muestra por retiro lo retirado, lo recibido, lo depositado y lo que sigue en custodia. Todo es de solo
inserción: una corrección es un registro nuevo, nunca un cambio.
"""
from __future__ import annotations

from datetime import date

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .caja import MIN_JUSTIFICACION, DatoInvalido, _iso, _monto, _pesos, _texto
from .operacion import Nucleo, TransicionInvalida

_id = lotes.nuevo_id


class Custodia(Nucleo):
    def _retiros(self, empresa_id: str, movimiento_id: str | None = None) -> list[dict]:
        filas = self.c.execute(
            "SELECT m.id, m.sucursal_id, -m.monto_clp, m.custodio_receptor, m.motivo, m.creado_en, u.nombre, "
            " r.monto_recibido_clp, r.nota, ur.nombre, r.creado_en, "
            " (SELECT COALESCE(sum(a.monto_clp), 0) FROM custodia_aplicaciones a WHERE a.empresa_id = m.empresa_id "
            "  AND a.movimiento_id = m.id), "
            " CASE WHEN n.id IS NULL THEN NULL WHEN EXISTS (SELECT 1 FROM notificacion_lecturas l WHERE l.empresa_id = n.empresa_id "
            "  AND l.notificacion_id = n.id) THEN 'leido' ELSE 'sin_leer' END "
            "FROM caja_movimientos m LEFT JOIN usuarios u ON u.id = m.custodio_emisor "
            "LEFT JOIN custodia_recepciones r ON r.empresa_id = m.empresa_id AND r.movimiento_id = m.id "
            "LEFT JOIN usuarios ur ON ur.id = r.recibido_por "
            "LEFT JOIN notificaciones n ON n.empresa_id = m.empresa_id AND n.canal = 'app' AND n.referencia = m.id "
            "WHERE m.empresa_id = %s AND m.tipo = 'retiro' AND (%s::text IS NULL OR m.id = %s) "
            "ORDER BY m.creado_en DESC LIMIT 500",
            (empresa_id, movimiento_id, movimiento_id)).fetchall()
        salida = []
        for (mid, suc, monto, receptor, motivo, creado, emisor, recibido, nota, recibio, recibido_en, depositado,
             aviso) in filas:
            depositado = int(depositado)
            if recibido is None:
                estado = "por_recoger"
            elif depositado < recibido:
                estado = "en_custodia"
            else:
                estado = "depositado"
            salida.append({
                "movimiento_id": mid, "sucursal_id": suc, "retirado_clp": monto, "entregado_a": receptor, "motivo": motivo,
                "retirado_en": _iso(creado), "retirado_por": emisor, "recibido_clp": recibido, "nota_recepcion": nota,
                "recibido_por": recibio, "recibido_en": _iso(recibido_en), "depositado_clp": depositado,
                "en_custodia_clp": 0 if recibido is None else recibido - depositado,
                "diferencia_recepcion_clp": None if recibido is None else recibido - monto,
                "aviso": aviso, "estado": estado})
        return salida

    def custodia(self, actor: Actor, empresa_id: str) -> dict:
        """Tareas y conciliación: retiros por recoger, efectivo en custodia y depositado, con los depósitos."""
        actor.exigir("ver_custodia", empresa_id, None)
        with self.c.transaction():
            retiros = self._retiros(empresa_id)
            depositos = self.c.execute(
                "SELECT d.id, d.fecha, d.banco, d.comprobante, d.monto_clp, u.nombre, d.nota, d.creado_en, "
                " (SELECT json_agg(json_build_object('movimiento_id', a.movimiento_id, 'monto_clp', a.monto_clp)) "
                "  FROM custodia_aplicaciones a WHERE a.empresa_id = d.empresa_id AND a.deposito_id = d.id), "
                " cc.estado, cc.monto_banco_clp, cc.diferencia_clp, cc.referencia_bancaria, cc.conciliado_por, cc.nota "
                "FROM custodia_depositos d LEFT JOIN usuarios u ON u.id = d.registrado_por "
                "LEFT JOIN custodia_conciliaciones cc ON cc.empresa_id = d.empresa_id AND cc.deposito_id = d.id "
                "WHERE d.empresa_id = %s "
                "ORDER BY d.fecha DESC, d.creado_en DESC LIMIT 200", (empresa_id,)).fetchall()
        return {
            "retiros": retiros,
            "depositos": [
                {
                    "deposito_id": i, "fecha": _iso(f), "banco": b, "comprobante": cp, "monto_clp": m, "registrado_por": u,
                    "nota": n, "registrado_en": _iso(c), "aplicaciones": ap or [],
                    "conciliacion_estado": cc_est or "pendiente",
                    "monto_banco_clp": cc_mb, "diferencia_banco_clp": cc_dif,
                    "referencia_bancaria": cc_ref, "conciliado_por": cc_por, "nota_conciliacion": cc_nota,
                }
                for i, f, b, cp, m, u, n, c, ap, cc_est, cc_mb, cc_dif, cc_ref, cc_por, cc_nota in depositos
            ],
            "totales": {
                "por_recoger_clp": sum(r["retirado_clp"] for r in retiros if r["estado"] == "por_recoger"),
                "en_custodia_clp": sum(r["en_custodia_clp"] for r in retiros),
                "depositado_clp": sum(r["depositado_clp"] for r in retiros),
                "diferencias_recepcion_clp": sum(r["diferencia_recepcion_clp"] or 0 for r in retiros),
            },
        }

    def recibir_retiro(self, actor: Actor, empresa_id: str, movimiento_id: str, monto_recibido_clp: int, *,
                       nota: str | None = None, clave: str | None = None) -> dict:
        """El encargado confirma lo que recibió del retiro. Si no cuadra con lo retirado, exige nota."""
        monto = _monto(monto_recibido_clp, "lo recibido", minimo=0)
        nota = _texto(nota, "la nota", 500)
        with self.c.transaction():
            fila = self.c.execute("SELECT sucursal_id, -monto_clp FROM caja_movimientos WHERE empresa_id = %s AND id = %s "
                                  "AND tipo = 'retiro'", (empresa_id, movimiento_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, retirado = fila
            actor.exigir("custodiar_efectivo", empresa_id, sucursal_id)

            def operacion():
                if self.c.execute("SELECT 1 FROM custodia_recepciones WHERE empresa_id = %s AND movimiento_id = %s FOR UPDATE",
                                  (empresa_id, movimiento_id)).fetchone():
                    raise TransicionInvalida("ese retiro ya se recibió")
                if monto != retirado and (not nota or len(nota) < MIN_JUSTIFICACION):
                    raise DatoInvalido(f"se retiraron {_pesos(retirado)} y recibes {_pesos(monto)}: explica la diferencia "
                                       f"(mínimo {MIN_JUSTIFICACION} caracteres)")
                self.c.execute(
                    "INSERT INTO custodia_recepciones (empresa_id, movimiento_id, sucursal_id, recibido_por, monto_retirado_clp, "
                    "monto_recibido_clp, nota) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, movimiento_id, sucursal_id, actor.usuario_id, retirado, monto, nota))
                self._auditar(actor, empresa_id, sucursal_id, "recibir_retiro", "caja_movimiento", movimiento_id, nota or "",
                              datos={"retirado_clp": retirado, "recibido_clp": monto})
                self._evento(empresa_id, "EfectivoRecibidoEnCustodia", movimiento_id, movimiento_id,
                             {"sucursal_id": sucursal_id, "retirado_clp": retirado, "recibido_clp": monto,
                              "recibido_por": actor.usuario_id})
                return self._retiros(empresa_id, movimiento_id)[0]

            return self._ejecutar(empresa_id, clave, "recibir_retiro",
                                  {"movimiento": movimiento_id, "monto": monto, "nota": nota}, operacion)

    def registrar_deposito(self, actor: Actor, empresa_id: str, *, fecha: date, banco: str, comprobante: str,
                           aplicaciones: list[dict], nota: str | None = None, clave: str | None = None) -> dict:
        """Depósito bancario aplicado a retiros ya recibidos. El monto del depósito es la suma de lo aplicado y
        cada retiro no puede recibir más de lo que sigue en custodia."""
        actor.exigir("custodiar_efectivo", empresa_id, None)
        if fecha > lotes.hoy():
            raise DatoInvalido("la fecha del depósito no puede ser futura")
        banco = _texto(banco, "el banco", 80, requerido=True, minimo=2)
        comprobante = _texto(comprobante, "el comprobante", 80, requerido=True, minimo=3)
        nota = _texto(nota, "la nota", 500)
        if not aplicaciones:
            raise DatoInvalido("indica a qué retiros corresponde el depósito")
        limpias, vistos = [], set()
        for a in aplicaciones:
            mid = a.get("movimiento_id") if isinstance(a, dict) else None
            if not mid or mid in vistos:
                raise DatoInvalido("cada retiro va una sola vez en el depósito")
            vistos.add(mid)
            limpias.append((mid, _monto(a.get("monto_clp"), "el monto aplicado")))
        total = sum(m for _, m in limpias)

        def operacion():
            for mid, monto in sorted(limpias):
                fila = self.c.execute(
                    "SELECT r.monto_recibido_clp, r.sucursal_id FROM custodia_recepciones r WHERE r.empresa_id = %s "
                    "AND r.movimiento_id = %s FOR UPDATE", (empresa_id, mid)).fetchone()
                if fila is None:
                    raise TransicionInvalida("solo se deposita efectivo ya recibido: confirma primero la recepción del retiro")
                actor.exigir("custodiar_efectivo", empresa_id, fila[1])
                (ya,) = self.c.execute("SELECT COALESCE(sum(monto_clp), 0) FROM custodia_aplicaciones WHERE empresa_id = %s "
                                       "AND movimiento_id = %s", (empresa_id, mid)).fetchone()
                if monto > fila[0] - int(ya):
                    raise TransicionInvalida(f"el retiro tiene {_pesos(fila[0] - int(ya))} en custodia y se aplican {_pesos(monto)}")
            if self.c.execute("SELECT 1 FROM custodia_depositos WHERE empresa_id = %s AND banco = %s AND comprobante = %s",
                              (empresa_id, banco, comprobante)).fetchone():
                raise TransicionInvalida("ese comprobante ya está registrado")
            deposito_id = _id("DEP")
            self.c.execute(
                "INSERT INTO custodia_depositos (empresa_id, id, fecha, banco, comprobante, monto_clp, registrado_por, nota) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, deposito_id, fecha, banco, comprobante, total, actor.usuario_id, nota))
            for mid, monto in limpias:
                self.c.execute("INSERT INTO custodia_aplicaciones (empresa_id, deposito_id, movimiento_id, monto_clp) "
                               "VALUES (%s, %s, %s, %s)", (empresa_id, deposito_id, mid, monto))
            self._auditar(actor, empresa_id, None, "registrar_deposito", "deposito", deposito_id, nota or "",
                          datos={"banco": banco, "comprobante": comprobante, "monto_clp": total,
                                 "aplicaciones": [{"retiro": m, "monto_clp": v} for m, v in limpias]})
            self._evento(empresa_id, "DepositoEfectivoRegistrado", deposito_id, deposito_id,
                         {"fecha": fecha.isoformat(), "banco": banco, "comprobante": comprobante, "monto_clp": total,
                          "retiros": [m for m, _ in limpias]})
            return {"deposito_id": deposito_id, "monto_clp": total, "fecha": fecha.isoformat()}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_deposito",
                                  {"fecha": fecha.isoformat(), "banco": banco, "comprobante": comprobante,
                                   "aplicaciones": sorted(limpias), "nota": nota}, operacion)

    def conciliar_deposito(self, actor: Actor, empresa_id: str, deposito_id: str, *, monto_banco_clp: int,
                           referencia_bancaria: str, nota: str | None = None, clave: str | None = None) -> dict:
        """Concilia un depósito contra el movimiento bancario (SDD-11, CA-11.01) con segregación de funciones."""
        actor.exigir("conciliar_depositos", empresa_id, None)
        monto_banco = _monto(monto_banco_clp, "el monto bancario", minimo=0)
        ref = _texto(referencia_bancaria, "la referencia bancaria", 120, requerido=True, minimo=3)
        nota = _texto(nota, "la nota", 500)

        def operacion():
            fila = self.c.execute(
                "SELECT monto_clp, registrado_por FROM custodia_depositos WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, deposito_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            monto_dep, registrado_por = int(fila[0]), fila[1]
            if registrado_por == actor.usuario_id:
                raise TransicionInvalida("segregación de funciones: quien registró el depósito no puede conciliarlo")
            if self.c.execute(
                "SELECT 1 FROM custodia_conciliaciones WHERE empresa_id = %s AND deposito_id = %s",
                (empresa_id, deposito_id),
            ).fetchone():
                raise TransicionInvalida("ese depósito ya fue conciliado")
            diferencia = monto_banco - monto_dep
            estado = "conciliado" if diferencia == 0 else "excepcion"
            if estado == "excepcion" and (not nota or len(nota) < MIN_JUSTIFICACION):
                raise DatoInvalido(f"diferencia bancaria de {_pesos(abs(diferencia))}: explica la excepción "
                                   f"(mínimo {MIN_JUSTIFICACION} caracteres)")
            cid = _id("CON")
            self.c.execute(
                "INSERT INTO custodia_conciliaciones "
                "(empresa_id, id, deposito_id, estado, monto_deposito_clp, monto_banco_clp, diferencia_clp, "
                "referencia_bancaria, nota, conciliado_por) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, cid, deposito_id, estado, monto_dep, monto_banco, diferencia, ref, nota, actor.usuario_id),
            )
            self._auditar(actor, empresa_id, None, "conciliar_deposito", "deposito", deposito_id, nota or "",
                          datos={"conciliacion_id": cid, "estado": estado, "monto_deposito_clp": monto_dep,
                                 "monto_banco_clp": monto_banco, "diferencia_clp": diferencia, "referencia_bancaria": ref})
            self._evento(empresa_id, "DepositoConciliado", cid, deposito_id,
                         {"deposito_id": deposito_id, "estado": estado, "diferencia_clp": diferencia})
            return {
                "conciliacion_id": cid, "deposito_id": deposito_id, "estado": estado,
                "monto_deposito_clp": monto_dep, "monto_banco_clp": monto_banco,
                "diferencia_clp": diferencia, "referencia_bancaria": ref,
            }

        with self.c.transaction():
            return self._ejecutar(
                empresa_id, clave, "conciliar_deposito",
                {"deposito": deposito_id, "monto_banco": monto_banco, "ref": ref, "nota": nota},
                operacion,
            )
