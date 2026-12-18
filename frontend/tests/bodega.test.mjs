import { test } from 'node:test'
import assert from 'node:assert/strict'
import { problemasLinea, cuerpoLinea, lineaVacia, cantidad, diasHasta, avisoVencimiento, periodoInicial, lineasCompraValidas } from '../lib/bodega.js'
import { problemaCorreccionCantidad, problemaCorreccionImporte, rangoPeriodo, precioVisible, contenidoInsumo, problemaPrecio, TIPOS_TEMPERATURA, rangoTemperatura } from '../lib/bodega.js'
import { textoCambio, edicionEncargo, revisionEncargo } from '../lib/bodega.js'
import { textoPedidoProveedor, enlaceWhatsapp, problemaPedidoProveedor } from '../lib/bodega.js'

const linea = (x) => ({ ...lineaVacia(), insumo_id: 'leche', recibida: '10', ...x })

test('una recepción simple no tiene problemas', () => {
  assert.deepEqual(problemasLinea(linea({})), [])
})

test('rechazo o cuarentena exigen motivo y no pueden superar lo recibido', () => {
  assert.ok(problemasLinea(linea({ cuarentena: '2' })).some((p) => p.includes('motivo')))
  assert.deepEqual(problemasLinea(linea({ cuarentena: '2', motivo: 'abollada' })), [])
  assert.ok(problemasLinea(linea({ rechazada: '8', cuarentena: '3', motivo: 'x' })).some((p) => p.includes('superar')))
})

test('números inválidos, cero y sin insumo se avisan', () => {
  assert.ok(problemasLinea(linea({ recibida: 'diez' })).some((p) => p.includes('mal escrito')))
  assert.ok(problemasLinea(linea({ recibida: '0' })).some((p) => p.includes('mayor que cero')))
  assert.ok(problemasLinea(linea({ insumo_id: '' })).some((p) => p.includes('insumo')))
})

test('el costo vacío no se envía: desconocido, nunca cero', () => {
  const c = cuerpoLinea(linea({ factor: '10', costo_unitario_clp: '' }))
  assert.equal('costo_unitario_clp' in c, false)
  assert.deepEqual(c, { insumo_id: 'leche', recibida: 10, factor: 10 })
  assert.equal(cuerpoLinea(linea({ costo_unitario_clp: '0' })).costo_unitario_clp, 0)
  assert.equal(cuerpoLinea(linea({ recibida: '2,5' })).recibida, 2.5)
})

test('cantidades y vencimientos en palabras', () => {
  assert.equal(cantidad('7.000000', 'porcion'), '7 porc.')
  assert.equal(cantidad('abc', 'g'), '—')
  const hoy = new Date(2026, 11, 3)
  assert.equal(diasHasta('2026-12-05', hoy), 2)
  assert.equal(avisoVencimiento('2026-12-02', hoy), 'vencido')
  assert.equal(avisoVencimiento('2026-12-03', hoy), 'vence hoy')
  assert.equal(avisoVencimiento('2026-12-04', hoy), 'vence en 1 día')
  assert.equal(avisoVencimiento('2026-12-20', hoy), '')
  assert.equal(avisoVencimiento(null, hoy), '')
})

test('el registro de temperaturas abre en los últimos 7 días, cruzando meses', () => {
  assert.deepEqual(periodoInicial(new Date(2026, 11, 3)), { desde: '2026-11-27', hasta: '2026-12-03' })
  assert.deepEqual(periodoInicial(new Date(2027, 0, 2)), { desde: '2026-12-27', hasta: '2027-01-02' })
})

test('órdenes y facturas: insumo, cantidad positiva y precio válido', () => {
  const l = { insumo_id: 'pan', cantidad: '10', precio_unitario_clp: '' }
  assert.equal(lineasCompraValidas([l]), true)
  assert.equal(lineasCompraValidas([l], { precioObligatorio: true }), false)
  assert.equal(lineasCompraValidas([{ ...l, precio_unitario_clp: '300' }], { precioObligatorio: true }), true)
  assert.equal(lineasCompraValidas([{ ...l, cantidad: '0' }]), false)
  assert.equal(lineasCompraValidas([{ ...l, insumo_id: '' }]), false)
  assert.equal(lineasCompraValidas([{ ...l, precio_unitario_clp: '-1' }]), false)
  assert.equal(lineasCompraValidas([]), false)
})

