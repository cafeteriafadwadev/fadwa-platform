import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ClavesPendientes } from '../lib/claves.js'

test('reintentar la misma intención reusa la clave (no cobra dos veces)', () => {
  let n = 0
  const c = new ClavesPendientes(() => `k${++n}`)
  assert.equal(c.para('pago:CTA-1:4500'), 'k1')
  assert.equal(c.para('pago:CTA-1:4500'), 'k1')
  assert.equal(c.para('pago:CTA-2:4500'), 'k2')
})

test('tras la respuesta del servicio, una nueva intención usa clave nueva', () => {
  let n = 0
  const c = new ClavesPendientes(() => `k${++n}`)
  c.para('comanda:CTA-1')
  c.liberar('comanda:CTA-1')
  assert.equal(c.para('comanda:CTA-1'), 'k2')
})
