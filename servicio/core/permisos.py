"""Autorización por rol y ámbito (RF-060, RF-002).

El ámbito se deriva en el servidor desde las membresías del usuario. Un registro
de otra empresa o de una sucursal sin membresía responde igual que uno
inexistente (NoEncontrado), para no revelar que existe. Con membresía pero sin
la acción, la respuesta es Denegado.
"""
from __future__ import annotations

from dataclasses import dataclass

# Documento Maestro RF-060: caja cobra y cierra su turno; producción prepara y registra
# entrega; bodega recibe y cuenta; administración autoriza ajustes y modalidades
# restringidas; finanzas concilia y gestiona deuda; gerencia aprueba cambios de
# negocio; auditoría lee su ámbito.
PERMISOS: dict[str, frozenset[str]] = {
    "caja": frozenset({"emitir_documento_venta", "ver_documentos_venta", "cerrar_canal_qr", "ver", "abrir_cuenta", "agregar_lineas", "enviar_comanda", "cancelar_unidad", "registrar_pago",
                       "registrar_conteo",
                       # Incremento 3 · caja y custodia (RF-040): abre, mueve y cierra su propio turno.
                       "ver_caja", "abrir_turno", "registrar_movimiento_caja", "cerrar_turno",
                       # INV (ADR-0015): cualquier trabajador anota lo que lleva de la bodega a la cocina.
                       "trasladar_inventario"}),
    "produccion": frozenset({"ver", "marcar_preparada", "confirmar_entrega", "registrar_temperatura", "solicitar_compra",
                             "trasladar_inventario",
                             # RF-071 (SDD-08): descongela porciones de un lote congelado.
                             "descongelar"}),
    "bodega": frozenset({"ver", "inventario_inicial", "registrar_recepcion", "registrar_conteo", "registrar_temperatura",
                         "solicitar_compra", "trasladar_inventario", "descongelar"}),
    "administracion": frozenset({
        # RF-042 (SDD-02, simulado hasta VT-01): documento de venta por pago.
        "emitir_documento_venta", "conciliar_documento_venta", "ver_documentos_venta",
        "ver", "abrir_cuenta", "abrir_cuenta_virtual", "abrir_cuenta_credito", "agregar_lineas",
        "enviar_comanda", "cancelar_unidad", "registrar_pago", "dar_de_baja", "confirmar_entrega",
        "inventario_inicial", "configurar_estructura", "revertir_pago",
        # RF-010 (ADR-0019): publica la revisión que ve el público.
        "publicar_catalogo_publico", "rotar_qr_mesa", "cerrar_canal_qr",
        # Incremento 2 · abastecimiento
        "gestionar_proveedores", "crear_orden", "aprobar_orden", "registrar_recepcion", "liberar_cuarentena",
        "registrar_conteo", "aprobar_ajuste", "registrar_temperatura", "registrar_factura", "aprobar_diferencia",
        "reclamar_proveedor", "ver_compras", "solicitar_compra", "configurar_reposicion", "autorizar_reposicion",
        "ver_pedidos_compras",
        # Incremento 3 · caja y custodia: además cierra el turno de otra persona (relevo, ausencia).
        "ver_caja", "abrir_turno", "registrar_movimiento_caja", "cerrar_turno", "cerrar_turno_ajeno", "cerrar_dia",
        "ver_custodia", "custodiar_efectivo",
        # INV (ADR-0015): corregir traslados y dar de baja insumos queda reservado a Administración.
        "trasladar_inventario", "corregir_traslado",
        # RF-034 (ADR-0013): anota los pagos hechos a proveedores.
        "pagar_proveedores",
        # RF-091: ve las correcciones de supervisor. RF-071 (SDD-08): descongela porciones de un lote congelado.
        "ver_correcciones", "descongelar",
        # RF-081 (SDD-14): simula precios (no los cambia) y decide la recomendación.
        "simular_precios", "aprobar_simulacion",
        # RF-063 (SDD-19): ve los fallos de integración de su ámbito y los reintenta.
        "ver_operabilidad", "reintentar_integracion",
        # RF-014 y RF-043 (SDD-04): facturación mensual y cobranza del crédito empresarial, simuladas (VT-02).
        "facturar_credito", "cobrar_credito", "ver_credito", "anular_factura_credito",
        # RF-084 (SDD-14): memoria y aprendizaje comercial.
        "registrar_experiencia", "ver_experiencias",
        # RF-083 (SDD-14): planifica, ejecuta y cierra experimentos comerciales.
        "planear_experimento", "registrar_resultado_experimento", "ver_experimentos",
        # RF-075 (ADR-0017): precios de mercado y cotizaciones.
        "ver_precios", "registrar_precio_mercado", "registrar_cotizacion",
        # RF-076 (D-07, D-08, ADR-0021): cambia cantidad y proveedor de los encargos autorizados, con versión.
        "revisar_encargo",
        # RF-082 (SDD-14): propone, decide (otra persona), activa y cierra promociones; ve su detalle.
        "proponer_promocion", "aprobar_promocion", "activar_promocion", "ver_promociones",
        # RF-073 (SDD-10): ciclo de vida del catálogo (archivo lógico y reactivación; nunca borra).
        "ver_ciclo_vida_catalogo", "proponer_archivo_catalogo", "aprobar_archivo_catalogo",
        # RF-075 / RF-053 (SDD-12, D-14): inteligencia comercial interna y estadísticas de ventas.
        "ver_inteligencia_interna", "exportar_inteligencia_interna",
        # RF-076..080 y RF-085 (SDD-14): inteligencia de mercado y gobernanza de fuentes e IA.
        "gestionar_fuentes_mercado", "aprobar_fuente_mercado", "ejecutar_recoleccion_mercado",
        "ver_inteligencia_mercado", "gestionar_eventos_mercado", "aprobar_evento_mercado",
        # RF-051 (SDD-13): ledger de fidelización, opt-out y migración reconciliada.
        "operar_fidelizacion", "ver_fidelizacion", "gestionar_fidelizacion",
    }),
    "finanzas": frozenset({"facturar_credito", "cobrar_credito", "ver_credito", "emitir_documento_venta", "conciliar_documento_venta", "ver_documentos_venta", "ver_financiamiento", "gestionar_financiamiento", "ver", "registrar_guia", "registrar_pago", "revertir_pago", "registrar_factura", "ver_caja",
                           "reclamar_proveedor", "ver_compras", "ver_custodia", "conciliar_depositos", "pagar_proveedores", "ver_correcciones",
                           "ver_precios", "ver_promociones", "ver_inteligencia_interna", "exportar_inteligencia_interna",
                           "ver_inteligencia_mercado", "ver_fidelizacion"}),
    "gerencia": frozenset({"ver_credito", "anular_factura_credito", "ver_documentos_venta", "ver_financiamiento", "gestionar_financiamiento", "decidir_financiamiento", "ver", "publicar_producto", "publicar_catalogo_publico", "rotar_qr_mesa", "cerrar_canal_qr", "configurar_estructura", "aprobar_orden", "ver_caja", "ver_compras",
                           "configurar_reposicion", "reabrir_dia", "ver_custodia", "conciliar_depositos", "ver_correcciones",
                           "ver_precios", "registrar_precio_mercado", "ver_operabilidad", "reintentar_integracion",
                           "simular_precios", "aprobar_simulacion",
                           "registrar_experiencia", "ver_experiencias", "aprobar_version_modelo",
                           "planear_experimento", "registrar_resultado_experimento", "ver_experimentos",
                           "fijar_politica_promocion", "proponer_promocion", "aprobar_promocion", "activar_promocion",
                           "ver_promociones",
                           "ver_ciclo_vida_catalogo", "proponer_archivo_catalogo", "aprobar_archivo_catalogo",
                           "ver_inteligencia_interna", "exportar_inteligencia_interna",
                           "gestionar_fuentes_mercado", "aprobar_fuente_mercado", "ejecutar_recoleccion_mercado",
                           "ver_inteligencia_mercado", "gestionar_eventos_mercado", "aprobar_evento_mercado",
                           "operar_fidelizacion", "ver_fidelizacion", "gestionar_fidelizacion"}),
    "auditoria": frozenset({"ver_credito", "ver_documentos_venta", "ver", "ver_caja", "ver_compras", "ver_custodia", "ver_correcciones", "ver_precios", "ver_operabilidad", "ver_experiencias", "ver_experimentos", "ver_promociones", "ver_ciclo_vida_catalogo", "ver_inteligencia_interna", "ver_inteligencia_mercado", "ver_fidelizacion"}),
    # Encargado de compras (Enrique): recibe los pedidos que autoriza el administrador del local; no aprueba.
    "compras": frozenset({"ver", "ver_compras", "ver_pedidos_compras", "ver_custodia", "custodiar_efectivo",
                          "trasladar_inventario",
                          # RF-075: Enrique anota precios vistos en el comercio y cotizaciones de proveedores.
                          "ver_precios", "registrar_precio_mercado", "registrar_cotizacion",
                          # RF-073 (SDD-10): compras evalúa y propone archivo lógico; Administración aprueba.
                          "ver_ciclo_vida_catalogo", "proponer_archivo_catalogo"}),
    # RF-071 (D-02, ADR-0016): supervisor autorizado (Ximena, Jocelyn, Ricardo y Linda), por sucursal o empresa.
    # Rebaja el importe reconocido de una factura y corrige cantidades ya recibidas.
    "supervisor": frozenset({"ver", "ver_correcciones", "corregir_importe", "corregir_recepcion"}),
}


