"""Turnos efectivos y remuneraciones ESTIMADAS con planilla Previred SIMULADA (RF-045, SDD-16, CA-16.02). VT-04 sin definir.

* Turnos: un cambio de turno cierra el anterior y abre uno nuevo; nunca se borra nada (la historia se conserva).
* Remuneraciones: cálculo ESTIMADO con porcentajes de simulación, SIN valor legal, sobre datos sintéticos. Las personas se
  identifican con una referencia sintética (`P-001`); se rechaza todo lo que parezca un RUT.
* Privacidad: solo gerencia ve, calcula y exporta remuneraciones; caja y el resto de los roles no tienen acceso. Ni los importes
  ni las referencias salen al log; la auditoría registra cuántas personas y la huella, nunca importes ni nombres.
* La planilla es un manifiesto simulado: no hay red, credenciales ni envío a Previred. El modo `real` queda bloqueado.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .contabilidad_simulada import _rango
from .operacion import Nucleo, TransicionInvalida

REF = re.compile(r"^[A-Z]{1,3}-[0-9]{3,6}$")
TURNOS = ("manana", "tarde", "noche", "partido")
# Porcentajes de SIMULACIÓN (no son los vigentes): el resultado es solo una estimación.
PENSION_PCT = 10
SALUD_PCT = 7
MAX_PERSONAS = 200
MAX_BRUTO_CLP = 100_000_000


def _ref(valor) -> str:
    if not isinstance(valor, str) or not REF.match(valor):
        raise TransicionInvalida("la persona se indica con una referencia sintética como P-001 (nunca RUT ni nombre)")
    return valor


def _modo_real_bloqueado(modo: str) -> None:
    if modo not in ("simulado", "real"):
        raise TransicionInvalida("el modo debe ser simulado o real")
    if modo == "real":
        if os.environ.get("PREVIRED_INTEGRACION_APROBADA") != "1":
            raise TransicionInvalida("sin definición de Previred (VT-04) la planilla solo se puede simular")
        raise TransicionInvalida("la integración real con Previred no está implementada: requiere el contrato de VT-04")


def estimar(bruto: int) -> dict:
    pension = bruto * PENSION_PCT // 100
    salud = bruto * SALUD_PCT // 100
    return {"pension_est_clp": pension, "salud_est_clp": salud, "liquido_est_clp": bruto - pension - salud}


class PersonalSimulado(Nucleo):
    # ------------------------------------------------------------------ turnos
    def registrar_turno(self, actor: Actor, empresa_id: str, sucursal_id: str, persona_ref: str, turno: str, *,
                        inicio: datetime | None = None, clave: str | None = None) -> dict:
        """Cambia el turno efectivo de una persona: cierra el abierto y abre el nuevo, conservando la historia."""
        actor.exigir("registrar_turno_personal", empresa_id, sucursal_id)
        persona_ref = _ref(persona_ref)
        if turno not in TURNOS:
            raise TransicionInvalida("el turno debe ser manana, tarde, noche o partido")
        momento = inicio or datetime.now(lotes.ZONA)
        if momento.tzinfo is None:
            raise TransicionInvalida("la hora del turno debe traer zona horaria")

        def operacion() -> dict:
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"turno:{empresa_id}:{persona_ref}",))
            abierto = self.c.execute("SELECT id, turno, inicio, sucursal_id FROM personal_turnos WHERE empresa_id = %s AND persona_ref = %s "
                                     "AND fin IS NULL FOR UPDATE", (empresa_id, persona_ref)).fetchone()
            if abierto and abierto[1] == turno and abierto[3] == sucursal_id:
                return {"turno_id": abierto[0], "persona_ref": persona_ref, "turno": turno, "sucursal_id": sucursal_id, "sin_cambio": True}
            if abierto:
                if momento < abierto[2]:
                    raise TransicionInvalida("el cambio no puede empezar antes que el turno que cierra")
                actor.exigir("registrar_turno_personal", empresa_id, abierto[3])
                self.c.execute("UPDATE personal_turnos SET fin = %s WHERE empresa_id = %s AND id = %s", (momento, empresa_id, abierto[0]))
            turno_id = lotes.nuevo_id("TUR")
            self.c.execute("INSERT INTO personal_turnos (empresa_id, id, sucursal_id, persona_ref, turno, inicio, registrado_por) "
                           "VALUES (%s, %s, %s, %s, %s, %s, %s)", (empresa_id, turno_id, sucursal_id, persona_ref, turno, momento, actor.usuario_id))
            self._auditar(actor, empresa_id, sucursal_id, "registrar_turno_personal", "turno_personal", turno_id,
                          datos={"persona_ref": persona_ref, "turno": turno, "cierra": abierto[0] if abierto else None})
            return {"turno_id": turno_id, "persona_ref": persona_ref, "turno": turno, "sucursal_id": sucursal_id, "sin_cambio": False,
                    "cierra_turno_id": abierto[0] if abierto else None}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_turno_personal",
                                  {"sucursal": sucursal_id, "persona": persona_ref, "turno": turno, "inicio": momento.isoformat()}, operacion)

    def turnos(self, actor: Actor, empresa_id: str, sucursal_id: str, persona_ref: str | None = None) -> list[dict]:
        actor.exigir("ver_turnos_personal", empresa_id, sucursal_id)
        if persona_ref is not None:
            persona_ref = _ref(persona_ref)
        filas = self.c.execute(
            "SELECT id, persona_ref, turno, inicio, fin FROM personal_turnos WHERE empresa_id = %s AND sucursal_id = %s "
            "AND (%s::text IS NULL OR persona_ref = %s) ORDER BY inicio DESC, id DESC LIMIT 500", (empresa_id, sucursal_id, persona_ref, persona_ref)).fetchall()
        return [{"turno_id": i, "persona_ref": p, "turno": t, "inicio": ini.isoformat(), "fin": fin.isoformat() if fin else None}
                for i, p, t, ini, fin in filas]

    # ------------------------------------------------------------------ remuneraciones estimadas
    def calcular(self, actor: Actor, empresa_id: str, periodo: str, personas: list[dict], *, clave: str | None = None) -> dict:
        """Guarda la estimación del período (datos sintéticos). Repetir lo mismo no cambia nada; cambiar un importe es conflicto."""
        _rango(periodo)
        actor.exigir("calcular_remuneraciones", empresa_id, None)
        if not isinstance(personas, list) or not 1 <= len(personas) <= MAX_PERSONAS:
            raise TransicionInvalida(f"indica entre 1 y {MAX_PERSONAS} personas")
        limpias: dict[str, int] = {}
        for p in personas:
            if not isinstance(p, dict) or set(p) != {"persona_ref", "bruto_clp"}:
                raise TransicionInvalida("cada persona lleva solo persona_ref y bruto_clp")
            ref, bruto = _ref(p["persona_ref"]), p["bruto_clp"]
            if isinstance(bruto, bool) or not isinstance(bruto, int) or not 1 <= bruto <= MAX_BRUTO_CLP:
                raise TransicionInvalida("el importe bruto debe ser un entero positivo")
            if ref in limpias:
                raise TransicionInvalida("una persona aparece dos veces en el período")
            limpias[ref] = bruto

        def operacion() -> dict:
            nuevas = 0
            for ref, bruto in sorted(limpias.items()):
                est = estimar(bruto)
                fila = self.c.execute("SELECT bruto_clp FROM remuneraciones_simuladas WHERE empresa_id = %s AND periodo = %s AND persona_ref = %s "
                                      "FOR UPDATE", (empresa_id, periodo, ref)).fetchone()
                if fila is not None:
                    if fila[0] != bruto:
                        raise TransicionInvalida("ya hay una estimación distinta para una persona de ese período; no se reescribe")
                    continue
                self.c.execute(
                    "INSERT INTO remuneraciones_simuladas (empresa_id, id, periodo, persona_ref, bruto_clp, pension_est_clp, salud_est_clp, "
                    "liquido_est_clp, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, lotes.nuevo_id("REM"), periodo, ref, bruto, est["pension_est_clp"], est["salud_est_clp"],
                     est["liquido_est_clp"], actor.usuario_id))
                nuevas += 1
            self._auditar(actor, empresa_id, None, "calcular_remuneraciones", "remuneraciones", periodo,
                          datos={"periodo": periodo, "personas": len(limpias), "nuevas": nuevas, "estimado": True})
            return {"periodo": periodo, "personas": len(limpias), "nuevas": nuevas, "estimado": True, "simulado": True,
                    "aviso": "ESTIMACIÓN con porcentajes de simulación, sin valor legal"}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "calcular_remuneraciones", {"periodo": periodo, "personas": sorted(limpias.items())}, operacion)

    def _filas(self, empresa_id: str, periodo: str) -> list[dict]:
        filas = self.c.execute("SELECT persona_ref, bruto_clp, pension_est_clp, salud_est_clp, liquido_est_clp FROM remuneraciones_simuladas "
                               "WHERE empresa_id = %s AND periodo = %s ORDER BY persona_ref", (empresa_id, periodo)).fetchall()
        return [dict(zip(("persona_ref", "bruto_clp", "pension_est_clp", "salud_est_clp", "liquido_est_clp"), f)) for f in filas]

    def ver(self, actor: Actor, empresa_id: str, periodo: str) -> dict:
        _rango(periodo)
        actor.exigir("ver_remuneraciones", empresa_id, None)
        self._auditar(actor, empresa_id, None, "ver_remuneraciones", "remuneraciones", periodo, datos={"periodo": periodo})
        filas = self._filas(empresa_id, periodo)
        return {"periodo": periodo, "estimado": True, "simulado": True, "personas": filas,
                "totales": {k: sum(f[k] for f in filas) for k in ("bruto_clp", "pension_est_clp", "salud_est_clp", "liquido_est_clp")}}

    def exportar_planilla(self, actor: Actor, empresa_id: str, periodo: str, *, modo: str = "simulado") -> dict:
        """Manifiesto SIMULADO de planilla Previred. Solo con autorización específica; deja registro con la huella, sin importes."""
        _rango(periodo)
        actor.exigir("exportar_remuneraciones", empresa_id, None)
        _modo_real_bloqueado(modo)
        with self.c.transaction():
            filas = self._filas(empresa_id, periodo)
            if not filas:
                raise NoEncontrado("recurso no encontrado")
            huella = hashlib.sha256("\n".join(f"{f['persona_ref']}|{f['bruto_clp']}|{f['pension_est_clp']}|{f['salud_est_clp']}"
                                              for f in filas).encode("utf-8")).hexdigest()
            planilla_id = lotes.nuevo_id("PLA")
            self.c.execute("INSERT INTO planillas_previred_simuladas (empresa_id, id, periodo, personas, huella, actor) VALUES (%s, %s, %s, %s, %s, %s)",
                           (empresa_id, planilla_id, periodo, len(filas), huella, actor.usuario_id))
            self._auditar(actor, empresa_id, None, "exportar_planilla_previred", "planilla_previred", planilla_id,
                          datos={"periodo": periodo, "personas": len(filas), "huella": huella, "simulado": True})
            return {"planilla_id": planilla_id, "periodo": periodo, "personas": len(filas), "huella": huella, "simulado": True,
                    "estimado": True, "aviso": "Manifiesto simulado sin valor legal: no se envió nada a Previred", "lineas": filas}
