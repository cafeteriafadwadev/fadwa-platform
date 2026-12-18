// Comprobante interno de una cuenta (no tributario). NO es boleta ni factura: el documento legal depende de VT-01 (RF-042).
// Solo ordena lo que el servicio ya respondió; no calcula montos nuevos.

const MEDIOS = { efectivo: 'Efectivo', tarjeta: 'Tarjeta', transferencia: 'Transferencia', credito: 'Crédito empresarial' }
export const AVISO_COMPROBANTE = 'Comprobante interno. No es boleta ni factura.'

/** Líneas agrupadas por producto y precio, sin lo cancelado o dado de baja. */
export function lineasComprobante(detalle) {
  const grupos = new Map()
  for (const u of detalle.unidades || []) {
    if (['cancelada', 'baja'].includes(u.estado)) continue
    const k = `${u.producto}|${u.precio_clp}`
    const g = grupos.get(k) || { producto: u.producto, precio_clp: u.precio_clp, cantidad: 0 }
    g.cantidad += u.cantidad || 1
    grupos.set(k, g)
  }
  return [...grupos.values()].map((g) => ({ ...g, subtotal_clp: g.cantidad * g.precio_clp }))
}

/** Pagos que valen: confirmados y no revertidos. El vuelto sale del pago, tal como lo calculó el servicio. */
export function pagosComprobante(detalle) {
  return (detalle.pagos || []).filter((p) => !p.revertido && p.estado === 'confirmado')
    .map((p) => ({ medio: MEDIOS[p.medio] || p.medio, aplicado_clp: p.aplicado_clp, cambio_clp: p.cambio_clp || 0 }))
}

/** Solo se ofrece cuando hay algo cobrado y los montos son definitivos (no estimados, no guardados sin conexión). */
export function puedeImprimir(detalle) {
  return !!detalle && !detalle.local && !detalle.estimado && pagosComprobante(detalle).length > 0
}
