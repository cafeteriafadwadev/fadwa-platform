// Pantalla de inicio y pantallas visibles según el rol en la cafetería.
// El servicio decide igual qué puede hacer cada uno; esto solo ordena el menú.

const PANTALLAS = [
  { ruta: '/caja', nombre: 'Caja', roles: ['caja', 'administracion', 'gerencia'] },
  { ruta: '/cocina', nombre: 'Cocina', roles: ['produccion', 'administracion', 'gerencia'] },
  { ruta: '/bodega', nombre: 'Bodega', roles: ['bodega', 'caja', 'produccion', 'administracion', 'gerencia', 'finanzas', 'compras', 'supervisor'] },
  { ruta: '/efectivo', nombre: 'Efectivo', roles: ['compras', 'administracion', 'finanzas', 'gerencia', 'auditoria'] },
  { ruta: '/carta', nombre: 'Carta y QR', roles: ['administracion', 'gerencia'] },
  { ruta: '/gestion', nombre: 'Gestión', roles: ['administracion', 'finanzas', 'gerencia', 'auditoria'] },
]

export function pantallaInicial(roles = []) {
  if (roles.includes('caja')) return '/caja'
  if (roles.includes('produccion')) return '/cocina'
  if (['bodega', 'finanzas', 'compras', 'supervisor'].some((r) => roles.includes(r))) return '/bodega'
  return '/caja'
}

export function pantallasPara(roles = []) {
  return PANTALLAS.filter((p) => p.roles.some((r) => roles.includes(r)))
}
