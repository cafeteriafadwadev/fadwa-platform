'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { fechaChile } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/abastecimiento'
const ESTADO = { agotado: 'Agotado', bajo_minimo: 'En su mínimo o menos', justo: 'Justo: quedará en su mínimo al cerrar las cuentas abiertas' }
const cifra = (v) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('es-CL', { maximumFractionDigits: 2 }))

// Lista de compras de la semana (RF-030, ADR-0014): se guarda una vez, después del cierre de caja.
// Es informativa: lo que se pide se autoriza en «Compra sugerida».
export function ListaSemanal({ sucursal, prepara, ejecutar, version }) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState('')
  const [verAhora, setVerAhora] = useState(false)

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const r = await api(`${BASE}/${sucursal}/lista-semanal`)
      if (r.estado === 200) { setDatos(r.datos); setError('') } else setError(mensajeError(r.estado, r.datos))
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar, version])

  async function preparar() {
    await ejecutar(`lista-semanal:${sucursal}:${datos.semana}`, `${BASE}/${sucursal}/lista-semanal`, {}, 'Lista de la semana preparada.')
    await cargar()
  }

  if (error) return <div className="aviso error" role="alert">{error}</div>
  if (!datos) return null
  const g = datos.guardada
  const lista = g && !verAhora ? g : datos.ahora
  return (
    <section className="panel bloque">
      <h2>Lista de compras de la semana</h2>
      <p className="chico">{g ? `Preparada por ${g.preparada_por || '—'} el ${fechaChile(g.preparada_en)}.`
        : 'Todavía no se prepara la de esta semana. Abajo ves lo que falta en este momento.'}</p>
      {lista.cuentas_abiertas > 0 && <p className="chico">{lista.cuentas_abiertas === 1 ? 'Hay 1 cuenta abierta con productos que todavía no se descuentan' : `Hay ${lista.cuentas_abiertas} cuentas abiertas con productos que todavía no se descuentan`} del inventario.</p>}
      {lista.lineas.length === 0 && <p className="chico">No falta nada.</p>}
      {lista.lineas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Insumo</th><th>Queda</th><th>En cuentas abiertas</th><th>Mínimo / ideal</th><th>Ya pedido</th><th>Sugerido</th></tr></thead>
          <tbody>
            {lista.lineas.map((l) => (
              <tr key={l.insumo_id}>
                <td>{l.nombre}<div className={`chico ${l.estado === 'agotado' ? 'alerta' : ''}`}>{ESTADO[l.estado]}</div>
                  {l.minimo === null && <div className="chico">Sin mínimo configurado</div>}</td>
                <td>{cifra(l.disponible)} {l.unidad}</td>
                <td>{Number(l.en_cuentas_abiertas) ? cifra(l.en_cuentas_abiertas) : '—'}</td>
                <td>{cifra(l.minimo)} / {cifra(l.objetivo)}</td>
                <td>{Number(l.en_camino) ? cifra(l.en_camino) : '—'}</td>
                <td>{cifra(l.sugerido)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="fila">
        {!g && prepara && <button className="primario" disabled={!!datos.impedimento} onClick={preparar}>Preparar la lista de esta semana</button>}
        {g && <button onClick={() => setVerAhora((v) => !v)}>{verAhora ? 'Ver la lista guardada' : 'Ver cómo está ahora'}</button>}
        <a className="enlace" href={urlApi(`${BASE}/${sucursal}/lista-compras.csv`)} download>Descargar para Excel</a>
      </div>
      {!g && prepara && datos.impedimento && <p className="chico">La lista se prepara después del cierre: {datos.impedimento}.</p>}
    </section>
  )
}
