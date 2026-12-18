import { test } from 'node:test'
import assert from 'node:assert/strict'
import { precioDeTexto, problemaPrecio, resumenPendiente, textoCanalQr } from '../lib/carta.js'

test('precio: enteros en pesos con o sin puntos de miles; nada de decimales, cero ni letras', () => {
  assert.equal(precioDeTexto('2500'), 2500)
  assert.equal(precioDeTexto('$ 2.500'), 2500)
  for (const malo of ['', '0', '-100', '12,5', '12.5x', 'abc', '1e3', null, undefined, '1234567890']) assert.equal(precioDeTexto(malo), null, String(malo))
})

test('un precio vacío no muestra error todavía; uno mal escrito sí', () => {
  assert.equal(problemaPrecio(''), '')
  assert.equal(problemaPrecio('2500'), '')
  assert.match(problemaPrecio('dos mil'), /pesos/)
})

test('resumen de lo pendiente de publicar', () => {
  assert.match(resumenPendiente({ revision: null, pendientes: 3 }), /Todavía no hay/)
  assert.match(resumenPendiente({ revision: { numero: 2 }, pendientes: 0 }), /al día/)
  assert.equal(resumenPendiente({ revision: { numero: 2 }, pendientes: 1 }), '1 producto con cambios sin publicar.')
  assert.equal(resumenPendiente({ revision: { numero: 2 }, pendientes: 2 }), '2 productos con cambios sin publicar.')
})

test('canal QR: sin emitir, abierto, cerrado o bloqueado', () => {
  assert.equal(textoCanalQr({ emitido: false }), 'Sin QR emitido')
  assert.equal(textoCanalQr({ emitido: true, canal: 'abierto', bloqueada: false }), 'Abierto')
  assert.equal(textoCanalQr({ emitido: true, canal: 'cerrado', bloqueada: false }), 'Cerrado')
  assert.match(textoCanalQr({ emitido: true, canal: 'abierto', bloqueada: true }), /Bloqueada/)
})
