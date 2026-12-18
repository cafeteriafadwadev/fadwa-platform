"""Operación de Cafetería Fadwa: cuentas, comandas, pagos e inventario (Diseño de Arquitectura y Datos, cap. 4 y 5).

Módulo propio de cafetería: no lo usa el hotel. Usa los servicios comunes de `servicio/core`
(permisos por ámbito, outbox, auditoría) y la idempotencia de Herencia.

Cada comando corre en una transacción PostgreSQL: valida ámbito y permiso,
bloquea la cuenta (SELECT ... FOR UPDATE), cambia estado, escribe kardex,
outbox y auditoría, y confirma todo junto. Con clave de idempotencia, la misma
clave y el mismo contenido devuelven el resultado original; otro contenido da
ConflictoIdempotencia (servicio/idempotencia.py, reutilizado de Herencia).

Tres disparadores excluyentes de salida definitiva (RF-020):
- ordinaria: el pago confirmado que cubre el saldo;
- virtual: la confirmación de entrega de cada unidad;
- crédito: la guía emitida que documenta el consumo (SIMULADA hasta VT-02).
La restricción `salida_unica_por_unidad` garantiza una sola salida por unidad (RF-021).

La conexión debe abrirse con autocommit=True: cada comando abre su propia transacción.
"""
from __future__ import annotations

import json
import uuid
from decimal import Decimal

from .. import idempotencia
from ..core.permisos import Actor, Denegado, NoEncontrado
from . import asientos_caja, lotes, sin_conexion

MEDIOS = ("efectivo", "tarjeta", "transferencia")


class TransicionInvalida(RuntimeError):
    """El estado actual no admite la operación."""


class ConflictoVersion(RuntimeError):
    """La versión esperada no coincide con la vigente."""


def _id(prefijo: str) -> str:
    return f"{prefijo}-{uuid.uuid4().hex}"


