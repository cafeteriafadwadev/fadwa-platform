"""Programa de fidelización (puntos): definición parametrizable, versionada y gobernada desde la plataforma.

Ninguna regla vive en el código de quien atiende al cliente. La plataforma guarda la definición
(niveles, multiplicadores, bonos, vencimientos, cupones, catálogo de recompensas), la valida con un
esquema estricto y la publica por versiones inmutables. Quien aplica las reglas (el club en caja o
el POS) las consume por la API de servicio y registra con qué versión calculó cada compra.

Flujo: borrador editable (uno por empresa) -> publicar -> versión inmutable; la anterior queda
archivada. Los identificadores de nivel (`clave`) son permanentes: una versión nueva puede agregar
niveles pero no quitar ni renombrar uno ya publicado, para no dejar clientes en un nivel inexistente.

Los valores de `REGLAS_INICIALES` son solo el punto de partida de un borrador nuevo (los del club
actual); no son una decisión de negocio. La contradicción entre el documento de niveles y el
código del club (cumpleaños 20 vs 200 pts, doble 1,5x vs 2x, bebida trimestral vs mensual) se
resuelve editando el borrador, no el código.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg
from psycopg.types.json import Jsonb

# ---------------------------------------------------------------- Punto de partida

REGLAS_INICIALES: dict = {
    "nombre_programa": "Club Fadwa",
    "zona_horaria": "America/Santiago",
    "clp_por_punto": 100,
    "ticket_promedio": 5000,
    "monto_maximo_compra": 1_000_000,
    "niveles": [
        {"clave": "bronce", "nombre": "Bronce", "emoji": "☕", "gasto_minimo": 0, "multiplicador": 1,
         "beneficios": ["10 puntos de bienvenida al registrarte"]},
        {"clave": "plata", "nombre": "Plata", "emoji": "🥈", "gasto_minimo": 60_000, "multiplicador": 1.15,
         "beneficios": ["Upgrade de tamaño gratis 1 vez al mes", "Acceso anticipado a novedades",
                        "Bebida gratis de cumpleaños"]},
        {"clave": "oro", "nombre": "Oro", "emoji": "🥇", "gasto_minimo": 120_000, "multiplicador": 1.3,
         "beneficios": ["Upgrade de tamaño gratis 1 vez al mes", "Acceso anticipado a novedades",
                        "Bebida gratis de cumpleaños",
                        "Bebida gratis mensual automática (té, café, latte o capuccino mediano)",
                        "Ofertas personalizadas"]},
    ],
    "meses_revision_nivel": 12,
    "meses_expiracion_puntos": 12,
    "doble_puntos": {"dias_semana": [1, 2], "factor": 2},
    "bonos": {"bienvenida": 10, "cumpleanos": 200, "regularidad": {"puntos": 10, "cada_meses": 2}},
    "cupones": {
        "upgrade_mensual": {"nombre": "Upgrade de tamaño gratis", "niveles": ["plata", "oro"],
                            "solo_mes_cumpleanos": False},
        "bebida_mensual": {"nombre": "Bebida gratis del mes (té, café, latte o capuccino mediano)",
                           "niveles": ["oro"], "solo_mes_cumpleanos": False},
        "bebida_cumpleanos": {"nombre": "Bebida gratis de cumpleaños", "niveles": ["plata", "oro"],
                              "solo_mes_cumpleanos": True},
    },
    "descuento_promocion": {"porcentaje": 10, "dias_vigencia": 15},
    "catalogo": [
        {"codigo": "te-sobre", "nombre": "Té en sobre gratis", "descripcion": "", "puntos": 150, "activa": True},
        {"codigo": "upgrade-tamano", "nombre": "Upgrade de tamaño gratis", "descripcion": "", "puntos": 250, "activa": True},
        {"codigo": "cafe-grano", "nombre": "Café de grano (drip/americano) gratis", "descripcion": "", "puntos": 500, "activa": True},
        {"codigo": "bebida-especialidad", "nombre": "Bebida especialidad gratis (latte, capuccino)", "descripcion": "", "puntos": 600, "activa": True},
        {"codigo": "combo-pasteleria", "nombre": "Combo bebida + pastelería (media luna o waffle solo)", "descripcion": "", "puntos": 1200, "activa": True},
    ],
}

# ---------------------------------------------------------------- Validación estricta


class ReglasInvalidas(ValueError):
    """La definición no cumple el esquema. `errores` lista todos los problemas, no solo el primero."""

    def __init__(self, errores: list[str]):
        super().__init__("; ".join(errores))
        self.errores = errores


_CLAVE_NIVEL = re.compile(r"^[a-z][a-z0-9_]{1,19}$")
_CLAVE_CUPON = re.compile(r"^[a-z][a-z0-9_]{1,29}$")
_CODIGO_RECOMPENSA = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")


def _entero(v, minimo, maximo) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and minimo <= v <= maximo


def _texto(v, minimo, maximo) -> bool:
    return isinstance(v, str) and minimo <= len(v.strip()) and len(v) <= maximo


def _decimal2(v) -> Decimal | None:
    """Número con a lo más 2 decimales (el multiplicador se aplica en centésimas)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    return d if d == d.quantize(Decimal("0.01")) else None


