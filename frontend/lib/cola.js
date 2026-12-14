// Cola sin conexión de la caja (RF-062, CP-06.03, ADR-0018).
//
// Gerencia (2026-12-14): «la idea es que todo pueda hacerse sin internet». Si la caja pierde internet, cada acción
// (abrir cuenta, agregar productos, enviar a cocina, cobrar, cancelar, abrir turno, retiros y movimientos, cerrar turno)
// se guarda en este equipo con un identificador estable, que es la misma Idempotency-Key que recibirá el servicio, y
// con la hora en que se hizo (cabecera X-Ocurrido-En). Al volver la conexión se envían en orden; reenviar la cola
// completa dos veces deja un solo registro. El servicio calcula los montos de verdad al recibirlas: lo que se ve sin
// conexión es una estimación.

export const TIPOS = ['abrir', 'lineas', 'comanda', 'pago', 'cancelacion', 'turno_abrir', 'movimiento', 'turno_cierre']
const LOCAL = 'local:'
const TURNO_LOCAL = 'turno-local:'
// Lo que crea algo nuevo y devuelve su id del servicio, para lo que vino después.
const CREA = { abrir: 'cuenta_id', turno_abrir: 'turno_id' }

export function esLocal(ref) {
  return typeof ref === 'string' && (ref.startsWith(LOCAL) || ref.startsWith(TURNO_LOCAL))
}

function ruta(item, id) {
  switch (item.tipo) {
    case 'abrir': return '/cafeteria/cuentas'
    case 'lineas': return `/cafeteria/cuentas/${id}/lineas`
    case 'comanda': return `/cafeteria/cuentas/${id}/comandas`
    case 'pago': return `/cafeteria/cuentas/${id}/pagos`
    case 'cancelacion': return `/cafeteria/unidades/${item.unidad}/cancelacion`
    case 'turno_abrir': return `/cafeteria/caja/${item.sucursal}/turnos`
    case 'movimiento': return `/cafeteria/caja/turnos/${id}/movimientos`
    default: return `/cafeteria/caja/turnos/${id}/cierre`
  }
}

export const NOMBRE_ACCION = {
  abrir: 'Abrir cuenta', lineas: 'Agregar productos', comanda: 'Enviar a cocina', pago: 'Cobro', cancelacion: 'Cancelar producto',
  turno_abrir: 'Abrir turno', movimiento: 'Movimiento de caja', turno_cierre: 'Cerrar turno',
}

