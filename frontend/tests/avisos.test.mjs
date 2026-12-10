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