# RF-044 y RF-045 (SDD-16, simulación; VT-04): contabilidad exportable y personal. Contabilidad es de finanzas y gerencia; los turnos
# los registra administración o gerencia; las remuneraciones solo las ve, calcula y exporta gerencia (caja y el resto, nada).
for _rol, _extra in {
    "finanzas": {"ver_contabilidad", "exportar_contabilidad"},
    "gerencia": {"ver_contabilidad", "exportar_contabilidad", "registrar_turno_personal", "ver_turnos_personal",
                 "ver_remuneraciones", "calcular_remuneraciones", "exportar_remuneraciones"},
    "administracion": {"registrar_turno_personal", "ver_turnos_personal"},
    "auditoria": {"ver_contabilidad"},
}.items():
    PERMISOS[_rol] = PERMISOS[_rol] | frozenset(_extra)

# RF-041 (SDD-02, SDD-11): conciliación Getnet SIMULADA (VT-03). Se agrega fuera del literal para no chocar con otros cambios.
_GETNET = {
    "administracion": {"importar_liquidacion_getnet", "ver_conciliacion_getnet", "decidir_conciliacion_getnet"},
    "finanzas": {"importar_liquidacion_getnet", "ver_conciliacion_getnet", "decidir_conciliacion_getnet"},
    "gerencia": {"ver_conciliacion_getnet", "decidir_conciliacion_getnet"},
    "auditoria": {"ver_conciliacion_getnet"},
    "caja": {"ver_conciliacion_getnet"},
}
for _rol, _acciones in _GETNET.items():
    PERMISOS[_rol] = PERMISOS[_rol] | frozenset(_acciones)


