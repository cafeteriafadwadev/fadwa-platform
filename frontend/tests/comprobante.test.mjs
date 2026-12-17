import { test } from 'node:test'
import assert from 'node:assert/strict'
import { lineasComprobante, pagosComprobante, puedeImprimir } from '../lib/comprobante.js'

const detalle = {
  unidades: [
    { producto: 'Espresso', precio_clp: 2200, estado: 'entregada' },
    { producto: 'Espresso', precio_clp: 2200, estado: 'enviada' },
    { producto: 'Pie de limón', precio_clp: 3300, estado: 'cancelada' },
    { producto: 'Jugo', precio_clp: 3500, estado: 'baja' },
    { producto: 'Sándwich', precio_clp: 5900, estado: 'preparada' },
  ],
  pagos: [
    { medio: 'efectivo', aplicado_clp: 10300, cambio_clp: 700, estado: 'confirmado', revertido: false },
    { medio: 'tarjeta', aplicado_clp: 500, cambio_clp: 0, estado: 'confirmado', revertido: true },
    { medio: 'tarjeta', aplicado_clp: 900, cambio_clp: 0, estado: 'pendiente', revertido: false },
  ],
}

test('agrupa por producto y precio y deja fuera lo cancelado y lo dado de baja', () => {
  assert.deepEqual(lineasComprobante(detalle), [
    { producto: 'Espresso', precio_clp: 2200, cantidad: 2, subtotal_clp: 4400 },
    { producto: 'Sándwich', precio_clp: 5900, cantidad: 1, subtotal_clp: 5900 },
  ])
})

test('solo cuentan los pagos confirmados y no revertidos, con su vuelto', () => {
  assert.deepEqual(pagosComprobante(detalle), [{ medio: 'Efectivo', aplicado_clp: 10300, cambio_clp: 700 }])
})

test('no se ofrece sin pagos, estimado o guardado sin conexión', () => {
  assert.equal(puedeImprimir(detalle), true)
  assert.equal(puedeImprimir({ ...detalle, estimado: true }), false)
  assert.equal(puedeImprimir({ ...detalle, local: true }), false)
  assert.equal(puedeImprimir({ unidades: [], pagos: [] }), false)
  assert.equal(puedeImprimir(null), false)
})
