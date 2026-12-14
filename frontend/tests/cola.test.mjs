import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ColaSinConexion, almacenEnMemoria, estimarCuenta } from '../lib/cola.js'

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

test('un tipo desconocido no se encola; abrir turno y cancelar exigen su dato', () => {
  assert.throws(() => cola().encolar('borrar', 'CTA-1', {}), /no encolable/)
  assert.throws(() => cola().encolar('turno_abrir', 'turno-local:1', {}), /sucursal/)
  assert.throws(() => cola().encolar('cancelacion', 'CTA-1', {}), /unidad/)
})

test('Gerencia 2026-12-14: todo sin internet. Turno, cuenta, cobro y cierre llegan en orden, con su hora y sin duplicar', async () => {
  const vistos = []
  const porClave = new Map()
  let n = 0
  const enviar = async (ruta, cuerpo, clave, ocurrido) => {
    if (!porClave.has(clave)) {
      vistos.push({ ruta, ocurrido })
      const datos = ruta.endsWith('/turnos') ? { turno_id: `TUR-${++n}` } : ruta === '/cafeteria/cuentas' ? { cuenta_id: `CTA-${++n}` } : {}
      porClave.set(clave, { estado: 200, datos })
    }
    return porClave.get(clave)
  }
  let minuto = 0
  const c = new ColaSinConexion(almacenEnMemoria(), 'cola', (() => { let k = 0; return () => `id-${++k}` })(),
    () => new Date(Date.UTC(2026, 11, 14, 22, minuto++)))
  const turno = c.nuevoTurnoLocal()
  c.encolar('turno_abrir', turno, { fondo_inicial_clp: 20000 }, undefined, { sucursal: 'CENTRO' })
  const cuenta = c.nuevaCuentaLocal()
  c.encolar('abrir', cuenta, { sucursal_id: 'CENTRO', modalidad: 'ordinaria', mesa_id: 'M1' })
  c.encolar('lineas', cuenta, { items: [{ producto_id: 'cafe', cantidad: 2 }] })
  c.encolar('pago', cuenta, { medio: 'efectivo', monto_clp: 5000, referencia_externa: 'EF-1' })
  c.encolar('cancelacion', 'CTA-77', { motivo: 'cliente se fue' }, undefined, { unidad: 'UNI-9' })
  c.encolar('movimiento', turno, { tipo: 'retiro', monto_clp: 10000, motivo: 'Depósito' })
  c.encolar('turno_cierre', turno, { arqueo: { 10000: 1 } })
  const copia = c.pendientes()
  const r = await c.sincronizar(enviar)
  assert.deepEqual([r.enviados, r.pendientes, r.conflictos], [7, 0, 0])
  assert.deepEqual(vistos.map((v) => v.ruta), ['/cafeteria/caja/CENTRO/turnos', '/cafeteria/cuentas', '/cafeteria/cuentas/CTA-2/lineas',
    '/cafeteria/cuentas/CTA-2/pagos', '/cafeteria/unidades/UNI-9/cancelacion', '/cafeteria/caja/turnos/TUR-1/movimientos',
    '/cafeteria/caja/turnos/TUR-1/cierre'])
  assert.equal(vistos[0].ocurrido, '2026-12-14T22:00:00.000Z') // la hora en que se hizo, no la del envío
  assert.equal(c.resuelto(turno), 'TUR-1')
  const otra = new ColaSinConexion(almacenEnMemoria(), 'otra')
  otra._guardar({ items: copia, conflictos: [], mapa: {} })
  await otra.sincronizar(enviar)
  assert.equal(vistos.length, 7) // reenviar todo no duplica nada
})

test('con la sesión vencida se detiene sin perder nada y pide volver a ingresar', async () => {
  const c = cola()
  c.encolar('pago', 'CTA-1', { medio: 'tarjeta', monto_clp: 3000, referencia_externa: 'V-1' })
  const r = await c.sincronizar(async () => ({ estado: 401, datos: {} }))
  assert.deepEqual([r.enviados, r.pendientes, r.conflictos, r.requiereIngreso], [0, 1, 0, true])
})

test('si el turno abierto sin conexión es rechazado, sus movimientos y su cierre quedan como conflicto', async () => {
  const c = cola()
  const turno = c.nuevoTurnoLocal()
  c.encolar('turno_abrir', turno, { fondo_inicial_clp: 0 }, undefined, { sucursal: 'CENTRO' })
  c.encolar('turno_cierre', turno, { arqueo: { 1000: 1 } })
  const r = await c.sincronizar(async () => ({ estado: 409, datos: { detail: { codigo: 'transicion_invalida' } } }))
  assert.equal(r.conflictos, 2)
})

test('saldo estimado sin conexión: lo último del servicio más lo guardado, con la última carta', () => {
  const carta = [{ producto_id: 'cafe', precio_clp: 2200 }, { producto_id: 'pie', precio_clp: 3300 }]
  const detalle = { total_clp: 3300, pagado_clp: 0, unidades: [{ unidad_id: 'U1', precio_clp: 3300 }] }
  const items = [
    { tipo: 'lineas', cuerpo: { items: [{ producto_id: 'cafe', cantidad: 2 }] } },
    { tipo: 'cancelacion', unidad: 'U1', cuerpo: {} },
    { tipo: 'pago', cuerpo: { medio: 'efectivo', monto_clp: 5000 } },
  ]
  assert.deepEqual(estimarCuenta(detalle, items, carta), { total_clp: 4400, pagado_clp: 4400, saldo_clp: 0 })
  const local = { local: true }
  assert.deepEqual(estimarCuenta(local, items.slice(0, 1), carta), { total_clp: 4400, pagado_clp: 0, saldo_clp: 4400 })
  // Un producto que no está en la carta guardada deja el total desconocido, nunca en cero.
  assert.equal(estimarCuenta(local, [{ tipo: 'lineas', cuerpo: { items: [{ producto_id: 'nuevo', cantidad: 1 }] } }], carta).total_clp, null)
})
