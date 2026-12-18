'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '../../lib/api.js'
import { fechaChile, pesos } from '../../lib/formato.js'
import { enteroPositivo, periodoValido } from '../../lib/gestion.js'

const BASE_CONT = '/cafeteria/contabilidad'
const BASE_PERS = '/cafeteria/personal'

function periodoActual() {
  return new Date().toISOString().slice(0, 7)
}

// RF-044 (Contabilidad Nubox simulada) y RF-045 (Turnos y remuneraciones estimadas Previred simuladas), SDD-16.
export function PanelContabilidadPersonal({ sucursal, puedeOperar, esGerencia, ejecutar }) {
  const [periodo, setPeriodo] = useState(periodoActual())
  const [exportaciones, setExportaciones] = useState([])
  const [manifiesto, setManifiesto] = useState(null)
  const [motivoReverso, setMotivoReverso] = useState('')

  // RF-045: turnos por sucursal + remuneraciones solo para Gerencia
  const [turnos, setTurnos] = useState([])
  const [nuevoTurno, setNuevoTurno] = useState({ persona_ref: '', turno: 'manana' })
  const [remuneracion, setRemuneracion] = useState(null)
  const [personaRem, setPersonaRem] = useState({ persona_ref: '', bruto_clp: '' })

  const cargar = useCallback(async () => {
    const qPer = periodoValido(periodo) ? `?periodo=${periodo}` : ''
    const pedidos = [
      api(`${BASE_CONT}/exportaciones${qPer}`).catch(() => null),
      sucursal ? api(`${BASE_PERS}/${sucursal}/turnos`).catch(() => null) : Promise.resolve(null),
      esGerencia && periodoValido(periodo) ? api(`${BASE_PERS}/remuneraciones/${periodo}`).catch(() => null) : Promise.resolve(null),
    ]
    const [rExp, rTur, rRem] = await Promise.all(pedidos)
    if (rExp && rExp.estado === 200) setExportaciones(rExp.datos.exportaciones || [])
    if (rTur && rTur.estado === 200) setTurnos(rTur.datos.turnos || [])
    if (rRem && rRem.estado === 200) setRemuneracion(rRem.datos)
    else if (rRem && rRem.estado === 404) setRemuneracion(null)
  }, [sucursal, periodo, esGerencia])

  useEffect(() => { cargar() }, [cargar])

  async function exportarNubox() {
    if (!periodoValido(periodo)) return
    const ok = await ejecutar(
      `nubox-exp:${periodo}:${Date.now()}`,
      `${BASE_CONT}/periodos/${periodo}/exportaciones`,
      { modo: 'simulado' },
      (d) => `Lote contable simulado ${d.lote_id || ''} generado para ${periodo}.`,
    )
    if (ok) cargar()
  }

  async function enviarLote(loteId) {
    const ok = await ejecutar(
      `nubox-env:${loteId}:${Date.now()}`,
      `${BASE_CONT}/exportaciones/${encodeURIComponent(loteId)}/envio`,
      { modo: 'simulado', rechazar: [] },
      () => `Envío simulado del lote ${loteId} registrado.`,
    )
    if (ok) cargar()
  }

  async function revertirLote(loteId) {
    const motivo = motivoReverso.trim() || 'Reverso solicitado desde Gestión'
    const ok = await ejecutar(
      `nubox-rev:${loteId}:${Date.now()}`,
      `${BASE_CONT}/exportaciones/${encodeURIComponent(loteId)}/reverso`,
      { motivo },
      () => `Lote ${loteId} revertido.`,
    )
    if (ok) { setMotivoReverso(''); cargar() }
  }

  async function verManifiesto(loteId) {
    const r = await api(`${BASE_CONT}/exportaciones/${encodeURIComponent(loteId)}`).catch(() => null)
    if (r && r.estado === 200) setManifiesto(r.datos)
  }

  async function registrarTurno(e) {
    e.preventDefault()
    if (!sucursal || nuevoTurno.persona_ref.trim().length < 3) return
    const ok = await ejecutar(
      `pers-turno:${sucursal}:${nuevoTurno.persona_ref.trim()}:${Date.now()}`,
      `${BASE_PERS}/${sucursal}/turnos`,
      { persona_ref: nuevoTurno.persona_ref.trim(), turno: nuevoTurno.turno },
      () => `Turno registrado para ${nuevoTurno.persona_ref.trim()}.`,
    )
    if (ok) { setNuevoTurno({ persona_ref: '', turno: 'manana' }); cargar() }
  }

  async function calcularRemuneracion(e) {
    e.preventDefault()
    const bruto = enteroPositivo(personaRem.bruto_clp)
    if (!periodoValido(periodo) || personaRem.persona_ref.trim().length < 3 || bruto === null) return
    const ok = await ejecutar(
      `pers-rem:${periodo}:${personaRem.persona_ref.trim()}:${Date.now()}`,
      `${BASE_PERS}/remuneraciones/${periodo}`,
      { personas: [{ persona_ref: personaRem.persona_ref.trim(), bruto_clp: bruto }] },
      () => `Remuneración estimada calculada para ${periodo}.`,
    )
    if (ok) { setPersonaRem({ persona_ref: '', bruto_clp: '' }); cargar() }
  }

  async function exportarPlanilla() {
    if (!periodoValido(periodo)) return
    const ok = await ejecutar(
      `pers-planilla:${periodo}:${Date.now()}`,
      `${BASE_PERS}/remuneraciones/${periodo}/planilla`,
      { modo: 'simulado' },
      () => `Planilla Previred simulada generada para ${periodo}.`,
    )
    if (ok) cargar()
  }

  return (
    <div className="bloque">
      <div className="aviso" role="note">
        <strong>Modo simulación (VT-04):</strong> las exportaciones a Nubox (RF-044) y la planilla Previred (RF-045)
        son simuladas hasta contar con la especificación y credenciales reales de Contabilidad.
      </div>

      <section className="panel bloque">
        <h2>Contabilidad Nubox simulada (RF-044 · SDD-16)</h2>
        <div className="fila">
          <label>Período <input placeholder="YYYY-MM" value={periodo} onChange={(e) => setPeriodo(e.target.value)} /></label>
          <button onClick={cargar}>Actualizar</button>
          {puedeOperar && (
            <button className="primario" onClick={exportarNubox} disabled={!periodoValido(periodo)}>
              Generar exportación simulada
            </button>
          )}
        </div>
        {puedeOperar && exportaciones.length > 0 && (
          <input placeholder="Motivo para revertir lote" value={motivoReverso} onChange={(e) => setMotivoReverso(e.target.value)} />
        )}
        {exportaciones.length === 0 ? <p className="chico">Sin lotes de exportación para este período.</p> : (
          <table className="tabla">
            <thead><tr><th>Lote</th><th>Período</th><th>Estado</th><th>Creado</th><th /></tr></thead>
            <tbody>
              {exportaciones.map((e) => (
                <tr key={e.id}>
                  <td><strong>{e.id}</strong></td>
                  <td>{e.periodo}</td>
                  <td>{e.estado}</td>
                  <td className="chico">{e.creado_en ? fechaChile(e.creado_en) : '—'}</td>
                  <td className="fila">
                    <button onClick={() => verManifiesto(e.id)}>Manifiesto</button>
                    {puedeOperar && e.estado === 'generado' && <button className="primario" onClick={() => enviarLote(e.id)}>Enviar sim.</button>}
                    {puedeOperar && e.estado !== 'revertido' && <button onClick={() => revertirLote(e.id)}>Revertir</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {manifiesto && <pre className="chico">{JSON.stringify(manifiesto, null, 2)}</pre>}
      </section>

      <section className="panel bloque">
        <h2>Personal y Previred simulado (RF-045 · SDD-16)</h2>
        {puedeOperar && sucursal && (
          <form className="fila" onSubmit={registrarTurno}>
            <input placeholder="Ref. persona (3-12 car.)" value={nuevoTurno.persona_ref} onChange={(e) => setNuevoTurno({ ...nuevoTurno, persona_ref: e.target.value })} />
            <select value={nuevoTurno.turno} onChange={(e) => setNuevoTurno({ ...nuevoTurno, turno: e.target.value })}>
              <option value="manana">Mañana</option>
              <option value="tarde">Tarde</option>
              <option value="noche">Noche</option>
              <option value="partido">Partido</option>
            </select>
            <button className="primario" type="submit" disabled={nuevoTurno.persona_ref.trim().length < 3}>Registrar turno</button>
          </form>
        )}
        {turnos.length === 0 ? <p className="chico">Sin turnos registrados en esta sucursal.</p> : (
          <table className="tabla">
            <thead><tr><th>Persona</th><th>Turno</th><th>Inicio</th></tr></thead>
            <tbody>
              {turnos.map((t) => (
                <tr key={t.id}>
                  <td>{t.persona_ref}</td>
                  <td>{t.turno}</td>
                  <td className="chico">{t.inicio ? fechaChile(t.inicio) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {esGerencia && (
          <div className="bloque">
            <h3>Remuneraciones estimadas · {periodo} (solo Gerencia)</h3>
            <form className="fila" onSubmit={calcularRemuneracion}>
              <input placeholder="Ref. persona (3-12)" value={personaRem.persona_ref} onChange={(e) => setPersonaRem({ ...personaRem, persona_ref: e.target.value })} />
              <input placeholder="Bruto CLP" value={personaRem.bruto_clp} onChange={(e) => setPersonaRem({ ...personaRem, bruto_clp: e.target.value })} />
              <button className="primario" type="submit" disabled={personaRem.persona_ref.trim().length < 3 || enteroPositivo(personaRem.bruto_clp) === null}>
                Calcular estimado
              </button>
              <button type="button" onClick={exportarPlanilla} disabled={!periodoValido(periodo)}>
                Exportar planilla simulada
              </button>
            </form>
            {remuneracion ? (
              <p className="chico">
                Total bruto estimado: <strong>{pesos(remuneracion.total_bruto_clp ?? 0)}</strong> ·
                Estado: <strong>{remuneracion.estado || 'calculado'}</strong>
              </p>
            ) : (
              <p className="chico">Sin cálculo de remuneraciones para {periodo}.</p>
            )}
          </div>
        )}
      </section>
    </div>
  )
}