test('montos de reclamo y nota de crédito: enteros positivos, con o sin puntos de miles', async () => {
  const { montoPesos, excedeSaldo } = await import('../lib/bodega.js')
  assert.equal(montoPesos('1.500'), 1500)
  assert.equal(montoPesos('1.234.567'), 1234567)
  assert.equal(montoPesos(' 600 '), 600)
  assert.equal(montoPesos('0'), null)
  assert.equal(montoPesos('12,5'), null)
  assert.equal(montoPesos('-3'), null)
  assert.equal(montoPesos(''), null)
  assert.equal(excedeSaldo(5000, 4000), true)
  assert.equal(excedeSaldo(4000, 4000), false)
  assert.equal(excedeSaldo(5000, null), false) // saldo desconocido: no se inventa un tope
})

test('factor de unidad: positivo, admite coma decimal; cero o texto no', async () => {
  const { factorValido } = await import('../lib/bodega.js')
  assert.equal(factorValido('12'), 12)
  assert.equal(factorValido('0,5'), 0.5)
  assert.equal(factorValido('0'), null)
  assert.equal(factorValido('doce'), null)
  assert.equal(factorValido(''), null)
})

test('solicitud de compra: insumo, cantidad positiva y sin repetir insumo', async () => {
  const { lineasSolicitudValidas } = await import('../lib/bodega.js')
  assert.equal(lineasSolicitudValidas([{ insumo_id: 'pan', cantidad: '30' }]), true)
  assert.equal(lineasSolicitudValidas([{ insumo_id: 'pan', cantidad: '0' }]), false)
  assert.equal(lineasSolicitudValidas([{ insumo_id: '', cantidad: '3' }]), false)
  assert.equal(lineasSolicitudValidas([{ insumo_id: 'pan', cantidad: '1' }, { insumo_id: 'pan', cantidad: '2' }]), false)
  assert.equal(lineasSolicitudValidas([]), false)
})

test('registro de bodega: cantidades con coma y pedido del encargado de compras a líneas de recepción', async () => {
  const { cantidadPositiva, lineasDePedido } = await import('../lib/bodega.js')
  assert.equal(cantidadPositiva('1,5'), 1.5)
  for (const mala of ['', '0', '-2', 'dos']) assert.equal(cantidadPositiva(mala), null)
  const [l, sinFactor] = lineasDePedido({ lineas: [{ insumo_id: 'leche', cantidad: '6.000000', factor: '1000.000000' }, { insumo_id: 'pan', cantidad: '2', factor: null }] })
  assert.deepEqual([l.insumo_id, l.recibida, l.factor], ['leche', '6', '1000'])
  assert.equal(sinFactor.factor, '') // sin configurar: la persona lo escribe
})

test('inventario por ubicación: bodega y cocina por separado, recepción con destino y mes del informe', async () => {
  const { enUbicacion, cuerpoLinea, lineaVacia, mesAnterior } = await import('../lib/bodega.js')
  const p = { ubicaciones: [{ tipo: 'almacen', saldo: '25', disponible: '20' }, { tipo: 'operativa', saldo: '-2', disponible: '-2' }, { tipo: 'almacen', saldo: '5', disponible: '5' }] }
  assert.deepEqual(enUbicacion(p, 'almacen'), { saldo: 30, disponible: 25 })
  assert.deepEqual(enUbicacion(p, 'operativa'), { saldo: -2, disponible: -2 })
  assert.deepEqual(enUbicacion({}, 'almacen'), { saldo: 0, disponible: 0 })
  assert.equal(cuerpoLinea({ ...lineaVacia(), insumo_id: 'leche', recibida: '2', ubicacion_id: 'COCINA' }).ubicacion_id, 'COCINA')
  assert.equal('ubicacion_id' in cuerpoLinea({ ...lineaVacia(), insumo_id: 'leche', recibida: '2' }), false) // el servicio decide
  assert.deepEqual(mesAnterior(new Date(2026, 0, 15)), { anio: 2025, mes: 12 })
  assert.deepEqual(mesAnterior(new Date(2026, 0, 15), true), { anio: 2026, mes: 1 })
})

