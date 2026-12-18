"""Financiamiento empresarial (RF-005, SDD-18, CA-18.01). SIMULACIÓN INTERNA.

Registra la necesidad de financiamiento de una sociedad, las ofertas que una persona anota a mano, las compara y guarda UNA decisión
humana (aceptar una oferta o rechazar). Reglas:
* Nunca genera una solicitud externa ni contrata nada; no hay entidades ni tasas reales (datos sintéticos).
* El acceso es por empresa: una sociedad ajena no ve el expediente (responde como si no existiera). Ver y gestionar: finanzas y
  gerencia; decidir: solo gerencia. Leer el expediente también queda auditado.
* Ofertas y decisión son de solo inserción; una vez decidida la necesidad no se agregan ofertas ni se vuelve a decidir.
* Aceptar exige una oferta vigente de esa necesidad y un motivo; rechazar exige motivo. Todo en CLP enteros.
* La comparación es referencial (cuota francesa con tasa nominal anual en puntos base); no es una cotización.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida

TOPE_CLP = 1_000_000_000_000
MIN_MOTIVO = 10
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _texto(valor, nombre: str, maximo: int, *, minimo: int = 1, obligatorio: bool = True) -> str | None:
    if valor is None and not obligatorio:
        return None
    if not isinstance(valor, str):
        raise TransicionInvalida(f"{nombre} inválido")
    limpio = _CONTROL.sub("", valor).strip()
    if not obligatorio and not limpio:
        return None
    if not minimo <= len(limpio) <= maximo:
        raise TransicionInvalida(f"{nombre} debe tener entre {minimo} y {maximo} caracteres")
    return limpio


def _entero(valor, nombre: str, minimo: int, maximo: int) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or not minimo <= valor <= maximo:
        raise TransicionInvalida(f"{nombre} inválido")
    return valor


def _fecha(valor, nombre: str) -> date:
    if isinstance(valor, date):
        return valor
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        raise TransicionInvalida(f"{nombre} inválida (usa AAAA-MM-DD)") from None


def _sumar_meses(base: date, meses: int) -> date:
    indice = base.year * 12 + (base.month - 1) + meses
    anio, mes = divmod(indice, 12)
    mes += 1
    siguiente = date(anio + (mes == 12), mes % 12 + 1, 1)
    return min(base.replace(year=anio, month=mes, day=1) + timedelta(days=base.day - 1), siguiente - timedelta(days=1))


def cuota_clp(monto: int, plazo_meses: int, tasa_anual_bps: int) -> int:
    """Cuota mensual referencial (sistema francés), redondeada al peso."""
    if tasa_anual_bps == 0:
        cuota = Decimal(monto) / plazo_meses
    else:
        r = Decimal(tasa_anual_bps) / Decimal(10_000) / Decimal(12)
        cuota = Decimal(monto) * r / (1 - (1 + r) ** -plazo_meses)
    return int(cuota.quantize(Decimal(1), rounding=ROUND_HALF_UP))


class Financiamiento(Nucleo):
    # ------------------------------------------------------------------ comandos
    def crear(self, actor: Actor, empresa_id: str, titulo, monto_necesario_clp, motivo, *, clave: str | None = None) -> dict:
        actor.exigir("gestionar_financiamiento", empresa_id, None)
        titulo = _texto(titulo, "título", 120)
        motivo = _texto(motivo, "motivo", 300)
        monto = _entero(monto_necesario_clp, "monto", 1, TOPE_CLP)

        def operacion() -> dict:
            fin_id = lotes.nuevo_id("FIN")
            self.c.execute("INSERT INTO financiamientos (empresa_id, id, titulo, monto_necesario_clp, motivo, creado_por) "
                           "VALUES (%s, %s, %s, %s, %s, %s)", (empresa_id, fin_id, titulo, monto, motivo, actor.usuario_id))
            self._auditar(actor, empresa_id, None, "crear_financiamiento", "financiamiento", fin_id, motivo,
                          datos={"titulo": titulo, "monto_necesario_clp": monto})
            return {"financiamiento_id": fin_id, "estado": "abierta", "monto_necesario_clp": monto, "solicitud_externa": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "crear_financiamiento", {"titulo": titulo, "monto": monto, "motivo": motivo}, operacion)

    def registrar_oferta(self, actor: Actor, empresa_id: str, financiamiento_id: str, entidad, monto_clp, plazo_meses,
                         tasa_anual_bps, vigente_hasta, *, referencia=None, clave: str | None = None) -> dict:
        actor.exigir("gestionar_financiamiento", empresa_id, None)
        entidad = _texto(entidad, "entidad", 80)
        referencia = _texto(referencia, "referencia", 80, obligatorio=False)
        monto = _entero(monto_clp, "monto", 1, TOPE_CLP)
        plazo = _entero(plazo_meses, "plazo", 1, 600)
        tasa = _entero(tasa_anual_bps, "tasa", 0, 20_000)
        vigente = _fecha(vigente_hasta, "vigencia")

        def operacion() -> dict:
            estado = self._necesidad(empresa_id, financiamiento_id, bloquear=True)[0]
            if estado != "abierta":
                raise TransicionInvalida("la necesidad ya está decidida: no se agregan ofertas")
            oferta_id = lotes.nuevo_id("OFE")
            self.c.execute(
                "INSERT INTO financiamiento_ofertas (empresa_id, id, financiamiento_id, entidad, monto_clp, plazo_meses, tasa_anual_bps, "
                "vigente_hasta, referencia, registrada_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, oferta_id, financiamiento_id, entidad, monto, plazo, tasa, vigente, referencia, actor.usuario_id))
            self._auditar(actor, empresa_id, None, "registrar_oferta_financiamiento", "financiamiento", financiamiento_id,
                          datos={"oferta": oferta_id, "entidad": entidad, "monto_clp": monto, "plazo_meses": plazo, "tasa_anual_bps": tasa})
            return {"oferta_id": oferta_id, "financiamiento_id": financiamiento_id, "cuota_clp": cuota_clp(monto, plazo, tasa),
                    "solicitud_externa": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_oferta_financiamiento",
                                  {"fin": financiamiento_id, "entidad": entidad, "monto": monto, "plazo": plazo, "tasa": tasa,
                                   "vigente": vigente.isoformat(), "referencia": referencia}, operacion)

    def decidir(self, actor: Actor, empresa_id: str, financiamiento_id: str, decision: str, motivo, *, oferta_id: str | None = None,
                referencia_contable=None, clave: str | None = None) -> dict:
        """Decisión humana (solo gerencia). No contrata ni envía nada: solo deja el registro y la referencia contable."""
        actor.exigir("decidir_financiamiento", empresa_id, None)
        if decision not in ("aceptar", "rechazar"):
            raise TransicionInvalida("la decisión debe ser aceptar o rechazar")
        motivo = _texto(motivo, "motivo", 300, minimo=MIN_MOTIVO)
        referencia_contable = _texto(referencia_contable, "referencia contable", 80, obligatorio=False)
        if (decision == "aceptar") != bool(oferta_id):
            raise TransicionInvalida("aceptar exige indicar la oferta; rechazar no lleva oferta")

        def operacion() -> dict:
            estado = self._necesidad(empresa_id, financiamiento_id, bloquear=True)[0]
            if estado != "abierta":
                raise TransicionInvalida("esa necesidad ya tiene una decisión")
            menor = None
            if decision == "aceptar":
                comparacion = self._comparar(empresa_id, financiamiento_id)
                elegida = next((o for o in comparacion["ofertas"] if o["oferta_id"] == oferta_id), None)
                if elegida is None:
                    raise TransicionInvalida("la oferta no pertenece a esta necesidad")
                if not elegida["vigente"]:
                    raise TransicionInvalida("la oferta está vencida: no se puede aceptar")
                menor = not elegida["menor_costo"]
            self.c.execute(
                "INSERT INTO financiamiento_decisiones (empresa_id, financiamiento_id, decision, oferta_id, motivo, referencia_contable, "
                "decidida_por) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, financiamiento_id, decision, oferta_id, motivo, referencia_contable, actor.usuario_id))
            self.c.execute("UPDATE financiamientos SET estado = 'decidida' WHERE empresa_id = %s AND id = %s", (empresa_id, financiamiento_id))
            self._auditar(actor, empresa_id, None, f"{decision}_financiamiento", "financiamiento", financiamiento_id, motivo,
                          datos={"oferta": oferta_id, "referencia_contable": referencia_contable, "no_es_la_de_menor_costo": menor})
            return {"financiamiento_id": financiamiento_id, "decision": decision, "oferta_id": oferta_id, "estado": "decidida",
                    "referencia_contable": referencia_contable, "no_es_la_de_menor_costo": menor, "solicitud_externa": False,
                    "nota": "Solo queda el registro: no se envió ninguna solicitud ni se contrató financiamiento."}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "decidir_financiamiento",
                                  {"fin": financiamiento_id, "decision": decision, "oferta": oferta_id, "motivo": motivo,
                                   "ref": referencia_contable}, operacion)

    # ------------------------------------------------------------------ lectura
    def _necesidad(self, empresa_id: str, financiamiento_id: str, *, bloquear: bool = False) -> tuple:
        fila = self.c.execute("SELECT estado, titulo, monto_necesario_clp, motivo, creado_por, creado_en FROM financiamientos "
                              "WHERE empresa_id = %s AND id = %s" + (" FOR UPDATE" if bloquear else ""),
                              (empresa_id, financiamiento_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return fila

    def _comparar(self, empresa_id: str, financiamiento_id: str) -> dict:
        estado, titulo, necesidad, *_ = self._necesidad(empresa_id, financiamiento_id)
        hoy = lotes.hoy()
        filas = self.c.execute(
            "SELECT id, entidad, monto_clp, plazo_meses, tasa_anual_bps, vigente_hasta, referencia FROM financiamiento_ofertas "
            "WHERE empresa_id = %s AND financiamiento_id = %s ORDER BY creado_en, id", (empresa_id, financiamiento_id)).fetchall()
        ofertas = []
        for oid, entidad, monto, plazo, tasa, vigente, referencia in filas:
            cuota = cuota_clp(monto, plazo, tasa)
            total = cuota * plazo
            ofertas.append({"oferta_id": oid, "entidad": entidad, "monto_clp": monto, "plazo_meses": plazo, "tasa_anual_bps": tasa,
                            "vigente_hasta": vigente.isoformat(), "vigente": vigente >= hoy, "referencia": referencia,
                            "cuota_clp": cuota, "costo_total_clp": total, "costo_financiero_clp": total - monto,
                            "cubre_la_necesidad": monto >= necesidad})
        ofertas.sort(key=lambda o: (o["costo_financiero_clp"] / o["monto_clp"], o["oferta_id"]))
        mejor = ofertas[0]["costo_financiero_clp"] / ofertas[0]["monto_clp"] if ofertas else None
        for o in ofertas:
            o["menor_costo"] = (o["costo_financiero_clp"] / o["monto_clp"]) == mejor
            o["costo_financiero_por_cada_100"] = round(o["costo_financiero_clp"] * 100 / o["monto_clp"], 2)
        return {"financiamiento_id": financiamiento_id, "titulo": titulo, "estado": estado, "monto_necesario_clp": necesidad,
                "ofertas": ofertas, "referencial": True,
                "criterio": "costo financiero por cada $100 prestados (cuota francesa con tasa nominal anual); referencial, no es una cotización"}

    def comparar(self, actor: Actor, empresa_id: str, financiamiento_id: str) -> dict:
        actor.exigir("ver_financiamiento", empresa_id, None)
        return self._comparar(empresa_id, financiamiento_id)

    def listar(self, actor: Actor, empresa_id: str) -> list[dict]:
        actor.exigir("ver_financiamiento", empresa_id, None)
        filas = self.c.execute(
            "SELECT f.id, f.titulo, f.monto_necesario_clp, f.estado, f.creado_en, (SELECT count(*) FROM financiamiento_ofertas o "
            "WHERE o.empresa_id = f.empresa_id AND o.financiamiento_id = f.id) FROM financiamientos f WHERE f.empresa_id = %s "
            "ORDER BY f.creado_en DESC, f.id LIMIT 200", (empresa_id,)).fetchall()
        return [{"financiamiento_id": i, "titulo": t, "monto_necesario_clp": m, "estado": e, "creado_en": c.isoformat(), "ofertas": n}
                for i, t, m, e, c, n in filas]

    def expediente(self, actor: Actor, empresa_id: str, financiamiento_id: str) -> dict:
        """Expediente completo (necesidad, ofertas comparadas, decisión). Leerlo queda en la auditoría."""
        actor.exigir("ver_financiamiento", empresa_id, None)
        estado, titulo, necesidad, motivo, creado_por, creado_en = self._necesidad(empresa_id, financiamiento_id)
        decision = self.c.execute(
            "SELECT decision, oferta_id, motivo, referencia_contable, decidida_por, creado_en FROM financiamiento_decisiones "
            "WHERE empresa_id = %s AND financiamiento_id = %s", (empresa_id, financiamiento_id)).fetchone()
        self._auditar(actor, empresa_id, None, "ver_expediente_financiamiento", "financiamiento", financiamiento_id)
        return {"financiamiento_id": financiamiento_id, "titulo": titulo, "estado": estado, "monto_necesario_clp": necesidad,
                "motivo": motivo, "creado_por": creado_por, "creado_en": creado_en.isoformat(),
                "comparacion": self._comparar(empresa_id, financiamiento_id),
                "decision": None if decision is None else {
                    "decision": decision[0], "oferta_id": decision[1], "motivo": decision[2], "referencia_contable": decision[3],
                    "decidida_por": decision[4], "decidida_en": decision[5].isoformat()},
                "solicitud_externa": False}

    def vencimientos(self, actor: Actor, empresa_id: str, dias: int = 60) -> list[dict]:
        """Qué vence pronto: ofertas abiertas que dejan de ser válidas y el plazo final de lo aceptado."""
        actor.exigir("ver_financiamiento", empresa_id, None)
        dias = _entero(dias, "días", 1, 3650)
        hoy = lotes.hoy()
        limite = hoy + timedelta(days=dias)
        salida = []
        for fid, titulo, oid, entidad, vigente in self.c.execute(
                "SELECT f.id, f.titulo, o.id, o.entidad, o.vigente_hasta FROM financiamientos f JOIN financiamiento_ofertas o "
                "ON o.empresa_id = f.empresa_id AND o.financiamiento_id = f.id WHERE f.empresa_id = %s AND f.estado = 'abierta' "
                "AND o.vigente_hasta <= %s ORDER BY o.vigente_hasta, o.id", (empresa_id, limite)).fetchall():
            salida.append({"tipo": "oferta", "financiamiento_id": fid, "titulo": titulo, "oferta_id": oid, "entidad": entidad,
                           "fecha": vigente.isoformat(), "vencida": vigente < hoy})
        for fid, titulo, oid, entidad, plazo, decidida in self.c.execute(
                "SELECT f.id, f.titulo, o.id, o.entidad, o.plazo_meses, d.creado_en FROM financiamiento_decisiones d "
                "JOIN financiamientos f ON f.empresa_id = d.empresa_id AND f.id = d.financiamiento_id "
                "JOIN financiamiento_ofertas o ON o.empresa_id = d.empresa_id AND o.id = d.oferta_id "
                "WHERE d.empresa_id = %s AND d.decision = 'aceptar'", (empresa_id,)).fetchall():
            final = _sumar_meses(decidida.astimezone(lotes.ZONA).date(), plazo)
            if final <= limite:
                salida.append({"tipo": "plazo_final", "financiamiento_id": fid, "titulo": titulo, "oferta_id": oid, "entidad": entidad,
                               "fecha": final.isoformat(), "vencida": final < hoy})
        return sorted(salida, key=lambda v: (v["fecha"], v["oferta_id"]))
