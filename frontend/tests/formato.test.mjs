import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pesos, minutosDesde, nombreEstado } from '../lib/formato.js'

test('pesos en formato chileno sin decimales', () => {
  assert.match(pesos(4500), /^\$\s?4\.500$/)
})

test('un monto desconocido nunca se muestra como cero', () => {
  assert.equal(pesos(null), 'sin dato')
  assert.equal(pesos(undefined), 'sin dato')
})

test('minutos de espera desde el envío a cocina', () => {
  const ahora = Date.parse('2026-12-03T12:10:30Z')
  assert.equal(minutosDesde('2026-12-03T12:00:00Z', ahora), 10)
  assert.equal(minutosDesde('no es fecha', ahora), null)
})

test('estados con nombre para el equipo', () => {
  assert.equal(nombreEstado('preparada'), 'Lista para entregar')
})
