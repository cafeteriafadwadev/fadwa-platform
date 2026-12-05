// Selección de productos en caja antes de agregarlos a la cuenta.
// Funciones puras: el precio que vale es el que congela el servicio; aquí
// solo se muestra una suma de referencia con los precios de la carta.

export function agregar(carrito, producto) {
  const i = carrito.findIndex((x) => x.producto_id === producto.producto_id)
  if (i < 0) return [...carrito, { producto_id: producto.producto_id, nombre: producto.nombre, precio_clp: producto.precio_clp, cantidad: 1 }]
  return carrito.map((x, j) => (j === i ? { ...x, cantidad: x.cantidad + 1 } : x))
}

export function quitar(carrito, productoId) {
  return carrito
    .map((x) => (x.producto_id === productoId ? { ...x, cantidad: x.cantidad - 1 } : x))
    .filter((x) => x.cantidad > 0)
}

export function totalReferencia(carrito) {
  return carrito.reduce((s, x) => s + x.precio_clp * x.cantidad, 0)
}

/** Cuerpo de POST /cafeteria/cuentas/{id}/lineas. */
export function aItems(carrito) {
  return carrito.map((x) => ({ producto_id: x.producto_id, cantidad: x.cantidad }))
}

/** Agrupa la carta por estación, en el orden cocina, barra, vitrina. */
export function porEstacion(carta) {
  const orden = ['cocina', 'barra', 'vitrina']
  const grupos = {}
  for (const p of carta) {
    if (!p.disponible) continue
    ;(grupos[p.estacion] ||= []).push(p)
  }
  return orden.filter((e) => grupos[e]).map((e) => ({ estacion: e, productos: grupos[e] }))
}
