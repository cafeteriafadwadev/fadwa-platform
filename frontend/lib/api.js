// Cliente HTTP del front: solo habla con API_BASE_URL y jamás calcula negocio.
import { ClavesPendientes } from './claves.js'

const BASE = (process.env.API_BASE_URL || '/api').replace(/\/$/, '')

export class ApiCaida extends Error {}

/** Dirección completa de una ruta del servicio (para descargas con enlace). */
export function urlApi(ruta) {
  return BASE + ruta
}

const pendientes = new ClavesPendientes()

/** ocurrido: hora ISO en que se hizo la acción, si se guardó sin conexión y se envía después (RF-062, ADR-0018). */
export async function api(ruta, { metodo = 'GET', cuerpo, clave, ocurrido } = {}) {
  const cabeceras = {}
  if (cuerpo !== undefined) cabeceras['Content-Type'] = 'application/json'
  if (clave) cabeceras['Idempotency-Key'] = clave
  if (ocurrido) cabeceras['X-Ocurrido-En'] = ocurrido
  let respuesta
  try {
    respuesta = await fetch(BASE + ruta, {
      method: metodo,
      headers: cabeceras,
      body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
      credentials: 'include',
      cache: 'no-store',
    })
  } catch {
    throw new ApiCaida('sin conexión con el sistema')
  }
  // El proxy (Vercel → Railway) responde 502-504 cuando el servicio no está alcanzable: es caída, no rechazo.
  if ([502, 503, 504].includes(respuesta.status)) throw new ApiCaida(`servicio no alcanzable (${respuesta.status})`)
  const texto = await respuesta.text()
  let datos = {}
  try {
    datos = texto ? JSON.parse(texto) : {}
  } catch {
    datos = { detail: texto }
  }
  return { estado: respuesta.status, datos }
}

/** Mutación idempotente: reintentar la misma intención reusa su clave. */
export async function accion(intencion, ruta, cuerpo = {}) {
  const clave = pendientes.para(intencion)
  let r
  try {
    r = await api(ruta, { metodo: 'POST', cuerpo, clave })
  } catch (e) {
    // La petición pudo llegar al servicio: quien la encole debe usar esta misma clave.
    if (e instanceof ApiCaida) e.clave = clave
    throw e
  }
  pendientes.liberar(intencion) // el servicio respondió: la intención terminó
  return r
}
