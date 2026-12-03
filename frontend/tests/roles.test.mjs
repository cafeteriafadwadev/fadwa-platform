import { test } from 'node:test'
import assert from 'node:assert/strict'
import { pantallaInicial } from '../lib/roles.js'

test('producción entra a cocina; caja y otros a caja', () => {
  assert.equal(pantallaInicial(['produccion']), '/cocina')
  assert.equal(pantallaInicial(['caja', 'produccion']), '/caja')
  assert.equal(pantallaInicial(['gerencia']), '/caja')
  assert.equal(pantallaInicial(), '/caja')
})