# RF-060: cuentas privilegiadas con autenticación reforzada (segundo factor TOTP de Herencia).
ROLES_CON_DOBLE_FACTOR = frozenset({"administracion", "finanzas", "gerencia", "compras", "supervisor"})


class NoEncontrado(LookupError):
    """No existe o está fuera del ámbito del actor (indistinguibles a propósito)."""


class Denegado(PermissionError):
    """El actor ve el ámbito pero su rol no permite la acción."""


@dataclass(frozen=True)
class Membresia:
    empresa_id: str
    sucursal_id: str | None
    rol: str


@dataclass(frozen=True)
class Actor:
    usuario_id: str
    membresias: tuple[Membresia, ...]

    def _aplicables(self, empresa_id: str, sucursal_id: str | None) -> list[Membresia]:
        return [
            m for m in self.membresias
            if m.empresa_id == empresa_id and (m.sucursal_id is None or m.sucursal_id == sucursal_id)
        ]

    @property
    def privilegiado(self) -> bool:
        return any(m.rol in ROLES_CON_DOBLE_FACTOR for m in self.membresias)

    def exigir(self, accion: str, empresa_id: str, sucursal_id: str | None) -> None:
        aplicables = self._aplicables(empresa_id, sucursal_id)
        if not aplicables:
            # Acción de toda la empresa pedida por alguien con ámbito de sucursal: ve la empresa, no la acción.
            if sucursal_id is None and any(m.empresa_id == empresa_id for m in self.membresias):
                raise Denegado(f"el ámbito no permite '{accion}' en toda la empresa")
            raise NoEncontrado("recurso no encontrado")
        if not any(accion in PERMISOS.get(m.rol, ()) for m in aplicables):
            raise Denegado(f"el rol no permite '{accion}'")


def cargar_actor(conexion, usuario_id: str) -> Actor:
    filas = conexion.execute(
        "SELECT empresa_id, sucursal_id, rol FROM membresias WHERE usuario_id = %s ORDER BY id",
        (usuario_id,),
    ).fetchall()
    return Actor(usuario_id, tuple(Membresia(*f) for f in filas))


class SegundoFactorRequerido(PermissionError):
    """Un rol privilegiado sin TOTP activo no opera (RF-060)."""


def exigir_segundo_factor(conexion, actor: Actor) -> None:
    if not actor.privilegiado:
        return
    fila = conexion.execute("SELECT totp_activado FROM usuarios WHERE id = %s", (actor.usuario_id,)).fetchone()
    if fila is None or not fila[0]:
        raise SegundoFactorRequerido("activa el segundo factor en /cuenta antes de operar")
