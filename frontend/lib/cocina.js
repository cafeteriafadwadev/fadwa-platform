// Parámetros de la pantalla de cocina para dejarla fija en un monitor: /cocina?estacion=barra&pantalla=1
export const ESTACIONES = ['cocina', 'barra', 'vitrina']

/** Estación y modo de pantalla completa desde la URL. Un valor desconocido se ignora: nunca deja la pantalla en blanco. */
export function leerParametros(search = '') {
  const q = new URLSearchParams(search)
  const e = (q.get('estacion') || '').toLowerCase()
  return { estacion: ESTACIONES.includes(e) ? e : null, pantalla: ['1', 'si', 'true'].includes((q.get('pantalla') || '').toLowerCase()) }
}