class Nucleo:
    def __init__(self, conexion):
        if not conexion.autocommit:
            raise ValueError("el núcleo exige una conexión con autocommit=True")
        self.c = conexion

    # ------------------------------------------------------------------ utilidades
    def _ejecutar(self, empresa_id: str, clave: str | None, comando: str, cuerpo: dict, operacion):
        if clave is None:
            return operacion()
        _, respuesta = idempotencia.ejecutar(
            self.c, empresa_id, clave, {"comando": comando, **cuerpo}, lambda: (200, operacion())
        )
        return respuesta if isinstance(respuesta, dict) else json.loads(respuesta)

    def _auditar(self, actor: Actor, empresa_id, sucursal_id, accion, entidad, entidad_id, motivo="", datos=None):
        self.c.execute(
            "INSERT INTO auditoria_operaciones (empresa_id, sucursal_id, actor, accion, entidad, entidad_id, motivo, datos) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (empresa_id, sucursal_id, actor.usuario_id, accion, entidad, entidad_id, motivo,
             json.dumps(sin_conexion.anotar(datos), ensure_ascii=False, default=str)),
        )

    def _evento(self, empresa_id, tipo, agregado_id, correlacion, carga):
        self.c.execute(
            "INSERT INTO outbox_eventos (empresa_id, tipo, agregado_id, correlacion, carga) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (empresa_id, tipo, agregado_id) DO NOTHING",
            (empresa_id, tipo, agregado_id, correlacion, json.dumps(carga, ensure_ascii=False, default=str)),
        )

    def _cuenta(self, actor: Actor, empresa_id: str, cuenta_id: str, accion: str, bloquear: bool = True) -> dict:
        fila = self.c.execute(
            "SELECT id, sucursal_id, modalidad, estado, total_clp, pagado_clp, version, cliente_id "
            "FROM cuentas WHERE empresa_id = %s AND id = %s" + (" FOR UPDATE" if bloquear else ""),
            (empresa_id, cuenta_id),
        ).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        cuenta = dict(zip(("id", "sucursal_id", "modalidad", "estado", "total_clp", "pagado_clp", "version", "cliente_id"), fila))
        actor.exigir(accion, empresa_id, cuenta["sucursal_id"])
        return cuenta

    def _unidad_y_cuenta(self, actor: Actor, empresa_id: str, unidad_id: str, accion: str) -> tuple[dict, dict]:
        """Bloquea en orden cuenta -> unidad (mismo orden que el cobro) para evitar interbloqueos."""
        fila = self.c.execute("SELECT cuenta_id, sucursal_id FROM unidades_consumo WHERE empresa_id = %s AND id = %s",
                              (empresa_id, unidad_id)).fetchone()
        if fila is None:
            raise NoEncontrado("recurso no encontrado")
        actor.exigir(accion, empresa_id, fila[1])
        cuenta = self._cuenta(actor, empresa_id, fila[0], accion)
        fila = self.c.execute(
            "SELECT id, sucursal_id, cuenta_id, linea_id, estacion, estado FROM unidades_consumo "
            "WHERE empresa_id = %s AND id = %s FOR NO KEY UPDATE",
            (empresa_id, unidad_id),
        ).fetchone()
        return dict(zip(("id", "sucursal_id", "cuenta_id", "linea_id", "estacion", "estado"), fila)), cuenta

    def _descontar_precio(self, empresa_id, cuenta, linea_id) -> None:
        precio = self.c.execute("SELECT precio_unitario_clp FROM lineas_cuenta WHERE empresa_id = %s AND id = %s",
                                (empresa_id, linea_id)).fetchone()[0]
        if cuenta["pagado_clp"] > cuenta["total_clp"] - precio:
            raise TransicionInvalida("el descuento deja lo pagado sobre el total: requiere reverso de pago autorizado")
        self._tocar_cuenta(empresa_id, cuenta["id"], total_delta=-precio)

    def _tocar_cuenta(self, empresa_id, cuenta_id, total_delta=0, pagado_delta=0, estado=None):
        self.c.execute(
            "UPDATE cuentas SET total_clp = total_clp + %s, pagado_clp = pagado_clp + %s, version = version + 1, "
            "estado = COALESCE(%s, estado), liquidada_en = CASE WHEN %s = 'liquidada' THEN now() ELSE liquidada_en END "
            "WHERE empresa_id = %s AND id = %s",
            (total_delta, pagado_delta, estado, estado, empresa_id, cuenta_id),
        )

    def _registrar_salida(self, actor: Actor, empresa_id, sucursal_id, unidad_id, causa, referencia) -> bool:
        """Salida definitiva de una unidad con todas sus líneas de receta. False si ya existía."""
        salida_id = _id("SAL")
        fila = self.c.execute(
            "INSERT INTO salidas_inventario (empresa_id, sucursal_id, id, unidad_id, causa, referencia, actor) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT ON CONSTRAINT salida_unica_por_unidad DO NOTHING RETURNING id",
            (empresa_id, sucursal_id, salida_id, unidad_id, causa, referencia, actor.usuario_id),
        ).fetchone()
        if fila is None:
            return False
        # Receta congelada: la de la versión del producto aplicada en la línea. Consumo por lote (FEFO),
        # insumos en orden fijo para que dos salidas simultáneas bloqueen lotes en el mismo orden.
        receta = self.c.execute(
            "SELECT r.insumo_id, r.cantidad FROM unidades_consumo u "
            "JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "JOIN receta_lineas r ON r.empresa_id = l.empresa_id AND r.producto_id = l.producto_id AND r.version = l.producto_version "
            "WHERE u.empresa_id = %s AND u.id = %s ORDER BY r.insumo_id",
            (empresa_id, unidad_id),
        ).fetchall()
        for insumo_id, cantidad in receta:
            lotes.consumir(self.c, empresa_id, sucursal_id, insumo_id, cantidad, causa, actor.usuario_id, salida_id=salida_id)
        return True

    # ------------------------------------------------------------------ catálogo (RF-010)
    def publicar_producto(self, actor: Actor, empresa_id: str, producto_id: str, nombre: str, precio_clp: int,
                          estacion: str, receta: dict[str, Decimal | str | int], sucursales: list[str]) -> dict:
        """Crea una versión inmutable con precio, estación y receta, y la deja vigente en las sucursales."""
        actor.exigir("publicar_producto", empresa_id, None)
        with self.c.transaction():
            self.c.execute(
                "INSERT INTO productos_venta (empresa_id, id, nombre) VALUES (%s, %s, %s) "
                "ON CONFLICT (empresa_id, id) DO UPDATE SET nombre = EXCLUDED.nombre",
                (empresa_id, producto_id, nombre),
            )
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", (empresa_id, producto_id))
            version = self.c.execute(
                "SELECT COALESCE(max(version), 0) + 1 FROM producto_versiones WHERE empresa_id = %s AND producto_id = %s",
                (empresa_id, producto_id),
            ).fetchone()[0]
            self.c.execute(
                "INSERT INTO producto_versiones (empresa_id, producto_id, version, precio_clp, estacion, creado_por) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (empresa_id, producto_id, version, precio_clp, estacion, actor.usuario_id),
            )
            for insumo_id, cantidad in receta.items():
                self.c.execute(
                    "INSERT INTO receta_lineas (empresa_id, producto_id, version, insumo_id, cantidad) VALUES (%s, %s, %s, %s, %s)",
                    (empresa_id, producto_id, version, insumo_id, Decimal(str(cantidad))),
                )
            for sucursal_id in sucursales:
                self.c.execute(
                    "INSERT INTO carta_sucursal (empresa_id, sucursal_id, producto_id, version) VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT (empresa_id, sucursal_id, producto_id) DO UPDATE SET version = EXCLUDED.version",
                    (empresa_id, sucursal_id, producto_id, version),
                )
            self._auditar(actor, empresa_id, None, "publicar_producto", "producto", producto_id,
                          datos={"version": version, "precio_clp": precio_clp, "receta": receta})
        return {"producto_id": producto_id, "version": version}

    def cambiar_precio(self, actor: Actor, empresa_id: str, sucursal_id: str, producto_id: str, precio_clp: int,
                       motivo: str = "", *, clave: str | None = None) -> dict:
        """Nueva versión del producto con otro precio SOLO en esta sucursal; conserva estación y receta.

        Caja y cocina la usan al instante; el público no la ve hasta publicar la carta (RF-010). Las cuentas abiertas
        conservan la versión con que se pidieron. Mismo precio: no crea versión.
        """
        actor.exigir("publicar_producto", empresa_id, sucursal_id)
        if isinstance(precio_clp, bool) or not isinstance(precio_clp, int) or precio_clp <= 0:
            raise TransicionInvalida("el precio debe ser un entero en pesos mayor que cero")

        def operacion():
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", (empresa_id, producto_id))
            actual = self.c.execute(
                "SELECT c.version, v.precio_clp, v.estacion FROM carta_sucursal c "
                "JOIN producto_versiones v ON v.empresa_id = c.empresa_id AND v.producto_id = c.producto_id AND v.version = c.version "
                "WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.producto_id = %s FOR UPDATE OF c",
                (empresa_id, sucursal_id, producto_id),
            ).fetchone()
            if actual is None:
                raise NoEncontrado("recurso no encontrado")
            version_actual, precio_actual, estacion = actual
            if precio_actual == precio_clp:
                return {"producto_id": producto_id, "version": version_actual, "precio_clp": precio_clp, "cambio": False}
            version = self.c.execute(
                "SELECT max(version) + 1 FROM producto_versiones WHERE empresa_id = %s AND producto_id = %s",
                (empresa_id, producto_id),
            ).fetchone()[0]
            self.c.execute(
                "INSERT INTO producto_versiones (empresa_id, producto_id, version, precio_clp, estacion, creado_por) "
                "VALUES (%s, %s, %s, %s, %s, %s)", (empresa_id, producto_id, version, precio_clp, estacion, actor.usuario_id),
            )
            self.c.execute(
                "INSERT INTO receta_lineas (empresa_id, producto_id, version, insumo_id, cantidad) "
                "SELECT empresa_id, producto_id, %s, insumo_id, cantidad FROM receta_lineas "
                "WHERE empresa_id = %s AND producto_id = %s AND version = %s",
                (version, empresa_id, producto_id, version_actual),
            )
            self.c.execute(
                "UPDATE carta_sucursal SET version = %s WHERE empresa_id = %s AND sucursal_id = %s AND producto_id = %s",
                (version, empresa_id, sucursal_id, producto_id),
            )
            self._auditar(actor, empresa_id, sucursal_id, "cambiar_precio", "producto", producto_id, motivo=motivo,
                          datos={"version": version, "precio_anterior_clp": precio_actual, "precio_clp": precio_clp})
            return {"producto_id": producto_id, "version": version, "precio_clp": precio_clp, "cambio": True}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "cambiar_precio",
                                  {"sucursal": sucursal_id, "producto": producto_id, "precio": precio_clp, "motivo": motivo}, operacion)

    def estado_carta_publica(self, actor: Actor, empresa_id: str, sucursal_id: str) -> dict:
        """Última revisión pública y qué productos de la carta operativa difieren de ella (precio o altas/bajas)."""
        actor.exigir("ver", empresa_id, sucursal_id)
        if self.c.execute("SELECT 1 FROM sucursales WHERE empresa_id = %s AND id = %s", (empresa_id, sucursal_id)).fetchone() is None:
            raise NoEncontrado("recurso no encontrado")
        rev = self.c.execute(
            "SELECT revision, publicada_por, publicada_en, motivo FROM catalogo_revisiones "
            "WHERE empresa_id = %s AND sucursal_id = %s ORDER BY revision DESC LIMIT 1", (empresa_id, sucursal_id),
        ).fetchone()
        publicados = {}
        if rev:
            publicados = {p: (v, pr) for p, v, pr in self.c.execute(
                "SELECT i.producto_id, i.version, v.precio_clp FROM catalogo_revision_items i "
                "JOIN producto_versiones v ON v.empresa_id = i.empresa_id AND v.producto_id = i.producto_id AND v.version = i.version "
                "WHERE i.empresa_id = %s AND i.sucursal_id = %s AND i.revision = %s", (empresa_id, sucursal_id, rev[0]))}
        productos = []
        for f in self.carta(actor, empresa_id, sucursal_id):
            pub = publicados.pop(f["producto_id"], None)
            productos.append({**f, "precio_publicado_clp": pub[1] if pub else None, "pendiente": pub is None or pub[0] != f["version"]})
        return {
            "sucursal_id": sucursal_id,
            "revision": ({"numero": rev[0], "publicada_por": rev[1], "publicada_en": rev[2].isoformat(), "motivo": rev[3]} if rev else None),
            "productos": productos,
            "retirados": len(publicados),  # en la revisión pública pero ya no en la carta operativa
            "pendientes": sum(p["pendiente"] for p in productos) + len(publicados),
        }

    def estado_qr_mesas(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Estado del canal QR de cada mesa. Nunca devuelve token ni PIN: solo se ven al emitir."""
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT m.id, m.nombre, q.epoca, q.activo, q.bloqueada_hasta > clock_timestamp(), q.actualizado_en FROM mesas m "
            "LEFT JOIN mesas_qr q ON q.empresa_id = m.empresa_id AND q.sucursal_id = m.sucursal_id AND q.mesa_id = m.id "
            "WHERE m.empresa_id = %s AND m.sucursal_id = %s ORDER BY m.nombre", (empresa_id, sucursal_id),
        ).fetchall()
        return [{"mesa_id": i, "nombre": nom, "emitido": ep is not None, "epoca": ep, "canal": None if ep is None else ("abierto" if act else "cerrado"),
                 "bloqueada": bool(blo), "actualizado_en": en.isoformat() if en else None} for i, nom, ep, act, blo, en in filas]

    def publicar_catalogo_publico(self, actor: Actor, empresa_id: str, sucursal_id: str, motivo: str = "",
                                  *, clave: str | None = None) -> dict:
        """Congela la carta operativa vigente de la sucursal como una revisión pública inmutable (RF-010, CP-01.03).

        Si la carta no cambió desde la última revisión devuelve esa misma revisión (sin duplicar).
        """
        actor.exigir("publicar_catalogo_publico", empresa_id, sucursal_id)
        if self.c.execute("SELECT 1 FROM sucursales WHERE empresa_id = %s AND id = %s", (empresa_id, sucursal_id)).fetchone() is None:
            raise NoEncontrado("recurso no encontrado")

        def operacion():
            self.c.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", (empresa_id, "catalogo:" + sucursal_id))
            vigente = self.c.execute(
                "SELECT producto_id, version FROM carta_sucursal WHERE empresa_id = %s AND sucursal_id = %s ORDER BY producto_id",
                (empresa_id, sucursal_id),
            ).fetchall()
            if not vigente:
                raise TransicionInvalida("la carta de la sucursal no tiene productos que publicar")
            ultima = self.c.execute(
                "SELECT COALESCE(max(revision), 0) FROM catalogo_revisiones WHERE empresa_id = %s AND sucursal_id = %s",
                (empresa_id, sucursal_id),
            ).fetchone()[0]
            if ultima:
                previa = self.c.execute(
                    "SELECT producto_id, version FROM catalogo_revision_items WHERE empresa_id = %s AND sucursal_id = %s "
                    "AND revision = %s ORDER BY producto_id", (empresa_id, sucursal_id, ultima),
                ).fetchall()
                prev_vars = self.c.execute(
                    "SELECT producto_id, variante_id, name, precio_clp, orden FROM catalogo_revision_variantes "
                    "WHERE empresa_id = %s AND sucursal_id = %s AND revision = %s "
                    "ORDER BY producto_id, orden, variante_id",
                    (empresa_id, sucursal_id, ultima),
                ).fetchall()
                vig_vars = self.c.execute(
                    "SELECT v.producto_id, v.id, v.name, v.precio_clp, v.orden FROM producto_variantes v "
                    "JOIN carta_sucursal c ON c.empresa_id = v.empresa_id AND c.producto_id = v.producto_id "
                    "WHERE c.empresa_id = %s AND c.sucursal_id = %s AND v.activo "
                    "ORDER BY v.producto_id, v.orden, v.id",
                    (empresa_id, sucursal_id),
                ).fetchall()
                if ([tuple(f) for f in previa] == [tuple(f) for f in vigente]
                        and [tuple(f) for f in prev_vars] == [tuple(f) for f in vig_vars]):
                    return {"sucursal_id": sucursal_id, "revision": ultima, "cambio": False}
            revision = ultima + 1
            self.c.execute(
                "INSERT INTO catalogo_revisiones (empresa_id, sucursal_id, revision, publicada_por, motivo) "
                "VALUES (%s, %s, %s, %s, %s)", (empresa_id, sucursal_id, revision, actor.usuario_id, motivo),
            )
            for producto_id, version in vigente:
                self.c.execute(
                    "INSERT INTO catalogo_revision_items (empresa_id, sucursal_id, revision, producto_id, version) "
                    "VALUES (%s, %s, %s, %s, %s)", (empresa_id, sucursal_id, revision, producto_id, version),
                )
                for variante_id, name, precio_clp, orden in self.c.execute(
                    "SELECT id, name, precio_clp, orden FROM producto_variantes "
                    "WHERE empresa_id = %s AND producto_id = %s AND activo ORDER BY orden, id",
                    (empresa_id, producto_id),
                ):
                    self.c.execute(
                        "INSERT INTO catalogo_revision_variantes "
                        "(empresa_id, sucursal_id, revision, producto_id, variante_id, name, precio_clp, orden) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (empresa_id, sucursal_id, revision, producto_id, variante_id, name, precio_clp, orden),
                    )
            self._auditar(actor, empresa_id, sucursal_id, "publicar_catalogo_publico", "catalogo", f"{sucursal_id}:{revision}",
                          motivo=motivo, datos={"revision": revision, "productos": len(vigente)})
            self._evento(empresa_id, "CatalogoPublicado", f"{sucursal_id}:{revision}", sucursal_id,
                         {"sucursal_id": sucursal_id, "revision": revision})
            return {"sucursal_id": sucursal_id, "revision": revision, "cambio": True}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "publicar_catalogo_publico",
                                  {"sucursal": sucursal_id, "motivo": motivo}, operacion)

    # ------------------------------------------------------------------ cuentas y líneas
    def abrir_cuenta(self, actor: Actor, empresa_id: str, sucursal_id: str, modalidad: str, *, mesa_id=None,
                     responsable=None, cliente_id=None, clave: str | None = None) -> dict:
        accion = {"ordinaria": "abrir_cuenta", "virtual": "abrir_cuenta_virtual", "credito": "abrir_cuenta_credito"}.get(modalidad)
        if accion is None:
            raise TransicionInvalida(f"modalidad desconocida: {modalidad}")
        actor.exigir(accion, empresa_id, sucursal_id)

        def operacion():
            if modalidad == "credito":
                cliente = self.c.execute(
                    "SELECT tipo, credito_autorizado FROM clientes_credito WHERE empresa_id = %s AND id = %s",
                    (empresa_id, cliente_id),
                ).fetchone()
                if cliente is None or cliente[0] != "empresa" or not cliente[1]:
                    raise Denegado("crédito solo para empresas autorizadas")
            cuenta_id = _id("CTA")
            self.c.execute(
                "INSERT INTO cuentas (empresa_id, sucursal_id, id, modalidad, mesa_id, responsable, cliente_id, abierta_por) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (empresa_id, sucursal_id, cuenta_id, modalidad, mesa_id, responsable, cliente_id, actor.usuario_id),
            )
            self._auditar(actor, empresa_id, sucursal_id, "abrir_cuenta", "cuenta", cuenta_id, datos={"modalidad": modalidad})
            return {"cuenta_id": cuenta_id, "version": 0}

        with self.c.transaction():
            return self._ejecutar(empresa_id, clave, "abrir_cuenta",
                                  {"sucursal": sucursal_id, "modalidad": modalidad, "mesa": mesa_id,
                                   "responsable": responsable, "cliente": cliente_id}, operacion)

    def agregar_lineas(self, actor: Actor, empresa_id: str, cuenta_id: str, items: list[dict], *,
                       version_esperada: int | None = None, clave: str | None = None) -> dict:
        """Congela precio y versión de receta por línea y crea una unidad de consumo por cantidad."""
        with self.c.transaction():
            cuenta = self._cuenta(actor, empresa_id, cuenta_id, "agregar_lineas")

            def operacion():
                if cuenta["estado"] != "abierta":
                    raise TransicionInvalida("la cuenta no está abierta")
                if version_esperada is not None and version_esperada != cuenta["version"]:
                    raise ConflictoVersion(f"versión {cuenta['version']} != {version_esperada}")
                total, unidades = 0, []
                for item in items:
                    cantidad = int(item["cantidad"])
                    if cantidad <= 0:
                        raise TransicionInvalida("cantidad inválida")
                    fila = self.c.execute(
                        "SELECT c.version, v.precio_clp, v.estacion FROM carta_sucursal c "
                        "JOIN productos_venta p ON p.empresa_id = c.empresa_id AND p.id = c.producto_id "
                        "JOIN producto_versiones v ON v.empresa_id = c.empresa_id AND v.producto_id = c.producto_id AND v.version = c.version "
                        "WHERE c.empresa_id = %s AND c.sucursal_id = %s AND c.producto_id = %s AND c.disponible AND p.activo",
                        (empresa_id, cuenta["sucursal_id"], item["producto_id"]),
                    ).fetchone()
                    if fila is None:
                        raise TransicionInvalida(f"producto no disponible: {item['producto_id']}")
                    version, precio, estacion = fila
                    linea_id = _id("LIN")
                    self.c.execute(
                        "INSERT INTO lineas_cuenta (empresa_id, id, sucursal_id, cuenta_id, producto_id, producto_version, "
                        "precio_unitario_clp, cantidad, observacion, creado_por) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (empresa_id, linea_id, cuenta["sucursal_id"], cuenta_id, item["producto_id"], version, precio,
                         cantidad, item.get("observacion", ""), actor.usuario_id),
                    )
                    for _ in range(cantidad):
                        unidad_id = _id("UC")
                        self.c.execute(
                            "INSERT INTO unidades_consumo (empresa_id, sucursal_id, id, cuenta_id, linea_id, estacion, reemplaza_a) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                            (empresa_id, cuenta["sucursal_id"], unidad_id, cuenta_id, linea_id, estacion, item.get("reemplaza_a")),
                        )
                        unidades.append(unidad_id)
                    total += precio * cantidad
                self._tocar_cuenta(empresa_id, cuenta_id, total_delta=total)
                self._auditar(actor, empresa_id, cuenta["sucursal_id"], "agregar_lineas", "cuenta", cuenta_id,
                              datos={"items": items, "total_agregado": total})
                return {"cuenta_id": cuenta_id, "unidades": unidades, "version": cuenta["version"] + 1}

            return self._ejecutar(empresa_id, clave, "agregar_lineas", {"cuenta": cuenta_id, "items": items}, operacion)

    # ------------------------------------------------------------------ comandas (RF-011)
    def enviar_comanda(self, actor: Actor, empresa_id: str, cuenta_id: str, *, clave: str | None = None) -> dict:
        """Envía las unidades registradas a su estación. Una comanda por estación y envío."""
        with self.c.transaction():
            cuenta = self._cuenta(actor, empresa_id, cuenta_id, "enviar_comanda")

            def operacion():
                filas = self.c.execute(
                    "SELECT id, estacion FROM unidades_consumo WHERE empresa_id = %s AND cuenta_id = %s AND estado = 'registrada' "
                    "ORDER BY estacion, id",
                    (empresa_id, cuenta_id),
                ).fetchall()
                if not filas:
                    raise TransicionInvalida("no hay unidades por enviar")
                por_estacion: dict[str, list[str]] = {}
                for unidad_id, estacion in filas:
                    por_estacion.setdefault(estacion, []).append(unidad_id)
                comandas = {}
                for estacion, unidades in por_estacion.items():
                    comanda_id = _id("COM")
                    self.c.execute(
                        "INSERT INTO comandas (empresa_id, id, sucursal_id, cuenta_id, estacion, creado_por) VALUES (%s, %s, %s, %s, %s, %s)",
                        (empresa_id, comanda_id, cuenta["sucursal_id"], cuenta_id, estacion, actor.usuario_id),
                    )
                    for unidad_id in unidades:
                        self.c.execute(
                            "UPDATE unidades_consumo SET estado = 'enviada', actualizado_en = now() WHERE empresa_id = %s AND id = %s",
                            (empresa_id, unidad_id),
                        )
                        self.c.execute(
                            "INSERT INTO comanda_eventos (empresa_id, comanda_id, revision, unidad_id, evento, actor) "
                            "VALUES (%s, %s, 1, %s, 'enviada', %s)",
                            (empresa_id, comanda_id, unidad_id, actor.usuario_id),
                        )
                    self._evento(empresa_id, "ComandaEnviada", comanda_id, cuenta_id,
                                 {"comanda_id": comanda_id, "estacion": estacion, "unidades": unidades, "revision": 1})
                    comandas[estacion] = {"comanda_id": comanda_id, "unidades": unidades}
                self._tocar_cuenta(empresa_id, cuenta_id)
                self._auditar(actor, empresa_id, cuenta["sucursal_id"], "enviar_comanda", "cuenta", cuenta_id, datos=comandas)
                return {"cuenta_id": cuenta_id, "comandas": comandas}

            return self._ejecutar(empresa_id, clave, "enviar_comanda", {"cuenta": cuenta_id}, operacion)

    def _comanda_de(self, empresa_id, unidad_id):
        return self.c.execute(
            "SELECT e.comanda_id, c.revision FROM comanda_eventos e JOIN comandas c ON c.empresa_id = e.empresa_id AND c.id = e.comanda_id "
            "WHERE e.empresa_id = %s AND e.unidad_id = %s AND e.evento = 'enviada' ORDER BY e.id DESC LIMIT 1",
            (empresa_id, unidad_id),
        ).fetchone()

    def cancelar_unidad(self, actor: Actor, empresa_id: str, unidad_id: str, motivo: str, *, revision_esperada: int | None = None,
                        clave: str | None = None) -> dict:
        """Cancela una unidad no preparada. Si ya estaba en la estación, publica una revisión de la comanda (CP-01.02)."""
        with self.c.transaction():
            unidad, cuenta = self._unidad_y_cuenta(actor, empresa_id, unidad_id, "cancelar_unidad")

            def operacion():
                if unidad["estado"] not in ("registrada", "enviada") or cuenta["estado"] != "abierta":
                    raise TransicionInvalida("solo se cancela una unidad no preparada de una cuenta abierta")
                resultado = {"unidad_id": unidad_id, "revision": None}
                if unidad["estado"] == "enviada":
                    comanda_id, revision = self._comanda_de(empresa_id, unidad_id)
                    if revision_esperada is not None and revision_esperada != revision:
                        raise ConflictoVersion(f"revisión {revision} != {revision_esperada}")
                    nueva = revision + 1
                    self.c.execute("UPDATE comandas SET revision = %s WHERE empresa_id = %s AND id = %s", (nueva, empresa_id, comanda_id))
                    self.c.execute(
                        "INSERT INTO comanda_eventos (empresa_id, comanda_id, revision, unidad_id, evento, actor, motivo) "
                        "VALUES (%s, %s, %s, %s, 'cancelada', %s, %s)",
                        (empresa_id, comanda_id, nueva, unidad_id, actor.usuario_id, motivo),
                    )
                    self._evento(empresa_id, "ComandaRevisada", f"{comanda_id}:{nueva}", cuenta["id"],
                                 {"comanda_id": comanda_id, "revision": nueva, "unidad_cancelada": unidad_id})
                    resultado["revision"] = nueva
                self._descontar_precio(empresa_id, cuenta, unidad["linea_id"])
                self.c.execute("UPDATE unidades_consumo SET estado = 'cancelada', actualizado_en = now() WHERE empresa_id = %s AND id = %s",
                               (empresa_id, unidad_id))
                self._auditar(actor, empresa_id, unidad["sucursal_id"], "cancelar_unidad", "unidad", unidad_id, motivo)
                return resultado

            return self._ejecutar(empresa_id, clave, "cancelar_unidad", {"unidad": unidad_id, "motivo": motivo}, operacion)

    def marcar_preparada(self, actor: Actor, empresa_id: str, unidad_id: str) -> dict:
        with self.c.transaction():
            unidad, _ = self._unidad_y_cuenta(actor, empresa_id, unidad_id, "marcar_preparada")
            if unidad["estado"] == "preparada":
                return {"unidad_id": unidad_id, "estado": "preparada"}
            if unidad["estado"] != "enviada":
                raise TransicionInvalida("solo se prepara una unidad enviada")
            comanda_id, revision = self._comanda_de(empresa_id, unidad_id)
            self.c.execute("UPDATE unidades_consumo SET estado = 'preparada', actualizado_en = now() WHERE empresa_id = %s AND id = %s",
                           (empresa_id, unidad_id))
            self.c.execute(
                "INSERT INTO comanda_eventos (empresa_id, comanda_id, revision, unidad_id, evento, actor) VALUES (%s, %s, %s, %s, 'preparada', %s)",
                (empresa_id, comanda_id, revision, unidad_id, actor.usuario_id),
            )
            return {"unidad_id": unidad_id, "estado": "preparada"}

    def confirmar_entrega(self, actor: Actor, empresa_id: str, unidad_id: str, *, clave: str | None = None) -> dict:
        """Registra la entrega. Solo en cuenta virtual dispara la salida definitiva (RF-013, RF-020)."""
        with self.c.transaction():
            unidad, cuenta = self._unidad_y_cuenta(actor, empresa_id, unidad_id, "confirmar_entrega")

            def operacion():
                if unidad["estado"] == "entregada":
                    return {"unidad_id": unidad_id, "salida": False, "repetida": True}
                if unidad["estado"] not in ("enviada", "preparada"):
                    raise TransicionInvalida("solo se entrega una unidad enviada o preparada")
                comanda_id, revision = self._comanda_de(empresa_id, unidad_id)
                self.c.execute("UPDATE unidades_consumo SET estado = 'entregada', actualizado_en = now() WHERE empresa_id = %s AND id = %s",
                               (empresa_id, unidad_id))
                self.c.execute(
                    "INSERT INTO comanda_eventos (empresa_id, comanda_id, revision, unidad_id, evento, actor) "
                    "VALUES (%s, %s, %s, %s, 'entregada', %s)",
                    (empresa_id, comanda_id, revision, unidad_id, actor.usuario_id),
                )
                salida = False
                if cuenta["modalidad"] == "virtual":
                    salida = self._registrar_salida(actor, empresa_id, unidad["sucursal_id"], unidad_id, "entrega_virtual", comanda_id)
                    self._evento(empresa_id, "EntregaConfirmada", unidad_id, cuenta["id"], {"unidad_id": unidad_id, "salida": salida})
                self._auditar(actor, empresa_id, unidad["sucursal_id"], "confirmar_entrega", "unidad", unidad_id, datos={"salida": salida})
                return {"unidad_id": unidad_id, "salida": salida, "repetida": False}

            return self._ejecutar(empresa_id, clave, "confirmar_entrega", {"unidad": unidad_id}, operacion)

    # ------------------------------------------------------------------ pagos y liquidación (RF-012)
    def registrar_pago(self, actor: Actor, empresa_id: str, cuenta_id: str, medio: str, monto_clp: int, referencia_externa: str,
                       estado: str = "confirmado", *, clave: str | None = None) -> dict:
        """Registra un pago. Solo un pago confirmado se aplica al saldo; pendiente o rechazado no lo cambian.

        La referencia externa es única por medio: repetir el aviso confirmado no aplica dos veces (CP-02.02, CP-06.01).
        """
        if medio not in MEDIOS or estado not in ("pendiente", "confirmado", "rechazado") or monto_clp <= 0:
            raise TransicionInvalida("pago inválido")
        with self.c.transaction():
            cuenta = self._cuenta(actor, empresa_id, cuenta_id, "registrar_pago")

            def operacion():
                previo = self.c.execute(
                    "SELECT id, cuenta_id, estado, monto_clp FROM pagos WHERE empresa_id = %s AND medio = %s AND referencia_externa = %s",
                    (empresa_id, medio, referencia_externa),
                ).fetchone()
                if previo is not None:
                    if previo[1] != cuenta_id or previo[3] != monto_clp:
                        raise TransicionInvalida("la referencia externa ya pertenece a otro pago")
                    if previo[2] != "pendiente" or estado == "pendiente":
                        return self._estado_pago(empresa_id, previo[0], repetido=True)
                    return self._resolver_pago(actor, empresa_id, cuenta, previo[0], estado)
                pago_id = _id("PAG")
                self.c.execute(
                    "INSERT INTO pagos (empresa_id, id, sucursal_id, cuenta_id, medio, monto_clp, estado, referencia_externa, registrado_por) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 'pendiente', %s, %s)",
                    (empresa_id, pago_id, cuenta["sucursal_id"], cuenta_id, medio, monto_clp, referencia_externa, actor.usuario_id),
                )
                if estado == "pendiente":
                    self._auditar(actor, empresa_id, cuenta["sucursal_id"], "pago_pendiente", "pago", pago_id)
                    return self._estado_pago(empresa_id, pago_id)
                return self._resolver_pago(actor, empresa_id, cuenta, pago_id, estado)

            return self._ejecutar(empresa_id, clave, "registrar_pago",
                                  {"cuenta": cuenta_id, "medio": medio, "monto": monto_clp, "ref": referencia_externa, "estado": estado},
                                  operacion)

    def _resolver_pago(self, actor: Actor, empresa_id, cuenta, pago_id, estado) -> dict:
        if estado == "rechazado":
            self.c.execute("UPDATE pagos SET estado = 'rechazado' WHERE empresa_id = %s AND id = %s", (empresa_id, pago_id))
            self._auditar(actor, empresa_id, cuenta["sucursal_id"], "pago_rechazado", "pago", pago_id)
            return self._estado_pago(empresa_id, pago_id)
        if cuenta["estado"] != "abierta":
            raise TransicionInvalida("la cuenta no admite pagos")
        medio, monto = self.c.execute("SELECT medio, monto_clp FROM pagos WHERE empresa_id = %s AND id = %s",
                                      (empresa_id, pago_id)).fetchone()
        saldo = cuenta["total_clp"] - cuenta["pagado_clp"]
        if saldo <= 0:
            raise TransicionInvalida("la cuenta no tiene saldo")
        if monto > saldo and medio != "efectivo":
            raise TransicionInvalida("el pago excede el saldo")
        aplicado, cambio = min(monto, saldo), max(0, monto - saldo)
        self.c.execute(
            "UPDATE pagos SET estado = 'confirmado', aplicado_clp = %s, cambio_clp = %s, confirmado_en = now() "
            "WHERE empresa_id = %s AND id = %s",
            (aplicado, cambio, empresa_id, pago_id),
        )
        liquida = aplicado == saldo
        self._tocar_cuenta(empresa_id, cuenta["id"], pagado_delta=aplicado, estado="liquidada" if liquida else None)
        # Incremento 3 (RF-040): lo aplicado entra a la caja del turno abierto en la sucursal, o queda sin turno.
        asientos_caja.asentar_cobro(self.c, empresa_id, cuenta["sucursal_id"], pago_id, medio, aplicado, actor.usuario_id)
        salidas = 0
        if liquida and cuenta["modalidad"] == "ordinaria":
            unidades = self.c.execute(
                "SELECT id FROM unidades_consumo WHERE empresa_id = %s AND cuenta_id = %s AND estado NOT IN ('cancelada', 'baja') ORDER BY id",
                (empresa_id, cuenta["id"]),
            ).fetchall()
            for (unidad_id,) in unidades:
                salidas += self._registrar_salida(actor, empresa_id, cuenta["sucursal_id"], unidad_id, "venta", pago_id)
            self._evento(empresa_id, "VentaLiquidada", cuenta["id"], cuenta["id"],
                         {"cuenta_id": cuenta["id"], "total_clp": cuenta["total_clp"], "pago_final": pago_id})
        self._auditar(actor, empresa_id, cuenta["sucursal_id"], "pago_confirmado", "pago", pago_id,
                      datos={"aplicado": aplicado, "cambio": cambio, "liquida": liquida, "salidas": salidas})
        resultado = self._estado_pago(empresa_id, pago_id)
        resultado.update(liquidada=liquida, salidas=salidas)
        return resultado

    def _estado_pago(self, empresa_id, pago_id, repetido=False) -> dict:
        estado, aplicado, cambio, cuenta_id = self.c.execute(
            "SELECT estado, aplicado_clp, cambio_clp, cuenta_id FROM pagos WHERE empresa_id = %s AND id = %s", (empresa_id, pago_id)
        ).fetchone()
        total, pagado = self.c.execute("SELECT total_clp, pagado_clp FROM cuentas WHERE empresa_id = %s AND id = %s",
                                       (empresa_id, cuenta_id)).fetchone()
        return {"pago_id": pago_id, "estado": estado, "aplicado_clp": aplicado, "cambio_clp": cambio,
                "saldo_clp": total - pagado, "repetido": repetido}

    # ------------------------------------------------------------------ reversa de pago (RF-012, SDD-02)
    def revertir_pago(self, actor: Actor, empresa_id: str, pago_id: str, motivo: str, *, clave: str | None = None) -> dict:
        """Revierte un pago confirmado con autorización y motivo. El pago original no se modifica.

        Si la cuenta estaba liquidada vuelve a quedar abierta con saldo. Las salidas de inventario ya
        registradas se conservan (la mercadería se consumió) y un nuevo cobro no las duplica.
        """
        if not motivo or not motivo.strip():
            raise TransicionInvalida("la reversa exige motivo")
        with self.c.transaction():
            fila = self.c.execute("SELECT cuenta_id FROM pagos WHERE empresa_id = %s AND id = %s", (empresa_id, pago_id)).fetchone()
            if fila is None:
                raise NoEncontrado("recurso no encontrado")
            cuenta = self._cuenta(actor, empresa_id, fila[0], "revertir_pago")

            def operacion():
                estado, aplicado = self.c.execute(
                    "SELECT estado, aplicado_clp FROM pagos WHERE empresa_id = %s AND id = %s", (empresa_id, pago_id)
                ).fetchone()
                previa = self.c.execute("SELECT id FROM reversas_pago WHERE empresa_id = %s AND pago_id = %s",
                                        (empresa_id, pago_id)).fetchone()
                if previa is not None:
                    return {"reversa_id": previa[0], "repetida": True, **self._saldo(empresa_id, cuenta["id"])}
                if estado != "confirmado" or aplicado <= 0:
                    raise TransicionInvalida("solo se revierte un pago confirmado")
                reversa_id = _id("REV")
                self.c.execute(
                    "INSERT INTO reversas_pago (empresa_id, id, pago_id, monto_clp, motivo, actor) VALUES (%s, %s, %s, %s, %s, %s)",
                    (empresa_id, reversa_id, pago_id, aplicado, motivo.strip(), actor.usuario_id),
                )
                self._tocar_cuenta(empresa_id, cuenta["id"], pagado_delta=-aplicado,
                                   estado="abierta" if cuenta["estado"] == "liquidada" else None)
                asientos_caja.asentar_reversa(self.c, empresa_id, cuenta["sucursal_id"], pago_id, reversa_id, aplicado,
                                              motivo.strip(), actor.usuario_id)
                self._evento(empresa_id, "PagoRevertido", reversa_id, cuenta["id"],
                             {"pago_id": pago_id, "monto_clp": aplicado, "cuenta_id": cuenta["id"]})
                self._auditar(actor, empresa_id, cuenta["sucursal_id"], "revertir_pago", "pago", pago_id, motivo.strip(),
                              datos={"monto": aplicado, "reversa_id": reversa_id})
                return {"reversa_id": reversa_id, "repetida": False, **self._saldo(empresa_id, cuenta["id"])}

            return self._ejecutar(empresa_id, clave, "revertir_pago", {"pago": pago_id, "motivo": motivo}, operacion)

    def _saldo(self, empresa_id, cuenta_id) -> dict:
        total, pagado, estado = self.c.execute(
            "SELECT total_clp, pagado_clp, estado FROM cuentas WHERE empresa_id = %s AND id = %s", (empresa_id, cuenta_id)
        ).fetchone()
        return {"saldo_clp": total - pagado, "estado_cuenta": estado}

    # ------------------------------------------------------------------ crédito empresarial (RF-014) · SIMULATED
    def registrar_guia_emitida(self, actor: Actor, empresa_id: str, cuenta_id: str, folio: str, unidades: list[str], *,
                               clave: str | None = None) -> dict:
        """Registra una guía SIMULADA y dispara una salida por consumo. Sin emisión real hasta VT-02."""
        with self.c.transaction():
            cuenta = self._cuenta(actor, empresa_id, cuenta_id, "registrar_guia")

            def operacion():
                if cuenta["modalidad"] != "credito":
                    raise TransicionInvalida("la guía solo aplica a cuentas de crédito")
                existente = self.c.execute("SELECT id, cuenta_id FROM guias WHERE empresa_id = %s AND folio = %s",
                                           (empresa_id, folio)).fetchone()
                if existente is not None:
                    if existente[1] != cuenta_id:
                        raise TransicionInvalida("el folio pertenece a otra cuenta")
                    return {"guia_id": existente[0], "salidas": 0, "repetida": True}
                monto, guia_id, salidas = 0, _id("GUI"), 0
                validas = self.c.execute(
                    "SELECT u.id, l.precio_unitario_clp FROM unidades_consumo u JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id "
                    "AND l.id = u.linea_id WHERE u.empresa_id = %s AND u.cuenta_id = %s AND u.id = ANY(%s) "
                    "AND u.estado NOT IN ('cancelada', 'baja')",
                    (empresa_id, cuenta_id, unidades),
                ).fetchall()
                if len(validas) != len(set(unidades)) or not validas:
                    raise TransicionInvalida("unidades inválidas para la guía")
                monto = sum(p for _, p in validas)
                self.c.execute(
                    "INSERT INTO guias (empresa_id, id, sucursal_id, cuenta_id, cliente_id, folio, monto_clp, creado_por) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (empresa_id, guia_id, cuenta["sucursal_id"], cuenta_id, cuenta["cliente_id"], folio, monto, actor.usuario_id),
                )
                for unidad_id, _ in validas:
                    self.c.execute("INSERT INTO guia_unidades (empresa_id, guia_id, unidad_id) VALUES (%s, %s, %s)",
                                   (empresa_id, guia_id, unidad_id))
                    salidas += self._registrar_salida(actor, empresa_id, cuenta["sucursal_id"], unidad_id, "guia_emitida", guia_id)
                self._evento(empresa_id, "GuiaEmitida", guia_id, cuenta_id, {"guia_id": guia_id, "folio": folio, "monto_clp": monto,
                                                                             "simulada": True})
                self._auditar(actor, empresa_id, cuenta["sucursal_id"], "guia_emitida", "guia", guia_id,
                              datos={"folio": folio, "monto": monto, "simulada": True})
                return {"guia_id": guia_id, "salidas": salidas, "repetida": False}

            return self._ejecutar(empresa_id, clave, "registrar_guia", {"cuenta": cuenta_id, "folio": folio, "unidades": sorted(unidades)},
                                  operacion)

    # ------------------------------------------------------------------ bajas (RF-015)
    def dar_de_baja_unidad(self, actor: Actor, empresa_id: str, unidad_id: str, motivo: str, *, clave: str | None = None) -> dict:
        """Baja de una unidad preparada. Sin salida previa genera merma; con salida previa solo registra el destino."""
        with self.c.transaction():
            unidad, cuenta = self._unidad_y_cuenta(actor, empresa_id, unidad_id, "dar_de_baja")

            def operacion():
                if unidad["estado"] in ("registrada", "cancelada", "baja"):
                    raise TransicionInvalida("una unidad no preparada se cancela, no se da de baja")
                ya_salio = self.c.execute(
                    "SELECT 1 FROM salidas_inventario WHERE empresa_id = %s AND unidad_id = %s", (empresa_id, unidad_id)
                ).fetchone() is not None
                merma = False
                if not ya_salio:
                    merma = self._registrar_salida(actor, empresa_id, unidad["sucursal_id"], unidad_id, "merma", motivo)
                if cuenta["estado"] == "abierta":
                    self._descontar_precio(empresa_id, cuenta, unidad["linea_id"])
                self.c.execute("UPDATE unidades_consumo SET estado = 'baja', actualizado_en = now() WHERE empresa_id = %s AND id = %s",
                               (empresa_id, unidad_id))
                self._evento(empresa_id, "BajaRegistrada", unidad_id, cuenta["id"], {"unidad_id": unidad_id, "merma": merma})
                self._auditar(actor, empresa_id, unidad["sucursal_id"], "dar_de_baja", "unidad", unidad_id, motivo,
                              datos={"merma": merma, "salida_previa": ya_salio})
                return {"unidad_id": unidad_id, "merma": merma, "salida_previa": ya_salio}

            return self._ejecutar(empresa_id, clave, "dar_de_baja", {"unidad": unidad_id, "motivo": motivo}, operacion)

    # ------------------------------------------------------------------ inventario
    def inventario_inicial(self, actor: Actor, empresa_id: str, sucursal_id: str, cantidades: dict[str, Decimal | str],
                           *, ubicacion_id: str | None = None) -> None:
        actor.exigir("inventario_inicial", empresa_id, sucursal_id)
        with self.c.transaction():
            ubicacion_id = lotes.ubicacion_valida(self.c, empresa_id, sucursal_id, ubicacion_id)
            hoy = lotes.hoy()
            for insumo_id, cantidad in cantidades.items():
                costo = self.c.execute("SELECT costo_referencia_clp FROM insumos WHERE empresa_id = %s AND id = %s",
                                       (empresa_id, insumo_id)).fetchone()
                if costo is None:
                    raise NoEncontrado("recurso no encontrado")
                # El inventario inicial también es un lote (sin vencimiento conocido) para que el FEFO lo vea.
                lote_id, _ = lotes.crear_lote(self.c, empresa_id, sucursal_id, insumo_id, fecha_recepcion=hoy,
                                              lote_proveedor="inventario inicial", costo_unitario=costo[0])
                self.c.execute(
                    "INSERT INTO movimientos_kardex (empresa_id, sucursal_id, insumo_id, cantidad, causa, costo_unitario_clp, "
                    "lote_id, actor, ubicacion_id) VALUES (%s, %s, %s, %s, 'inventario_inicial', %s, %s, %s, %s)",
                    (empresa_id, sucursal_id, insumo_id, Decimal(str(cantidad)), costo[0], lote_id, actor.usuario_id, ubicacion_id),
                )
            self._auditar(actor, empresa_id, sucursal_id, "inventario_inicial", "sucursal", sucursal_id,
                          datos={k: str(v) for k, v in cantidades.items()})

    def saldo_insumo(self, actor: Actor, empresa_id: str, sucursal_id: str, insumo_id: str) -> Decimal:
        """Stock reconocido en kardex. No incluye compromisos (ver CR-0001)."""
        actor.exigir("ver", empresa_id, sucursal_id)
        return self.c.execute(
            "SELECT COALESCE(sum(cantidad), 0) FROM movimientos_kardex WHERE empresa_id = %s AND sucursal_id = %s AND insumo_id = %s",
            (empresa_id, sucursal_id, insumo_id),
        ).fetchone()[0]

    # ------------------------------------------------------------------ consultas para caja y cocina
    def carta(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT p.id, p.nombre, v.version, v.precio_clp, v.estacion, c.disponible FROM carta_sucursal c "
            "JOIN productos_venta p ON p.empresa_id = c.empresa_id AND p.id = c.producto_id "
            "JOIN producto_versiones v ON v.empresa_id = c.empresa_id AND v.producto_id = c.producto_id AND v.version = c.version "
            "WHERE c.empresa_id = %s AND c.sucursal_id = %s ORDER BY v.estacion, p.nombre",
            (empresa_id, sucursal_id),
        ).fetchall()
        return [dict(zip(("producto_id", "nombre", "version", "precio_clp", "estacion", "disponible"), f)) for f in filas]

    def mesas(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        """Mesas con su cuenta abierta, si tiene. Las cuentas abiertas quedan visibles al cierre (RF-012)."""
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT m.id, m.nombre, c.id, c.total_clp - c.pagado_clp, c.version FROM mesas m "
            "LEFT JOIN cuentas c ON c.empresa_id = m.empresa_id AND c.sucursal_id = m.sucursal_id AND c.mesa_id = m.id "
            "AND c.estado = 'abierta' WHERE m.empresa_id = %s AND m.sucursal_id = %s ORDER BY m.nombre",
            (empresa_id, sucursal_id),
        ).fetchall()
        return [dict(zip(("mesa_id", "nombre", "cuenta_id", "saldo_clp", "version"), f)) for f in filas]

    def cuentas_abiertas(self, actor: Actor, empresa_id: str, sucursal_id: str) -> list[dict]:
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT id, modalidad, mesa_id, responsable, cliente_id, total_clp, pagado_clp, abierta_en FROM cuentas "
            "WHERE empresa_id = %s AND sucursal_id = %s AND estado = 'abierta' ORDER BY abierta_en",
            (empresa_id, sucursal_id),
        ).fetchall()
        return [dict(zip(("cuenta_id", "modalidad", "mesa_id", "responsable", "cliente_id", "total_clp", "pagado_clp", "abierta_en"), f))
                for f in filas]

    def detalle_cuenta(self, actor: Actor, empresa_id: str, cuenta_id: str) -> dict:
        cuenta = self.ver_cuenta(actor, empresa_id, cuenta_id)
        unidades = self.c.execute(
            "SELECT u.id, p.nombre, l.precio_unitario_clp, l.observacion, u.estacion, u.estado, l.id FROM unidades_consumo u "
            "JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "JOIN productos_venta p ON p.empresa_id = l.empresa_id AND p.id = l.producto_id "
            "WHERE u.empresa_id = %s AND u.cuenta_id = %s ORDER BY l.creado_en, u.id",
            (empresa_id, cuenta_id),
        ).fetchall()
        pagos = self.c.execute(
            "SELECT p.id, p.medio, p.monto_clp, p.aplicado_clp, p.cambio_clp, p.estado, r.id IS NOT NULL FROM pagos p "
            "LEFT JOIN reversas_pago r ON r.empresa_id = p.empresa_id AND r.pago_id = p.id "
            "WHERE p.empresa_id = %s AND p.cuenta_id = %s ORDER BY p.creado_en",
            (empresa_id, cuenta_id),
        ).fetchall()
        cuenta["unidades"] = [dict(zip(("unidad_id", "producto", "precio_clp", "observacion", "estacion", "estado", "linea_id"), f))
                              for f in unidades]
        cuenta["pagos"] = [dict(zip(("pago_id", "medio", "monto_clp", "aplicado_clp", "cambio_clp", "estado", "revertido"), f))
                           for f in pagos]
        return cuenta

    def pendientes_estacion(self, actor: Actor, empresa_id: str, sucursal_id: str, estacion: str) -> list[dict]:
        """Pantalla de cocina o barra (KDS): unidades enviadas o preparadas, y cancelaciones recientes como aviso."""
        actor.exigir("ver", empresa_id, sucursal_id)
        filas = self.c.execute(
            "SELECT co.id, co.revision, c.mesa_id, m.nombre, c.responsable, u.id, p.nombre, l.observacion, u.estado, co.creado_en "
            "FROM unidades_consumo u "
            "JOIN cuentas c ON c.empresa_id = u.empresa_id AND c.id = u.cuenta_id "
            "JOIN lineas_cuenta l ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
            "JOIN productos_venta p ON p.empresa_id = l.empresa_id AND p.id = l.producto_id "
            "JOIN LATERAL (SELECT e.comanda_id FROM comanda_eventos e WHERE e.empresa_id = u.empresa_id AND e.unidad_id = u.id "
            "  AND e.evento = 'enviada' ORDER BY e.id DESC LIMIT 1) ult ON true "
            "JOIN comandas co ON co.empresa_id = u.empresa_id AND co.id = ult.comanda_id "
            "LEFT JOIN mesas m ON m.empresa_id = c.empresa_id AND m.sucursal_id = c.sucursal_id AND m.id = c.mesa_id "
            "WHERE u.empresa_id = %s AND u.sucursal_id = %s AND u.estacion = %s "
            "AND (u.estado IN ('enviada', 'preparada') OR (u.estado = 'cancelada' AND u.actualizado_en > now() - interval '15 minutes')) "
            "ORDER BY co.creado_en, co.id, u.id",
            (empresa_id, sucursal_id, estacion),
        ).fetchall()
        comandas: dict[str, dict] = {}
        for comanda_id, revision, mesa, mesa_nombre, responsable, unidad_id, producto, obs, estado, creado in filas:
            item = comandas.setdefault(comanda_id, {"comanda_id": comanda_id, "revision": revision, "mesa_id": mesa, "mesa": mesa_nombre,
                                                    "responsable": responsable, "enviada_en": creado, "unidades": []})
            item["unidades"].append({"unidad_id": unidad_id, "producto": producto, "observacion": obs, "estado": estado})
        return list(comandas.values())

    def ver_cuenta(self, actor: Actor, empresa_id: str, cuenta_id: str) -> dict:
        with self.c.transaction():
            cuenta = self._cuenta(actor, empresa_id, cuenta_id, "ver", bloquear=False)
            pagado_hist = self.c.execute(
                "SELECT COALESCE(sum(p.aplicado_clp), 0) - COALESCE(sum(r.monto_clp), 0) FROM pagos p "
                "LEFT JOIN reversas_pago r ON r.empresa_id = p.empresa_id AND r.pago_id = p.id "
                "WHERE p.empresa_id = %s AND p.cuenta_id = %s AND p.estado = 'confirmado'",
                (empresa_id, cuenta_id),
            ).fetchone()[0]
            total_hist = self.c.execute(
                "SELECT COALESCE(sum(l.precio_unitario_clp), 0) FROM unidades_consumo u JOIN lineas_cuenta l "
                "ON l.empresa_id = u.empresa_id AND l.id = u.linea_id "
                "WHERE u.empresa_id = %s AND u.cuenta_id = %s AND (u.estado NOT IN ('cancelada', 'baja') "
                "OR EXISTS (SELECT 1 FROM salidas_inventario s WHERE s.empresa_id = u.empresa_id AND s.unidad_id = u.id AND s.causa <> 'merma'))",
                (empresa_id, cuenta_id),
            ).fetchone()[0]
        cuenta.update(saldo_clp=cuenta["total_clp"] - cuenta["pagado_clp"], pagado_desde_historial=int(pagado_hist),
                      total_desde_historial=int(total_hist))
        return cuenta
