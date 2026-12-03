// Claves de idempotencia (Idempotency-Key): una por intención del usuario.
// Si la red falla y se reintenta, se reenvía la MISMA clave y el servicio
// devuelve el resultado original en vez de cobrar o enviar dos veces.
// La clave se libera solo cuando el servicio respondió (éxito o rechazo).

export class ClavesPendientes {
  constructor(generar = () => globalThis.crypto.randomUUID()) {
    this.generar = generar
    this.claves = new Map()
  }

  /** accion: texto que identifica la intención, p. ej. «pago:CTA-1:efectivo:4500». */
  para(accion) {
    if (!this.claves.has(accion)) this.claves.set(accion, this.generar())
    return this.claves.get(accion)
  }

  liberar(accion) {
    this.claves.delete(accion)
  }
}
