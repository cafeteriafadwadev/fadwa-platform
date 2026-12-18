"""Memoria y aprendizaje comercial (RF-084, SDD-14, CA-14.09).

* Una **experiencia** guarda hipótesis, versión de modelo o regla, referencias, decisión humana, resultado y lección. Es de solo
  inserción: una lección se corrige con un registro nuevo enlazado, nunca editando. Una campaña fallida conserva su evidencia y su
  resultado `fracaso`; pasarla a éxito exige evidencia nueva. Se recuperan solo las del ámbito autorizado.
* Una **versión de modelo o regla** se evalúa OFFLINE contra una línea base (otra versión registrada) con una métrica y un conjunto
  de datos. La evaluación nunca despliega nada: solo una persona con `aprobar_version_modelo` promueve la versión, y solo si superó
  la línea base. Quien usa datos externos debe dejar la referencia del permiso para usarlos.
* Los modelos son de la empresa completa: exigen un rol con ámbito de empresa.
Todo queda auditado. Nada de este módulo escribe en el POS, la carta ni los precios.
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .operacion import Nucleo, TransicionInvalida

TIPOS = ("campana", "experimento", "regla", "otro")
RESULTADOS = ("exito", "fracaso", "inconcluso")
MAX_REFERENCIAS = 20


def _texto(valor, nombre: str, minimo: int, maximo: int = 2000) -> str:
    if not isinstance(valor, str):
        raise TransicionInvalida(f"{nombre} inválido")
    limpio = valor.strip()
    if len(limpio) < minimo:
        raise TransicionInvalida(f"escribe {nombre}, con al menos {minimo} letras")
    if len(limpio) > maximo:
        raise TransicionInvalida(f"{nombre} es demasiado largo")
    return limpio


def _numero(valor, nombre: str) -> Decimal:
    if isinstance(valor, bool) or valor is None:
        raise TransicionInvalida(f"{nombre} inválido")
    try:
        d = Decimal(str(valor))
    except InvalidOperation:
        raise TransicionInvalida(f"{nombre} inválido") from None
    if not d.is_finite() or abs(d) >= Decimal(10) ** 17:
        raise TransicionInvalida(f"{nombre} inválido")
    return d


def _referencias(valor) -> list[str]:
    if valor is None:
        return []
    if not isinstance(valor, list) or len(valor) > MAX_REFERENCIAS:
        raise TransicionInvalida(f"las referencias son una lista de hasta {MAX_REFERENCIAS}")
    return [_texto(v, "referencia", 1, 200) for v in valor]


class Memoria(Nucleo):
    # ------------------------------------------------------------------ experiencias
    def registrar_experiencia(self, actor: Actor, empresa_id: str, *, tipo: str, referencia: str, hipotesis: str,
                              decision_humana: str, resultado: str, leccion: str, evidencia: str, sucursal_id: str | None = None,
                              version_modelo: str | None = None, referencias=None, clave: str | None = None) -> dict:
        actor.exigir("registrar_experiencia", empresa_id, sucursal_id)
        if tipo not in TIPOS:
            raise TransicionInvalida("el tipo debe ser campana, experimento, regla u otro")
        if resultado not in RESULTADOS:
            raise TransicionInvalida("el resultado debe ser exito, fracaso o inconcluso")
        campos = {"tipo": tipo, "referencia": _texto(referencia, "la referencia", 1, 200), "hipotesis": _texto(hipotesis, "la hipótesis", 10),
                  "decision_humana": _texto(decision_humana, "la decisión humana", 3), "resultado": resultado,
                  "leccion": _texto(leccion, "la lección", 5), "evidencia": _texto(evidencia, "la evidencia", 5),
                  "version_modelo": _texto(version_modelo, "la versión", 1, 120) if version_modelo else None,
                  "referencias": _referencias(referencias)}

        def operacion() -> dict:
            experiencia_id = lotes.nuevo_id("EXP")
            self._insertar(empresa_id, experiencia_id, sucursal_id, campos, None, actor)
            self._auditar(actor, empresa_id, sucursal_id, "registrar_experiencia", "experiencia", experiencia_id,
                          datos={"tipo": tipo, "resultado": resultado, "referencia": campos["referencia"]})
            return self._ver(empresa_id, experiencia_id)

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_experiencia", {"sucursal": sucursal_id, **campos}, operacion)

    def _insertar(self, empresa_id, experiencia_id, sucursal_id, c: dict, corrige_id, actor: Actor) -> None:
        self.c.execute(
            "INSERT INTO experiencias (empresa_id, id, sucursal_id, tipo, referencia, hipotesis, version_modelo, referencias, "
            "decision_humana, resultado, leccion, evidencia, corrige_id, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, experiencia_id, sucursal_id, c["tipo"], c["referencia"], c["hipotesis"], c["version_modelo"],
             json.dumps(c["referencias"], ensure_ascii=False), c["decision_humana"], c["resultado"], c["leccion"], c["evidencia"],
             corrige_id, actor.usuario_id))

    _COLUMNAS = ("id", "sucursal_id", "tipo", "referencia", "hipotesis", "version_modelo", "referencias", "decision_humana",
                 "resultado", "leccion", "evidencia", "corrige_id", "actor", "creado_en")
    _SELECT = ("SELECT e.id, e.sucursal_id, e.tipo, e.referencia, e.hipotesis, e.version_modelo, e.referencias, e.decision_humana, "
               "e.resultado, e.leccion, e.evidencia, e.corrige_id, e.actor, e.creado_en, "
               "(SELECT s.id FROM experiencias s WHERE s.empresa_id = e.empresa_id AND s.corrige_id = e.id) FROM experiencias e ")

    def _fila(self, fila) -> dict:
        d = dict(zip(self._COLUMNAS, fila[:14]))
        d["creado_en"] = d["creado_en"].isoformat()
        d["corregida_por"] = fila[14]
        d["vigente"] = fila[14] is None
        d["es_exito"] = d["resultado"] == "exito"
        return d

    def _ver(self, empresa_id: str, experiencia_id: str) -> dict:
        fila = self.c.execute(self._SELECT + "WHERE e.empresa_id = %s AND e.id = %s", (empresa_id, experiencia_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return self._fila(fila)

    def corregir_experiencia(self, actor: Actor, empresa_id: str, experiencia_id: str, *, leccion: str, evidencia: str, motivo: str,
                             resultado: str | None = None, clave: str | None = None) -> dict:
        """Registro NUEVO enlazado al original (que no cambia). Pasar un fracaso a éxito exige evidencia distinta de la original."""
        motivo = _texto(motivo, "el motivo", 10, 300)
        with self.c.transaction():
            original = self.c.execute(self._SELECT + "WHERE e.empresa_id = %s AND e.id = %s FOR UPDATE OF e", (empresa_id, experiencia_id)).fetchone()
            if original is None:
                raise NoEncontrado("recurso no encontrado")
            original = self._fila(original)
            actor.exigir("registrar_experiencia", empresa_id, original["sucursal_id"])
            nuevo_resultado = resultado or original["resultado"]
            if nuevo_resultado not in RESULTADOS:
                raise TransicionInvalida("el resultado debe ser exito, fracaso o inconcluso")
            evidencia, leccion = _texto(evidencia, "la evidencia", 5), _texto(leccion, "la lección", 5)
            if original["resultado"] != "exito" and nuevo_resultado == "exito" and evidencia == original["evidencia"]:
                raise TransicionInvalida("para pasar a éxito una campaña que no lo fue hace falta evidencia nueva")

            def operacion() -> dict:
                if original["corregida_por"]:
                    raise TransicionInvalida("esa experiencia ya tiene una corrección: corrige la más reciente")
                nuevo_id = lotes.nuevo_id("EXP")
                campos = {k: original[k] for k in ("tipo", "referencia", "hipotesis", "version_modelo", "referencias", "decision_humana")}
                campos.update(resultado=nuevo_resultado, leccion=leccion, evidencia=evidencia)
                self._insertar(empresa_id, nuevo_id, original["sucursal_id"], campos, experiencia_id, actor)
                self._auditar(actor, empresa_id, original["sucursal_id"], "corregir_experiencia", "experiencia", experiencia_id, motivo,
                              datos={"nueva": nuevo_id, "resultado_anterior": original["resultado"], "resultado": nuevo_resultado})
                return self._ver(empresa_id, nuevo_id)

            return self._ejecutar(empresa_id, clave, "corregir_experiencia", {"id": experiencia_id, "resultado": nuevo_resultado,
                                                                              "leccion": leccion, "evidencia": evidencia}, operacion)

    def experiencias(self, actor: Actor, empresa_id: str, sucursal_id: str | None = None, *, resultado: str | None = None,
                     solo_vigentes: bool = True) -> dict:
        """Lo del ámbito autorizado. Con sucursal: las de esa sucursal y las de toda la empresa. Sin sucursal: exige ámbito de empresa."""
        actor.exigir("ver_experiencias", empresa_id, sucursal_id)
        if resultado is not None and resultado not in RESULTADOS:
            raise TransicionInvalida("el resultado debe ser exito, fracaso o inconcluso")
        filas = self.c.execute(
            self._SELECT + "WHERE e.empresa_id = %s AND (%s::text IS NULL OR e.sucursal_id = %s OR e.sucursal_id IS NULL) "
            "AND (%s::text IS NULL OR e.resultado = %s) ORDER BY e.creado_en DESC, e.id DESC LIMIT 500",
            (empresa_id, sucursal_id, sucursal_id, resultado, resultado)).fetchall()
        items = [self._fila(f) for f in filas]
        if solo_vigentes:
            items = [i for i in items if i["vigente"]]
        cuenta = {r: sum(1 for i in items if i["resultado"] == r) for r in RESULTADOS}
        return {"experiencias": items, "resumen": cuenta}

    # ------------------------------------------------------------------ versiones de modelo o regla
    def registrar_version(self, actor: Actor, empresa_id: str, nombre: str, version: str, descripcion: str, *,
                          usa_datos_externos: bool = False, permiso_datos_externos: str | None = None, clave: str | None = None) -> dict:
        actor.exigir("registrar_experiencia", empresa_id, None)
        nombre, version = _texto(nombre, "el nombre", 1, 120), _texto(version, "la versión", 1, 60)
        descripcion = _texto(descripcion, "la descripción", 5)
        if not isinstance(usa_datos_externos, bool):
            raise TransicionInvalida("usa_datos_externos debe ser verdadero o falso")
        permiso = _texto(permiso_datos_externos, "la referencia del permiso para datos externos", 3, 300) if permiso_datos_externos else None
        if usa_datos_externos and permiso is None:
            raise TransicionInvalida("no se entrena ni se evalúa con datos externos sin la referencia de su permiso")

        def operacion() -> dict:
            if self.c.execute("SELECT 1 FROM versiones_modelo WHERE empresa_id = %s AND nombre = %s AND version = %s",
                              (empresa_id, nombre, version)).fetchone():
                raise TransicionInvalida("esa versión ya está registrada")
            version_id = lotes.nuevo_id("VMO")
            self.c.execute("INSERT INTO versiones_modelo (empresa_id, id, nombre, version, descripcion, usa_datos_externos, "
                           "permiso_datos_externos, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                           (empresa_id, version_id, nombre, version, descripcion, usa_datos_externos, permiso, actor.usuario_id))
            self._auditar(actor, empresa_id, None, "registrar_version_modelo", "version_modelo", version_id,
                          datos={"nombre": nombre, "version": version, "datos_externos": usa_datos_externos})
            return {"version_id": version_id, "nombre": nombre, "version": version, "usa_datos_externos": usa_datos_externos,
                    "en_uso": False}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "registrar_version_modelo", {"nombre": nombre, "version": version}, operacion)

    def _version(self, empresa_id: str, version_id: str) -> dict:
        fila = self.c.execute("SELECT nombre, version, usa_datos_externos FROM versiones_modelo WHERE empresa_id = %s AND id = %s",
                              (empresa_id, version_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        return {"id": version_id, "nombre": fila[0], "version": fila[1], "usa_datos_externos": fila[2]}

    def evaluar(self, actor: Actor, empresa_id: str, version_id: str, linea_base_id: str, *, metrica: str, conjunto: str,
                valor_linea_base, valor_version, mayor_es_mejor: bool = True, clave: str | None = None) -> dict:
        """Compara OFFLINE la versión con su línea base. Solo registra la evaluación: no promueve ni despliega nada."""
        actor.exigir("registrar_experiencia", empresa_id, None)
        metrica, conjunto = _texto(metrica, "la métrica", 1, 120), _texto(conjunto, "el conjunto de datos de la evaluación", 3, 300)
        base, nuevo = _numero(valor_linea_base, "el valor de la línea base"), _numero(valor_version, "el valor de la versión")
        if not isinstance(mayor_es_mejor, bool):
            raise TransicionInvalida("mayor_es_mejor debe ser verdadero o falso")

        def operacion() -> dict:
            v, b = self._version(empresa_id, version_id), self._version(empresa_id, linea_base_id)
            if v["id"] == b["id"] or v["nombre"] != b["nombre"]:
                raise TransicionInvalida("la línea base debe ser otra versión del mismo modelo o regla")
            supera = nuevo > base if mayor_es_mejor else nuevo < base
            evaluacion_id = lotes.nuevo_id("EVM")
            self.c.execute("INSERT INTO evaluaciones_modelo (empresa_id, id, version_id, linea_base_id, metrica, mayor_es_mejor, conjunto, "
                           "valor_linea_base, valor_version, supera, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                           (empresa_id, evaluacion_id, version_id, linea_base_id, metrica, mayor_es_mejor, conjunto, base, nuevo, supera,
                            actor.usuario_id))
            self._auditar(actor, empresa_id, None, "evaluar_version_modelo", "version_modelo", version_id,
                          datos={"evaluacion": evaluacion_id, "linea_base": linea_base_id, "metrica": metrica, "supera": supera})
            return {"evaluacion_id": evaluacion_id, "version_id": version_id, "linea_base_id": linea_base_id, "metrica": metrica,
                    "valor_linea_base": str(base), "valor_version": str(nuevo), "supera": supera, "offline": True,
                    "despliegue_automatico": False, "requiere_aprobacion": True}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "evaluar_version_modelo",
                                  {"version": version_id, "base": linea_base_id, "metrica": metrica, "a": str(base), "b": str(nuevo)}, operacion)

    def promover(self, actor: Actor, empresa_id: str, version_id: str, evaluacion_id: str, decision: str, motivo: str, *,
                 clave: str | None = None) -> dict:
        """Aprobación humana explícita. Solo se aprueba una versión que superó a su línea base en esa evaluación."""
        actor.exigir("aprobar_version_modelo", empresa_id, None)
        if decision not in ("aprobada", "rechazada"):
            raise TransicionInvalida("la decisión debe ser aprobada o rechazada")
        motivo = _texto(motivo, "el motivo", 10, 300)

        def operacion() -> dict:
            self._version(empresa_id, version_id)
            e = self.c.execute("SELECT supera FROM evaluaciones_modelo WHERE empresa_id = %s AND id = %s AND version_id = %s",
                               (empresa_id, evaluacion_id, version_id)).fetchone()
            if e is None:
                raise NoEncontrado("recurso no encontrado")
            if decision == "aprobada":
                if not e[0]:
                    raise TransicionInvalida("la versión no supera a su línea base en esa evaluación: no se puede aprobar")
                if self.c.execute("SELECT 1 FROM promociones_modelo WHERE empresa_id = %s AND version_id = %s AND decision = 'aprobada'",
                                  (empresa_id, version_id)).fetchone():
                    raise TransicionInvalida("esa versión ya fue aprobada")
            promocion_id = lotes.nuevo_id("PMO")
            self.c.execute("INSERT INTO promociones_modelo (empresa_id, id, version_id, evaluacion_id, decision, motivo, actor) "
                           "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                           (empresa_id, promocion_id, version_id, evaluacion_id, decision, motivo, actor.usuario_id))
            self._auditar(actor, empresa_id, None, "aprobar_version_modelo" if decision == "aprobada" else "rechazar_version_modelo", "version_modelo",
                          version_id, motivo, datos={"promocion": promocion_id, "evaluacion": evaluacion_id, "decision": decision})
            return {"promocion_id": promocion_id, "version_id": version_id, "decision": decision, "en_uso": decision == "aprobada"}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "promover_version_modelo",
                                  {"version": version_id, "evaluacion": evaluacion_id, "decision": decision}, operacion)

    def modelo(self, actor: Actor, empresa_id: str, nombre: str) -> dict:
        """Versiones de un modelo o regla con su última evaluación y su decisión; `en_uso` es la última aprobada."""
        actor.exigir("ver_experiencias", empresa_id, None)
        filas = self.c.execute(
            "SELECT v.id, v.version, v.descripcion, v.usa_datos_externos, v.creado_en, "
            "(SELECT row_to_json(x) FROM (SELECT ev.id AS evaluacion_id, ev.metrica, ev.valor_linea_base::text AS valor_linea_base, "
            "  ev.valor_version::text AS valor_version, ev.supera, ev.linea_base_id FROM evaluaciones_modelo ev "
            "  WHERE ev.empresa_id = v.empresa_id AND ev.version_id = v.id ORDER BY ev.creado_en DESC, ev.id DESC LIMIT 1) x), "
            "(SELECT p.decision FROM promociones_modelo p WHERE p.empresa_id = v.empresa_id AND p.version_id = v.id "
            "  ORDER BY p.creado_en DESC, p.id DESC LIMIT 1), "
            "(SELECT max(p.creado_en) FROM promociones_modelo p WHERE p.empresa_id = v.empresa_id AND p.version_id = v.id "
            "  AND p.decision = 'aprobada') "
            "FROM versiones_modelo v WHERE v.empresa_id = %s AND v.nombre = %s ORDER BY v.creado_en, v.id", (empresa_id, nombre)).fetchall()
        if not filas:
            raise NoEncontrado("recurso no encontrado")
        versiones = [{"version_id": f[0], "version": f[1], "descripcion": f[2], "usa_datos_externos": f[3], "creada_en": f[4].isoformat(),
                      "ultima_evaluacion": f[5], "decision": f[6], "aprobada_en": f[7].isoformat() if f[7] else None} for f in filas]
        aprobadas = [v for v in versiones if v["aprobada_en"]]
        en_uso = max(aprobadas, key=lambda v: v["aprobada_en"])["version_id"] if aprobadas else None
        for v in versiones:
            v["en_uso"] = v["version_id"] == en_uso
        return {"nombre": nombre, "versiones": versiones, "en_uso": en_uso}
