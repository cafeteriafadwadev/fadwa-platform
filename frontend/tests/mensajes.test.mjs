import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mensajeError } from '../lib/mensajes.js'

test('conflicto de versión se explica en palabras del equipo', () => {
  assert.match(mensajeError(409, { detail: { codigo: 'conflicto_version', detalle: 'x' } }), /Otra persona/)
})

test('segundo factor y TOTP', () => {
  assert.match(mensajeError(403, { detail: { codigo: 'segundo_factor_requerido' } }), /dos pasos/)
  assert.match(mensajeError(401, { detail: 'codigo_totp_requerido' }), /código/)
})

test('errores genéricos por estado', () => {
  assert.match(mensajeError(404, {}), /No existe/)
  assert.match(mensajeError(500, {}), /no se duplicará/)
})