def _solo_claves(obj, permitidas: set, ruta: str, errores: list[str]) -> bool:
    if not isinstance(obj, dict):
        errores.append(f"{ruta}: debe ser un objeto")
        return False
    for extra in sorted(set(obj) - permitidas):
        errores.append(f"{ruta}.{extra}: campo desconocido")
    for falta in sorted(permitidas - set(obj)):
        errores.append(f"{ruta}.{falta}: falta")
    return not (set(obj) ^ permitidas)


def validar_reglas(reglas) -> dict:
    """Devuelve la definición normalizada o lanza `ReglasInvalidas` con todos los errores."""
    e: list[str] = []
    top = {"nombre_programa", "zona_horaria", "clp_por_punto", "ticket_promedio", "monto_maximo_compra",
           "niveles", "meses_revision_nivel", "meses_expiracion_puntos", "doble_puntos", "bonos", "cupones",
           "descuento_promocion", "catalogo"}
    if not _solo_claves(reglas, top, "reglas", e):
        if not isinstance(reglas, dict):
            raise ReglasInvalidas(e)
    r = reglas

    if "nombre_programa" in r and not _texto(r["nombre_programa"], 1, 60):
        e.append("nombre_programa: texto de 1 a 60 caracteres")
    if "zona_horaria" in r:
        try:
            ZoneInfo(r["zona_horaria"])
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            e.append("zona_horaria: zona IANA inválida (p. ej. America/Santiago)")
    for campo, lo, hi in (("clp_por_punto", 1, 100_000), ("ticket_promedio", 1, 10_000_000),
                          ("monto_maximo_compra", 1, 100_000_000), ("meses_revision_nivel", 1, 60),
                          ("meses_expiracion_puntos", 1, 120)):
        if campo in r and not _entero(r[campo], lo, hi):
            e.append(f"{campo}: entero entre {lo} y {hi}")

    claves_nivel: list[str] = []
    niveles = r.get("niveles")
    if "niveles" in r:
        if not isinstance(niveles, list) or not 1 <= len(niveles) <= 8:
            e.append("niveles: lista de 1 a 8 niveles")
        else:
            previo = -1
            for i, n in enumerate(niveles):
                ruta = f"niveles[{i}]"
                if not _solo_claves(n, {"clave", "nombre", "emoji", "gasto_minimo", "multiplicador", "beneficios"}, ruta, e):
                    continue
                if not (isinstance(n["clave"], str) and _CLAVE_NIVEL.match(n["clave"])):
                    e.append(f"{ruta}.clave: minúsculas, dígitos o _ (2 a 20, empieza con letra)")
                elif n["clave"] in claves_nivel:
                    e.append(f"{ruta}.clave: repetida")
                else:
                    claves_nivel.append(n["clave"])
                if not _texto(n["nombre"], 1, 30):
                    e.append(f"{ruta}.nombre: texto de 1 a 30 caracteres")
                if not (isinstance(n["emoji"], str) and len(n["emoji"]) <= 8):
                    e.append(f"{ruta}.emoji: texto de hasta 8 caracteres")
                if not _entero(n["gasto_minimo"], 0, 1_000_000_000):
                    e.append(f"{ruta}.gasto_minimo: entero ≥ 0")
                else:
                    if i == 0 and n["gasto_minimo"] != 0:
                        e.append(f"{ruta}.gasto_minimo: el primer nivel debe partir en 0")
                    if n["gasto_minimo"] <= previo:
                        e.append(f"{ruta}.gasto_minimo: debe ser mayor que el del nivel anterior")
                    previo = n["gasto_minimo"]
                m = _decimal2(n["multiplicador"])
                if m is None or not Decimal("0.1") <= m <= 10:
                    e.append(f"{ruta}.multiplicador: número de 0,1 a 10 con hasta 2 decimales")
                b = n["beneficios"]
                if not (isinstance(b, list) and len(b) <= 10 and all(_texto(x, 1, 160) for x in b)):
                    e.append(f"{ruta}.beneficios: hasta 10 textos de 1 a 160 caracteres")

    if "doble_puntos" in r and _solo_claves(r["doble_puntos"], {"dias_semana", "factor"}, "doble_puntos", e):
        d = r["doble_puntos"]
        dias = d["dias_semana"]
        if not (isinstance(dias, list) and all(_entero(x, 0, 6) for x in dias) and len(set(dias)) == len(dias)):
            e.append("doble_puntos.dias_semana: días distintos de 0 (domingo) a 6 (sábado)")
        if not _entero(d["factor"], 1, 10):
            e.append("doble_puntos.factor: entero entre 1 y 10")

    if "bonos" in r and _solo_claves(r["bonos"], {"bienvenida", "cumpleanos", "regularidad"}, "bonos", e):
        b = r["bonos"]
        for campo in ("bienvenida", "cumpleanos"):
            if not _entero(b[campo], 0, 100_000):
                e.append(f"bonos.{campo}: entero entre 0 y 100000")
        if _solo_claves(b["regularidad"], {"puntos", "cada_meses"}, "bonos.regularidad", e):
            if not _entero(b["regularidad"]["puntos"], 0, 100_000):
                e.append("bonos.regularidad.puntos: entero entre 0 y 100000")
            if not _entero(b["regularidad"]["cada_meses"], 1, 24):
                e.append("bonos.regularidad.cada_meses: entero entre 1 y 24")

    if "cupones" in r:
        c = r["cupones"]
        if not isinstance(c, dict) or len(c) > 12:
            e.append("cupones: objeto con hasta 12 cupones")
        else:
            for clave, cupon in c.items():
                ruta = f"cupones.{clave}"
                if not _CLAVE_CUPON.match(str(clave)):
                    e.append(f"{ruta}: clave inválida (minúsculas, dígitos o _)")
                if not _solo_claves(cupon, {"nombre", "niveles", "solo_mes_cumpleanos"}, ruta, e):
                    continue
                if not _texto(cupon["nombre"], 1, 120):
                    e.append(f"{ruta}.nombre: texto de 1 a 120 caracteres")
                nv = cupon["niveles"]
                if not (isinstance(nv, list) and nv and all(x in claves_nivel for x in nv)):
                    e.append(f"{ruta}.niveles: lista no vacía de claves de niveles existentes")
                if not isinstance(cupon["solo_mes_cumpleanos"], bool):
                    e.append(f"{ruta}.solo_mes_cumpleanos: verdadero o falso")

    if "descuento_promocion" in r and _solo_claves(r["descuento_promocion"], {"porcentaje", "dias_vigencia"},
                                                    "descuento_promocion", e):
        d = r["descuento_promocion"]
        if not _entero(d["porcentaje"], 1, 100):
            e.append("descuento_promocion.porcentaje: entero entre 1 y 100")
        if not _entero(d["dias_vigencia"], 1, 365):
            e.append("descuento_promocion.dias_vigencia: entero entre 1 y 365")

    if "catalogo" in r:
        cat = r["catalogo"]
        if not isinstance(cat, list) or len(cat) > 200:
            e.append("catalogo: lista de hasta 200 recompensas")
        else:
            vistos: set[str] = set()
            for i, rec in enumerate(cat):
                ruta = f"catalogo[{i}]"
                if not _solo_claves(rec, {"codigo", "nombre", "descripcion", "puntos", "activa"}, ruta, e):
                    continue
                if not (isinstance(rec["codigo"], str) and _CODIGO_RECOMPENSA.match(rec["codigo"])):
                    e.append(f"{ruta}.codigo: minúsculas, dígitos o - (2 a 40)")
                elif rec["codigo"] in vistos:
                    e.append(f"{ruta}.codigo: repetido")
                else:
                    vistos.add(rec["codigo"])
                if not _texto(rec["nombre"], 1, 120):
                    e.append(f"{ruta}.nombre: texto de 1 a 120 caracteres")
                if not (isinstance(rec["descripcion"], str) and len(rec["descripcion"]) <= 300):
                    e.append(f"{ruta}.descripcion: texto de hasta 300 caracteres")
                if not _entero(rec["puntos"], 1, 1_000_000):
                    e.append(f"{ruta}.puntos: entero entre 1 y 1000000")
                if not isinstance(rec["activa"], bool):
                    e.append(f"{ruta}.activa: verdadero o falso")

    if e:
        raise ReglasInvalidas(e)
    limpio = copy.deepcopy(r)
    for n in limpio["niveles"]:
        n["multiplicador"] = float(_decimal2(n["multiplicador"]))
    return limpio


