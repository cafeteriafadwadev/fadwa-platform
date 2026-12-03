// Cola sin conexión (RF-062, CP-06.03).
//
// Si la caja pierde internet, abrir cuenta, agregar productos y enviar a
// cocina se guardan en este equipo con un identificador estable, que es la
// misma Idempotency-Key que recibirá el servicio. Al volver la conexión se
// envían en orden; reenviar la cola completa dos veces deja un solo registro.
// Los cobros NO se encolan: un pago sin confirmar queda fuera hasta que haya
// conexión (RF-062: pagos inciertos pendientes de confirmación).

export const TIPOS = ['abrir', 'lineas', 'comanda']
const LOCAL = 'local:'

export function esLocal(ref) {
  return typeof ref === 'string' && ref.startsWith(LOCAL)
}

function ruta(item, cuentaId) {
  if (item.tipo === 'abrir') return '/cafeteria/cuentas'
  if (item.tipo === 'lineas') return `/cafeteria/cuentas/${cuentaId}/lineas`
  return `/cafeteria/cuentas/${cuentaId}/comandas`
}

export class ColaSinConexion {
  /** almacen: objeto con getItem/setItem (localStorage o un doble de prueba). */
  constructor(almacen, nombre, generar = () => globalThis.crypto.randomUUID()) {
    this.almacen = almacen
    this.nombre = nombre
    this.generar = generar
  }

  _leer() {
    try {
      const d = JSON.parse(this.almacen.getItem(this.nombre) || '{}')
      return { items: d.items || [], conflictos: d.conflictos || [], mapa: d.mapa || {} }
    } catch {
      return { items: [], conflictos: [], mapa: {} }
    }
  }

  _guardar(d) {
    this.almacen.setItem(this.nombre, JSON.stringify(d))
  }

  pendientes() {
    return this._leer().items
  }

  conflictos() {
    return this._leer().conflictos
  }

  /** Referencia local para una cuenta abierta sin conexión. */
  nuevaCuentaLocal() {
    return LOCAL + this.generar()
  }

  /** tipo: abrir | lineas | comanda. cuentaRef: id del servicio o referencia local.
   *  id: la Idempotency-Key; si ya hubo un intento que pudo llegar, se pasa la de ese intento. */
  encolar(tipo, cuentaRef, cuerpo = {}, id = this.generar()) {
    if (!TIPOS.includes(tipo)) throw new Error(`tipo no encolable: ${tipo}`)
    const d = this._leer()
    const item = { id, tipo, cuentaRef, cuerpo, creado: new Date().toISOString() }
    d.items.push(item)
    this._guardar(d)
    return item
  }

  descartarConflicto(id) {
    const d = this._leer()
    d.conflictos = d.conflictos.filter((c) => c.id !== id)
    this._guardar(d)
  }

  /**
   * Envía la cola en orden. enviar(ruta, cuerpo, clave) devuelve {estado, datos}
   * o lanza si no hay red. Sin red se detiene y conserva el resto.
   * Un rechazo del servicio pasa a conflictos (visible para resolver) junto con
   * lo que dependía de esa misma cuenta local.
   */
  async sincronizar(enviar) {
    const d = this._leer()
    let enviados = 0
    while (d.items.length) {
      const item = d.items[0]
      const caida = d.conflictos.find((c) => c.tipo === 'abrir' && c.cuentaRef === item.cuentaRef && esLocal(item.cuentaRef))
      const cuentaId = esLocal(item.cuentaRef) ? d.mapa[item.cuentaRef] : item.cuentaRef
      if (caida || (item.tipo !== 'abrir' && !cuentaId)) {
        d.conflictos.push({ ...item, motivo: 'la cuenta abierta sin conexión no se pudo crear' })
        d.items.shift()
        this._guardar(d)
        continue
      }
      let r
      try {
        r = await enviar(ruta(item, cuentaId), item.cuerpo, item.id)
      } catch {
        break // sin red: se reintenta después con las mismas claves
      }
      if (r.estado === 200) {
        if (item.tipo === 'abrir' && esLocal(item.cuentaRef)) d.mapa[item.cuentaRef] = r.datos.cuenta_id
        enviados += 1
      } else {
        d.conflictos.push({ ...item, estado: r.estado, datos: r.datos })
      }
      d.items.shift()
      this._guardar(d)
    }
    this._guardar(d)
    return { enviados, pendientes: d.items.length, conflictos: d.conflictos.length, mapa: d.mapa }
  }
}

/** Almacén en memoria para pruebas o navegadores sin localStorage. */
export function almacenEnMemoria() {
  const m = new Map()
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) }
}
