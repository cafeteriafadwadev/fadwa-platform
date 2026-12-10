import { test } from 'node:test'
import assert from 'node:assert/strict'
import { enlaceSeguro, etiquetaAvisos } from '../lib/avisos_texto.js'

test('el botón de avisos muestra cuántos faltan por leer', () => {
  assert.equal(etiquetaAvisos(0), 'Avisos')
  assert.equal(etiquetaAvisos(3), 'Avisos (3)')
  assert.equal(etiquetaAvisos(150), 'Avisos (99+)')
})

test('un aviso solo lleva a pantallas de la propia aplicación', () => {
  assert.equal(enlaceSeguro('/efectivo'), '/efectivo')
  assert.equal(enlaceSeguro('https://otro.sitio'), '/')
  assert.equal(enlaceSeguro('//otro.sitio'), '/')
  assert.equal(enlaceSeguro('javascript:alert(1)'), '/')
  assert.equal(enlaceSeguro(null), '/')
})

import { claveABytes, estadoNotificaciones } from '../lib/avisos_texto.js'

test('la clave del servidor se convierte a los 65 bytes que pide el teléfono', () => {
  const clave = 'BA' + 'A'.repeat(85) // 87 caracteres base64url = 65 bytes
  const bytes = claveABytes(clave)
  assert.equal(bytes.length, 65)
  assert.equal(bytes[0], 4)
})

test('qué ofrece cada teléfono para las notificaciones', () => {
  const base = { tieneSW: true, tienePush: true, permiso: 'default', esIphone: false, instalada: false }
  assert.equal(estadoNotificaciones(base), 'disponible') // Android con Chrome, aunque no esté instalada
  assert.equal(estadoNotificaciones({ ...base, esIphone: true }), 'instalar_iphone') // iPhone exige la app en la pantalla de inicio
  assert.equal(estadoNotificaciones({ ...base, esIphone: true, instalada: true }), 'disponible')
  assert.equal(estadoNotificaciones({ ...base, permiso: 'denied' }), 'bloqueado')
  assert.equal(estadoNotificaciones({ ...base, tienePush: false }), 'no_soportado')
})
