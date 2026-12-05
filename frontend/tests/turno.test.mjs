import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  montoEntero, cuerpoArqueo, totalConteo, problemasApertura, problemasMovimiento, cuerpoMovimiento,
  problemasCierre, cuerpoCierre, nombreMovimiento, DENOMINACIONES,
} from '../lib/turno.js'

test('montos en pesos: enteros, con puntos de miles, vacío o mal escrito', () => {
  assert.equal(montoEntero('20.000'), 20000)
  assert.equal(montoEntero(' 500 '), 500)
  assert.equal(montoEntero(''), '')
  assert.equal(montoEntero('10,5'), null)
  assert.equal(montoEntero('-3'), null)
  assert.equal(montoEntero('mil'), null)
})

test('el arqueo suma por denominación y no envía lo vacío', () => {
  const conteo = { 20000: '1', 2000: '2', 500: '', 10: '0' }
  assert.equal(totalConteo(conteo), 24000)
  assert.deepEqual(cuerpoArqueo(conteo), { 20000: 1, 2000: 2, 10: 0 })
  assert.equal(totalConteo({ 1000: 'dos' }), null)
  assert.equal(DENOMINACIONES[0], 20000)
})

test('apertura: fondo obligatorio y nota si no cuadra con lo entregado', () => {
  assert.deepEqual(problemasApertura({ fondo: '0', nota: '' }, null), [])
  assert.ok(problemasApertura({ fondo: '', nota: '' }, null).length)
  const entrega = { monto_clp: 3500 }
  assert.deepEqual(problemasApertura({ fondo: '3.500', nota: '' }, entrega), [])
  assert.ok(problemasApertura({ fondo: '3000', nota: 'corto' }, entrega).some((p) => p.includes('nota')))
  assert.deepEqual(problemasApertura({ fondo: '3000', nota: 'Faltaban $500 en el sobre' }, entrega), [])
})

test('movimientos: monto, motivo y receptor del retiro', () => {
  assert.deepEqual(problemasMovimiento({ tipo: 'egreso', monto: '3000', motivo: 'Hielo' }), [])
  assert.ok(problemasMovimiento({ tipo: 'retiro', monto: '1000', motivo: 'Depósito', receptor: '' }).some((p) => p.includes('quién')))
  assert.ok(problemasMovimiento({ tipo: 'ingreso', monto: '0', motivo: 'xxx' }).some((p) => p.includes('mayor')))
  assert.deepEqual(cuerpoMovimiento({ tipo: 'retiro', monto: '10.000', motivo: ' Depósito ', respaldo: '', receptor: 'Enrique' }),
    { tipo: 'retiro', monto_clp: 10000, motivo: 'Depósito', custodio_receptor: 'Enrique' })
  assert.equal('custodio_receptor' in cuerpoMovimiento({ tipo: 'egreso', monto: '1', motivo: 'xyz', receptor: 'X' }), false)
})

test('cierre: diferencia exige justificación y el retiro exige receptor', () => {
  const base = { conteo: { 20000: '1', 2000: '2' }, tarjeta: '', transferencia: '', justificacion: '', retiro: '', receptor: '' }
  assert.deepEqual(problemasCierre(base, 24000, { tarjeta: 0 }), [])
  assert.ok(problemasCierre(base, 24500).some((p) => p.includes('justifícalas')))
  assert.deepEqual(problemasCierre({ ...base, justificacion: 'Faltan $500, se revisa' }, 24500), [])
  assert.ok(problemasCierre({ ...base, tarjeta: '3000' }, 24000, { tarjeta: 4000 }).some((p) => p.includes('justifícalas')))
  assert.ok(problemasCierre({ ...base, retiro: '20000' }, 24000).some((p) => p.includes('quién')))
  assert.ok(problemasCierre({ ...base, retiro: '30000', receptor: 'Enrique' }, 24000).some((p) => p.includes('superar')))
  assert.ok(problemasCierre({ ...base, conteo: {} }, 0).some((p) => p.includes('Cuenta')))
})

test('cuerpo del cierre: solo lo declarado y el retiro con receptor', () => {
  const c = cuerpoCierre({ conteo: { 10000: '1' }, tarjeta: '4.000', transferencia: '', justificacion: '', retiro: '5000', receptor: 'Enrique', respaldo: 'sobre 8' })
  assert.deepEqual(c, { arqueo: { 10000: 1 }, declarado: { tarjeta: 4000 }, retiro_al_cierre: { monto_clp: 5000, custodio_receptor: 'Enrique', respaldo: 'sobre 8' } })
  assert.equal(nombreMovimiento('reversa_cobro'), 'Devolución')
})
