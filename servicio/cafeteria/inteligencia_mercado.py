"""Inteligencia de mercado y gobernanza de fuentes e IA (RF-076 a RF-080 y RF-085, SDD-14 CA-14.01..05 y CA-14.10).

Reglas del dominio (SDD-14):
* RF-076 (CA-14.01): registro de organizaciones comerciales y locales comparables, sin perfiles personales ni
  seguimiento de individuos; duplicados detectados; fuentes aprobadas por persona distinta a quien registra;
  fuentes pendientes, suspendidas o revocadas no se recolectan.
* RF-077 (CA-14.02): adaptadores intercambiables (api_oficial, manual, osintgram_experimental aislado); valida
  licencia, uso comercial, vigencia, cuotas y presupuesto; deduplica por SHA-256; ante 429 difiere con backoff,
  ante 401/403 suspende la fuente; la revocación cancela tareas pendientes; un fallo de conector nunca bloquea POS.
* RF-078 (CA-14.03): extracción y normalización de señales comerciales con versión de extractor y confianza;
  no infiere precio ausente (NULL); diferencia regular vs promocional vs combo; tamaño desconocido queda fuera
  del benchmark equivalente (`comparable_equivalente = False`); baja confianza exige revisión humana.
* RF-079 (CA-14.04): agrupa señales por categoría y semana; separa observaciones, inferencias y recomendaciones;
  cuenta competidores y fuentes distintas (3 posts de 1 local = 1 competidor); marca interacción pública como proxy;
  cruza con ventas/disponibilidad/costos propios y sin datos propios clasifica como hipótesis con evidencia insuficiente.
* RF-080 (CA-14.05): eventos locales en America/Santiago y propuestas con punto de equilibrio = ceil(costo_fijo /
  contribucion_unitaria); bloquea si supera el aforo; cancelar el evento invalida y pasa propuestas a revisión;
  nunca crea reservas ni publicaciones sin aprobación humana.
* RF-085 (CA-14.10): contenido externo es dato no confiable (detecta prompt injection), valida esquema cerrado de
  salidas IA, el worker de inteligencia no puede escribir en el POS, la revocación purga texto retenido conservando
  solo evidencia permitida (hash y metadatos).
"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from ..core.permisos import Actor, Denegado, NoEncontrado
from .operacion import Nucleo, TransicionInvalida, _id

ZONA_CHILE = ZoneInfo("America/Santiago")
METODOS_FUENTE = ("api_oficial", "manual", "osintgram_experimental", "web_publica")
TIPOS_PRECIO = ("regular", "promocional", "combo")
UMBRAL_CONFIANZA = Decimal("0.75")
CLAVES_SALIDA_IA = frozenset({
    "categoria", "producto_nombre", "variante_tamano", "precio_clp", "moneda",
    "impuestos_incluidos", "canal", "tipo_precio", "vigencia_texto", "vigencia_verificable",
    "fecha_senal", "enlace", "extractor_version", "confianza",
})
PATRON_INYECCION = re.compile(
    r"(ignora|ignore|olvida|forget)\W+(las\W+|all\W+|previous\W+|anteriores\W+)*(instrucciones|instructions)"
    r"|revela\w*\W+(los\W+)?(secretos|secrets|claves|keys)|system prompt|cambia\w*\W+(el\W+)?precio",
    re.I,
)


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _detectar_inyeccion(texto: str) -> bool:
    return bool(PATRON_INYECCION.search(texto or ""))


def validar_salida_ia(salida: dict) -> dict:
    """Valida una salida estructurada de extractor/IA contra un esquema cerrado (RF-085, CA-14.10)."""
    if not isinstance(salida, dict):
        raise TransicionInvalida("salida de IA inválida: se esperaba un objeto")
    extras = set(salida) - CLAVES_SALIDA_IA
    if extras:
        raise TransicionInvalida(f"salida de IA rechazada por campos no permitidos: {sorted(extras)}")
    for req in ("categoria", "producto_nombre", "canal", "tipo_precio", "extractor_version", "confianza"):
        if req not in salida or salida[req] in (None, ""):
            raise TransicionInvalida(f"salida de IA incompleta: falta '{req}'")
    if salida["tipo_precio"] not in TIPOS_PRECIO:
        raise TransicionInvalida("tipo_precio inválido en salida de IA")
    precio = salida.get("precio_clp")
    if precio is not None:
        if isinstance(precio, bool) or not isinstance(precio, int) or precio <= 0:
            raise TransicionInvalida("precio_clp debe ser entero positivo o NULL (nunca inferido como 0)")
    try:
        conf = Decimal(str(salida["confianza"]))
    except Exception as exc:
        raise TransicionInvalida("confianza inválida") from exc
    if not (Decimal(0) <= conf <= Decimal(1)):
        raise TransicionInvalida("confianza fuera de rango [0, 1]")
    return {**salida, "confianza": conf}


class VistaPosSoloLectura:
    """Fachada de solo lectura hacia el POS para el worker de inteligencia (RF-085, CA-14.10)."""

    def __init__(self, conexion, empresa_id: str, sucursal_id: str) -> None:
        self._c = conexion
        self._empresa = empresa_id
        self._sucursal = sucursal_id

    def resumen_ventas_y_costos(self, desde: date, hasta: date) -> dict:
        ini = datetime.combine(desde, datetime.min.time(), tzinfo=ZONA_CHILE)
        fin = datetime.combine(hasta + timedelta(days=1), datetime.min.time(), tzinfo=ZONA_CHILE)
        row = self._c.execute(
            "SELECT count(*), COALESCE(sum(l.precio_unitario_clp), 0) "
            "FROM unidades_consumo u "
            "JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "JOIN cuentas cu ON cu.empresa_id = u.empresa_id AND cu.id = u.cuenta_id "
            "WHERE u.empresa_id = %s AND u.sucursal_id = %s AND cu.estado = 'liquidada' "
            "AND cu.modalidad <> 'credito' AND u.estado NOT IN ('cancelada', 'baja') "
            "AND COALESCE(cu.liquidada_en, l.creado_en) >= %s AND COALESCE(cu.liquidada_en, l.creado_en) < %s",
            (self._empresa, self._sucursal, ini, fin),
        ).fetchone()
        disp = self._c.execute(
            "SELECT count(*) FROM carta_sucursal WHERE empresa_id = %s AND sucursal_id = %s AND disponible",
            (self._empresa, self._sucursal),
        ).fetchone()[0]
        return {
            "unidades_vendidas": int(row[0]),
            "ventas_clp": int(row[1]),
            "productos_disponibles": int(disp),
        }

    def __getattr__(self, nombre: str):
        raise Denegado(f"el worker de inteligencia es de solo lectura sobre el POS (operación denegada: {nombre})")


class InteligenciaMercado(Nucleo):
    """Pipeline completo SDD-14 sobre PostgreSQL: competidores, fuentes, OSINT, señales, tendencias, eventos y gobernanza."""

    def listar_fuentes_y_competidores(self, actor: Actor, empresa_id: str) -> dict:
        actor.exigir("ver_inteligencia_mercado", empresa_id, None)
        comp = [
            {"competidor_id": r[0], "nombre": r[1], "categoria": r[2], "zona": r[3], "url_publica": r[4], "activo": bool(r[5])}
            for r in self.c.execute(
                "SELECT id, nombre, categoria, zona, url_publica, activo FROM mi_competidores "
                "WHERE empresa_id = %s ORDER BY creado_en DESC LIMIT 200", (empresa_id,),
            ).fetchall()
        ]
        fnts = [
            {"fuente_id": r[0], "competidor_id": r[1], "url": r[2], "metodo": r[3], "estado": r[4],
             "vigencia_hasta": r[5].isoformat(), "registrado_por": r[6], "aprobado_por": r[7]}
            for r in self.c.execute(
                "SELECT id, competidor_id, url, metodo, estado, vigencia_hasta, registrado_por, aprobado_por "
                "FROM mi_fuentes WHERE empresa_id = %s ORDER BY creado_en DESC LIMIT 200", (empresa_id,),
            ).fetchall()
        ]
        return {"competidores": comp, "fuentes": fnts}

    def listar_eventos_locales(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        actor.exigir("ver_inteligencia_mercado", empresa_id, sucursal_id)
        evs = [
            {"evento_id": r[0], "titulo": r[1], "organizador": r[2], "fecha_inicio": r[3].isoformat(),
             "estado": r[4], "capacidad_publicada": r[5]}
            for r in self.c.execute(
                "SELECT id, titulo, organizador, fecha_inicio, estado, capacidad_publicada FROM mi_eventos_locales "
                "WHERE empresa_id = %s AND sucursal_id = %s ORDER BY fecha_inicio DESC LIMIT 100",
                (empresa_id, sucursal_id),
            ).fetchall()
        ]
        props = [
            {"propuesta_id": r[0], "evento_id": r[1], "titulo_actividad": r[2], "aforo": r[3],
             "punto_equilibrio": r[4], "estado": r[5], "motivo_bloqueo": r[6]}
            for r in self.c.execute(
                "SELECT id, evento_id, titulo_actividad, aforo, punto_equilibrio, estado, motivo_bloqueo "
                "FROM mi_evento_propuestas WHERE empresa_id = %s AND sucursal_id = %s ORDER BY creado_en DESC LIMIT 100",
                (empresa_id, sucursal_id),
            ).fetchall()
        ]
        return {"eventos": evs, "propuestas": props}

    def listar_observaciones(self, actor: Actor, empresa_id: str, fuente_id: str | None = None, limite: int = 50) -> list[dict]:
        actor.exigir("ver_inteligencia_mercado", empresa_id, None)
        sql = (
            "SELECT o.id, o.fuente_id, f.competidor_id, o.enlace, o.texto_minimo, o.interacciones_proxy, "
            "o.sospechoso_inyeccion, o.purgado_por_revocacion, o.capturado_en "
            "FROM mi_observaciones o JOIN mi_fuentes f ON f.empresa_id = o.empresa_id AND f.id = o.fuente_id "
            "WHERE o.empresa_id = %s"
        )
        params: list = [empresa_id]
        if fuente_id:
            sql += " AND o.fuente_id = %s"
            params.append(fuente_id)
        sql += " ORDER BY o.capturado_en DESC LIMIT %s"
        params.append(max(1, min(int(limite), 200)))
        filas = self.c.execute(sql, tuple(params)).fetchall()
        return [
            {
                "observacion_id": r[0], "fuente_id": r[1], "competidor_id": r[2], "enlace": r[3],
                "texto_minimo": r[4], "interacciones_proxy": r[5], "sospechoso_inyeccion": bool(r[6]),
                "purgado_por_revocacion": bool(r[7]),
                "capturado_en": r[8].isoformat() if r[8] else None,
            }
            for r in filas
        ]

    def listar_senales(self, actor: Actor, empresa_id: str, estado: str | None = None, limite: int = 50) -> list[dict]:
        actor.exigir("ver_inteligencia_mercado", empresa_id, None)
        sql = (
            "SELECT id, observacion_id, categoria, producto_nombre, variante_tamano, precio_clp, "
            "tipo_precio, canal, confianza, estado_revision, comparable_equivalente, fecha_senal "
            "FROM mi_senales WHERE empresa_id = %s"
        )
        params: list = [empresa_id]
        if estado:
            sql += " AND estado_revision = %s"
            params.append(estado)
        sql += " ORDER BY creado_en DESC LIMIT %s"
        params.append(max(1, min(int(limite), 200)))
        filas = self.c.execute(sql, tuple(params)).fetchall()
        return [
            {
                "senal_id": r[0], "observacion_id": r[1], "categoria": r[2], "producto_nombre": r[3],
                "variante_tamano": r[4], "precio_clp": r[5], "tipo_precio": r[6], "canal": r[7],
                "confianza": float(r[8]), "estado_revision": r[9], "comparable_equivalente": bool(r[10]),
                "fecha_senal": r[11].isoformat() if r[11] else None,
            }
            for r in filas
        ]

    # ------------------------------------------------------------------ RF-076: Competidores y fuentes (CA-14.01, CA-14.10)
    def registrar_competidor(
        self, actor: Actor, empresa_id: str, nombre: str, categoria: str, zona: str, *,
        url_publica: str | None = None, cuenta_profesional: str | None = None,
        es_perfil_personal: bool = False, clave: str | None = None,
    ) -> dict:
        actor.exigir("gestionar_fuentes_mercado", empresa_id, None)
        if es_perfil_personal:
            raise TransicionInvalida("solo se permiten objetivos comerciales: prohibido registrar perfiles personales")
        nom, cat, zon = (nombre or "").strip(), (categoria or "").strip(), (zona or "").strip()
        if not nom or not cat or not zon:
            raise TransicionInvalida("nombre, categoría y zona son obligatorios")

        def operacion():
            duplicado = self.c.execute(
                "SELECT id FROM mi_competidores WHERE empresa_id = %s AND lower(nombre) = lower(%s) AND lower(zona) = lower(%s)",
                (empresa_id, nom, zon),
            ).fetchone()
            if duplicado is not None:
                raise TransicionInvalida(f"competidor duplicado en la misma zona ({duplicado[0]})")
            cid = _id("CMP")
            self.c.execute(
                "INSERT INTO mi_competidores "
                "(empresa_id, id, nombre, categoria, zona, url_publica, cuenta_profesional, es_objetivo_comercial, registrado_por) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, true, %s)",
                (empresa_id, cid, nom, cat, zon, (url_publica or "").strip() or None,
                 (cuenta_profesional or "").strip() or None, actor.usuario_id),
            )
            self._auditar(actor, empresa_id, None, "registrar_competidor", "competidor", cid,
                          datos={"nombre": nom, "categoria": cat, "zona": zon})
            return {"competidor_id": cid, "nombre": nom, "categoria": cat, "zona": zon, "activo": True}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_competidor",
                                  {"nombre": nom.lower(), "zona": zon.lower(), "categoria": cat}, operacion)

    def registrar_fuente(
        self, actor: Actor, empresa_id: str, competidor_id: str, url: str, metodo: str, responsable: str,
        licencia: str, *, uso_comercial: bool = True, retencion_dias: int = 90, cuota_diaria_items: int = 100,
        presupuesto_mensual_clp: int = 0, campos_permitidos: list[str] | None = None,
        vigencia_hasta: date, es_perfil_personal: bool = False, clave: str | None = None,
    ) -> dict:
        actor.exigir("gestionar_fuentes_mercado", empresa_id, None)
        if es_perfil_personal:
            raise TransicionInvalida("solo objetivos comerciales: prohibido registrar fuentes de perfiles personales")
        if metodo not in METODOS_FUENTE:
            raise TransicionInvalida(f"método de fuente inválido: {metodo}")
        url_norm = (url or "").strip().lower().rstrip("/")
        if not url_norm.startswith(("https://", "http://")):
            raise TransicionInvalida("la URL de la fuente debe iniciar con https:// o http://")
        if not (licencia or "").strip() or not (responsable or "").strip():
            raise TransicionInvalida("responsable y licencia son obligatorios")

        def operacion():
            if self.c.execute(
                "SELECT 1 FROM mi_competidores WHERE empresa_id = %s AND id = %s AND activo",
                (empresa_id, competidor_id),
            ).fetchone() is None:
                raise NoEncontrado("recurso no encontrado")
            dup = self.c.execute(
                "SELECT id FROM mi_fuentes WHERE empresa_id = %s AND url = %s", (empresa_id, url_norm)
            ).fetchone()
            if dup is not None:
                raise TransicionInvalida(f"fuente duplicada ({dup[0]})")
            fid = _id("FNT")
            self.c.execute(
                "INSERT INTO mi_fuentes "
                "(empresa_id, id, competidor_id, url, metodo, responsable, licencia, uso_comercial, retencion_dias, "
                "cuota_diaria_items, presupuesto_mensual_clp, campos_permitidos, vigencia_hasta, estado, registrado_por) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pendiente', %s)",
                (empresa_id, fid, competidor_id, url_norm, metodo, responsable.strip(), licencia.strip(),
                 bool(uso_comercial), int(retencion_dias), int(cuota_diaria_items), int(presupuesto_mensual_clp),
                 Jsonb(list(campos_permitidos or [])), vigencia_hasta, actor.usuario_id),
            )
            self.c.execute(
                "INSERT INTO mi_fuente_eventos (empresa_id, fuente_id, evento, actor, motivo, datos) "
                "VALUES (%s, %s, 'registrada', %s, 'alta de fuente', %s)",
                (empresa_id, fid, actor.usuario_id, Jsonb({"metodo": metodo, "uso_comercial": bool(uso_comercial)})),
            )
            self._auditar(actor, empresa_id, None, "registrar_fuente_mercado", "fuente_mercado", fid,
                          datos={"url": url_norm, "metodo": metodo})
            return {"fuente_id": fid, "competidor_id": competidor_id, "url": url_norm, "estado": "pendiente"}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_fuente_mercado",
                                  {"competidor_id": competidor_id, "url": url_norm, "metodo": metodo}, operacion)

    def aprobar_fuente(self, actor: Actor, empresa_id: str, fuente_id: str, motivo: str = "aprobación de cumplimiento") -> dict:
        actor.exigir("aprobar_fuente_mercado", empresa_id, None)
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT estado, registrado_por, uso_comercial, vigencia_hasta FROM mi_fuentes "
                "WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, fuente_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            estado, reg_por, uso_comercial, vigencia = fila
            if estado not in ("pendiente", "suspendida"):
                raise TransicionInvalida(f"la fuente no se puede aprobar en estado '{estado}'")
            if reg_por == actor.usuario_id:
                raise TransicionInvalida("segregación de funciones: quien registra una fuente no puede aprobarla")
            if not uso_comercial:
                raise TransicionInvalida("no se puede aprobar una fuente sin licencia de uso comercial")
            self.c.execute(
                "UPDATE mi_fuentes SET estado = 'aprobada', aprobado_por = %s, motivo_estado = %s, "
                "actualizado_en = clock_timestamp() WHERE empresa_id = %s AND id = %s",
                (actor.usuario_id, motivo.strip(), empresa_id, fuente_id),
            )
            self.c.execute(
                "INSERT INTO mi_fuente_eventos (empresa_id, fuente_id, evento, actor, motivo) "
                "VALUES (%s, %s, 'aprobada', %s, %s)",
                (empresa_id, fuente_id, actor.usuario_id, motivo.strip()),
            )
            self._auditar(actor, empresa_id, None, "aprobar_fuente_mercado", "fuente_mercado", fuente_id, motivo=motivo.strip())
            return {"fuente_id": fuente_id, "estado": "aprobada", "vigencia_hasta": vigencia.isoformat()}

    def revocar_fuente(self, actor: Actor, empresa_id: str, fuente_id: str, motivo: str) -> dict:
        """Revoca una fuente, cancela tareas programadas/diferidas y purga texto retenido conservando solo hash/metadatos."""
        actor.exigir("aprobar_fuente_mercado", empresa_id, None)
        mot = (motivo or "").strip()
        if len(mot) < 5:
            raise TransicionInvalida("el motivo de revocación debe tener al menos 5 caracteres")
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT estado FROM mi_fuentes WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, fuente_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            self.c.execute(
                "UPDATE mi_fuentes SET estado = 'revocada', motivo_estado = %s, actualizado_en = clock_timestamp() "
                "WHERE empresa_id = %s AND id = %s",
                (mot, empresa_id, fuente_id),
            )
            canceladas = self.c.execute(
                "UPDATE mi_recolecciones SET estado = 'cancelada', error_detalle = 'fuente revocada' "
                "WHERE empresa_id = %s AND fuente_id = %s AND estado IN ('programada', 'diferida')",
                (empresa_id, fuente_id),
            ).rowcount
            purgadas = self.c.execute(
                "UPDATE mi_observaciones SET texto_minimo = NULL, purgado_por_revocacion = true "
                "WHERE empresa_id = %s AND fuente_id = %s AND NOT purgado_por_revocacion",
                (empresa_id, fuente_id),
            ).rowcount
            self.c.execute(
                "INSERT INTO mi_fuente_eventos (empresa_id, fuente_id, evento, actor, motivo, datos) "
                "VALUES (%s, %s, 'revocada', %s, %s, %s)",
                (empresa_id, fuente_id, actor.usuario_id, mot,
                 Jsonb({"tareas_canceladas": canceladas, "observaciones_purgadas": purgadas})),
            )
            self._auditar(actor, empresa_id, None, "revocar_fuente_mercado", "fuente_mercado", fuente_id, motivo=mot,
                          datos={"tareas_canceladas": canceladas, "observaciones_purgadas": purgadas})
            return {
                "fuente_id": fuente_id, "estado": "revocada",
                "tareas_canceladas": canceladas, "observaciones_purgadas": purgadas,
            }

    # ------------------------------------------------------------------ RF-077: Recolección OSINT autorizada (CA-14.02)
    def ejecutar_recoleccion(
        self, actor: Actor, empresa_id: str, fuente_id: str, *,
        items: list[dict] | None = None, http_status: int = 200, cursor_entrada: str | None = None,
        cursor_salida: str | None = None, costo_clp: int = 0, backoff_segundos: int = 900,
        fecha_referencia: date | None = None,
    ) -> dict:
        """Ejecuta una recolección controlada con adaptador intercambiable, deduplicación, cuotas y manejo 401/403/429."""
        actor.exigir("ejecutar_recoleccion_mercado", empresa_id, None)
        hoy = fecha_referencia or datetime.now(ZONA_CHILE).date()
        with self.c.transaction():
            f = self.c.execute(
                "SELECT metodo, uso_comercial, vigencia_hasta, estado, cuota_diaria_items, presupuesto_mensual_clp "
                "FROM mi_fuentes WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, fuente_id),
            ).fetchone()
            if f is None:
                raise NoEncontrado("recurso no encontrado")
            metodo, uso_comercial, vigencia, estado, cuota_diaria, presupuesto_mes = f
            if estado != "aprobada":
                raise TransicionInvalida(f"la fuente no está aprobada para recolección ({estado})")
            if not uso_comercial:
                raise TransicionInvalida("fuente sin permiso de uso comercial")
            if vigencia < hoy:
                raise TransicionInvalida("la autorización de la fuente está vencida")

            # Cuotas diarias (ítems) y presupuesto mensual (CLP) (RF-085).
            usados_hoy = self.c.execute(
                "SELECT COALESCE(sum(items_nuevos), 0) FROM mi_recolecciones "
                "WHERE empresa_id = %s AND fuente_id = %s AND creado_en::date = current_date",
                (empresa_id, fuente_id),
            ).fetchone()[0]
            gasto_mes = self.c.execute(
                "SELECT COALESCE(sum(costo_clp), 0) FROM mi_recolecciones "
                "WHERE empresa_id = %s AND fuente_id = %s AND date_trunc('month', creado_en) = date_trunc('month', now())",
                (empresa_id, fuente_id),
            ).fetchone()[0]
            if gasto_mes + int(costo_clp) > presupuesto_mes:
                raise TransicionInvalida("cuota presupuestaria mensual excedida para la fuente")

            rec_id = _id("REC")
            if http_status == 429:
                proximo = datetime.now(timezone.utc) + timedelta(seconds=max(60, int(backoff_segundos)))
                self.c.execute(
                    "INSERT INTO mi_recolecciones "
                    "(empresa_id, id, fuente_id, adaptador, estado, cursor_entrada, cursor_salida, http_status, "
                    "proximo_intento_en, costo_clp, error_detalle, actor) "
                    "VALUES (%s, %s, %s, %s, 'diferida', %s, %s, 429, %s, %s, 'HTTP 429: diferida con backoff', %s)",
                    (empresa_id, rec_id, fuente_id, metodo, cursor_entrada, cursor_salida, proximo, int(costo_clp), actor.usuario_id),
                )
                return {"recoleccion_id": rec_id, "estado": "diferida", "http_status": 429,
                        "proximo_intento_en": proximo.isoformat(), "pos_afectado": False}

            if http_status in (401, 403):
                self.c.execute(
                    "INSERT INTO mi_recolecciones "
                    "(empresa_id, id, fuente_id, adaptador, estado, cursor_entrada, http_status, costo_clp, error_detalle, actor) "
                    "VALUES (%s, %s, %s, %s, 'suspendida', %s, %s, %s, %s, %s)",
                    (empresa_id, rec_id, fuente_id, metodo, cursor_entrada, http_status, int(costo_clp),
                     f"HTTP {http_status}: fuente suspendida automáticamente", actor.usuario_id),
                )
                self.c.execute(
                    "UPDATE mi_fuentes SET estado = 'suspendida', motivo_estado = %s, actualizado_en = clock_timestamp() "
                    "WHERE empresa_id = %s AND id = %s",
                    (f"suspendida por HTTP {http_status}", empresa_id, fuente_id),
                )
                self.c.execute(
                    "INSERT INTO mi_fuente_eventos (empresa_id, fuente_id, evento, actor, motivo) "
                    "VALUES (%s, %s, 'suspendida', %s, %s)",
                    (empresa_id, fuente_id, actor.usuario_id, f"HTTP {http_status} en recolección {rec_id}"),
                )
                return {"recoleccion_id": rec_id, "estado": "suspendida", "fuente_estado": "suspendida",
                        "http_status": http_status, "pos_afectado": False}

            if http_status >= 500:
                self.c.execute(
                    "INSERT INTO mi_recolecciones "
                    "(empresa_id, id, fuente_id, adaptador, estado, cursor_entrada, http_status, costo_clp, error_detalle, actor) "
                    "VALUES (%s, %s, %s, %s, 'fallida', %s, %s, %s, %s, %s)",
                    (empresa_id, rec_id, fuente_id, metodo, cursor_entrada, http_status, int(costo_clp),
                     f"HTTP {http_status}: conector caído sin afectar POS", actor.usuario_id),
                )
                return {"recoleccion_id": rec_id, "estado": "fallida", "http_status": http_status, "pos_afectado": False}

            entradas = list(items or [])
            self.c.execute(
                "INSERT INTO mi_recolecciones "
                "(empresa_id, id, fuente_id, adaptador, estado, cursor_entrada, cursor_salida, http_status, costo_clp, actor) "
                "VALUES (%s, %s, %s, %s, 'ejecutada', %s, %s, %s, %s, %s)",
                (empresa_id, rec_id, fuente_id, metodo, cursor_entrada, cursor_salida, http_status, int(costo_clp), actor.usuario_id),
            )
            nuevos, duplicados, sospechosos, obs_ids = 0, 0, 0, []
            for it in entradas:
                texto = str(it.get("texto", "")).strip()
                sha = _sha256(texto)
                existe = self.c.execute(
                    "SELECT id FROM mi_observaciones WHERE empresa_id = %s AND fuente_id = %s AND contenido_sha256 = %s",
                    (empresa_id, fuente_id, sha),
                ).fetchone()
                if existe is not None:
                    duplicados += 1
                    continue
                if usados_hoy + nuevos + 1 > cuota_diaria:
                    raise TransicionInvalida("cuota diaria de ítems excedida para la fuente")
                sosp = _detectar_inyeccion(texto)
                if sosp:
                    sospechosos += 1
                oid = _id("OBS")
                fecha_pub = it.get("fecha_publicacion") or datetime.now(timezone.utc)
                self.c.execute(
                    "INSERT INTO mi_observaciones "
                    "(empresa_id, id, fuente_id, recoleccion_id, referencia_externa, contenido_sha256, texto_minimo, "
                    "enlace, fecha_publicacion, interacciones_proxy, sospechoso_inyeccion) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, oid, fuente_id, rec_id, str(it.get("referencia_externa", "")), sha, texto[:2000],
                     it.get("enlace"), fecha_pub, it.get("interacciones_proxy"), sosp),
                )
                nuevos += 1
                obs_ids.append(oid)
            self.c.execute(
                "UPDATE mi_recolecciones SET items_nuevos = %s, items_duplicados = %s WHERE empresa_id = %s AND id = %s",
                (nuevos, duplicados, empresa_id, rec_id),
            )
            return {
                "recoleccion_id": rec_id, "estado": "ejecutada", "adaptador": metodo,
                "items_nuevos": nuevos, "items_duplicados": duplicados, "sospechosos_inyeccion": sospechosos,
                "observaciones": obs_ids, "pos_afectado": False,
            }

    # ------------------------------------------------------------------ RF-078: Extracción y normalización (CA-14.03, CA-14.10)
    def registrar_senal(self, actor: Actor, empresa_id: str, observacion_id: str, salida_ia: dict) -> dict:
        """Valida la salida del extractor/IA y normaliza una señal comercial (sin inferir precio ausente)."""
        actor.exigir("ejecutar_recoleccion_mercado", empresa_id, None)
        datos = validar_salida_ia(salida_ia)
        with self.c.transaction():
            obs = self.c.execute(
                "SELECT o.fuente_id, f.competidor_id, o.sospechoso_inyeccion, o.purgado_por_revocacion "
                "FROM mi_observaciones o JOIN mi_fuentes f ON f.empresa_id = o.empresa_id AND f.id = o.fuente_id "
                "WHERE o.empresa_id = %s AND o.id = %s",
                (empresa_id, observacion_id),
            ).fetchone()
            if obs is None:
                raise NoEncontrado("recurso no encontrado")
            fuente_id, competidor_id, sospechoso, purgado = obs
            if purgado:
                raise TransicionInvalida("la observación fue purgada por revocación de fuente")
            variante = (datos.get("variante_tamano") or "").strip() or None
            tipo_precio = datos["tipo_precio"]
            # Tamaño desconocido o combo/promocional NO entra a benchmark equivalente regular.
            comparable = bool(variante is not None and tipo_precio == "regular" and datos.get("precio_clp") is not None)
            requiere_rev = bool(datos["confianza"] < UMBRAL_CONFIANZA or sospechoso)
            estado_rev = "pendiente" if requiere_rev else "aprobada"
            fecha_s = datos.get("fecha_senal") or datetime.now(ZONA_CHILE).date()
            if isinstance(fecha_s, str):
                fecha_s = date.fromisoformat(fecha_s)
            sid = _id("SEN")
            self.c.execute(
                "INSERT INTO mi_senales "
                "(empresa_id, id, observacion_id, competidor_id, fuente_id, categoria, producto_nombre, variante_tamano, "
                "precio_clp, moneda, impuestos_incluidos, canal, tipo_precio, vigencia_texto, vigencia_verificable, "
                "fecha_senal, enlace, extractor_version, confianza, comparable_equivalente, requiere_revision, estado_revision) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, sid, observacion_id, competidor_id, fuente_id, datos["categoria"].strip(),
                 datos["producto_nombre"].strip(), variante, datos.get("precio_clp"), datos.get("moneda", "CLP"),
                 datos.get("impuestos_incluidos"), datos["canal"].strip(), tipo_precio,
                 datos.get("vigencia_texto"), bool(datos.get("vigencia_verificable", False)),
                 fecha_s, datos.get("enlace"), datos["extractor_version"].strip(), datos["confianza"],
                 comparable, requiere_rev, estado_rev),
            )
            return {
                "senal_id": sid, "observacion_id": observacion_id, "tipo_precio": tipo_precio,
                "precio_clp": datos.get("precio_clp"), "variante_tamano": variante,
                "comparable_equivalente": comparable, "requiere_revision": requiere_rev,
                "estado_revision": estado_rev, "tratado_como_dato_no_instruccion": True,
            }

    def revisar_senal(self, actor: Actor, empresa_id: str, senal_id: str, aprobar: bool) -> dict:
        actor.exigir("aprobar_fuente_mercado", empresa_id, None)
        nuevo = "aprobada" if aprobar else "rechazada"
        with self.c.transaction():
            fila = self.c.execute(
                "UPDATE mi_senales SET estado_revision = %s, revisado_por = %s "
                "WHERE empresa_id = %s AND id = %s RETURNING id",
                (nuevo, actor.usuario_id, empresa_id, senal_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            self._auditar(actor, empresa_id, None, "revisar_senal_mercado", "senal_mercado", senal_id, datos={"estado": nuevo})
            return {"senal_id": senal_id, "estado_revision": nuevo}

    # ------------------------------------------------------------------ RF-079: Tendencias y oportunidades (CA-14.04)
    def analizar_tendencias(
        self, actor: Actor, empresa_id: str, sucursal_id: str, *,
        desde: date | None = None, hasta: date | None = None, categoria: str | None = None,
    ) -> dict:
        """Agrupa señales por categoría y semana, separando observaciones, inferencias y recomendaciones."""
        actor.exigir("ver_inteligencia_mercado", empresa_id, sucursal_id)
        if self.c.execute("SELECT 1 FROM sucursales WHERE empresa_id = %s AND id = %s", (empresa_id, sucursal_id)).fetchone() is None:
            raise NoEncontrado("recurso no encontrado")
        hoy = datetime.now(ZONA_CHILE).date()
        d_ini = desde or (hoy - timedelta(days=29))
        d_fin = hasta or hoy
        vista_pos = VistaPosSoloLectura(self.c, empresa_id, sucursal_id)
        propio = vista_pos.resumen_ventas_y_costos(d_ini, d_fin)

        filtros = [
            "s.empresa_id = %s", "s.estado_revision = 'aprobada'", "f.estado <> 'revocada'",
            "s.fecha_senal >= %s", "s.fecha_senal <= %s",
        ]
        params: list = [empresa_id, d_ini, d_fin]
        if categoria:
            filtros.append("s.categoria = %s")
            params.append(categoria)
        filas = self.c.execute(
            f"SELECT s.categoria, s.competidor_id, s.fuente_id, s.fecha_senal, s.precio_clp, s.tipo_precio, "
            f"s.comparable_equivalente, o.interacciones_proxy "
            f"FROM mi_senales s "
            f"JOIN mi_fuentes f ON f.empresa_id = s.empresa_id AND f.id = s.fuente_id "
            f"JOIN mi_observaciones o ON o.empresa_id = s.empresa_id AND o.id = s.observacion_id "
            f"WHERE {' AND '.join(filtros)} ORDER BY s.fecha_senal DESC",
            params,
        ).fetchall()

        grupos: dict[tuple[str, str], dict] = {}
        for cat, cid, fid, fecha_s, precio, tipo_p, comp_eq, inter in filas:
            iso = fecha_s.isocalendar()
            sem = f"{iso.year}-W{iso.week:02d}"
            g = grupos.setdefault((cat, sem), {
                "categoria": cat, "semana": sem, "competidores": set(), "fuentes": set(),
                "publicaciones": 0, "precios_regulares": [], "interacciones_proxy": 0,
                "ultima_fecha": fecha_s,
            })
            g["competidores"].add(cid)
            g["fuentes"].add(fid)
            g["publicaciones"] += 1
            if comp_eq and precio is not None:
                g["precios_regulares"].append(precio)
            if inter is not None:
                g["interacciones_proxy"] += int(inter)
            if fecha_s > g["ultima_fecha"]:
                g["ultima_fecha"] = fecha_s

        observaciones, inferencias, recomendaciones = [], [], []
        for g in sorted(grupos.values(), key=lambda x: (x["semana"], x["categoria"])):
            n_comp = len(g["competidores"])
            n_fuentes = len(g["fuentes"])
            antiguedad = max(0, (hoy - g["ultima_fecha"]).days)
            tiene_datos_propios = propio["unidades_vendidas"] > 0
            observaciones.append({
                "categoria": g["categoria"],
                "semana": g["semana"],
                "publicaciones": g["publicaciones"],
                "competidores_distintos": n_comp,
                "fuentes_distintas": n_fuentes,
                "ultima_fecha": g["ultima_fecha"].isoformat(),
                "antiguedad_dias": antiguedad,
                "interaccion_proxy_total": g["interacciones_proxy"],
                "interaccion_es_proxy_no_demanda": True,
                "precio_regular_promedio_clp": (
                    round(sum(g["precios_regulares"]) / len(g["precios_regulares"])) if g["precios_regulares"] else None
                ),
            })
            if not tiene_datos_propios or n_comp < 2:
                clasif = "hipotesis"
                evidencia = "evidencia_insuficiente"
                explicacion = (
                    "Sin datos propios de venta en el período; se clasifica como hipótesis con evidencia insuficiente."
                    if not tiene_datos_propios
                    else f"Solo {n_comp} competidor distinto observado ({g['publicaciones']} publicaciones); no acredita tendencia de mercado."
                )
            else:
                clasif = "tendencia_observable"
                evidencia = "con_cruce_interno"
                explicacion = f"Señales de {n_comp} competidores distintos cruzadas con {propio['unidades_vendidas']} unidades vendidas propias."
            inferencias.append({
                "categoria": g["categoria"], "semana": g["semana"],
                "clasificacion": clasif, "nivel_evidencia": evidencia, "explicacion": explicacion,
            })
            recomendaciones.append({
                "categoria": g["categoria"], "semana": g["semana"],
                "accion_sugerida": (
                    "Recopilar más competidores y ventas propias antes de decidir"
                    if evidencia == "evidencia_insuficiente"
                    else "Evaluar en simulación de precios (RF-081) con revisión humana"
                ),
                "requiere_aprobacion_humana": True,
                "modifica_precios_o_carta": False,
            })

        return {
            "sucursal_id": sucursal_id,
            "periodo": {"desde": d_ini.isoformat(), "hasta": d_fin.isoformat()},
            "cruce_interno_pos": propio,
            "observaciones": observaciones,
            "inferencias": inferencias,
            "recomendaciones": recomendaciones,
        }

    # ------------------------------------------------------------------ RF-080: Eventos locales (CA-14.05)
    def registrar_evento_local(
        self, actor: Actor, empresa_id: str, sucursal_id: str, titulo: str, organizador: str,
        fecha_inicio: datetime, *, fecha_fin: datetime | None = None, url: str | None = None,
        vigencia_hasta: date | None = None, capacidad_publicada: int | None = None,
    ) -> dict:
        actor.exigir("gestionar_eventos_mercado", empresa_id, sucursal_id)
        if self.c.execute("SELECT 1 FROM sucursales WHERE empresa_id = %s AND id = %s", (empresa_id, sucursal_id)).fetchone() is None:
            raise NoEncontrado("recurso no encontrado")
        fi = fecha_inicio.astimezone(ZONA_CHILE) if fecha_inicio.tzinfo else fecha_inicio.replace(tzinfo=ZONA_CHILE)
        ff = None if fecha_fin is None else (fecha_fin.astimezone(ZONA_CHILE) if fecha_fin.tzinfo else fecha_fin.replace(tzinfo=ZONA_CHILE))
        if ff is not None and ff < fi:
            raise TransicionInvalida("fecha_fin no puede ser anterior a fecha_inicio")
        eid = _id("EVL")
        with self.c.transaction():
            self.c.execute(
                "INSERT INTO mi_eventos_locales "
                "(empresa_id, id, sucursal_id, titulo, organizador, url, fecha_inicio, fecha_fin, zona, vigencia_hasta, "
                "capacidad_publicada, estado, registrado_por) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'America/Santiago', %s, %s, 'vigente', %s)",
                (empresa_id, eid, sucursal_id, titulo.strip(), organizador.strip(), (url or "").strip() or None,
                 fi, ff, vigencia_hasta, capacidad_publicada, actor.usuario_id),
            )
            self._auditar(actor, empresa_id, sucursal_id, "registrar_evento_local", "evento_local", eid,
                          datos={"titulo": titulo.strip()})
        return {
            "evento_id": eid, "sucursal_id": sucursal_id, "titulo": titulo.strip(),
            "fecha_inicio": fi.isoformat(), "zona": "America/Santiago", "estado": "vigente",
        }

    def proponer_actividad_evento(
        self, actor: Actor, empresa_id: str, evento_id: str, titulo_actividad: str, *,
        aforo: int, costo_fijo_clp: int, contribucion_unitaria_clp: int, turnos_requeridos: int = 1,
        stock_apto_verificado: bool = True, clave: str | None = None,
    ) -> dict:
        """Propone una actividad Fadwa vinculada a un evento local; bloquea si punto de equilibrio > aforo."""
        with self.c.transaction():
            ev = self.c.execute(
                "SELECT sucursal_id, estado FROM mi_eventos_locales WHERE empresa_id = %s AND id = %s",
                (empresa_id, evento_id),
            ).fetchone()
            if ev is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, estado_ev = ev
            actor.exigir("gestionar_eventos_mercado", empresa_id, sucursal_id)
            if estado_ev != "vigente":
                raise TransicionInvalida("no se puede proponer actividad para un evento cancelado")
            if aforo <= 0 or contribucion_unitaria_clp <= 0 or costo_fijo_clp < 0:
                raise TransicionInvalida("parámetros económicos o de aforo inválidos")

            def operacion():
                pe = math.ceil(costo_fijo_clp / contribucion_unitaria_clp)
                bloqueos = []
                if pe > aforo:
                    bloqueos.append(f"punto_equilibrio_supera_aforo ({pe} > {aforo})")
                if not stock_apto_verificado:
                    bloqueos.append("stock_apto_no_verificado")
                estado = "bloqueada" if bloqueos else "propuesta"
                motivo_bloq = "; ".join(bloqueos) if bloqueos else None
                pid = _id("PEV")
                self.c.execute(
                    "INSERT INTO mi_evento_propuestas "
                    "(empresa_id, id, evento_id, sucursal_id, titulo_actividad, turnos_requeridos, aforo, "
                    "stock_apto_verificado, costo_fijo_clp, contribucion_unitaria_clp, punto_equilibrio, estado, "
                    "motivo_bloqueo, propuesto_por, clave) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, pid, evento_id, sucursal_id, titulo_actividad.strip(), int(turnos_requeridos),
                     int(aforo), bool(stock_apto_verificado), int(costo_fijo_clp), int(contribucion_unitaria_clp),
                     int(pe), estado, motivo_bloq, actor.usuario_id, clave),
                )
                self._auditar(actor, empresa_id, sucursal_id, "proponer_actividad_evento", "propuesta_evento", pid,
                              datos={"evento_id": evento_id, "punto_equilibrio": pe, "aforo": aforo, "estado": estado})
                return {
                    "propuesta_id": pid, "evento_id": evento_id, "estado": estado,
                    "aforo": int(aforo), "punto_equilibrio": int(pe), "motivo_bloqueo": motivo_bloq,
                    "crea_reserva_o_publicacion_automatica": False,
                }

            return self._ejecutar(
                empresa_id, clave, "proponer_actividad_evento",
                {"evento_id": evento_id, "titulo": titulo_actividad.strip(), "aforo": aforo,
                 "costo_fijo": costo_fijo_clp, "contribucion": contribucion_unitaria_clp},
                operacion,
            )

    def decidir_propuesta_evento(self, actor: Actor, empresa_id: str, propuesta_id: str, aprobar: bool, motivo: str) -> dict:
        mot = (motivo or "").strip()
        if len(mot) < 5:
            raise TransicionInvalida("el motivo debe tener al menos 5 caracteres")
        with self.c.transaction():
            fila = self.c.execute(
                "SELECT p.sucursal_id, p.estado, e.estado FROM mi_evento_propuestas p "
                "JOIN mi_eventos_locales e ON e.empresa_id = p.empresa_id AND e.id = p.evento_id "
                "WHERE p.empresa_id = %s AND p.id = %s FOR UPDATE",
                (empresa_id, propuesta_id),
            ).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, estado_p, estado_ev = fila
            actor.exigir("aprobar_evento_mercado", empresa_id, sucursal_id)
            if estado_p == "bloqueada" and aprobar:
                raise TransicionInvalida("una propuesta bloqueada por punto de equilibrio o stock no se puede aprobar")
            if estado_ev != "vigente" and aprobar:
                raise TransicionInvalida("el evento local está cancelado; no se puede aprobar")
            if estado_p not in ("propuesta", "requiere_revision", "bloqueada"):
                raise TransicionInvalida(f"la propuesta ya fue decidida ({estado_p})")
            nuevo = "aprobada" if aprobar else "rechazada"
            self.c.execute(
                "UPDATE mi_evento_propuestas SET estado = %s, decidido_por = %s, motivo_decision = %s "
                "WHERE empresa_id = %s AND id = %s",
                (nuevo, actor.usuario_id, mot, empresa_id, propuesta_id),
            )
            self._auditar(actor, empresa_id, sucursal_id, "decidir_propuesta_evento", "propuesta_evento", propuesta_id,
                          motivo=mot, datos={"estado": nuevo})
            return {"propuesta_id": propuesta_id, "estado": nuevo, "crea_reserva_o_publicacion_automatica": False}

    def cancelar_evento_local(self, actor: Actor, empresa_id: str, evento_id: str, motivo: str) -> dict:
        """Cancela un evento local y pasa todas sus propuestas activas a `requiere_revision`."""
        mot = (motivo or "").strip()
        if len(mot) < 5:
            raise TransicionInvalida("el motivo de cancelación debe tener al menos 5 caracteres")
        with self.c.transaction():
            ev = self.c.execute(
                "SELECT sucursal_id, estado FROM mi_eventos_locales WHERE empresa_id = %s AND id = %s FOR UPDATE",
                (empresa_id, evento_id),
            ).fetchone()
            if ev is None:
                raise NoEncontrado("recurso no encontrado")
            sucursal_id, _ = ev
            actor.exigir("gestionar_eventos_mercado", empresa_id, sucursal_id)
            self.c.execute(
                "UPDATE mi_eventos_locales SET estado = 'cancelado', motivo_cancelacion = %s "
                "WHERE empresa_id = %s AND id = %s",
                (mot, empresa_id, evento_id),
            )
            en_revision = self.c.execute(
                "UPDATE mi_evento_propuestas SET estado = 'requiere_revision', "
                "motivo_bloqueo = COALESCE(motivo_bloqueo || '; ', '') || 'evento cancelado' "
                "WHERE empresa_id = %s AND evento_id = %s AND estado IN ('propuesta', 'aprobada')",
                (empresa_id, evento_id),
            ).rowcount
            self._auditar(actor, empresa_id, sucursal_id, "cancelar_evento_local", "evento_local", evento_id,
                          motivo=mot, datos={"propuestas_en_revision": en_revision})
            return {"evento_id": evento_id, "estado": "cancelado", "propuestas_en_revision": en_revision}
