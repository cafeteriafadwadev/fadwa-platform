// Cliente HTTP del front: solo habla con API_BASE_URL y jamás calcula negocio.
import { ClavesPendientes } from './claves.js'

const BASE = (process.env.API_BASE_URL || '/api').replace(/\/$/, '')

export class ApiCaida extends Error {}

const pendientes = new ClavesPendientes()

export async function api(ruta, { metodo = 'GET', cuerpo, clave } = {}) {
  const cabeceras = {}
  if (cuerpo !== undefined) cabeceras['Content-Type'] = 'application/json'
  if (clave) cabeceras['Idempotency-Key'] = clave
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
  const r = await api(ruta, { metodo: 'POST', cuerpo, clave })
  pendientes.liberar(intencion) // el servicio respondió: la intención terminó
  return r
}
