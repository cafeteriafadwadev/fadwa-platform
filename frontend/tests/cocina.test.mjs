import { test } from 'node:test'
import assert from 'node:assert/strict'
import { leerParametros } from '../lib/cocina.js'

test('estación y pantalla fija salen de la URL', () => {
  assert.deepEqual(leerParametros('?estacion=barra&pantalla=1'), { estacion: 'barra', pantalla: true })
  assert.deepEqual(leerParametros('?estacion=VITRINA'), { estacion: 'vitrina', pantalla: false })
  assert.deepEqual(leerParametros('?pantalla=si'), { estacion: null, pantalla: true })
})

test('valores desconocidos o vacíos no rompen la pantalla', () => {
  assert.deepEqual(leerParametros('?estacion=bodega&pantalla=0'), { estacion: null, pantalla: false })
  assert.deepEqual(leerParametros(''), { estacion: null, pantalla: false })
  assert.deepEqual(leerParametros(), { estacion: null, pantalla: false })
})