def huella(reglas: dict) -> str:
    """Huella estable de una definición (JSON canónico): sirve de ETag y de prueba de qué se calculó."""
    return hashlib.sha256(json.dumps(reglas, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


# ---------------------------------------------------------------- Cálculo (mismo resultado que el club)


def _centesimas(v) -> int:
    return int((Decimal(str(v)) * 100).to_integral_value(ROUND_HALF_UP))


def _dia_semana(fecha: datetime, zona: str) -> int:
    """0 = domingo … 6 = sábado, en la zona del programa."""
    return (fecha.astimezone(ZoneInfo(zona)).weekday() + 1) % 7


def nivel_por_gasto(reglas: dict, gasto: int) -> dict:
    return [n for n in reglas["niveles"] if gasto >= n["gasto_minimo"]][-1]


def calcular_puntos_compra(reglas: dict, monto: int, nivel_clave: str, fecha: datetime) -> dict:
    """puntos = floor(monto / clp_por_punto) × multiplicador × factor del día, redondeo medio hacia arriba."""
    if not _entero(monto, 1, reglas["monto_maximo_compra"]):
        raise ValueError(f"el monto debe ser un entero entre 1 y {reglas['monto_maximo_compra']}")
    nivel = next((n for n in reglas["niveles"] if n["clave"] == nivel_clave), None)
    if nivel is None:
        raise ValueError(f"nivel desconocido: {nivel_clave}")
    dp = reglas["doble_puntos"]
    factor_dia = dp["factor"] if _dia_semana(fecha, reglas["zona_horaria"]) in dp["dias_semana"] else 1
    base = monto // reglas["clp_por_punto"]
    cent = _centesimas(nivel["multiplicador"]) * factor_dia
    return {"base": base, "multiplicador": nivel["multiplicador"], "factor_dia": factor_dia,
            "multiplicador_total": cent / 100, "puntos": (base * cent + 50) // 100}


# ---------------------------------------------------------------- Persistencia versionada


class ConflictoDeVersion(RuntimeError):
    """La publicación violaría una regla de versiones (niveles quitados, sin borrador…)."""


@dataclass(frozen=True)
class Version:
    id: str
    version: int
    estado: str
    reglas: dict
    huella: str
    nota: str | None
    creado_por: str
    publicado_por: str | None
    publicado_en: datetime | None


_COLS = "id, version, estado, reglas, huella, nota, creado_por, publicado_por, publicado_en"


def _version(fila) -> Version:
    return Version(*fila)


def obtener_activa(conexion: psycopg.Connection, empresa_id: str) -> Version | None:
    fila = conexion.execute(
        f"SELECT {_COLS} FROM fidelizacion_reglas WHERE empresa_id = %s AND estado = 'publicada'", (empresa_id,)
    ).fetchone()
    return _version(fila) if fila else None


def obtener_borrador(conexion: psycopg.Connection, empresa_id: str, actor: str) -> Version:
    """Borrador vigente; si no hay, nace como copia de la publicada (o de los valores iniciales)."""
    fila = conexion.execute(
        f"SELECT {_COLS} FROM fidelizacion_reglas WHERE empresa_id = %s AND estado = 'borrador'", (empresa_id,)
    ).fetchone()
    if fila:
        return _version(fila)
    activa = obtener_activa(conexion, empresa_id)
    base = copy.deepcopy(activa.reglas if activa else REGLAS_INICIALES)
    (siguiente,) = conexion.execute(
        "SELECT coalesce(max(version), 0) + 1 FROM fidelizacion_reglas WHERE empresa_id = %s", (empresa_id,)
    ).fetchone()
    nuevo_id = f"FID-{uuid.uuid4().hex[:12]}"
    conexion.execute(
        "INSERT INTO fidelizacion_reglas (id, empresa_id, version, estado, reglas, huella, creado_por)"
        " VALUES (%s, %s, %s, 'borrador', %s, %s, %s)",
        (nuevo_id, empresa_id, siguiente, Jsonb(base), huella(base), actor),
    )
    return _version(conexion.execute(f"SELECT {_COLS} FROM fidelizacion_reglas WHERE id = %s", (nuevo_id,)).fetchone())


def guardar_borrador(conexion: psycopg.Connection, empresa_id: str, reglas, actor: str) -> Version:
    """Valida y reemplaza el borrador. No afecta a quien consume la versión publicada."""
    limpio = validar_reglas(reglas)
    borrador = obtener_borrador(conexion, empresa_id, actor)
    conexion.execute(
        "UPDATE fidelizacion_reglas SET reglas = %s, huella = %s, actualizado_por = %s,"
        " actualizado_en = clock_timestamp() WHERE id = %s",
        (Jsonb(limpio), huella(limpio), actor, borrador.id),
    )
    return _version(conexion.execute(f"SELECT {_COLS} FROM fidelizacion_reglas WHERE id = %s", (borrador.id,)).fetchone())


def publicar(conexion: psycopg.Connection, empresa_id: str, actor: str, nota: str | None = None) -> Version:
    """El borrador pasa a publicada; la anterior se archiva. Los niveles ya publicados no pueden desaparecer."""
    fila = conexion.execute(
        f"SELECT {_COLS} FROM fidelizacion_reglas WHERE empresa_id = %s AND estado = 'borrador' FOR UPDATE",
        (empresa_id,),
    ).fetchone()
    if not fila:
        raise ConflictoDeVersion("no hay borrador que publicar")
    borrador = _version(fila)
    limpio = validar_reglas(borrador.reglas)
    if nota is not None and len(nota) > 300:
        raise ConflictoDeVersion("la nota admite hasta 300 caracteres")
    nuevas = {n["clave"] for n in limpio["niveles"]}
    historicas: set[str] = set()
    for (reglas_previas,) in conexion.execute(
        "SELECT reglas FROM fidelizacion_reglas WHERE empresa_id = %s AND estado IN ('publicada', 'archivada')",
        (empresa_id,),
    ).fetchall():
        historicas |= {n["clave"] for n in reglas_previas["niveles"]}
    quitados = sorted(historicas - nuevas)
    if quitados:
        raise ConflictoDeVersion(
            "los niveles ya publicados no se pueden quitar ni renombrar: " + ", ".join(quitados)
        )
    conexion.execute(
        "UPDATE fidelizacion_reglas SET estado = 'archivada' WHERE empresa_id = %s AND estado = 'publicada'",
        (empresa_id,),
    )
    conexion.execute(
        "UPDATE fidelizacion_reglas SET estado = 'publicada', reglas = %s, huella = %s, nota = %s,"
        " publicado_por = %s, publicado_en = clock_timestamp() WHERE id = %s",
        (Jsonb(limpio), huella(limpio), nota, actor, borrador.id),
    )
    return _version(conexion.execute(f"SELECT {_COLS} FROM fidelizacion_reglas WHERE id = %s", (borrador.id,)).fetchone())


def listar_versiones(conexion: psycopg.Connection, empresa_id: str) -> list[dict]:
    filas = conexion.execute(
        "SELECT version, estado, huella, nota, creado_por, publicado_por, publicado_en"
        " FROM fidelizacion_reglas WHERE empresa_id = %s ORDER BY version DESC",
        (empresa_id,),
    ).fetchall()
    return [{"version": f[0], "estado": f[1], "huella": f[2], "nota": f[3], "creado_por": f[4],
             "publicado_por": f[5], "publicado_en": f[6].isoformat() if f[6] else None} for f in filas]
