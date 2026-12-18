"""Ledger de fidelización, canje concurrente sin sobregiro, opt-out y migración reconciliada (RF-051, SDD-13 CA-13.01)."""
from __future__ import annotations

from ..core.permisos import Actor, NoEncontrado
from .operacion import Nucleo, TransicionInvalida, _id


class FidelizacionLedger(Nucleo):
    """Gestiona socios, acumulación/canje/reversa idempotentes, exclusión opt-out y migración reconciliada."""

    def registrar_socio(self, actor: Actor, empresa_id: str, identificador: str, nombre: str, *,
                        nivel: str = "bronce", opt_out_campanas: bool = False, clave: str | None = None) -> dict:
        actor.exigir("operar_fidelizacion", empresa_id, None)
        ident = (identificador or "").strip().lower()
        nom = (nombre or "").strip()
        if not ident or not nom:
            raise TransicionInvalida("identificador y nombre son obligatorios")

        def operacion():
            existe = self.c.execute(
                "SELECT id, saldo_puntos, opt_out_campanas FROM fidelizacion_socios WHERE empresa_id = %s AND identificador = %s",
                (empresa_id, ident),
            ).fetchone()
            if existe is not None:
                return {"socio_id": existe[0], "saldo_puntos": int(existe[1]), "opt_out_campanas": bool(existe[2]), "repetido": True}
            sid = _id("SOC")
            self.c.execute(
                "INSERT INTO fidelizacion_socios (empresa_id, id, identificador, nombre, nivel, opt_out_campanas) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (empresa_id, sid, ident, nom, nivel, bool(opt_out_campanas)),
            )
            self._auditar(actor, empresa_id, None, "registrar_socio_fidelizacion", "socio_fidelizacion", sid,
                          datos={"nivel": nivel, "opt_out_campanas": bool(opt_out_campanas)})
            return {"socio_id": sid, "saldo_puntos": 0, "opt_out_campanas": bool(opt_out_campanas), "repetido": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_socio_fidelizacion",
                                  {"identificador": ident, "nombre": nom, "nivel": nivel}, operacion)

    def configurar_opt_out(self, actor: Actor, empresa_id: str, socio_id: str, opt_out: bool) -> dict:
        actor.exigir("operar_fidelizacion", empresa_id, None)
        with self.c.transaction():
            fila = self.c.execute(
                "UPDATE fidelizacion_socios SET opt_out_campanas = %s, actualizado_en = clock_timestamp() "
                "WHERE empresa_id = %s AND id = %s RETURNING id, opt_out_campanas",
                (bool(opt_out), empresa_id, socio_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            self._auditar(actor, empresa_id, None, "opt_out_fidelizacion", "socio_fidelizacion", socio_id,
                          datos={"opt_out_campanas": bool(opt_out)})
            return {"socio_id": fila[0], "opt_out_campanas": bool(fila[1])}

    def acumular(self, actor: Actor, empresa_id: str, socio_id: str, puntos: int, referencia_venta: str, *,
                 version_reglas: int | None = None, motivo: str = "acumulación por compra", clave: str | None = None) -> dict:
        """Acumula puntos por una venta. Repetir la misma `referencia_venta` afecta puntos una sola vez."""
        actor.exigir("operar_fidelizacion", empresa_id, None)
        if isinstance(puntos, bool) or not isinstance(puntos, int) or puntos <= 0:
            raise TransicionInvalida("los puntos a acumular deben ser entero positivo")
        ref = (referencia_venta or "").strip()
        if not ref:
            raise TransicionInvalida("referencia_venta obligatoria")

        def operacion():
            previo = self.c.execute(
                "SELECT id, puntos FROM fidelizacion_movimientos "
                "WHERE empresa_id = %s AND tipo = 'acumulacion' AND referencia_venta = %s",
                (empresa_id, ref),
            ).fetchone()
            socio = self.c.execute(
                "SELECT saldo_puntos FROM fidelizacion_socios WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, socio_id),
            ).fetchone()
            if socio is None:
                raise NoEncontrado("recurso no encontrado")
            if previo is not None:
                return {"movimiento_id": previo[0], "puntos": int(previo[1]), "saldo_puntos": int(socio[0]), "repetido": True}
            mid = _id("FMO")
            self.c.execute(
                "INSERT INTO fidelizacion_movimientos "
                "(empresa_id, id, socio_id, tipo, puntos, referencia_venta, version_reglas, motivo, actor, clave) "
                "VALUES (%s, %s, %s, 'acumulacion', %s, %s, %s, %s, %s, %s)",
                (empresa_id, mid, socio_id, puntos, ref, version_reglas, motivo.strip(), actor.usuario_id, clave),
            )
            nuevo_saldo = self.c.execute(
                "UPDATE fidelizacion_socios SET saldo_puntos = saldo_puntos + %s, actualizado_en = clock_timestamp() "
                "WHERE empresa_id = %s AND id = %s RETURNING saldo_puntos",
                (puntos, empresa_id, socio_id),
            ).fetchone()[0]
            self._auditar(actor, empresa_id, None, "acumular_puntos", "socio_fidelizacion", socio_id,
                          datos={"movimiento_id": mid, "puntos": puntos, "referencia_venta": ref})
            return {"movimiento_id": mid, "puntos": puntos, "saldo_puntos": int(nuevo_saldo), "repetido": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "acumular_puntos",
                                  {"socio_id": socio_id, "puntos": puntos, "referencia_venta": ref}, operacion)

    def revertir_venta(self, actor: Actor, empresa_id: str, socio_id: str, referencia_venta: str, motivo: str, *,
                       clave: str | None = None) -> dict:
        """Revierte los puntos acumulados por una venta. Repetir la reversa afecta puntos una sola vez."""
        actor.exigir("operar_fidelizacion", empresa_id, None)
        ref = (referencia_venta or "").strip()
        if not ref or len((motivo or "").strip()) < 5:
            raise TransicionInvalida("referencia_venta y motivo (>= 5 caracteres) son obligatorios")

        def operacion():
            socio = self.c.execute(
                "SELECT saldo_puntos FROM fidelizacion_socios WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, socio_id),
            ).fetchone()
            if socio is None:
                raise NoEncontrado("recurso no encontrado")
            previa = self.c.execute(
                "SELECT id, puntos FROM fidelizacion_movimientos "
                "WHERE empresa_id = %s AND tipo = 'reversa' AND referencia_venta = %s",
                (empresa_id, ref),
            ).fetchone()
            if previa is not None:
                return {"movimiento_id": previa[0], "puntos": int(previa[1]), "saldo_puntos": int(socio[0]), "repetido": True}
            orig = self.c.execute(
                "SELECT puntos FROM fidelizacion_movimientos "
                "WHERE empresa_id = %s AND socio_id = %s AND tipo = 'acumulacion' AND referencia_venta = %s",
                (empresa_id, socio_id, ref),
            ).fetchone()
            if orig is None:
                raise NoEncontrado("no existe acumulación para esa referencia de venta")
            delta = -int(orig[0])
            if int(socio[0]) + delta < 0:
                raise TransicionInvalida("saldo insuficiente para revertir la venta (puntos ya canjeados)")
            mid = _id("FMO")
            self.c.execute(
                "INSERT INTO fidelizacion_movimientos "
                "(empresa_id, id, socio_id, tipo, puntos, referencia_venta, motivo, actor, clave) "
                "VALUES (%s, %s, %s, 'reversa', %s, %s, %s, %s, %s)",
                (empresa_id, mid, socio_id, delta, ref, motivo.strip(), actor.usuario_id, clave),
            )
            nuevo_saldo = self.c.execute(
                "UPDATE fidelizacion_socios SET saldo_puntos = saldo_puntos + %s, actualizado_en = clock_timestamp() "
                "WHERE empresa_id = %s AND id = %s RETURNING saldo_puntos",
                (delta, empresa_id, socio_id),
            ).fetchone()[0]
            self._auditar(actor, empresa_id, None, "revertir_puntos", "socio_fidelizacion", socio_id, motivo=motivo.strip(),
                          datos={"movimiento_id": mid, "puntos": delta, "referencia_venta": ref})
            return {"movimiento_id": mid, "puntos": delta, "saldo_puntos": int(nuevo_saldo), "repetido": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "revertir_puntos",
                                  {"socio_id": socio_id, "referencia_venta": ref}, operacion)

    def canjear(self, actor: Actor, empresa_id: str, socio_id: str, puntos: int, recompensa: str, *,
                clave: str | None = None) -> dict:
        """Canjea puntos con bloqueo `FOR UPDATE`: canjes simultáneos nunca sobregiran el saldo."""
        actor.exigir("operar_fidelizacion", empresa_id, None)
        if isinstance(puntos, bool) or not isinstance(puntos, int) or puntos <= 0:
            raise TransicionInvalida("los puntos a canjear deben ser entero positivo")
        rec = (recompensa or "").strip()
        if not rec:
            raise TransicionInvalida("recompensa obligatoria")

        def operacion():
            socio = self.c.execute(
                "SELECT saldo_puntos FROM fidelizacion_socios WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, socio_id),
            ).fetchone()
            if socio is None:
                raise NoEncontrado("recurso no encontrado")
            if int(socio[0]) < puntos:
                raise TransicionInvalida(f"saldo insuficiente ({socio[0]} < {puntos})")
            mid = _id("FMO")
            self.c.execute(
                "INSERT INTO fidelizacion_movimientos "
                "(empresa_id, id, socio_id, tipo, puntos, motivo, actor, clave) "
                "VALUES (%s, %s, %s, 'canje', %s, %s, %s, %s)",
                (empresa_id, mid, socio_id, -puntos, f"canje: {rec}", actor.usuario_id, clave),
            )
            nuevo_saldo = self.c.execute(
                "UPDATE fidelizacion_socios SET saldo_puntos = saldo_puntos - %s, actualizado_en = clock_timestamp() "
                "WHERE empresa_id = %s AND id = %s RETURNING saldo_puntos",
                (puntos, empresa_id, socio_id),
            ).fetchone()[0]
            self._auditar(actor, empresa_id, None, "canjear_puntos", "socio_fidelizacion", socio_id,
                          datos={"movimiento_id": mid, "puntos": -puntos, "recompensa": rec})
            return {"movimiento_id": mid, "puntos": -puntos, "saldo_puntos": int(nuevo_saldo)}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "canjear_puntos",
                                  {"socio_id": socio_id, "puntos": puntos, "recompensa": rec}, operacion)

    def listar_socios(self, actor: Actor, empresa_id: str) -> list[dict]:
        """Lista todos los socios de fidelización de la empresa con su saldo y estado opt-out."""
        actor.exigir("ver_fidelizacion", empresa_id, None)
        filas = self.c.execute(
            "SELECT id, identificador, nombre, nivel, saldo_puntos, opt_out_campanas FROM fidelizacion_socios "
            "WHERE empresa_id = %s ORDER BY creado_en DESC, id DESC LIMIT 200",
            (empresa_id,),
        ).fetchall()
        return [
            {"socio_id": r[0], "identificador": r[1], "nombre": r[2], "nivel": r[3],
             "saldo_puntos": int(r[4]), "opt_out_campanas": bool(r[5])}
            for r in filas
        ]

    def elegibles_campana(self, actor: Actor, empresa_id: str) -> list[dict]:
        """Lista socios elegibles para campañas comerciales, excluyendo estrictamente opt-out."""
        actor.exigir("ver_fidelizacion", empresa_id, None)
        filas = self.c.execute(
            "SELECT id, nombre, nivel, saldo_puntos FROM fidelizacion_socios "
            "WHERE empresa_id = %s AND NOT opt_out_campanas ORDER BY id",
            (empresa_id,),
        ).fetchall()
        return [{"socio_id": r[0], "nombre": r[1], "nivel": r[2], "saldo_puntos": int(r[3])} for r in filas]

    def ensayar_migracion(self, actor: Actor, empresa_id: str, origen: str, registros: list[dict],
                          *, puntos_esperados_total: int) -> dict:
        """Ensaya migración de saldos y reconcilia contra total esperado: discrepancia bloquea activación."""
        actor.exigir("gestionar_fidelizacion", empresa_id, None)
        migrados_pts = 0
        with self.c.transaction():
            for reg in registros:
                ident = str(reg["identificador"]).strip().lower()
                nom = str(reg["nombre"]).strip()
                pts = int(reg["saldo_puntos"])
                if pts < 0:
                    raise TransicionInvalida("saldo negativo inválido en migración")
                opt_out = bool(reg.get("opt_out_campanas", False))
                migrados_pts += pts
                existe = self.c.execute(
                    "SELECT id FROM fidelizacion_socios WHERE empresa_id = %s AND identificador = %s",
                    (empresa_id, ident),
                ).fetchone()
                if existe is None:
                    sid = _id("SOC")
                    self.c.execute(
                        "INSERT INTO fidelizacion_socios (empresa_id, id, identificador, nombre, saldo_puntos, opt_out_campanas) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (empresa_id, sid, ident, nom, pts, opt_out),
                    )
                    if pts > 0:
                        self.c.execute(
                            "INSERT INTO fidelizacion_movimientos (empresa_id, id, socio_id, tipo, puntos, motivo, actor) "
                            "VALUES (%s, %s, %s, 'migracion', %s, %s, %s)",
                            (empresa_id, _id("FMO"), sid, pts, f"migración desde {origen}", actor.usuario_id),
                        )
            disc = migrados_pts - int(puntos_esperados_total)
            estado = "ensayo_ok" if disc == 0 else "bloqueada_discrepancia"
            mig_id = _id("FMG")
            self.c.execute(
                "INSERT INTO fidelizacion_migraciones "
                "(empresa_id, id, origen, socios_esperados, socios_migrados, puntos_esperados, puntos_migrados, "
                "discrepancia_puntos, estado, creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, mig_id, origen.strip(), len(registros), len(registros),
                 int(puntos_esperados_total), migrados_pts, disc, estado, actor.usuario_id),
            )
            self._auditar(actor, empresa_id, None, "ensayar_migracion_fidelizacion", "fidelizacion_migracion", mig_id,
                          datos={"estado": estado, "discrepancia_puntos": disc})
            return {
                "migracion_id": mig_id, "estado": estado,
                "puntos_esperados": int(puntos_esperados_total), "puntos_migrados": migrados_pts,
                "discrepancia_puntos": disc,
            }

    def activar_migracion(self, actor: Actor, empresa_id: str, migracion_id: str) -> dict:
        actor.exigir("gestionar_fidelizacion", empresa_id, None)
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT estado, discrepancia_puntos FROM fidelizacion_migraciones WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, migracion_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            if fila[0] != "ensayo_ok" or int(fila[1]) != 0:
                raise TransicionInvalida("no se puede activar una migración con discrepancia de saldos")
            self.c.execute(
                "UPDATE fidelizacion_migraciones SET estado = 'activada', aprobado_por = %s WHERE empresa_id = %s AND id = %s",
                (actor.usuario_id, empresa_id, migracion_id),
            )
            self._auditar(actor, empresa_id, None, "activar_migracion_fidelizacion", "fidelizacion_migracion", migracion_id)
            return {"migracion_id": migracion_id, "estado": "activada"}
