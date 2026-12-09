// Formato chileno para lo que ve el equipo. Sin dependencias del navegador,
// para poder probarlo con node --test.

const CLP = new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP', maximumFractionDigits: 0 })

/** 4500 → «$4.500». Un monto desconocido se muestra como tal, nunca como $0. */
export function pesos(monto) {
  if (monto === null || monto === undefined || Number.isNaN(Number(monto))) return 'sin dato'
  return CLP.format(Number(monto))
}

/** Minutos transcurridos desde una fecha ISO, para el tiempo de espera en cocina. */
export function minutosDesde(iso, ahora = Date.now()) {
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return null
  return Math.max(0, Math.floor((ahora - t) / 60000))
}

const ESTACIONES = { cocina: 'Cocina', barra: 'Barra', vitrina: 'Vitrina' }
export function nombreEstacion(e) {
  return ESTACIONES[e] || e
}

const ESTADOS = {
  registrada: 'Por enviar',
  guardada: 'Guardado sin conexión',
  guardada_envio: 'Se enviará a cocina al volver internet',
  enviada: 'En preparación',
  preparada: 'Lista para entregar',
  entregada: 'Entregada',
  cancelada: 'Cancelada',
  baja: 'Dada de baja',
}
export function nombreEstado(e) {
  return ESTADOS[e] || e
}

/** Fecha (AAAA-MM-DD) de un instante del servicio en hora de Chile: un registro de las 21:00 no aparece como del día siguiente. */
export function fechaChile(iso) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Santiago', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d)
}
