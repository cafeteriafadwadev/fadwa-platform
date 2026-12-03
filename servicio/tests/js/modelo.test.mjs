import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  aNumero, claveValida, clavesBloqueadas, copiar, diferencias, erroresPorSeccion, fijar, leer, lineas, mostrar,
  nuevaRecompensa, nuevoCupon, nuevoNivel,
} from '../../static/fidelizacion/modelo.js';

const base = () => ({
  clp_por_punto: 100,
  niveles: [
    { clave: 'bronce', gasto_minimo: 0, multiplicador: 1, beneficios: [] },
    { clave: 'plata', gasto_minimo: 60000, multiplicador: 1.15, beneficios: ['a'] },
  ],
  bonos: { cumpleanos: 200, regularidad: { puntos: 10, cada_meses: 2 } },
  catalogo: [{ codigo: 'te', nombre: 'Té', puntos: 150, activa: true }],
});

test('leer y fijar siguen rutas con índices', () => {
  const r = base();
  assert.equal(leer(r, ['niveles', 1, 'clave']), 'plata');
  assert.equal(leer(r, ['no', 'existe']), undefined);
  fijar(r, ['bonos', 'regularidad', 'puntos'], 25);
  assert.equal(r.bonos.regularidad.puntos, 25);
});

test('aNumero entiende coma decimal, vacío y texto inválido', () => {
  assert.equal(aNumero('1,15'), 1.15);
  assert.equal(aNumero(' 200 '), 200);
  assert.equal(aNumero(''), null);
  assert.ok(Number.isNaN(aNumero('abc')));
  assert.ok(Number.isNaN(aNumero('1.2.3')));
});

test('los elementos nuevos parten de valores coherentes', () => {
  const r = base();
  assert.equal(nuevoNivel(r).gasto_minimo, 120000);
  assert.equal(nuevoNivel(r).clave, 'nivel3');
  assert.deepEqual(nuevoCupon(r).niveles, ['plata']);
  assert.equal(nuevaRecompensa().activa, true);
});

test('claveValida y lineas', () => {
  assert.ok(claveValida('oro_2'));
  for (const mala of ['Oro', '1oro', 'o', 'oro!', 'a'.repeat(21)]) assert.equal(claveValida(mala), false, mala);
  assert.deepEqual(lineas(' uno \n\n dos\n'), ['uno', 'dos']);
});

test('diferencias detecta cambios simples, altas y bajas por clave', () => {
  const a = base();
  const b = copiar(a);
  b.clp_por_punto = 50;
  b.bonos.regularidad.puntos = 20;
  b.niveles[1].multiplicador = 1.2;
  b.niveles.push({ clave: 'oro', gasto_minimo: 120000, multiplicador: 1.3, beneficios: [] });
  b.catalogo = [];
  const rutas = Object.fromEntries(diferencias(a, b).map((d) => [d.ruta, d]));
  assert.deepEqual(rutas['clp_por_punto'], { ruta: 'clp_por_punto', antes: 100, despues: 50 });
  assert.equal(rutas['bonos › regularidad › puntos'].despues, 20);
  assert.equal(rutas['niveles › plata › multiplicador'].despues, 1.2);
  assert.equal(rutas['niveles › oro'].antes, undefined);
  assert.equal(rutas['catalogo › te'].despues, undefined);
  assert.equal(diferencias(a, copiar(a)).length, 0);
});

test('erroresPorSeccion agrupa lo que devuelve la plataforma', () => {
  const g = erroresPorSeccion(['reglas.bonos: falta', 'clp_por_punto: entero entre 1 y 100000', 'niveles[1].multiplicador: mal', 'niveles[2].clave: repetida', 'cupones.x.niveles: mal']);
  assert.deepEqual(Object.keys(g).sort(), ['bonos', 'clp_por_punto', 'cupones', 'niveles']);
  assert.equal(g.niveles.length, 2);
  assert.equal(erroresPorSeccion('boom').boom.length, 1);
});

test('mostrar y clavesBloqueadas', () => {
  assert.equal(mostrar(undefined), '—');
  assert.equal(mostrar({ a: 1 }), '{"a":1}');
  assert.deepEqual([...clavesBloqueadas(base())], ['bronce', 'plata']);
  assert.equal(clavesBloqueadas(null).size, 0);
});
