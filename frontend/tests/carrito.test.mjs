import { test } from 'node:test'
import assert from 'node:assert/strict'
import { agregar, quitar, totalReferencia, aItems, porEstacion } from '../lib/carrito.js'

const cafe = { producto_id: 'P1', nombre: 'Café', precio_clp: 2500, estacion: 'barra', disponible: true }
const sand = { producto_id: 'P2', nombre: 'Sándwich', precio_clp: 5900, estacion: 'cocina', disponible: true }

test('agregar suma cantidad del mismo producto', () => {
  let c = agregar([], cafe)
  c = agregar(c, cafe)
  c = agregar(c, sand)
  assert.deepEqual(aItems(c), [{ producto_id: 'P1', cantidad: 2 }, { producto_id: 'P2', cantidad: 1 }])
  assert.equal(totalReferencia(c), 2 * 2500 + 5900)
})

test('quitar hasta cero elimina la línea', () => {
  const c = quitar(agregar([], cafe), 'P1')
  assert.deepEqual(c, [])
})

test('la carta se agrupa por estación y oculta lo no disponible', () => {
  const g = porEstacion([cafe, sand, { ...cafe, producto_id: 'P3', disponible: false }])
  assert.deepEqual(g.map((x) => x.estacion), ['cocina', 'barra'])
  assert.equal(g[1].productos.length, 1)
})
