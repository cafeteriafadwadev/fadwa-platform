import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ColaSinConexion, almacenEnMemoria } from '../lib/cola.js'

// Servicio simulado con la misma regla que el real: una clave = un resultado.
function servicioFalso() {
  const porClave = new Map()
  const s = { cuentas: 0, comandas: 0, lineas: 0, red: true, perderRespuesta: false, cerradas: new Set() }
  s.enviar = async (ruta, cuerpo, clave) => {
    if (!s.red) throw new Error('sin red')
    if (!porClave.has(clave)) {
      let r
      if (ruta === '/cafeteria/cuentas') r = { estado: 200, datos: { cuenta_id: `CTA-${++s.cuentas}` } }
      else if (s.cerradas.has(ruta.split('/')[3])) r = { estado: 409, datos: { detail: { codigo: 'transicion_invalida' } } }
      else if (ruta.endsWith('/lineas')) { s.lineas += cuerpo.items.length; r = { estado: 200, datos: {} } }
      else { s.comandas += 1; r = { estado: 200, datos: { comanda_id: `COM-${s.comandas}` } } }
      porClave.set(clave, r)
    }
    if (s.perderRespuesta) { s.perderRespuesta = false; throw new Error('respuesta perdida') }
    return porClave.get(clave)
  }
  return s
}

function cola() {
  let n = 0
  return new ColaSinConexion(almacenEnMemoria(), 'cola-test', () => `id-${++n}`)
}

test('CP-06.03: comanda sin internet, sincronizada dos veces, queda una sola', async () => {
  const s = servicioFalso()
  const c = cola()
  const ref = c.nuevaCuentaLocal()
  c.encolar('abrir', ref, { sucursal_id: 'CENTRO', modalidad: 'ordinaria', mesa_id: 'M1' })
  c.encolar('lineas', ref, { items: [{ producto_id: 'cafe', cantidad: 2 }] })
  c.encolar('comanda', ref)
  const copia = c.pendientes()

  const r1 = await c.sincronizar(s.enviar)
  assert.deepEqual([r1.enviados, r1.pendientes, r1.conflictos], [3, 0, 0])

  // Segundo envío de la misma cola (otra pestaña, o reintento tras corte).
  const otra = cola()
  otra._guardar({ items: copia, conflictos: [], mapa: {} }) // mismos ids = mismas claves
  await otra.sincronizar(s.enviar)

  assert.equal(s.cuentas, 1)
  assert.equal(s.comandas, 1)
  assert.equal(s.lineas, 1)
})

test('sin red se detiene y conserva todo; al volver reenvía con las mismas claves', async () => {
  const s = servicioFalso()
  const c = cola()
  c.encolar('lineas', 'CTA-9', { items: [{ producto_id: 'cafe', cantidad: 1 }] })
  c.encolar('comanda', 'CTA-9')
  s.red = false
  const r = await c.sincronizar(s.enviar)
  assert.deepEqual([r.enviados, r.pendientes], [0, 2])
  const claves = c.pendientes().map((i) => i.id)

  s.red = true
  s.perderRespuesta = true // el servicio procesó, pero la respuesta no llegó
  await c.sincronizar(s.enviar)
  assert.deepEqual(c.pendientes().map((i) => i.id), claves)
  await c.sincronizar(s.enviar)
  assert.equal(c.pendientes().length, 0)
  assert.equal(s.lineas, 1)
  assert.equal(s.comandas, 1)
})

test('un rechazo queda visible como conflicto y arrastra lo que dependía de la cuenta local', async () => {
  const s = servicioFalso()
  s.enviar = ((orig) => async (ruta, cuerpo, clave) =>
    ruta === '/cafeteria/cuentas' ? { estado: 403, datos: { detail: 'sin permiso' } } : orig(ruta, cuerpo, clave))(s.enviar)
  const c = cola()
  const ref = c.nuevaCuentaLocal()
  c.encolar('abrir', ref, {})
  c.encolar('comanda', ref)
  const r = await c.sincronizar(s.enviar)
  assert.equal(r.conflictos, 2)
  assert.equal(s.comandas, 0)
  c.descartarConflicto(c.conflictos()[0].id)
  assert.equal(c.conflictos().length, 1)
})

test('cuenta cerrada por otra caja mientras se estaba sin conexión: conflicto, no se pierde', async () => {
  const s = servicioFalso()
  s.cerradas.add('CTA-5')
  const c = cola()
  c.encolar('lineas', 'CTA-5', { items: [{ producto_id: 'pie', cantidad: 1 }] })
  const r = await c.sincronizar(s.enviar)
  assert.equal(r.conflictos, 1)
  assert.equal(c.conflictos()[0].datos.detail.codigo, 'transicion_invalida')
})

test('los cobros no se pueden encolar', () => {
  assert.throws(() => cola().encolar('pago', 'CTA-1', {}), /no encolable/)
})
