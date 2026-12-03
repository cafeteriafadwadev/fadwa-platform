// Pantalla de inicio según el rol en la cafetería: producción va a cocina,
// el resto a caja (el servicio decide igual qué puede hacer cada uno).
export function pantallaInicial(roles = []) {
  if (roles.includes('produccion') && !roles.includes('caja')) return '/cocina'
  return '/caja'
}