test('pago a proveedor: comprobante, montos por factura y total', async () => {
  const { problemasPago } = await import('../lib/bodega.js')
  const base = { comprobante: 'T-123', monto: 10000, aplicaciones: [{ monto_clp: 8000, maximo: 8000 }] }
  assert.deepEqual(problemasPago(base), []) // lo que sobra es anticipo
  assert.deepEqual(problemasPago({ ...base, aplicaciones: [] }), [])
  assert.equal(problemasPago({ ...base, comprobante: ' ' }).length, 1)
  assert.equal(problemasPago({ ...base, monto: null }).length, 1)
  assert.equal(problemasPago({ ...base, monto: 7999 }).length, 1)
  assert.equal(problemasPago({ ...base, aplicaciones: [{ monto_clp: 8001, maximo: 8000 }] }).length, 1)
  assert.equal(problemasPago({ ...base, aplicaciones: [{ monto_clp: null, maximo: 8000 }] }).length, 1)
})

test('RF-071: la corrección de supervisor pide cantidad distinta, importe menor y motivo', () => {
  const motivo = 'llegó una caja menos'
  assert.equal(problemaCorreccionCantidad({ nueva: '7', actual: '8.000000', motivo }), null)
  assert.equal(problemaCorreccionCantidad({ nueva: '0', actual: 8, motivo }), null)
  assert.match(problemaCorreccionCantidad({ nueva: '8', actual: '8.000000', motivo }), /ya es/)
  assert.match(problemaCorreccionCantidad({ nueva: '', actual: 8, motivo }), /cantidad/)
  assert.match(problemaCorreccionCantidad({ nueva: '-1', actual: 8, motivo }), /cantidad/)
  assert.match(problemaCorreccionCantidad({ nueva: '7', actual: 8, motivo: 'corto' }), /motivo/)
  assert.equal(problemaCorreccionImporte({ nuevo: '$9.000', reconocido: 10000, motivo }), null)
  assert.match(problemaCorreccionImporte({ nuevo: '10000', reconocido: 10000, motivo }), /rebajar/)
  assert.match(problemaCorreccionImporte({ nuevo: '9000,5', reconocido: 10000, motivo }), /sin decimales/)
  assert.match(problemaCorreccionImporte({ nuevo: '9000', reconocido: 10000, motivo: '' }), /motivo/)
})

test('RF-071: reporte de correcciones del día o del mes', () => {
  assert.deepEqual(rangoPeriodo('dia', '2026-12-13'), { desde: '2026-12-13', hasta: '2026-12-13' })
  assert.deepEqual(rangoPeriodo('mes', '2026-02'), { desde: '2026-02-01', hasta: '2026-02-28' })
  assert.deepEqual(rangoPeriodo('mes', '2028-02'), { desde: '2028-02-01', hasta: '2028-02-29' })
  assert.deepEqual(rangoPeriodo('mes', '2026-12'), { desde: '2026-12-01', hasta: '2026-12-31' })
  assert.equal(rangoPeriodo('dia', ''), null)
  assert.equal(rangoPeriodo('mes', '2026-1'), null)
})

test('RF-075: precios por litro o kilo, como en el comercio', () => {
  assert.deepEqual(precioVisible('1.250000', 'ml'), { valor: 1250, unidad: 'L' })
  assert.deepEqual(precioVisible(8.76, 'g'), { valor: 8760, unidad: 'kg' })
  assert.deepEqual(precioVisible(184, 'u'), { valor: 184, unidad: 'u' })
  assert.equal(precioVisible(null, 'ml'), null)
  assert.equal(contenidoInsumo('0,9', 'ml'), 900)
  assert.equal(contenidoInsumo('30', 'u'), 30)
  assert.equal(contenidoInsumo('0', 'g'), null)
  const base = { insumo: 'leche', precio: '1190', contenido: '1', comercio: 'Unimarc', producto: 'Leche 1 L', fecha: '2026-12-02', hoy: '2026-12-13' }
  assert.equal(problemaPrecio(base), '')
  assert.match(problemaPrecio({ ...base, comercio: ' ' }), /comercio/)
  assert.match(problemaPrecio({ ...base, precio: '0' }), /mayor que cero/)
  assert.match(problemaPrecio({ ...base, fecha: '2027-01-01' }), /futura/)
  assert.equal(problemaPrecio({ insumo: 'leche', precio: '900', contenido: '1', fecha: '2026-12-01' }), '')
})

