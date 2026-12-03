// Lógica pura de la pantalla de reglas (sin DOM): se prueba con `node --test` y la usa el navegador.

export const DIAS = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];

export const copiar = (v) => JSON.parse(JSON.stringify(v));

/** Lee un valor de `obj` siguiendo una ruta como ['niveles', 1, 'nombre']. */
export const leer = (obj, ruta) => ruta.reduce((a, k) => (a == null ? undefined : a[k]), obj);

/** Asigna un valor en `obj` siguiendo la ruta; devuelve el mismo objeto. */
export function fijar(obj, ruta, valor) {
  const padre = leer(obj, ruta.slice(0, -1));
  padre[ruta.at(-1)] = valor;
  return obj;
}

/** Convierte lo que escribió la persona: '' queda vacío, '1,15' o '1.15' pasan a número, otro texto se deja igual. */
export function aNumero(texto) {
  const t = String(texto).trim().replace(',', '.');
  if (t === '') return null;
  return /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : NaN;
}

export const nuevoNivel = (reglas) => ({
  clave: `nivel${reglas.niveles.length + 1}`,
  nombre: 'Nuevo nivel',
  emoji: '',
  gasto_minimo: (reglas.niveles.at(-1)?.gasto_minimo ?? 0) + 60_000,
  multiplicador: 1,
  beneficios: [],
});

export const nuevoCupon = (reglas) => ({ nombre: 'Nuevo cupón', niveles: [reglas.niveles.at(-1).clave], solo_mes_cumpleanos: false });

export const nuevaRecompensa = () => ({ codigo: 'nueva-recompensa', nombre: 'Nueva recompensa', descripcion: '', puntos: 100, activa: true });

/** Una clave de nivel o de cupón: minúsculas, dígitos y _, como exige la plataforma. */
export const claveValida = (t) => /^[a-z][a-z0-9_]{1,19}$/.test(t);

/** Líneas de texto (una por beneficio) → lista, sin vacías. */
export const lineas = (texto) => texto.split('\n').map((l) => l.trim()).filter(Boolean);

/**
 * Cambios entre la versión publicada y el borrador, en palabras. Sirve para revisar antes de publicar.
 * Devuelve [{ ruta, antes, despues }] con la ruta legible.
 */
export function diferencias(antes, despues, ruta = '') {
  const lista = [];
  const mismo = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  if (mismo(antes, despues)) return lista;
  const objeto = (v) => v && typeof v === 'object' && !Array.isArray(v);
  if (objeto(antes) && objeto(despues)) {
    for (const k of new Set([...Object.keys(antes), ...Object.keys(despues)])) {
      lista.push(...diferencias(antes[k], despues[k], ruta ? `${ruta} › ${k}` : k));
    }
    return lista;
  }
  if (Array.isArray(antes) && Array.isArray(despues) && antes.every((x) => objeto(x) && ('clave' in x || 'codigo' in x))) {
    const id = (x) => x.clave ?? x.codigo;
    const previos = new Map(antes.map((x) => [id(x), x]));
    const nuevos = new Map(despues.map((x) => [id(x), x]));
    for (const [k, v] of nuevos) {
      if (!previos.has(k)) lista.push({ ruta: `${ruta} › ${k}`, antes: undefined, despues: v });
      else lista.push(...diferencias(previos.get(k), v, `${ruta} › ${k}`));
    }
    for (const [k, v] of previos) if (!nuevos.has(k)) lista.push({ ruta: `${ruta} › ${k}`, antes: v, despues: undefined });
    return lista;
  }
  lista.push({ ruta, antes, despues });
  return lista;
}

/** El detalle de un 422 de la plataforma (lista de textos «ruta: mensaje») agrupado por sección. */
export function erroresPorSeccion(detalle) {
  const lista = Array.isArray(detalle) ? detalle : [String(detalle)];
  const grupos = {};
  for (const e of lista) {
    const partes = String(e).split(/[.\[:]/);
    const seccion = (partes[0] === 'reglas' ? partes[1] : partes[0]).trim() || 'general';
    (grupos[seccion] ??= []).push(e);
  }
  return grupos;
}

/** Texto corto de un valor para mostrar en el resumen de cambios. */
export function mostrar(v) {
  if (v === undefined) return '—';
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/** Claves de nivel que ya fueron publicadas: la plataforma no permite quitarlas ni renombrarlas. */
export const clavesBloqueadas = (publicada) => new Set((publicada?.niveles ?? []).map((n) => n.clave));
