// Turno de caja (Incremento 3): validación de formularios y armado de cuerpos.
// El servicio calcula lo esperado y las diferencias; aquí solo se suma el conteo
// del arqueo como vista previa para quien cuenta. Sin dependencias del navegador.

export const DENOMINACIONES = [20000, 10000, 5000, 2000, 1000, 500, 100, 50, 10]
export const MIN_JUSTIFICACION = 10

/** Texto de un campo de pesos → entero, '' si está vacío, null si está mal escrito. Acepta «20.000». */
export function montoEntero(texto) {
  const t = String(texto ?? '').trim().replace(/\./g, '')
  if (t === '') return ''
  if (!/^\d+$/.test(t)) return null
  return Number(t)
}

/** Conteo {denominación: texto} → cuerpo del arqueo con cantidades enteras; ignora lo vacío. */
export function cuerpoArqueo(conteo = {}) {
  const cuerpo = {}
  for (const [denominacion, texto] of Object.entries(conteo)) {
    const n = montoEntero(texto)
    if (n === '') continue
    cuerpo[String(denominacion)] = n
  }
  return cuerpo
}

/** Suma del conteo (vista previa). null si alguna cantidad está mal escrita. */
export function totalConteo(conteo = {}) {
  let total = 0
  for (const [denominacion, texto] of Object.entries(conteo)) {
    const n = montoEntero(texto)
    if (n === null) return null
    if (n === '') continue
    total += Number(denominacion) * n
  }
  return total
}

export function problemasApertura({ fondo, nota }, entregaPendiente) {
  const p = []
  const f = montoEntero(fondo)
  if (f === '' || f === null) p.push('Escribe el fondo inicial en pesos (puede ser 0).')
  if (entregaPendiente && typeof f === 'number' && f !== entregaPendiente.monto_clp && (nota || '').trim().length < MIN_JUSTIFICACION) {
    p.push(`El turno anterior entregó otro monto: explica la diferencia en la nota (mínimo ${MIN_JUSTIFICACION} caracteres).`)
  }
  return p
}

export function problemasMovimiento({ tipo, monto, motivo, receptor }) {
  const p = []
  if (!['ingreso', 'egreso', 'retiro'].includes(tipo)) p.push('Elige el tipo de movimiento.')
  const m = montoEntero(monto)
  if (m === null || m === '' || m <= 0) p.push('El monto debe ser mayor que $0, sin decimales.')
  if ((motivo || '').trim().length < 3) p.push('Escribe el motivo.')
  if (tipo === 'retiro' && !(receptor || '').trim()) p.push('Indica quién recibe el efectivo.')
  return p
}

export function cuerpoMovimiento({ tipo, monto, motivo, respaldo, receptor }) {
  const cuerpo = { tipo, monto_clp: montoEntero(monto), motivo: motivo.trim() }
  if ((respaldo || '').trim()) cuerpo.respaldo = respaldo.trim()
  if (tipo === 'retiro') cuerpo.custodio_receptor = receptor.trim()
  return cuerpo
}

/** Problemas del cierre. `esperado` es el efectivo que calcula el servicio; sirve para avisar antes de enviar. */
export function problemasCierre({ conteo, tarjeta, transferencia, justificacion, retiro, receptor }, esperado, sistema = {}) {
  const p = []
  const contado = totalConteo(conteo)
  if (contado === null) p.push('Hay cantidades mal escritas en el arqueo.')
  if (Object.keys(cuerpoArqueo(conteo)).length === 0) p.push('Cuenta los billetes y monedas (escribe 0 si no hay).')
  for (const [nombre, valor] of [['tarjeta', tarjeta], ['transferencia', transferencia]]) {
    if (montoEntero(valor) === null) p.push(`Lo declarado en ${nombre} está mal escrito.`)
  }
  const r = montoEntero(retiro)
  if (r === null) p.push('El retiro al cierre está mal escrito.')
  if (typeof r === 'number' && r > 0 && !(receptor || '').trim()) p.push('Indica quién recibe el retiro al cierre.')
  if (typeof r === 'number' && contado !== null && r > contado) p.push('El retiro no puede superar lo contado.')
  const hayDiferencia = (contado !== null && typeof esperado === 'number' && contado !== esperado) ||
    [['tarjeta', tarjeta], ['transferencia', transferencia]].some(([m, v]) => typeof montoEntero(v) === 'number' && montoEntero(v) !== (sistema[m] || 0))
  if (hayDiferencia && (justificacion || '').trim().length < MIN_JUSTIFICACION) {
    p.push(`Hay diferencias: justifícalas (mínimo ${MIN_JUSTIFICACION} caracteres).`)
  }
  return p
}