test('VT-07: rangos sugeridos por tipo de alimento (por confirmar)', () => {
  assert.deepEqual(rangoTemperatura('refrigerado'), { minimo_c: '0', maximo_c: '5' })
  assert.deepEqual(rangoTemperatura('congelado'), { minimo_c: '-30', maximo_c: '-18' })
  assert.deepEqual(rangoTemperatura('caliente'), { minimo_c: '65', maximo_c: '100' })
  assert.equal(rangoTemperatura('otro'), null)
  for (const t of TIPOS_TEMPERATURA) assert.ok(t.minimo < t.maximo, t.id)
})

test('RF-076: revisión de un encargo, solo cantidad y proveedor, con motivo y versión', () => {
  const encargo = { version: 1, proveedor_id: null, lineas: [
    { insumo_id: 'leche', insumo: 'Leche', cantidad: '10' }, { insumo_id: 'pan', insumo: 'Pan', cantidad: '20' }] }
  const ed = edicionEncargo(encargo)
  assert.deepEqual(ed, { leche: { cantidad: '10', destino: '' }, pan: { cantidad: '20', destino: '' } })
  assert.deepEqual(revisionEncargo(encargo, ed, 'nada').problemas, ['No hay cambios: cambia una cantidad o un proveedor.', 'Explica el cambio (mínimo 5 caracteres).'])
  const r = revisionEncargo(encargo, { ...ed, leche: { cantidad: '12', destino: '' }, pan: { cantidad: '20', destino: 'PRV-1' } }, ' más clientes ')
  assert.deepEqual(r.problemas, [])
  assert.deepEqual(r.cuerpo, { lineas: [{ insumo_id: 'leche', cantidad: 12 }, { insumo_id: 'pan', cantidad: 20, proveedor_id: 'PRV-1' }],
    motivo: 'más clientes', version_esperada: 1 })
  assert.match(revisionEncargo(encargo, { ...ed, leche: { cantidad: '0', destino: '' } }, 'motivo largo').problemas[0], /mayor que cero/)
  assert.equal(textoCambio({ insumo: 'Leche', unidad: 'ml', cantidad: ['10', '12'], destino: ['Encargado de compras', 'Verdulería'] }),
    'Leche: 10 → 12 · Encargado de compras → Verdulería')
})

test('pedido al proveedor directo por su página o por WhatsApp: el mensaje se arma, no se envía (ADR-0022)', () => {
  const encargo = { version: 2, lineas: [{ insumo: 'Café en grano', cantidad: '3' }, { insumo: 'Torta', cantidad: '1500' }] }
  const texto = textoPedidoProveedor(encargo, 'CENTRO')
  assert.equal(texto, 'Hola, somos Cafetería Fadwa, local CENTRO. Queremos hacer este pedido (versión 2, reemplaza la anterior):\n- Café en grano: 3\n- Torta: 1.500\nGracias.')
  const enlace = enlaceWhatsapp('+56 9 0000 0001', 'Hola & chao')
  assert.equal(enlace, 'https://wa.me/56900000001?text=Hola%20%26%20chao')
  assert.equal(problemaPedidoProveedor({ canal: 'web', sitio: 'https://proveedor.example/pedidos' }), null)
  assert.match(problemaPedidoProveedor({ canal: 'web', sitio: 'proveedor.example' }), /https/)
  assert.match(problemaPedidoProveedor({ canal: 'whatsapp', whatsapp: '123' }), /código del país/)
  assert.equal(problemaPedidoProveedor({ canal: '' }), null)
})
