'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '../../lib/api.js'
import { fechaChile } from '../../lib/formato.js'

const BASE = '/cafeteria/operabilidad'

// RF-063 / SDD-19 (CA-19.08): fallos de integración con ámbito, operación e intentos (sin carga ni secretos) y reintento auditado.
export function PanelOperabilidad({ sucursal, puedeReintentar, ejecutar }) {
  const [todos, setTodos] = useState(false)
  const [fallos, setFallos] = useState([])

  const cargar = useCallback(async () => {
    const q = new URLSearchParams({ ...(sucursal ? { sucursal_id: sucursal } : {}), todos: String(todos) })
    const r = await api(`${BASE}/fallos?${q}`).catch(() => null)
    if (r && r.estado === 200) setFallos(r.datos.fallos || [])
  }, [sucursal, todos])

  useEffect(() => { cargar() }, [cargar])

  async function reintentar(id) {
    const ok = await ejecutar(
      `op-reintento:${id}:${Date.now()}`,
      `${BASE}/fallos/${id}/reintento`,
      {},
      () => `Fallo #${id} marcado para reintento.`,
    )
    if (ok) cargar()
  }

  return (
    <section className="panel bloque">
      <h2>Salud de integraciones y bandeja de salida (RF-063 · SDD-19)</h2>
      <p className="chico">
        Solo registra ámbito, operación, intentos y clase de error (sin carga ni secretos). Al tercer intento se avisa a
        Administración y Gerencia.
      </p>
      <div className="fila">
        <label className="fila"><input type="checkbox" checked={todos} onChange={(e) => setTodos(e.target.checked)} /> Mostrar también recuperados</label>
        <button onClick={cargar}>Actualizar</button>
      </div>
      {fallos.length === 0 ? <p className="chico">Sin fallos abiertos en este ámbito.</p> : (
        <table className="tabla">
          <thead><tr><th>ID</th><th>Ámbito / operación</th><th>Clase de error</th><th>Intentos / estado</th><th /></tr></thead>
          <tbody>
            {fallos.map((f) => (
              <tr key={f.id}>
                <td>#{f.id}</td>
                <td className="chico">{f.sucursal_id || 'empresa'} · <strong>{f.operacion}</strong><br />{f.ultimo_fallo_en ? fechaChile(f.ultimo_fallo_en) : ''}</td>
                <td className="chico">{f.error_clase}</td>
                <td className={f.estado === 'en_revision' ? 'alerta' : ''}>{f.intentos} · {f.estado}</td>
                <td>
                  {puedeReintentar && f.estado === 'en_revision' && (
                    <button className="primario" onClick={() => reintentar(f.id)}>Reintentar</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
