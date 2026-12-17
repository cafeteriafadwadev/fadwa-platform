"""Encargos de compra versionados (RF-076, D-07, D-08, CP-C01.03, ADR-0021).

Gerencia (2026-12-02): la solicitud y la orden se generan en la plataforma. Lo que compra Enrique (encargado de compras)
llega a su perfil; lo de compra directa va al proveedor. Desde la cafetería, con permiso, se puede cambiar la cantidad
y el proveedor de cada línea. Esos cambios quedan versionados, se comunican al destinatario y no piden aprobación
adicional fuera de la cafetería. Cualquier otro cambio (agregar o quitar insumos, precios) sigue el flujo vigente.

Las líneas autorizadas no se editan: cada cambio crea la versión siguiente del encargo, que reemplaza a la anterior, y
deja una revisión (quién, cuándo, por qué y qué cambió). Una línea que cambia de proveedor pasa a la versión siguiente del
encargo de ese proveedor dentro de la misma autorización, o a uno nuevo. El envío al proveedor por correo espera el correo
de compras (D-11): mientras tanto queda en la bandeja de salida como pendiente de envío.
"""
from __future__ import annotations

from decimal import Decimal

from psycopg.types.json import Json

from ..core.permisos import Actor, NoEncontrado
from . import lotes
from .abastecimiento import Abastecimiento, _dec, vigente
from .operacion import ConflictoVersion, TransicionInvalida

_id = lotes.nuevo_id
COMPRAS = None  # destino «encargado de compras» (Enrique); un proveedor es su id
MIN_MOTIVO = 5


def _cifra(d: Decimal) -> str:
    return format(d.normalize(), "f") if d == d.to_integral() else str(d.normalize())