export class ColaSinConexion {
  /** almacen: objeto con getItem/setItem (localStorage o un doble de prueba). */
  constructor(almacen, nombre, generar = () => globalThis.crypto.randomUUID(), reloj = () => new Date()) {
    this.almacen = almacen
    this.nombre = nombre
    this.generar = generar
    this.reloj = reloj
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

  /** Id del servicio que recibió una referencia local, si ya se envió. */
  resuelto(ref) {
    return this._leer().mapa[ref]
  }

  /** Referencia local para una cuenta abierta sin conexión. */
  nuevaCuentaLocal() {
    return LOCAL + this.generar()
  }

  /** Referencia local para un turno abierto sin conexión. */
  nuevoTurnoLocal() {
    return TURNO_LOCAL + this.generar()
  }

  /** tipo: uno de TIPOS. cuentaRef: cuenta o turno al que pertenece (id del servicio o referencia local).
   *  id: la Idempotency-Key; si ya hubo un intento que pudo llegar, se pasa la de ese intento.
   *  extra: { sucursal } para abrir turno, { unidad } para cancelar. */
  encolar(tipo, cuentaRef, cuerpo = {}, id = this.generar(), extra = {}) {
    if (!TIPOS.includes(tipo)) throw new Error(`tipo no encolable: ${tipo}`)
    if (tipo === 'turno_abrir' && !extra.sucursal) throw new Error('abrir turno exige la sucursal')
    if (tipo === 'cancelacion' && !extra.unidad) throw new Error('cancelar exige la unidad')
    const d = this._leer()
    const item = { id, tipo, cuentaRef, cuerpo, ...extra, creado: this.reloj().toISOString() }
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
   * Envía la cola en orden. enviar(ruta, cuerpo, clave, ocurrido) devuelve {estado, datos}
   * o lanza si no hay red. Sin red se detiene y conserva el resto. Con la sesión vencida (401)
   * también se detiene: lo guardado espera a que alguien vuelva a ingresar.
   * Un rechazo del servicio pasa a conflictos (visible para resolver) junto con
   * lo que dependía de esa misma cuenta o turno local.
   */
  async sincronizar(enviar) {
    const d = this._leer()
    let enviados = 0
    let requiereIngreso = false
    while (d.items.length) {
      const item = d.items[0]
      const local = esLocal(item.cuentaRef)
      const caida = local && d.conflictos.find((c) => CREA[c.tipo] && c.cuentaRef === item.cuentaRef)
      const id = local ? d.mapa[item.cuentaRef] : item.cuentaRef
      if (caida || (!CREA[item.tipo] && item.tipo !== 'cancelacion' && !id)) {
        d.conflictos.push({ ...item, motivo: 'la cuenta o el turno abierto sin conexión no se pudo crear' })
        d.items.shift()
        this._guardar(d)
        continue
      }
      let r
      try {
        r = await enviar(ruta(item, id), item.cuerpo, item.id, item.creado)
      } catch {
        break // sin red: se reintenta después con las mismas claves
      }
      if (r.estado === 401) { requiereIngreso = true; break }
      if (r.estado === 200) {
        if (CREA[item.tipo] && local) d.mapa[item.cuentaRef] = r.datos[CREA[item.tipo]]
        enviados += 1
      } else {
        d.conflictos.push({ ...item, estado: r.estado, datos: r.datos })
      }
      d.items.shift()
      this._guardar(d)
    }
    this._guardar(d)
    return { enviados, pendientes: d.items.length, conflictos: d.conflictos.length, mapa: d.mapa, requiereIngreso }
  }
}

/** Almacén en memoria para pruebas o navegadores sin localStorage. */
export function almacenEnMemoria() {
  const m = new Map()
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) }
}

/**
 * Saldo estimado de una cuenta mientras no hay conexión (ADR-0018): parte de lo último que dijo el servicio y le suma lo
 * guardado en el equipo, con los precios de la última carta conocida. Es solo para cobrar sin internet; al volver la
 * conexión manda lo que calcule el servicio. Un precio desconocido deja el total desconocido (null), nunca en cero.
 */
export function estimarCuenta(detalle, items, carta) {
  let total = detalle && detalle.total_clp !== null && detalle.total_clp !== undefined ? detalle.total_clp : (detalle && !detalle.local ? null : 0)
  let pagado = (detalle && detalle.pagado_clp) || 0
  const precio = (id) => { const p = carta.find((x) => x.producto_id === id); return p ? p.precio_clp : null }
  for (const i of items) {
    if (i.tipo === 'lineas') {
      for (const x of i.cuerpo.items || []) {
        const p = precio(x.producto_id)
        total = total === null || p === null || p === undefined ? null : total + p * x.cantidad
      }
    } else if (i.tipo === 'cancelacion') {
      const u = detalle && (detalle.unidades || []).find((v) => v.unidad_id === i.unidad)
      if (total !== null && u && u.precio_clp !== null && u.precio_clp !== undefined) total -= u.precio_clp
    } else if (i.tipo === 'pago') {
      const saldo = total === null ? null : total - pagado
      const monto = i.cuerpo.monto_clp
      pagado += saldo === null ? monto : Math.min(monto, Math.max(saldo, 0))
    }
  }
  return { total_clp: total, pagado_clp: pagado, saldo_clp: total === null ? null : total - pagado }
}
