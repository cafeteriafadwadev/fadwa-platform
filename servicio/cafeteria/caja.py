"""Incremento 3 · caja y custodia de Cafetería Fadwa (RF-040, SDD-02, CP-02.03).

Turno de caja por sucursal: apertura con fondo inicial y operador, movimientos
(cobros y reversas que vienen de los pagos, ingresos, egresos y retiros de
efectivo con custodio emisor y receptor), arqueo por denominación y cierre con
cuadratura por medio de pago. Las diferencias exigen justificación y quedan en
el cierre; lo contado que no sale en un retiro pasa al turno siguiente, que lo
recibe al abrir (relevo con traspaso de custodia).

Adaptado de la caja del hotel (Herencia `servicio/contabilidad.py`, migración
0050): mismas reglas de turno único, entrega al siguiente, cobros sin turno y
justificación mínima. Aquí todo va por empresa y sucursal con el ámbito de las
membresías, idempotencia por clave, auditoría y bandeja de salida del núcleo.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from psycopg.types.json import Json, Jsonb

from ..core.permisos import Actor, Denegado, NoEncontrado
from . import asientos_caja, lotes
from .operacion import Nucleo, TransicionInvalida

# Billetes y monedas de curso legal en Chile (Banco Central). No es dato de operación del local.
DENOMINACIONES = (20000, 10000, 5000, 2000, 1000, 500, 100, 50, 10)
MEDIOS = ("efectivo", "tarjeta", "transferencia")
MEDIOS_DECLARADOS = ("tarjeta", "transferencia")  # subtotal Getnet y transferencias verificadas
TIPOS_MANUALES = ("ingreso", "egreso", "retiro")
MIN_JUSTIFICACION = 10
CLAVE_TOLERANCIA = "caja_tolerancia_revision_clp"
CAJA = asientos_caja.CAJA_POR_DEFECTO

_id = lotes.nuevo_id

_COLUMNAS = ("id, sucursal_id, caja, estado, fecha_negocio, abierto_por, abierto_en, fondo_inicial_clp, recibido_de_turno_id, "
             "diferencia_recepcion_clp, nota_apertura, cerrado_por, cerrado_en, efectivo_esperado_clp, efectivo_contado_clp, "
             "diferencia_clp, justificacion, arqueo, cuadratura, requiere_revision, entrega_siguiente_clp")
_NOMBRES = tuple(n.strip() for n in _COLUMNAS.split(","))


class DatoInvalido(ValueError):
    """Dato mal formado o fuera de regla (la ruta responde 422)."""


def _iso(valor):
    return valor.isoformat() if isinstance(valor, (date, datetime)) else valor


def _pesos(monto: int) -> str:
    return f"${monto:,}".replace(",", ".")


def total_arqueo(arqueo: dict) -> int:
    """Suma del conteo por denominación. Rechaza denominaciones que no existen y cantidades inválidas."""
    if not isinstance(arqueo, dict) or not arqueo:
        raise DatoInvalido("el arqueo es el conteo de billetes y monedas por denominación")
    total = 0
    for clave, cantidad in arqueo.items():
        try:
            valor = int(clave)
        except (TypeError, ValueError):
            raise DatoInvalido(f"denominación inválida: {clave}") from None
        if valor not in DENOMINACIONES:
            raise DatoInvalido(f"la denominación {_pesos(valor)} no existe")
        if isinstance(cantidad, bool) or not isinstance(cantidad, int) or not 0 <= cantidad <= 100000:
            raise DatoInvalido(f"cantidad inválida para {_pesos(valor)}")
        total += valor * cantidad
    return total


def _texto(valor, campo: str, maximo: int, requerido: bool = False, minimo: int = 1) -> str | None:
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if requerido:
            raise DatoInvalido(f"falta {campo}")
        return None
    if not isinstance(valor, str):
        raise DatoInvalido(f"{campo}: debe ser texto")
    limpio = valor.strip()
    if len(limpio) > maximo:
        raise DatoInvalido(f"{campo}: hasta {maximo} caracteres")
    if len(limpio) < minimo:
        raise DatoInvalido(f"{campo}: mínimo {minimo} caracteres")
    return limpio


def _monto(valor, campo: str, minimo: int = 1) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < minimo or valor > 1_000_000_000:
        raise DatoInvalido(f"{campo}: monto en pesos{' mayor que $0' if minimo > 0 else ', cero o más'}")
    return valor


class Caja(Nucleo):
    # ------------------------------------------------------------------ lectura base
    def _turno(self, actor: Actor, empresa_id: str, turno_id: str, accion: str, bloquear: bool = False) -> dict:
        fila = self.c.execute(
            f"SELECT {_COLUMNAS} FROM caja_turnos WHERE empresa_id = %s AND id = %s" + (" FOR UPDATE" if bloquear else ""),
            (empresa_id, turno_id),
        ).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        turno = self._dict(fila)
        actor.exigir(accion, empresa_id, turno["sucursal_id"])
        return turno

    @staticmethod
    def _dict(fila) -> dict:
        turno = {("turno_id" if n == "id" else n): _iso(v) for n, v in zip(_NOMBRES, fila)}
        return turno

    def _abierto(self, empresa_id: str, sucursal_id: str, caja: str = CAJA) -> dict | None:
        fila = self.c.execute(
            f"SELECT {_COLUMNAS} FROM caja_turnos WHERE empresa_id = %s AND sucursal_id = %s AND caja = %s AND estado = 'abierto'",
            (empresa_id, sucursal_id, caja),
        ).fetchone()
        return self._dict(fila) if fila else None

    def _entrega_pendiente(self, empresa_id: str, sucursal_id: str, caja: str = CAJA) -> dict | None:
        """Último turno cerrado cuyo efectivo todavía no recibe otro turno."""
        fila = self.c.execute(
            "SELECT t.id, t.cerrado_por, t.entrega_siguiente_clp, t.cerrado_en FROM caja_turnos t "
            "WHERE t.empresa_id = %s AND t.sucursal_id = %s AND t.caja = %s AND t.estado = 'cerrado' "
            "AND t.entrega_siguiente_clp IS NOT NULL AND NOT EXISTS (SELECT 1 FROM caja_turnos s "
            "WHERE s.empresa_id = t.empresa_id AND s.recibido_de_turno_id = t.id) ORDER BY t.cerrado_en DESC LIMIT 1",
            (empresa_id, sucursal_id, caja),
        ).fetchone()
        if fila is None:
            return None
        return {"turno_id": fila[0], "entregado_por": fila[1], "monto_clp": fila[2], "cerrado_en": _iso(fila[3])}

    _FILTRO_TURNO = (
        "(m.empresa_id = %(e)s AND (m.turno_id = %(t)s OR (m.turno_id IS NULL AND m.sucursal_id = %(s)s AND m.caja = %(k)s "
        "AND m.creado_en <= %(a)s AND m.creado_en > COALESCE((SELECT max(p.cerrado_en) FROM caja_turnos p "
        "WHERE p.empresa_id = %(e)s AND p.sucursal_id = %(s)s AND p.caja = %(k)s AND p.estado = 'cerrado' "
        "AND p.abierto_en < %(a)s), '-infinity'::timestamptz))))"
    )

    def _parametros_turno(self, empresa_id: str, turno: dict) -> dict:
        return {"e": empresa_id, "t": turno["turno_id"], "s": turno["sucursal_id"], "k": turno["caja"],
                "a": datetime.fromisoformat(turno["abierto_en"])}

    def totales(self, empresa_id: str, turno: dict) -> dict:
        """Totales del turno por medio y tipo. Incluye los cobros que llegaron con la caja cerrada antes de abrirlo."""
        filas = self.c.execute(
            f"SELECT m.tipo, m.medio, COALESCE(sum(m.monto_clp), 0), count(*), bool_or(m.turno_id IS NULL) "
            f"FROM caja_movimientos m WHERE {self._FILTRO_TURNO} GROUP BY m.tipo, m.medio",
            self._parametros_turno(empresa_id, turno),
        ).fetchall()
        por_medio = {m: 0 for m in MEDIOS}
        cobros = {m: 0 for m in MEDIOS}
        reversas = {m: 0 for m in MEDIOS}
        ingresos = egresos = retiros = efectivo_mov = sin_turno = 0
        cantidad_cobros = 0
        for tipo, medio, suma, cantidad, _ in filas:
            suma = int(suma)
            if medio == "efectivo":
                efectivo_mov += suma
            if tipo == "cobro":
                cobros[medio] += suma
                por_medio[medio] += suma
                cantidad_cobros += cantidad
            elif tipo == "reversa_cobro":
                reversas[medio] += -suma
                por_medio[medio] += suma
            elif tipo == "ingreso":
                ingresos += suma
            elif tipo == "egreso":
                egresos += -suma
            elif tipo == "retiro":
                retiros += -suma
        (sin_turno,) = self.c.execute(
            f"SELECT COALESCE(sum(m.monto_clp), 0) FROM caja_movimientos m WHERE {self._FILTRO_TURNO} AND m.turno_id IS NULL",
            self._parametros_turno(empresa_id, turno),
        ).fetchone()
        return {
            "por_medio_clp": por_medio, "cobros_clp": cobros, "reversas_clp": reversas, "cantidad_cobros": cantidad_cobros,
            "ingresos_clp": ingresos, "egresos_clp": egresos, "retiros_clp": retiros,
            "total_ventas_clp": sum(por_medio.values()), "recibido_sin_turno_clp": int(sin_turno),
            "efectivo_esperado_clp": turno["fondo_inicial_clp"] + efectivo_mov,
        }

    def _movimientos(self, empresa_id: str, turno: dict) -> list[dict]:
        filas = self.c.execute(
            "SELECT m.id, m.turno_id, m.tipo, m.medio, m.monto_clp, m.pago_id, m.reversa_id, m.motivo, m.respaldo, "
            "m.custodio_emisor, m.custodio_receptor, m.actor, m.creado_en, p.cuenta_id FROM caja_movimientos m "
            "LEFT JOIN pagos p ON p.empresa_id = m.empresa_id AND p.id = m.pago_id "
            f"WHERE {self._FILTRO_TURNO} ORDER BY m.creado_en, m.id LIMIT 2000",
            self._parametros_turno(empresa_id, turno),
        ).fetchall()
        nombres = ("movimiento_id", "turno_id", "tipo", "medio", "monto_clp", "pago_id", "reversa_id", "motivo", "respaldo",
                   "custodio_emisor", "custodio_receptor", "actor", "registrado_en", "cuenta_id")
        return [{n: _iso(v) for n, v in zip(nombres, f)} for f in filas]

    def _tolerancia(self) -> int:
        fila = self.c.execute("SELECT valor FROM ajustes_plataforma WHERE clave = %s", (CLAVE_TOLERANCIA,)).fetchone()
        return int(fila[0]) if fila else 0

    # ------------------------------------------------------------------ apertura
    def abrir_turno(self, actor: Actor, empresa_id: str, sucursal_id: str, fondo_inicial_clp: int, *, nota: str | None = None,
                    caja: str = CAJA, clave: str | None = None) -> dict:
        """Abre la caja con fondo y operador. Si el turno anterior entregó efectivo, lo recibe; una diferencia exige nota."""
        actor.exigir("abrir_turno", empresa_id, sucursal_id)
        fondo = _monto(fondo_inicial_clp, "el fondo inicial", minimo=0)
        nota = _texto(nota, "la nota", 500)
        caja = _texto(caja, "la caja", 40, requerido=True)

        def operacion():
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext('caja_turno'), hashtext(%s))",
                           (f"{empresa_id}|{sucursal_id}|{caja}",))
            if self._abierto(empresa_id, sucursal_id, caja) is not None:
                raise TransicionInvalida("ya hay un turno abierto en esta caja: ciérralo antes de abrir otro")
            if self._ultimo_dia(empresa_id, sucursal_id, lotes.hoy())["estado"] == "cerrado":
                raise TransicionInvalida("el día de hoy ya se cerró en esta sucursal: Gerencia debe reabrirlo para abrir otro turno")
            pendiente = self._entrega_pendiente(empresa_id, sucursal_id, caja)
            diferencia = None
            if pendiente is not None:
                diferencia = fondo - pendiente["monto_clp"]
                if diferencia != 0 and (not nota or len(nota) < MIN_JUSTIFICACION):
                    raise DatoInvalido(f"el turno anterior entregó {_pesos(pendiente['monto_clp'])} y recibes {_pesos(fondo)}: "
                                       f"explica la diferencia en la nota (mínimo {MIN_JUSTIFICACION} caracteres)")
            turno_id = _id("TUR")
            self.c.execute(
                "INSERT INTO caja_turnos (empresa_id, id, sucursal_id, caja, fecha_negocio, abierto_por, fondo_inicial_clp, "
                "recibido_de_turno_id, diferencia_recepcion_clp, nota_apertura) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, turno_id, sucursal_id, caja, lotes.hoy(), actor.usuario_id, fondo,
                 pendiente["turno_id"] if pendiente else None, diferencia, nota),
            )
            self._auditar(actor, empresa_id, sucursal_id, "abrir_turno", "caja_turno", turno_id, nota or "",
                          datos={"fondo_inicial_clp": fondo, "recibido_de": pendiente and pendiente["turno_id"],
                                 "diferencia_recepcion_clp": diferencia, "caja": caja})
            self._evento(empresa_id, "TurnoCajaAbierto", turno_id, turno_id,
                         {"sucursal_id": sucursal_id, "caja": caja, "fondo_inicial_clp": fondo, "abierto_por": actor.usuario_id})
            turno = self._turno(actor, empresa_id, turno_id, "abrir_turno")
            return {**turno, "totales": self.totales(empresa_id, turno)}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "abrir_turno",
                                  {"sucursal": sucursal_id, "caja": caja, "fondo": fondo, "nota": nota}, operacion)

    # ------------------------------------------------------------------ movimientos manuales
    def registrar_movimiento(self, actor: Actor, empresa_id: str, turno_id: str, tipo: str, monto_clp: int, motivo: str, *,
                             respaldo: str | None = None, custodio_receptor: str | None = None,
                             clave: str | None = None) -> dict:
        """Ingreso, egreso o retiro de efectivo del turno abierto. El retiro registra custodio emisor y receptor (RF-040)."""
        if tipo not in TIPOS_MANUALES:
            raise DatoInvalido("tipo de movimiento: ingreso, egreso o retiro")
        monto = _monto(monto_clp, "el monto")
        motivo = _texto(motivo, "el motivo", 500, requerido=True, minimo=3)
        respaldo = _texto(respaldo, "el respaldo", 120)
        receptor = _texto(custodio_receptor, "quien recibe el efectivo", 120, requerido=(tipo == "retiro"))
        with self.c.transaction():
            turno = self._turno(actor, empresa_id, turno_id, "registrar_movimiento_caja", bloquear=True)

            def operacion():
                if turno["estado"] != "abierto":
                    raise TransicionInvalida("el turno está cerrado")
                disponible = self.totales(empresa_id, turno)["efectivo_esperado_clp"]
                if tipo != "ingreso" and monto > disponible:
                    raise TransicionInvalida(f"supera el efectivo que debería haber en caja ({_pesos(disponible)})")
                return self._insertar_movimiento(actor, empresa_id, turno, tipo, monto, motivo, respaldo, receptor)

            return self._ejecutar(empresa_id, clave, "movimiento_caja",
                                  {"turno": turno_id, "tipo": tipo, "monto": monto, "motivo": motivo, "respaldo": respaldo,
                                   "receptor": receptor}, operacion)

    def _insertar_movimiento(self, actor: Actor, empresa_id: str, turno: dict, tipo: str, monto: int, motivo: str,
                             respaldo: str | None, receptor: str | None) -> dict:
        movimiento_id = _id("MOV")
        signo = 1 if tipo == "ingreso" else -1
        self.c.execute(
            "INSERT INTO caja_movimientos (empresa_id, id, sucursal_id, caja, turno_id, tipo, medio, monto_clp, motivo, respaldo, "
            "custodio_emisor, custodio_receptor, actor) VALUES (%s, %s, %s, %s, %s, %s, 'efectivo', %s, %s, %s, %s, %s, %s)",
            (empresa_id, movimiento_id, turno["sucursal_id"], turno["caja"], turno["turno_id"], tipo, signo * monto, motivo,
             respaldo, actor.usuario_id if tipo == "retiro" else None, receptor, actor.usuario_id),
        )
        self._auditar(actor, empresa_id, turno["sucursal_id"], f"caja_{tipo}", "caja_movimiento", movimiento_id, motivo,
                      datos={"turno_id": turno["turno_id"], "monto_clp": monto, "respaldo": respaldo, "custodio_receptor": receptor})
        if tipo == "retiro":
            # D-12: tarea para el encargado de compras (el retiro sin recepción) y aviso por WhatsApp. El aviso se
            # guarda aquí, en la misma transacción; lo envía después el despachador (avisos_whatsapp.py).
            # El destino es fijo (Gerencia, 2026-12-10): siempre depósito en Banco Santander, cuenta de Cafetería Fadwa;
            # va en el texto de la plantilla, no como parámetro.
            parametros = [turno["sucursal_id"], _pesos(monto)]
            self.c.execute(
                "INSERT INTO notificaciones (empresa_id, id, canal, destinatario_rol, sucursal_id, referencia, texto, parametros) "
                "VALUES (%s, %s, 'whatsapp', 'compras', %s, %s, %s, %s)",
                (empresa_id, _id("NOT"), turno["sucursal_id"], movimiento_id,
                 f"Retiro de efectivo en {parametros[0]}: {parametros[1]} para retirar y depositar en Banco Santander, "
                 "cuenta de Cafetería Fadwa.",
                 Jsonb(parametros)))
            self._evento(empresa_id, "RetiroEfectivoRegistrado", movimiento_id, turno["turno_id"],
                         {"sucursal_id": turno["sucursal_id"], "turno_id": turno["turno_id"], "monto_clp": monto,
                          "custodio_emisor": actor.usuario_id, "custodio_receptor": receptor, "motivo": motivo})
        return {"movimiento_id": movimiento_id, "turno_id": turno["turno_id"], "tipo": tipo, "monto_clp": monto,
                "efectivo_esperado_clp": self.totales(empresa_id, turno)["efectivo_esperado_clp"]}

    # ------------------------------------------------------------------ cierre
    def cerrar_turno(self, actor: Actor, empresa_id: str, turno_id: str, arqueo: dict, *, declarado: dict | None = None,
                     justificacion: str | None = None, retiro_al_cierre: dict | None = None, clave: str | None = None) -> dict:
        """Cierre con arqueo por denominación y cuadratura por medio (CP-02.03).

        Efectivo: contado contra esperado (fondo + cobros - reversas + ingresos - egresos - retiros).
        Tarjeta y transferencia: lo declarado (subtotal Getnet del turno, transferencias verificadas) contra
        el sistema; si no se declara se toma el del sistema y queda marcado como no declarado.
        Toda diferencia exige justificación; sobre la tolerancia el cierre queda para revisión.
        Lo contado que no sale en el retiro al cierre pasa al turno siguiente.
        """
        contado = total_arqueo(arqueo)
        declarado = declarado or {}
        if not isinstance(declarado, dict) or set(declarado) - set(MEDIOS_DECLARADOS):
            raise DatoInvalido("cuadratura: solo tarjeta y transferencia")
        justificacion = _texto(justificacion, "la justificación", 1000)
        retiro = retiro_al_cierre or {}
        monto_retiro = _monto(retiro.get("monto_clp", 0) or 0, "el retiro al cierre", minimo=0)
        if monto_retiro > contado:
            raise DatoInvalido("el retiro al cierre no puede superar el efectivo contado")
        receptor = _texto(retiro.get("custodio_receptor"), "quien recibe el retiro", 120, requerido=monto_retiro > 0)
        respaldo = _texto(retiro.get("respaldo"), "el respaldo del retiro", 120)
        with self.c.transaction():
            turno = self._turno(actor, empresa_id, turno_id, "cerrar_turno", bloquear=True)

            def operacion():
                if turno["estado"] != "abierto":
                    raise TransicionInvalida("el turno ya está cerrado")
                if turno["abierto_por"] != actor.usuario_id:
                    try:
                        actor.exigir("cerrar_turno_ajeno", empresa_id, turno["sucursal_id"])
                    except (Denegado, NoEncontrado):
                        raise Denegado("solo quien abrió el turno o Administración puede cerrarlo") from None
                totales = self.totales(empresa_id, turno)
                esperado = totales["efectivo_esperado_clp"]
                cuadratura = {"efectivo": {"sistema_clp": esperado, "declarado_clp": contado, "diferencia_clp": contado - esperado}}
                sin_declarar = []
                for medio in MEDIOS_DECLARADOS:
                    sistema = totales["por_medio_clp"][medio]
                    valor = declarado.get(medio)
                    if valor is None:
                        valor = sistema
                        if sistema:
                            sin_declarar.append(medio)
                    valor = _monto(valor, f"lo declarado en {medio}", minimo=0)
                    cuadratura[medio] = {"sistema_clp": sistema, "declarado_clp": valor, "diferencia_clp": valor - sistema}
                diferencias = {m: c["diferencia_clp"] for m, c in cuadratura.items() if c["diferencia_clp"]}
                if diferencias and (not justificacion or len(justificacion) < MIN_JUSTIFICACION):
                    raise DatoInvalido(f"hay diferencias en la cuadratura: justifícalas (mínimo {MIN_JUSTIFICACION} caracteres)")
                tolerancia = self._tolerancia()
                revision = any(abs(d) > tolerancia for d in diferencias.values())
                if monto_retiro:
                    self._insertar_movimiento(actor, empresa_id, turno, "retiro", monto_retiro, "Retiro al cierre del turno",
                                              respaldo, receptor)
                resumen = {**cuadratura, "sin_declarar": sin_declarar, "retiro_al_cierre_clp": monto_retiro,
                           "tolerancia_clp": tolerancia, "totales": totales}
                self.c.execute(
                    "UPDATE caja_turnos SET estado = 'cerrado', cerrado_en = clock_timestamp(), cerrado_por = %s, "
                    "efectivo_esperado_clp = %s, efectivo_contado_clp = %s, diferencia_clp = %s, justificacion = %s, arqueo = %s, "
                    "cuadratura = %s, requiere_revision = %s, entrega_siguiente_clp = %s WHERE empresa_id = %s AND id = %s",
                    (actor.usuario_id, esperado, contado, contado - esperado, justificacion,
                     Json({str(k): v for k, v in arqueo.items()}), Json(resumen), revision, contado - monto_retiro,
                     empresa_id, turno_id),
                )
                self._auditar(actor, empresa_id, turno["sucursal_id"], "cerrar_turno", "caja_turno", turno_id, justificacion or "",
                              datos={"esperado": esperado, "contado": contado, "diferencias": diferencias, "revision": revision,
                                     "entrega_siguiente_clp": contado - monto_retiro})
                self._evento(empresa_id, "TurnoCajaCerrado", turno_id, turno_id,
                             {"sucursal_id": turno["sucursal_id"], "esperado_clp": esperado, "contado_clp": contado,
                              "diferencias": diferencias, "requiere_revision": revision})
                return self._detalle(actor, empresa_id, turno_id)

            return self._ejecutar(empresa_id, clave, "cerrar_turno",
                                  {"turno": turno_id, "arqueo": {str(k): v for k, v in arqueo.items()}, "declarado": declarado,
                                   "justificacion": justificacion, "retiro": monto_retiro, "receptor": receptor,
                                   "respaldo": respaldo}, operacion)

    # ------------------------------------------------------------------ consultas
    def _detalle(self, actor: Actor, empresa_id: str, turno_id: str) -> dict:
        turno = self._turno(actor, empresa_id, turno_id, "ver_caja")
        return {**turno, "totales": self.totales(empresa_id, turno), "movimientos": self._movimientos(empresa_id, turno)}

    def detalle_turno(self, actor: Actor, empresa_id: str, turno_id: str) -> dict:
        with self.c.transaction():
            return self._detalle(actor, empresa_id, turno_id)

    def estado(self, actor: Actor, empresa_id: str, sucursal_id: str, caja: str = CAJA) -> dict:
        """Lo que ve la pestaña Turno: turno abierto con totales en vivo, efectivo por recibir y denominaciones."""
        actor.exigir("ver_caja", empresa_id, sucursal_id)
        with self.c.transaction():
            turno = self._abierto(empresa_id, sucursal_id, caja)
            if turno:
                turno = {**turno, "totales": self.totales(empresa_id, turno), "movimientos": self._movimientos(empresa_id, turno)}
            sin_turno = self.c.execute(
                "SELECT COALESCE(sum(monto_clp), 0), count(*) FROM caja_movimientos m WHERE m.empresa_id = %s AND m.sucursal_id = %s "
                "AND m.caja = %s AND m.turno_id IS NULL AND m.creado_en > COALESCE((SELECT max(cerrado_en) FROM caja_turnos p "
                "WHERE p.empresa_id = m.empresa_id AND p.sucursal_id = m.sucursal_id AND p.caja = m.caja AND p.estado = 'cerrado'), "
                "'-infinity'::timestamptz)",
                (empresa_id, sucursal_id, caja),
            ).fetchone()
            return {
                "sucursal_id": sucursal_id, "caja": caja, "fecha_negocio": lotes.hoy().isoformat(), "turno": turno,
                "dia_cerrado": self._ultimo_dia(empresa_id, sucursal_id, lotes.hoy())["estado"] == "cerrado",
                "entrega_pendiente": None if turno else self._entrega_pendiente(empresa_id, sucursal_id, caja),
                # Cobros con la caja cerrada que absorberá el próximo turno.
                "cobros_sin_turno": None if turno else {"monto_clp": int(sin_turno[0]), "cantidad": sin_turno[1]},
                "denominaciones": list(DENOMINACIONES),
            }

    def turnos(self, actor: Actor, empresa_id: str, sucursal_id: str, desde: date, hasta: date) -> list[dict]:
        actor.exigir("ver_caja", empresa_id, sucursal_id)
        if hasta < desde or (hasta - desde).days > 92:
            raise DatoInvalido("período inválido (máximo 92 días)")
        with self.c.transaction():
            filas = self.c.execute(
                f"SELECT {_COLUMNAS} FROM caja_turnos WHERE empresa_id = %s AND sucursal_id = %s AND fecha_negocio BETWEEN %s AND %s "
                "ORDER BY abierto_en DESC LIMIT 500",
                (empresa_id, sucursal_id, desde, hasta),
            ).fetchall()
            salida = []
            for fila in filas:
                turno = self._dict(fila)
                salida.append({**turno, "totales": self.totales(empresa_id, turno)})
            return salida

    def resumen_dia(self, actor: Actor, empresa_id: str, sucursal_id: str, fecha: date) -> dict:
        """Resumen diario de la sucursal: turnos del día con sus totales y diferencias, saldos pendientes y si
        el día está cerrado, con el historial de cierres y reaperturas."""
        resumen = self._calcular_dia(actor, empresa_id, sucursal_id, fecha)
        with self.c.transaction():
            return {**resumen, "cierre": self._ultimo_dia(empresa_id, sucursal_id, fecha),
                    "historial_cierre": self._historial_dia(empresa_id, sucursal_id, fecha)}

    # ------------------------------------------------------------------ cierre diario
    def _ultimo_dia(self, empresa_id: str, sucursal_id: str, fecha: date) -> dict:
        fila = self.c.execute(
            "SELECT version, tipo, actor, motivo, creado_en FROM caja_dias WHERE empresa_id = %s AND sucursal_id = %s "
            "AND fecha = %s ORDER BY version DESC LIMIT 1", (empresa_id, sucursal_id, fecha)).fetchone()
        if fila is None:
            return {"estado": "abierto", "version": 0}
        version, tipo, quien, motivo, cuando = fila
        return {"estado": "cerrado" if tipo == "cierre" else "reabierto", "version": version, "por": quien,
                "motivo": motivo, "en": _iso(cuando)}

    def _historial_dia(self, empresa_id: str, sucursal_id: str, fecha: date) -> list[dict]:
        filas = self.c.execute(
            "SELECT d.version, d.tipo, d.actor, u.nombre, d.motivo, d.creado_en, d.resumen->'total_ventas_clp', "
            "d.resumen->'diferencia_efectivo_clp' FROM caja_dias d LEFT JOIN usuarios u ON u.id = d.actor "
            "WHERE d.empresa_id = %s AND d.sucursal_id = %s AND d.fecha = %s ORDER BY d.version",
            (empresa_id, sucursal_id, fecha)).fetchall()
        return [{"version": v, "tipo": t, "por": n or a, "motivo": m, "en": _iso(c), "total_ventas_clp": tv,
                 "diferencia_efectivo_clp": de} for v, t, a, n, m, c, tv, de in filas]

    def _calcular_dia(self, actor: Actor, empresa_id: str, sucursal_id: str, fecha: date) -> dict:
        """Totales del día (lo que muestra el resumen y lo que congela el cierre)."""
        turnos = self.turnos(actor, empresa_id, sucursal_id, fecha, fecha)
        por_medio = {m: sum(t["totales"]["por_medio_clp"][m] for t in turnos) for m in MEDIOS}
        inicio = datetime.combine(fecha, time.min, lotes.ZONA)
        fin = datetime.combine(fecha + timedelta(days=1), time.min, lotes.ZONA)
        with self.c.transaction():
            pendientes = self.c.execute(
                "SELECT count(*), COALESCE(sum(total_clp - pagado_clp), 0) FROM cuentas WHERE empresa_id = %s AND sucursal_id = %s "
                "AND estado = 'abierta' AND total_clp > pagado_clp",
                (empresa_id, sucursal_id),
            ).fetchone()
            sin_turno = self.c.execute(
                "SELECT COALESCE(sum(monto_clp), 0), count(*) FROM caja_movimientos WHERE empresa_id = %s AND sucursal_id = %s "
                "AND turno_id IS NULL AND creado_en >= %s AND creado_en < %s",
                (empresa_id, sucursal_id, inicio, fin),
            ).fetchone()
        return {
            "sucursal_id": sucursal_id, "fecha": fecha.isoformat(), "turnos": turnos,
            "turnos_abiertos": sum(1 for t in turnos if t["estado"] == "abierto"),
            "ventas_por_medio_clp": por_medio, "total_ventas_clp": sum(por_medio.values()),
            "diferencia_efectivo_clp": sum(t["diferencia_clp"] or 0 for t in turnos),
            "turnos_en_revision": sum(1 for t in turnos if t["requiere_revision"]),
            "cobros_sin_turno": {"monto_clp": int(sin_turno[0]), "cantidad": sin_turno[1]},
            "saldos_pendientes": {"cuentas": pendientes[0], "monto_clp": int(pendientes[1])},
        }

    def cerrar_dia(self, actor: Actor, empresa_id: str, sucursal_id: str, fecha: date, *, observacion: str | None = None,
                   clave: str | None = None) -> dict:
        """Cierre diario definitivo (Administración): exige todos los turnos del día cerrados y congela los totales.

        Si quedan turnos en revisión, cobros sin turno o cuentas con saldo, o el día no tuvo turnos, el cierre
        exige una observación. Con el día cerrado no se abre otro turno ese día hasta que Gerencia lo reabra.
        """
        actor.exigir("cerrar_dia", empresa_id, sucursal_id)
        if fecha > lotes.hoy():
            raise DatoInvalido("no se puede cerrar un día que todavía no llega")
        observacion = _texto(observacion, "la observación", 1000)

        def operacion():
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext('caja_dia'), hashtext(%s))",
                           (f"{empresa_id}|{sucursal_id}|{fecha.isoformat()}",))
            ultimo = self._ultimo_dia(empresa_id, sucursal_id, fecha)
            if ultimo["estado"] == "cerrado":
                raise TransicionInvalida("el día ya está cerrado")
            # Cualquier turno abierto de la sucursal impide cerrar (también uno de un día anterior olvidado).
            abiertos = self.c.execute(
                "SELECT count(*) FROM caja_turnos WHERE empresa_id = %s AND sucursal_id = %s AND estado = 'abierto' "
                "AND fecha_negocio <= %s", (empresa_id, sucursal_id, fecha)).fetchone()[0]
            if abiertos:
                raise TransicionInvalida("hay turnos de caja abiertos: ciérralos antes de cerrar el día")
            resumen = self._calcular_dia(actor, empresa_id, sucursal_id, fecha)
            pendientes = []
            if not resumen["turnos"]:
                pendientes.append("el día no tuvo turnos de caja")
            if resumen["turnos_en_revision"]:
                pendientes.append(f"{resumen['turnos_en_revision']} turno(s) en revisión")
            if resumen["cobros_sin_turno"]["cantidad"]:
                pendientes.append(f"cobros sin turno por {_pesos(resumen['cobros_sin_turno']['monto_clp'])}")
            if resumen["saldos_pendientes"]["cuentas"]:
                pendientes.append(f"{resumen['saldos_pendientes']['cuentas']} cuenta(s) con saldo pendiente")
            if pendientes and (not observacion or len(observacion) < MIN_JUSTIFICACION):
                raise DatoInvalido("para cerrar con pendientes (" + "; ".join(pendientes) +
                                   f") escribe una observación (mínimo {MIN_JUSTIFICACION} caracteres)")
            version = ultimo["version"] + 1
            foto = {**resumen, "pendientes": pendientes}
            self.c.execute(
                "INSERT INTO caja_dias (empresa_id, sucursal_id, fecha, version, tipo, actor, motivo, resumen) "
                "VALUES (%s, %s, %s, %s, 'cierre', %s, %s, %s)",
                (empresa_id, sucursal_id, fecha, version, actor.usuario_id, observacion, Json(foto)))
            self._auditar(actor, empresa_id, sucursal_id, "cerrar_dia", "caja_dia", f"{sucursal_id}:{fecha.isoformat()}",
                          observacion or "", datos={"version": version, "total_ventas_clp": resumen["total_ventas_clp"],
                                                    "pendientes": pendientes})
            self._evento(empresa_id, "DiaCajaCerrado", f"{sucursal_id}:{fecha.isoformat()}:v{version}", f"{sucursal_id}:{fecha.isoformat()}",
                         {"sucursal_id": sucursal_id, "fecha": fecha.isoformat(), "version": version,
                          "total_ventas_clp": resumen["total_ventas_clp"], "ventas_por_medio_clp": resumen["ventas_por_medio_clp"],
                          "diferencia_efectivo_clp": resumen["diferencia_efectivo_clp"], "pendientes": pendientes})
            return {"sucursal_id": sucursal_id, "fecha": fecha.isoformat(), "estado": "cerrado", "version": version,
                    "pendientes": pendientes, "total_ventas_clp": resumen["total_ventas_clp"]}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "cerrar_dia",
                                  {"sucursal": sucursal_id, "fecha": fecha.isoformat(), "observacion": observacion}, operacion)

    def reabrir_dia(self, actor: Actor, empresa_id: str, sucursal_id: str, fecha: date, motivo: str, *,
                    clave: str | None = None) -> dict:
        """Reapertura autorizada (Gerencia) con motivo. El cierre anterior y su foto quedan en el historial."""
        actor.exigir("reabrir_dia", empresa_id, sucursal_id)
        motivo = _texto(motivo, "el motivo", 1000, requerido=True, minimo=MIN_JUSTIFICACION)

        def operacion():
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext('caja_dia'), hashtext(%s))",
                           (f"{empresa_id}|{sucursal_id}|{fecha.isoformat()}",))
            ultimo = self._ultimo_dia(empresa_id, sucursal_id, fecha)
            if ultimo["estado"] != "cerrado":
                raise TransicionInvalida("el día no está cerrado")
            version = ultimo["version"] + 1
            self.c.execute(
                "INSERT INTO caja_dias (empresa_id, sucursal_id, fecha, version, tipo, actor, motivo) "
                "VALUES (%s, %s, %s, %s, 'reapertura', %s, %s)",
                (empresa_id, sucursal_id, fecha, version, actor.usuario_id, motivo))
            self._auditar(actor, empresa_id, sucursal_id, "reabrir_dia", "caja_dia", f"{sucursal_id}:{fecha.isoformat()}",
                          motivo, datos={"version": version, "cierre_anterior": ultimo["version"]})
            self._evento(empresa_id, "DiaCajaReabierto", f"{sucursal_id}:{fecha.isoformat()}:v{version}", f"{sucursal_id}:{fecha.isoformat()}",
                         {"sucursal_id": sucursal_id, "fecha": fecha.isoformat(), "version": version, "motivo": motivo,
                          "autorizado_por": actor.usuario_id})
            return {"sucursal_id": sucursal_id, "fecha": fecha.isoformat(), "estado": "reabierto", "version": version}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "reabrir_dia",
                                  {"sucursal": sucursal_id, "fecha": fecha.isoformat(), "motivo": motivo}, operacion)