class Encargos(Abastecimiento):
    # ------------------------------------------------------------------ lectura
    def _lineas(self, empresa_id: str, tipo: str, doc_id: str) -> list[dict]:
        tabla, columna = ("orden_lineas", "orden_id") if tipo == "orden" else ("solicitud_lineas", "solicitud_id")
        precio = "x.precio_unitario_clp" if tipo == "orden" else "NULL"
        filas = self.c.execute(
            f"SELECT x.insumo_id, i.nombre, i.unidad, x.cantidad, x.cantidad_sugerida, {precio} FROM {tabla} x "
            f"JOIN insumos i ON i.empresa_id = x.empresa_id AND i.id = x.insumo_id WHERE x.empresa_id = %s AND x.{columna} = %s "
            "ORDER BY x.linea", (empresa_id, doc_id)).fetchall()
        return [{"insumo_id": i, "insumo": n, "unidad": u, "cantidad": q, "cantidad_sugerida": s, "precio_unitario_clp": p}
                for i, n, u, q, s, p in filas]

    def _documento(self, empresa_id: str, tipo: str, doc_id: str, *, bloquear: bool) -> dict:
        cerrojo = " FOR UPDATE" if bloquear else ""
        if tipo == "orden":
            fila = self.c.execute(
                "SELECT o.sucursal_id, o.version, COALESCE(o.autorizacion_id, o.id), o.proveedor_id, o.origen, "
                f"o.canal = 'directo' AND o.estado = 'aprobada' AND {vigente('orden', 'o')} "
                "AND NOT EXISTS (SELECT 1 FROM recepciones r WHERE r.empresa_id = o.empresa_id AND r.orden_id = o.id) "
                f"FROM ordenes_compra o WHERE o.empresa_id = %s AND o.id = %s{cerrojo}", (empresa_id, doc_id)).fetchone()
        elif tipo == "pedido":
            fila = self.c.execute(
                "SELECT s.sucursal_id, s.version, COALESCE(s.autorizacion_id, s.id), NULL, s.origen, "
                f"s.estado = 'autorizada' AND {vigente('pedido', 's')} "
                "AND NOT EXISTS (SELECT 1 FROM pedidos_compras_recibidos pr WHERE pr.empresa_id = s.empresa_id AND pr.solicitud_id = s.id) "
                f"FROM solicitudes_compra s WHERE s.empresa_id = %s AND s.id = %s{cerrojo}", (empresa_id, doc_id)).fetchone()
        else:
            raise NoEncontrado("recurso no encontrado")
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        s, v, grupo, proveedor, origen, editable = fila
        return {"tipo": tipo, "id": doc_id, "sucursal_id": s, "version": v, "autorizacion_id": grupo, "destino": proveedor,
                "origen": origen, "editable": bool(editable)}

    def encargos(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Encargos vigentes del local que todavía no llegan: órdenes directas aprobadas y pedidos al encargado de compras,
        con su versión, sus líneas y lo que se les cambió."""
        actor.exigir("ver_compras", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT 'orden', o.id, o.creado_en, o.version, COALESCE(o.autorizacion_id, o.id), o.proveedor_id, p.razon_social, "
            "p.canal_pedido, p.sitio_pedido, p.whatsapp_pedido FROM ordenes_compra o JOIN proveedores p ON p.empresa_id = o.empresa_id AND p.id = o.proveedor_id "
            "WHERE o.empresa_id = %s AND o.sucursal_id = %s AND o.canal = 'directo' AND o.estado = 'aprobada' "
            f"AND {vigente('orden', 'o')} AND NOT EXISTS (SELECT 1 FROM recepciones r WHERE r.empresa_id = o.empresa_id AND r.orden_id = o.id) "
            "UNION ALL "
            "SELECT 'pedido', s.id, s.creado_en, s.version, COALESCE(s.autorizacion_id, s.id), NULL, NULL, NULL, NULL, NULL "
            "FROM solicitudes_compra s "
            f"WHERE s.empresa_id = %s AND s.sucursal_id = %s AND s.estado = 'autorizada' AND {vigente('pedido', 's')} "
            "AND NOT EXISTS (SELECT 1 FROM pedidos_compras_recibidos pr WHERE pr.empresa_id = s.empresa_id AND pr.solicitud_id = s.id) "
            "ORDER BY 3 DESC LIMIT 100", (empresa_id, sucursal_id, empresa_id, sucursal_id)).fetchall()
        grupos = {f[4] for f in filas}
        historial = self._revisiones(empresa_id, list(grupos))
        return [{"tipo": t, "id": i, "creado_en": c, "version": v, "autorizacion_id": g, "proveedor_id": pid,
                 "destino": prov or "Encargado de compras", "lineas": self._lineas(empresa_id, t, i),
                 "pedido_por": {"canal": cp, "sitio": sp, "whatsapp": w} if cp else None,
                 "revisiones": [r for r in historial.get(g, []) if i in (r["nuevo_id"], r["anterior_id"])]}
                for t, i, c, v, g, pid, prov, cp, sp, w in filas]

    def _revisiones(self, empresa_id: str, grupos: list[str]) -> dict:
        if not grupos:
            return {}
        filas = self.c.execute(
            "SELECT r.autorizacion_id, r.revision, r.tipo, r.anterior_id, r.nuevo_id, r.version, r.motivo, r.cambios, "
            "COALESCE(u.nombre, r.actor), r.creado_en FROM encargo_revisiones r LEFT JOIN usuarios u ON u.id = r.actor "
            "WHERE r.empresa_id = %s AND r.autorizacion_id = ANY(%s) ORDER BY r.creado_en DESC, r.id",
            (empresa_id, grupos)).fetchall()
        salida: dict = {}
        for g, rev, t, a, n, v, m, cambios, u, c in filas:
            salida.setdefault(g, []).append({"revision": rev, "tipo": t, "anterior_id": a, "nuevo_id": n, "version": v,
                                             "motivo": m, "cambios": cambios, "por": u, "en": c})
        return salida

    # ------------------------------------------------------------------ revisión
    def _vigente_de(self, empresa_id: str, sucursal_id: str, grupo: str, destino) -> dict | None:
        """Encargo vigente y aún sin recibir de la misma autorización para ese destino (proveedor o compras)."""
        if destino is COMPRAS:
            fila = self.c.execute(
                "SELECT s.id FROM solicitudes_compra s WHERE s.empresa_id = %s AND s.sucursal_id = %s "
                f"AND COALESCE(s.autorizacion_id, s.id) = %s AND s.estado = 'autorizada' AND {vigente('pedido', 's')} "
                "AND NOT EXISTS (SELECT 1 FROM pedidos_compras_recibidos pr WHERE pr.empresa_id = s.empresa_id AND pr.solicitud_id = s.id) "
                "ORDER BY s.creado_en DESC LIMIT 1 FOR UPDATE", (empresa_id, sucursal_id, grupo)).fetchone()
            tipo = "pedido"
        else:
            fila = self.c.execute(
                "SELECT o.id FROM ordenes_compra o WHERE o.empresa_id = %s AND o.sucursal_id = %s "
                "AND COALESCE(o.autorizacion_id, o.id) = %s AND o.canal = 'directo' AND o.estado = 'aprobada' AND o.proveedor_id = %s "
                f"AND {vigente('orden', 'o')} AND NOT EXISTS (SELECT 1 FROM recepciones r WHERE r.empresa_id = o.empresa_id AND r.orden_id = o.id) "
                "ORDER BY o.creado_en DESC LIMIT 1 FOR UPDATE", (empresa_id, sucursal_id, grupo, destino)).fetchone()
            tipo = "orden"
        return None if fila is None else self._documento(empresa_id, tipo, fila[0], bloquear=False)

    def _nuevo_encargo(self, actor, empresa_id, sucursal_id, destino, lineas, *, grupo, version, origen) -> tuple[str, str]:
        if destino is COMPRAS:
            return "pedido", self._insertar_solicitud(actor, empresa_id, sucursal_id, "reposición sugerida", lineas, origen=origen,
                                                      autorizada=True, autorizacion_id=grupo, version=version)
        orden_id = self._insertar_orden(actor, empresa_id, sucursal_id, destino, lineas, canal="directo", origen=origen,
                                        autorizacion_id=grupo, version=version)
        self.c.execute("UPDATE ordenes_compra SET estado = 'aprobada', aprobado_por = %s WHERE empresa_id = %s AND id = %s",
                       (actor.usuario_id, empresa_id, orden_id))
        return "orden", orden_id

    def _reemplazar(self, actor, empresa_id, doc: dict, nuevas: list[dict] | None, *, revision, motivo, cambios) -> dict:
        """Cierra la versión `doc` y, si quedan líneas, crea la siguiente. Devuelve el encargo resultante (o None)."""
        nuevo = None
        version = doc["version"] + 1
        if nuevas:
            tipo, nuevo = self._nuevo_encargo(actor, empresa_id, doc["sucursal_id"], doc["destino"], nuevas,
                                              grupo=doc["autorizacion_id"], version=version, origen=doc["origen"])
        if doc["tipo"] == "orden":
            texto = f"reemplazada por la versión {version}" if nuevo else "sus líneas pasaron a otro encargo"
            self.c.execute("UPDATE ordenes_compra SET estado = 'cancelada', motivo_cancelacion = %s WHERE empresa_id = %s AND id = %s",
                           (f"{texto}: {motivo}", empresa_id, doc["id"]))
        self._revision(actor, empresa_id, doc["sucursal_id"], doc["autorizacion_id"], revision, doc["tipo"], doc["id"], nuevo,
                       version, motivo, cambios)
        return {"tipo": doc["tipo"], "id": nuevo, "version": version, "destino": doc["destino"], "reemplaza_a": doc["id"]}

    def _revision(self, actor, empresa_id, sucursal_id, grupo, revision, tipo, anterior, nuevo, version, motivo, cambios):
        self.c.execute(
            "INSERT INTO encargo_revisiones (empresa_id, id, sucursal_id, autorizacion_id, revision, tipo, anterior_id, nuevo_id, "
            "version, motivo, cambios, actor) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, _id("REV"), sucursal_id, grupo, revision, tipo, anterior, nuevo, version, motivo,
             Json(cambios), actor.usuario_id))

    def revisar(self, actor: Actor, empresa_id: str, tipo: str, doc_id: str, lineas: list[dict], motivo: str, *,
                version_esperada: int, clave: str | None = None) -> dict:
        """Cambia cantidad y proveedor de las líneas de un encargo autorizado. `lineas`: todas las del encargo, cada una
        con su cantidad nueva y su destino (`proveedor_id`, o vacío para el encargado de compras)."""
        motivo = (motivo or "").strip()
        with self.c.transaction():
            doc = self._documento(empresa_id, tipo, doc_id, bloquear=True)
            actor.exigir("revisar_encargo", empresa_id, doc["sucursal_id"])
            if len(motivo) < MIN_MOTIVO:
                raise TransicionInvalida(f"explica el cambio (mínimo {MIN_MOTIVO} caracteres)")

            def operacion():
                if not doc["editable"]:
                    raise TransicionInvalida("este encargo ya no se puede cambiar: fue reemplazado o ya empezó a llegar")
                if doc["version"] != version_esperada:
                    raise ConflictoVersion(f"el encargo ya va en la versión {doc['version']}: recarga antes de cambiarlo")
                actuales = {l["insumo_id"]: l for l in self._lineas(empresa_id, tipo, doc_id)}
                pedidas = [l.get("insumo_id") for l in lineas]
                if len(set(pedidas)) != len(pedidas) or set(pedidas) != set(actuales):
                    raise TransicionInvalida("solo se cambian cantidad y proveedor de las líneas del encargo; "
                                             "agregar o quitar insumos sigue el flujo de aprobación")
                proveedores = {p for p in (l.get("proveedor_id") for l in lineas) if p}
                if proveedores:
                    conocidos = {r[0] for r in self.c.execute(
                        "SELECT id FROM proveedores WHERE empresa_id = %s AND id = ANY(%s)", (empresa_id, list(proveedores))).fetchall()}
                    if proveedores - conocidos:
                        raise NoEncontrado("recurso no encontrado")
                quedan, salen, cambios = [], {}, []
                for l in lineas:
                    antes = actuales[l["insumo_id"]]
                    cantidad = _dec(l.get("cantidad"), "cantidad")
                    if cantidad <= 0:
                        raise TransicionInvalida("cantidad: debe ser mayor que cero (quitar un insumo sigue el flujo de aprobación)")
                    destino = l.get("proveedor_id") or COMPRAS
                    nueva = {"insumo_id": antes["insumo_id"], "cantidad": cantidad, "cantidad_sugerida": antes["cantidad_sugerida"],
                             "precio_unitario_clp": antes["precio_unitario_clp"] if destino == doc["destino"] else None}
                    cambio = {"insumo_id": antes["insumo_id"], "insumo": antes["insumo"], "unidad": antes["unidad"]}
                    if cantidad != antes["cantidad"]:
                        cambio["cantidad"] = [_cifra(antes["cantidad"]), _cifra(cantidad)]
                    if destino != doc["destino"]:
                        cambio["destino"] = [self._nombre_destino(empresa_id, doc["destino"]), self._nombre_destino(empresa_id, destino)]
                    if len(cambio) > 3:
                        cambios.append(cambio)
                    (quedan if destino == doc["destino"] else salen.setdefault(destino, [])).append(nueva)
                if not cambios:
                    raise TransicionInvalida("no hay cambios: cambia una cantidad o un proveedor")
                revision = _id("RVS")
                resultado = [self._reemplazar(actor, empresa_id, doc, quedan, revision=revision, motivo=motivo, cambios=cambios)]
                for destino, ls in salen.items():
                    llegan = [c for c in cambios if "destino" in c and c["insumo_id"] in {x["insumo_id"] for x in ls}]
                    otro = self._vigente_de(empresa_id, doc["sucursal_id"], doc["autorizacion_id"], destino)
                    if otro is None:
                        tipo_nuevo, nuevo = self._nuevo_encargo(actor, empresa_id, doc["sucursal_id"], destino, ls,
                                                                grupo=doc["autorizacion_id"], version=1, origen=doc["origen"])
                        self._revision(actor, empresa_id, doc["sucursal_id"], doc["autorizacion_id"], revision, tipo_nuevo, None,
                                       nuevo, 1, motivo, llegan)
                        resultado.append({"tipo": tipo_nuevo, "id": nuevo, "version": 1, "destino": destino, "reemplaza_a": None})
                        continue
                    previas = self._lineas(empresa_id, otro["tipo"], otro["id"])
                    repetidos = {x["insumo_id"] for x in previas} & {x["insumo_id"] for x in ls}
                    if repetidos:
                        raise TransicionInvalida("ese proveedor ya tiene ese insumo en esta autorización: cambia la cantidad allí")
                    resultado.append(self._reemplazar(actor, empresa_id, otro, previas + ls, revision=revision, motivo=motivo,
                                                      cambios=llegan))
                self._avisar(actor, empresa_id, doc["sucursal_id"], resultado, motivo, cambios)
                self._auditar(actor, empresa_id, doc["sucursal_id"], "revisar_encargo", tipo, doc_id, motivo,
                              datos={"revision": revision, "cambios": cambios,
                                     "encargos": [{k: r[k] for k in ("tipo", "id", "version", "reemplaza_a")} for r in resultado]})
                return {"revision": revision, "encargos": resultado, "cambios": cambios}

            return self._ejecutar(empresa_id, clave, "revisar_encargo",
                                  {"tipo": tipo, "id": doc_id, "lineas": lineas, "motivo": motivo, "version": version_esperada},
                                  operacion)

    def _nombre_destino(self, empresa_id: str, destino) -> str:
        if destino is COMPRAS:
            return "Encargado de compras"
        fila = self.c.execute("SELECT razon_social FROM proveedores WHERE empresa_id = %s AND id = %s", (empresa_id, destino)).fetchone()
        return fila[0] if fila else destino

    def _avisar(self, actor, empresa_id, sucursal_id, resultado, motivo, cambios):
        """Cada destinatario recibe la versión nueva: Enrique en su perfil (aviso al teléfono), el proveedor por la bandeja
        de salida (el correo espera a D-11) y contabilidad, que sigue los pedidos desde la autorización."""
        resumen = "; ".join(
            f"{c['insumo']}: " + ", ".join(
                ([f"{c['cantidad'][0]} → {c['cantidad'][1]}"] if "cantidad" in c else [])
                + ([f"{c['destino'][0]} → {c['destino'][1]}"] if "destino" in c else []))
            for c in cambios)
        if any(r["tipo"] == "pedido" for r in resultado):
            lotes.notificar(self.c, empresa_id, sucursal_id, ["compras"], "encargo_revisado", "Pedido de compras cambiado",
                            f"{sucursal_id}: {resumen}. Motivo: {motivo}")
        for r in resultado:
            if r["tipo"] == "orden" and r["id"]:
                self._evento(empresa_id, "orden_revisada", r["id"], sucursal_id,
                             {"proveedor": r["destino"], "version": r["version"], "reemplaza_a": r["reemplaza_a"],
                              "motivo": motivo, "informar_a": ["proveedor", "contabilidad"],
                              "envio_proveedor": "pendiente: correo de compras por definir (D-11)"})
        lotes.notificar(self.c, empresa_id, sucursal_id, ["finanzas"], "encargo_revisado", "Encargo de compra cambiado",
                        f"{sucursal_id}: {resumen}. Motivo: {motivo}")
