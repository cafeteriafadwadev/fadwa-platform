// Pantalla de inicio y pantallas visibles según el rol en la cafetería.
// El servicio decide igual qué puede hacer cada uno; esto solo ordena el menú.

const PANTALLAS = [
  { ruta: '/caja', nombre: 'Caja', roles: ['caja', 'administracion', 'gerencia'] },
  { ruta: '/cocina', nombre: 'Cocina', roles: ['produccion', 'administracion', 'gerencia'] },
  { ruta: '/bodega', nombre: 'Bodega', roles: ['bodega', 'caja', 'produccion', 'administracion', 'gerencia', 'finanzas', 'compras'] },
  { ruta: '/efectivo', nombre: 'Efectivo', roles: ['compras', 'administracion', 'finanzas', 'gerencia', 'auditoria'] },
]

export function pantallaInicial(roles = []) {
  if (roles.includes('caja')) return '/caja'
  if (roles.includes('produccion')) return '/cocina'
  if (roles.includes('bodega') || roles.includes('finanzas') || roles.includes('compras')) return '/bodega'
  return '/caja'
}

export function pantallasPara(roles = []) {
  return PANTALLAS.filter((p) => p.roles.some((r) => roles.includes(r)))
}
