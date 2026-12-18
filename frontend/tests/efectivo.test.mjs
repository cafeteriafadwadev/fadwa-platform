import { test } from 'node:test'
import assert from 'node:assert/strict'
import { aplicacionesValidas, conciliacionValida, montoEnteroPositivo } from '../lib/efectivo.js'

test('montos de efectivo: enteros en pesos, con puntos de miles, sin decimales', () => {
  assert.equal(montoEnteroPositivo('30.000'), 30000)
  assert.equal(montoEnteroPositivo('0'), null)
  assert.equal(montoEnteroPositivo('0', true), 0)
  assert.equal(montoEnteroPositivo('12,5'), null)
  assert.equal(montoEnteroPositivo('-5'), null)
  assert.equal(montoEnteroPositivo(''), null)
})

test('un depósito no puede aplicar más de lo que está en custodia', () => {
  assert.equal(aplicacionesValidas([]), false)
  assert.equal(aplicacionesValidas([{ monto_clp: 30000, maximo: 30000 }]), true)
  assert.equal(aplicacionesValidas([{ monto_clp: 30001, maximo: 30000 }]), false)
  assert.equal(aplicacionesValidas([{ monto_clp: null, maximo: 30000 }]), false)
})

test('conciliación bancaria exige referencia >= 3 y nota >= 10 cuando hay diferencia (RF-074)', () => {
  assert.equal(conciliacionValida(30000, '30.000', 'CARTOLA-1', ''), true)
  assert.equal(conciliacionValida(30000, '30000', 'AB', ''), false)
  assert.equal(conciliacionValida(30000, '29500', 'CARTOLA-1', 'corta'), false)
  assert.equal(conciliacionValida(30000, '29500', 'CARTOLA-1', 'Comisión bancaria caja vecina'), true)
})