export function cuerpoCierre({ conteo, tarjeta, transferencia, justificacion, retiro, receptor, respaldo }) {
  const cuerpo = { arqueo: cuerpoArqueo(conteo), declarado: {} }
  for (const [m, v] of [['tarjeta', tarjeta], ['transferencia', transferencia]]) {
    if (typeof montoEntero(v) === 'number') cuerpo.declarado[m] = montoEntero(v)
  }
  if ((justificacion || '').trim()) cuerpo.justificacion = justificacion.trim()
  const r = montoEntero(retiro)
  if (typeof r === 'number' && r > 0) {
    cuerpo.retiro_al_cierre = { monto_clp: r, custodio_receptor: receptor.trim() }
    if ((respaldo || '').trim()) cuerpo.retiro_al_cierre.respaldo = respaldo.trim()
  }
  return cuerpo
}

const MOVIMIENTOS = { cobro: 'Cobro', reversa_cobro: 'Devolución', ingreso: 'Ingreso', egreso: 'Egreso', retiro: 'Retiro' }
export function nombreMovimiento(tipo) {
  return MOVIMIENTOS[tipo] || tipo
}

const MEDIOS = { efectivo: 'Efectivo', tarjeta: 'Tarjeta', transferencia: 'Transferencia' }
export function nombreMedio(medio) {
  return MEDIOS[medio] || medio
}

/**
 * Turno visto sin conexión (RF-062, ADR-0018): el último estado que dio el servicio, o el turno abierto en este equipo,
 * más los cobros y movimientos guardados. Lo que se ve es una estimación: el cuadre real lo calcula el servicio al recibir
 * todo. Devuelve null si no hay turno abierto (o si su cierre ya quedó guardado).
 */
export function turnoSinConexion(base, items, sucursal, ahora = new Date()) {
  let turno = base ? { ...base, totales: { ...base.totales, por_medio_clp: { ...base.totales.por_medio_clp } }, movimientos: [...(base.movimientos || [])] } : null
  for (const i of items) {
    if (i.tipo === 'turno_abrir' && i.sucursal === sucursal) {
      const fondo = i.cuerpo.fondo_inicial_clp
      turno = { turno_id: i.cuentaRef, local: true, abierto_por: 'este equipo (sin conexión)', abierto_en: i.creado || ahora.toISOString(),
        fecha_negocio: new Date(i.creado || ahora).toLocaleDateString('sv-SE', { timeZone: 'America/Santiago' }), fondo_inicial_clp: fondo, movimientos: [],
        totales: { por_medio_clp: { efectivo: 0, tarjeta: 0, transferencia: 0 }, ingresos_clp: 0, egresos_clp: 0, retiros_clp: 0,
          efectivo_esperado_clp: fondo, recibido_sin_turno_clp: 0 } }
    } else if (!turno) {
      continue
    } else if (i.tipo === 'turno_cierre' && i.cuentaRef === turno.turno_id) {
      turno = null
    } else if (i.tipo === 'pago') {
      const m = i.cuerpo.medio
      const aplicado = typeof i.aplicado === 'number' ? i.aplicado : i.cuerpo.monto_clp // sin el vuelto, si se conocía
      turno.totales.por_medio_clp[m] = (turno.totales.por_medio_clp[m] || 0) + aplicado
      if (m === 'efectivo') turno.totales.efectivo_esperado_clp += aplicado
    } else if (i.tipo === 'movimiento' && i.cuentaRef === turno.turno_id) {
      const { tipo, monto_clp: monto } = i.cuerpo
      const campo = { ingreso: 'ingresos_clp', egreso: 'egresos_clp', retiro: 'retiros_clp' }[tipo]
      turno.totales[campo] += monto
      turno.totales.efectivo_esperado_clp += tipo === 'ingreso' ? monto : -monto
      turno.movimientos.push({ movimiento_id: i.id, tipo, medio: 'efectivo', motivo: `${i.cuerpo.motivo} (guardado sin conexión)`,
        custodio_receptor: i.cuerpo.custodio_receptor, registrado_en: i.creado, actor: 'este equipo', monto_clp: tipo === 'ingreso' ? monto : -monto })
    }
  }
  if (turno && items.some((i) => ['pago', 'movimiento', 'turno_abrir'].includes(i.tipo))) turno.estimado = true
  return turno
}
