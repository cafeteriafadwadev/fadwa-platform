import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  abonoCreditoValido,
  decimalEnRango,
  enteroPositivo,
  etiquetaDisponibilidad,
  fuenteMercadoValida,
  lineaGetnetValida,
  necesidadFinanciamientoValida,
  ofertaFinanciamientoValida,
  periodoValido,
  promocionValida,
  senalMercadoValida,
  simulacionValida,
} from '../lib/gestion.js'

test('enteroPositivo y decimalEnRango validan formatos chilenos sin inventar ceros', () => {
  assert.equal(enteroPositivo('12.500'), 12500)
  assert.equal(enteroPositivo('0'), null)
  assert.equal(enteroPositivo('0', true), 0)
  assert.equal(enteroPositivo('abc'), null)
  assert.equal(decimalEnRango('25,5', 0, 100, true, true), 25.5)
  assert.equal(decimalEnRango('0', 0, 100, true, true), null)
  assert.equal(decimalEnRango('100', 0, 100, true, true), null)
})

test('simulacionValida y promocionValida validan entradas de RF-081 y RF-082', () => {
  assert.equal(simulacionValida({ precio1: '3000', unidades1: '100', precio2: '3300', unidades2: '90', costo: '', benchmark: '3200' }), true)
  assert.equal(simulacionValida({ precio1: '0', unidades1: '100', precio2: '3300', unidades2: '90' }), false)
  assert.equal(promocionValida({ producto_id: 'torta-1', descuento: '20', demanda: '2', incremento: '50' }), true)
  assert.equal(promocionValida({ producto_id: '', descuento: '20', demanda: '2', incremento: '50' }), false)
  assert.equal(promocionValida({ producto_id: 'torta-1', descuento: '100', demanda: '2', incremento: '50' }), false)
})

test('validaciones de financiamiento (RF-005) y etiquetas de disponibilidad (SDD-12)', () => {
  assert.equal(necesidadFinanciamientoValida({ titulo: 'Horno', monto: '2.500.000', motivo: 'Ampliación cocina' }), true)
  assert.equal(necesidadFinanciamientoValida({ titulo: '', monto: '2500000', motivo: 'x' }), false)
  assert.equal(ofertaFinanciamientoValida({ entidad: 'Banco A', monto: '2500000', plazo: '24', tasaBps: '1200', vigenteHasta: '2027-01-31' }), true)
  assert.equal(ofertaFinanciamientoValida({ entidad: 'Banco A', monto: '2500000', plazo: '700', tasaBps: '1200', vigenteHasta: '2027-01-31' }), false)
  assert.equal(etiquetaDisponibilidad('quiebre_stock'), 'Quiebre de stock')
  assert.equal(etiquetaDisponibilidad('disponible_sin_ventas'), 'Disponible (0 ventas)')
})

test('validaciones de integraciones simuladas: período, línea Getnet (RF-041) y abono crédito (RF-014)', () => {
  assert.equal(periodoValido('2026-12'), true)
  assert.equal(periodoValido('2026-13'), false)
  assert.equal(lineaGetnetValida({ fecha_liquidacion: '2026-12-18', referencia: 'GTX-1', monto_clp: '15.000', comision_clp: '300' }), true)
  assert.equal(lineaGetnetValida({ fecha_liquidacion: '2026-12-18', referencia: '', monto_clp: '15000', comision_clp: '0' }), false)
  assert.equal(abonoCreditoValido({ factura_id: 'FAC-1', monto_clp: '50.000', referencia: 'TRF-01' }), true)
  assert.equal(abonoCreditoValido({ factura_id: 'FAC-1', monto_clp: '50.000', referencia: 'ab' }), false)
})

test('validaciones de mercado autorizado: fuente api_oficial/manual y señal comercial (RF-077, RF-085)', () => {
  assert.equal(fuenteMercadoValida({
    competidor_id: 'CMP-1', url: 'https://cafe.example/api/menu', metodo: 'api_oficial',
    responsable: 'Admin', licencia: 'Uso comercial', vigencia_hasta: '2027-06-01',
  }), true)
  assert.equal(fuenteMercadoValida({
    competidor_id: 'CMP-1', url: 'https://cafe.example/osint', metodo: 'osintgram_experimental',
    responsable: 'Admin', licencia: 'Uso comercial', vigencia_hasta: '2027-06-01',
  }), false)
  assert.equal(senalMercadoValida({
    observacion_id: 'OBS-1', categoria: 'frios', producto_nombre: 'Iced Latte', precio_clp: '3.800', confianza: '0.85',
  }), true)
  assert.equal(senalMercadoValida({
    observacion_id: 'OBS-1', categoria: 'frios', producto_nombre: 'Iced Latte', precio_clp: '', confianza: '0.6',
  }), true)
  assert.equal(senalMercadoValida({
    observacion_id: 'OBS-1', categoria: 'frios', producto_nombre: 'Iced Latte', precio_clp: '0', confianza: '0.8',
  }), false)
})
