import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pantallaInicial, pantallasPara } from '../lib/roles.js'

test('producción entra a cocina; caja y otros a caja; bodega a bodega', () => {
  assert.equal(pantallaInicial(['produccion']), '/cocina')
  assert.equal(pantallaInicial(['caja', 'produccion']), '/caja')
  assert.equal(pantallaInicial(['gerencia']), '/caja')
  assert.equal(pantallaInicial(['bodega']), '/bodega')
  assert.equal(pantallaInicial(['compras']), '/bodega') // encargado de compras
  assert.equal(pantallaInicial(['supervisor']), '/bodega') // corrige lo recibido y las facturas (RF-071)
  assert.equal(pantallaInicial(), '/caja')
})

test('el menú muestra solo las pantallas del rol', () => {
  assert.deepEqual(pantallasPara(['bodega']).map((p) => p.ruta), ['/bodega'])
  assert.deepEqual(pantallasPara(['caja']).map((p) => p.ruta), ['/caja', '/bodega'])
  assert.deepEqual(pantallasPara(['administracion']).map((p) => p.ruta), ['/caja', '/cocina', '/bodega', '/efectivo', '/carta', '/gestion'])
  assert.deepEqual(pantallasPara(['gerencia']).map((p) => p.ruta), ['/caja', '/cocina', '/bodega', '/efectivo', '/carta', '/gestion'])
  assert.deepEqual(pantallasPara(['finanzas']).map((p) => p.ruta), ['/bodega', '/efectivo', '/gestion'])
  assert.deepEqual(pantallasPara(['auditoria']).map((p) => p.ruta), ['/efectivo', '/gestion'])
  assert.deepEqual(pantallasPara(['compras']).map((p) => p.ruta), ['/bodega', '/efectivo']) // encargado de compras
  assert.deepEqual(pantallasPara(['produccion']).map((p) => p.ruta), ['/cocina', '/bodega']) // cocina pide compras
  assert.deepEqual(pantallasPara([]), [])
})
