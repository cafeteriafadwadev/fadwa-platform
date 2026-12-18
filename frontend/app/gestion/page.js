'use client'

import { useState } from 'react'
import { accion, ApiCaida } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { mensajeError } from '../../lib/mensajes.js'
import { PanelInteligencia } from './inteligencia.js'
import { PanelFidelizacion } from './fidelizacion.js'
import { PanelFinanciamiento } from './financiamiento.js'
import { PanelMercado } from './mercado.js'
import { PanelOperabilidad } from './operabilidad.js'
import { PanelTesoreriaExterna } from './tesoreria_externa.js'
import { PanelCredito } from './credito.js'
import { PanelContabilidadPersonal } from './contabilidad_personal.js'

// Centro administrativo y gerencial: integra inteligencia interna (SDD-12 / D-14), fidelización (RF-051),
// financiamiento (RF-005), inteligencia de mercado y eventos (SDD-14), salud de integraciones (RF-063)
// y paneles de integraciones simuladas (RF-014, RF-041..RF-045, sujetos a VT-01..VT-04).
export default function Gestion() {
  const { ambito, sucursal, setSucursal, error: errorAmbito, salir } = useAmbito()
  const [pestana, setPestana] = useState('inteligencia')
  const [aviso, setAviso] = useState({ tipo: '', texto: '' })
  const [sinRed, setSinRed] = useState(false)

  const roles = ambito?.roles || []
  const accede = ['administracion', 'finanzas', 'gerencia', 'auditoria'].some((r) => roles.includes(r))
  const esGerencia = roles.includes('gerencia')
  const puedeOperar = ['administracion', 'gerencia'].some((r) => roles.includes(r))
  const veFinanciamiento = ['finanzas', 'gerencia'].some((r) => roles.includes(r))
  const puedeTesoreria = ['administracion', 'finanzas', 'gerencia'].some((r) => roles.includes(r))
  const puedeReintentar = ['administracion', 'gerencia'].some((r) => roles.includes(r))

  async function ejecutar(intencion, ruta, cuerpo, exito) {
    setAviso({ tipo: '', texto: '' })
    try {
      const r = await accion(intencion, ruta, cuerpo)
      setSinRed(false)
      if (r.estado === 200) {
        setAviso({ tipo: 'ok', texto: typeof exito === 'function' ? exito(r.datos) : exito })
        return true
      }
      setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    } catch (e) {
      if (e instanceof ApiCaida) setSinRed(true)
      setAviso({ tipo: 'error', texto: 'Sin conexión: no se registró. Reintenta; no se duplicará.' })
    }
    return false
  }

  const pestanas = [
    ['inteligencia', 'Ventas y márgenes'],
    ['fidelizacion', 'Fidelización y puntos'],
    ...(veFinanciamiento ? [['financiamiento', 'Financiamiento']] : []),
    ['mercado', 'Mercado y eventos'],
    ['tesoreria', 'Getnet y DTE (sim.)'],
    ['credito', 'Crédito empresas (sim.)'],
    ['contabilidad', 'Nubox y personal (sim.)'],
    ['operabilidad', 'Integraciones'],
  ]

  return (
    <>
      <Barra titulo="Gestión" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir} />
      <main className="pagina">
        {errorAmbito && <div className="aviso error" role="alert">{errorAmbito}</div>}
        {sinRed && <div className="aviso error" role="status">Sin conexión con el sistema.</div>}
        {aviso.texto && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
        {ambito && !accede && <div className="aviso error" role="alert">Esta pantalla es para administración, finanzas, gerencia o auditoría.</div>}
        {accede && (
          <div className="bloque">
            <div className="pestanas" role="tablist">
              {pestanas.map(([id, nombre]) => (
                <button key={id} role="tab" aria-selected={pestana === id} className={pestana === id ? 'primario' : ''}
                  onClick={() => { setPestana(id); setAviso({ tipo: '', texto: '' }) }}>{nombre}</button>
              ))}
            </div>
            {pestana === 'inteligencia' && sucursal && <PanelInteligencia sucursal={sucursal} />}
            {pestana === 'fidelizacion' && <PanelFidelizacion puedeOperar={puedeOperar} ejecutar={ejecutar} />}
            {pestana === 'financiamiento' && veFinanciamiento && (
              <PanelFinanciamiento puedeGestionar={veFinanciamiento} esGerencia={esGerencia} ejecutar={ejecutar} />
            )}
            {pestana === 'mercado' && sucursal && <PanelMercado sucursal={sucursal} puedeGestionar={puedeOperar} ejecutar={ejecutar} />}
            {pestana === 'tesoreria' && sucursal && (
              <PanelTesoreriaExterna sucursal={sucursal} puedeOperar={puedeTesoreria} ejecutar={ejecutar} />
            )}
            {pestana === 'credito' && sucursal && (
              <PanelCredito sucursal={sucursal} puedeOperar={puedeTesoreria} ejecutar={ejecutar} />
            )}
            {pestana === 'contabilidad' && (
              <PanelContabilidadPersonal sucursal={sucursal} puedeOperar={puedeTesoreria} esGerencia={esGerencia} ejecutar={ejecutar} />
            )}
            {pestana === 'operabilidad' && (
              <PanelOperabilidad sucursal={sucursal} puedeReintentar={puedeReintentar} ejecutar={ejecutar} />
            )}
          </div>
        )}
      </main>
    </>
  )
}
