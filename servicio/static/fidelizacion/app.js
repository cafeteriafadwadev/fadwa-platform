// Pantalla de reglas del programa de puntos. Habla con la API de la plataforma (/fidelizacion/*).
// Sin frameworks ni innerHTML: el DOM se construye con `el()`.
import {
  aNumero, claveValida, clavesBloqueadas, copiar, DIAS, diferencias, erroresPorSeccion, fijar, leer, lineas, mostrar,
  nuevaRecompensa, nuevoCupon, nuevoNivel,
} from './modelo.js';

const raiz = document.getElementById('app');
const fmt = new Intl.NumberFormat('es-CL');

const estado = {
  sesion: null,
  pestana: 'reglas',
  borrador: null, // lo que se está editando
  guardado: null, // última copia del borrador en el servidor
  publicada: null, // { version, huella, reglas, ... } o null
  versiones: [],
  soloLectura: false,
  errores: null,
  mensaje: null,
  pidiendoTotp: false,
};

// ------------------------------------------------------------ utilidades

function el(tag, atributos, ...hijos) {
  const nodo = document.createElement(tag);
  for (const [k, v] of Object.entries(atributos ?? {})) {
    if (v === false || v == null) continue;
    if (k === 'class') nodo.className = v;
    else if (k === 'value') nodo.value = v; // textarea y select no leen el atributo
    else if (k.startsWith('on')) nodo.addEventListener(k.slice(2), v);
    else if (k in nodo && typeof v !== 'string') nodo[k] = v;
    else nodo.setAttribute(k, v === true ? '' : v);
  }
  for (const h of hijos.flat(Infinity)) if (h != null && h !== false) nodo.append(h);
  return nodo;
}

async function api(metodo, ruta, cuerpo, cabeceras = {}) {
  const r = await fetch(ruta, {
    method: metodo,
    credentials: 'same-origin',
    headers: { ...(cuerpo !== undefined && { 'Content-Type': 'application/json' }), ...cabeceras },
    body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo),
  });
  let datos = null;
  try { datos = await r.json(); } catch { /* sin cuerpo */ }
  return { estado: r.status, ok: r.ok, datos };
}

const sucio = () => JSON.stringify(estado.borrador) !== JSON.stringify(estado.guardado);

// ------------------------------------------------------------ carga

async function cargar() {
  const sesion = await api('GET', '/sesion');
  if (!sesion.ok) { estado.sesion = null; return pintar(); }
  estado.sesion = sesion.datos;
  const [b, p, v] = await Promise.all([api('GET', '/fidelizacion/borrador'), api('GET', '/fidelizacion/reglas'), api('GET', '/fidelizacion/versiones')]);
  estado.publicada = p.ok ? p.datos : null;
  estado.versiones = v.ok ? v.datos.versiones : [];
  estado.soloLectura = !b.ok;
  if (b.ok) {
    estado.borrador = copiar(b.datos.reglas);
    estado.guardado = copiar(b.datos.reglas);
  } else {
    estado.borrador = estado.publicada ? copiar(estado.publicada.reglas) : null;
    estado.guardado = estado.borrador ? copiar(estado.borrador) : null;
  }
  pintar();
}

// ------------------------------------------------------------ campos enlazados al borrador

const bloqueado = () => estado.soloLectura;

function campoTexto(etiqueta, ruta, { ayuda, numero = false, leerSolo = false, ancho } = {}) {
  const valor = leer(estado.borrador, ruta);
  const entrada = el('input', {
    type: 'text', value: valor ?? '', readOnly: leerSolo || bloqueado(), inputMode: numero ? 'decimal' : undefined, autocomplete: 'off',
    oninput: (e) => {
      const v = e.target.value;
      if (!numero) return fijar(estado.borrador, ruta, v);
      const n = aNumero(v);
      fijar(estado.borrador, ruta, n === null ? '' : Number.isNaN(n) ? v : n);
      e.target.setAttribute('aria-invalid', Number.isNaN(n) ? 'true' : 'false');
      marcarCambios();
    },
  });
  if (!numero) entrada.addEventListener('input', marcarCambios);
  return el('label', { class: ancho }, el('span', { class: 't' }, etiqueta), entrada, ayuda && el('span', { class: 'ayuda' }, ayuda));
}

function campoMarca(etiqueta, ruta) {
  return el('label', null, el('input', {
    type: 'checkbox', checked: !!leer(estado.borrador, ruta), disabled: bloqueado(),
    onchange: (e) => { fijar(estado.borrador, ruta, e.target.checked); marcarCambios(); },
  }), ' ', etiqueta);
}

function marcarCambios() {
  const info = document.getElementById('info-cambios');
  if (info) info.textContent = sucio() ? 'Hay cambios sin guardar' : 'Borrador guardado';
  const g = document.getElementById('btn-guardar');
  if (g) g.disabled = bloqueado() || !sucio();
}

// ------------------------------------------------------------ secciones del editor

function seccionGeneral() {
  return el('fieldset', null, el('legend', null, 'General'),
    el('div', { class: 'rejilla' },
      campoTexto('Nombre del programa', ['nombre_programa']),
      campoTexto('Zona horaria', ['zona_horaria'], { ayuda: 'Define qué día es «lunes» para el doble de puntos.' }),
      campoTexto('Pesos por punto', ['clp_por_punto'], { numero: true, ayuda: '1 punto por cada este monto en CLP.' }),
      campoTexto('Ticket promedio (CLP)', ['ticket_promedio'], { numero: true, ayuda: 'Solo estima «visitas aprox.».' }),
      campoTexto('Compra máxima (CLP)', ['monto_maximo_compra'], { numero: true }),
      campoTexto('Revisión de nivel (meses)', ['meses_revision_nivel'], { numero: true, ayuda: 'Subir es inmediato; bajar se revisa cada tanto.' }),
      campoTexto('Vencimiento de puntos (meses)', ['meses_expiracion_puntos'], { numero: true, ayuda: 'Sin compras, canjes ni cupones.' }),
    ));
}

function seccionNiveles() {
  const bloqueadas = clavesBloqueadas(estado.publicada?.reglas);
  const niveles = estado.borrador.niveles;
  return el('fieldset', null, el('legend', null, 'Niveles'),
    el('p', { class: 'ayuda' }, 'Se miden por el gasto de los últimos 12 meses. Las claves de los niveles ya publicados no se pueden cambiar ni quitar.'),
    niveles.map((n, i) => {
      const fija = bloqueadas.has(n.clave);
      return el('div', { class: 'tarjeta' },
        el('div', { class: 'cabeza' }, el('span', null, `${n.emoji ?? ''} ${n.nombre || 'Nivel'}`),
          el('button', { class: 'peligro', type: 'button', disabled: bloqueado() || fija || niveles.length === 1,
            title: fija ? 'Ya está publicado: no se puede quitar' : undefined,
            onclick: () => { niveles.splice(i, 1); pintar(); } }, 'Quitar')),
        el('div', { class: 'rejilla' },
          campoTexto('Clave', ['niveles', i, 'clave'], { leerSolo: fija, ayuda: fija ? 'Permanente (ya publicada).' : 'Minúsculas, dígitos y _' }),
          campoTexto('Nombre', ['niveles', i, 'nombre']),
          campoTexto('Emoji', ['niveles', i, 'emoji']),
          campoTexto('Gasto mínimo (CLP, 12 meses)', ['niveles', i, 'gasto_minimo'], { numero: true }),
          campoTexto('Multiplicador de puntos', ['niveles', i, 'multiplicador'], { numero: true, ayuda: 'Ej.: 1,15' })),
        el('label', null, el('span', { class: 't' }, 'Beneficios (uno por línea)'),
          el('textarea', { value: n.beneficios.join('\n'), readOnly: bloqueado(),
            oninput: (e) => { n.beneficios = lineas(e.target.value); marcarCambios(); } })));
    }),
    !bloqueado() && el('button', { class: 'sec', type: 'button', onclick: () => { niveles.push(nuevoNivel(estado.borrador)); pintar(); } }, '+ Agregar nivel'));
}

function seccionDoble() {
  const dias = estado.borrador.doble_puntos.dias_semana;
  return el('fieldset', null, el('legend', null, 'Días de puntos multiplicados'),
    el('div', { class: 'marcas' }, DIAS.map((nombre, d) => el('label', null, el('input', {
      type: 'checkbox', checked: dias.includes(d), disabled: bloqueado(),
      onchange: (e) => {
        const set = new Set(estado.borrador.doble_puntos.dias_semana);
        if (e.target.checked) set.add(d); else set.delete(d);
        estado.borrador.doble_puntos.dias_semana = [...set].sort();
        marcarCambios();
      } }), ' ', nombre))),
    el('div', { class: 'rejilla' }, campoTexto('Factor', ['doble_puntos', 'factor'], { numero: true, ayuda: 'Entero: 2 = doble. Se multiplica con el del nivel.' })));
}

function seccionBonos() {
  return el('fieldset', null, el('legend', null, 'Bonos'),
    el('div', { class: 'rejilla' },
      campoTexto('Bienvenida (puntos)', ['bonos', 'bienvenida'], { numero: true }),
      campoTexto('Cumpleaños (puntos)', ['bonos', 'cumpleanos'], { numero: true, ayuda: 'Una vez al año, a clientes con actividad.' }),
      campoTexto('Regularidad (puntos)', ['bonos', 'regularidad', 'puntos'], { numero: true }),
      campoTexto('Regularidad: cada (meses seguidos)', ['bonos', 'regularidad', 'cada_meses'], { numero: true })));
}

function seccionCupones() {
  const claves = estado.borrador.niveles.map((n) => n.clave);
  const cupones = estado.borrador.cupones;
  const nueva = el('input', { type: 'text', placeholder: 'clave_nueva', autocomplete: 'off', disabled: bloqueado() });
  const error = el('span', { class: 'ayuda', role: 'alert' });
  return el('fieldset', null, el('legend', null, 'Cupones de beneficio'),
    el('p', { class: 'ayuda' }, 'Se emiten cada mes a los niveles indicados y valen solo durante ese mes.'),
    Object.entries(cupones).map(([clave, c]) => el('div', { class: 'tarjeta' },
      el('div', { class: 'cabeza' }, el('span', null, clave),
        el('button', { class: 'peligro', type: 'button', disabled: bloqueado(), onclick: () => { delete cupones[clave]; pintar(); } }, 'Quitar')),
      campoTexto('Nombre', ['cupones', clave, 'nombre']),
      el('div', { class: 'marcas' }, el('span', { class: 'ayuda' }, 'Niveles:'), claves.map((k) => el('label', null, el('input', {
        type: 'checkbox', checked: c.niveles.includes(k), disabled: bloqueado(),
        onchange: (e) => { c.niveles = e.target.checked ? [...new Set([...c.niveles, k])] : c.niveles.filter((x) => x !== k); marcarCambios(); } }), ' ', k)),
        campoMarca('Solo el mes de cumpleaños', ['cupones', clave, 'solo_mes_cumpleanos'])))),
    !bloqueado() && el('div', { class: 'marcas' }, nueva,
      el('button', { class: 'sec', type: 'button', onclick: () => {
        const k = nueva.value.trim();
        if (!claveValida(k) || k in cupones) { error.textContent = 'Clave inválida o repetida (minúsculas, dígitos y _).'; return; }
        cupones[k] = nuevoCupon(estado.borrador); pintar();
      } }, '+ Agregar cupón'), error));
}

function seccionDescuento() {
  return el('fieldset', null, el('legend', null, 'Descuento de reactivación'),
    el('div', { class: 'rejilla' },
      campoTexto('Porcentaje', ['descuento_promocion', 'porcentaje'], { numero: true }),
      campoTexto('Vigencia (días)', ['descuento_promocion', 'dias_vigencia'], { numero: true })));
}

function seccionCatalogo() {
  const cat = estado.borrador.catalogo;
  return el('fieldset', null, el('legend', null, 'Catálogo de recompensas'),
    el('p', { class: 'ayuda' }, 'Lo que el cliente puede canjear con puntos. Las que se desactivan o se quitan dejan de ofrecerse; los canjes pasados no cambian.'),
    cat.map((r, i) => el('div', { class: 'tarjeta' },
      el('div', { class: 'cabeza' }, el('span', null, r.nombre || r.codigo),
        el('button', { class: 'peligro', type: 'button', disabled: bloqueado(), onclick: () => { cat.splice(i, 1); pintar(); } }, 'Quitar')),
      el('div', { class: 'rejilla' },
        campoTexto('Código', ['catalogo', i, 'codigo'], { ayuda: 'minúsculas, dígitos y -' }),
        campoTexto('Nombre', ['catalogo', i, 'nombre']),
        campoTexto('Descripción', ['catalogo', i, 'descripcion']),
        campoTexto('Puntos', ['catalogo', i, 'puntos'], { numero: true })),
      campoMarca('Activa', ['catalogo', i, 'activa']))),
    !bloqueado() && el('button', { class: 'sec', type: 'button', onclick: () => { cat.push(nuevaRecompensa()); pintar(); } }, '+ Agregar recompensa'));
}

// ------------------------------------------------------------ acciones

async function guardar() {
  estado.errores = null; estado.mensaje = null;
  const r = await api('PUT', '/fidelizacion/borrador', estado.borrador);
  if (r.ok) {
    estado.guardado = copiar(r.datos.reglas);
    estado.borrador = copiar(r.datos.reglas);
    estado.mensaje = 'Borrador guardado. Todavía no está publicado: el club y el POS siguen con la versión publicada.';
  } else if (r.estado === 422) estado.errores = r.datos.detail;
  else estado.errores = [r.datos?.detail ?? `Error ${r.estado}`];
  pintar();
  return r.ok;
}

async function descartar() {
  if (sucio() && !confirm('Se perderán los cambios que no guardaste. ¿Continuar?')) return;
  estado.errores = null; estado.mensaje = null;
  await cargar();
}

async function abrirPublicar() {
  if (sucio() && !(await guardar())) return;
  const cambios = estado.publicada ? diferencias(estado.publicada.reglas, estado.borrador) : [];
  const nota = el('textarea', { maxLength: 300, placeholder: 'Qué cambia y por qué (opcional)' });
  const error = el('p', { class: 'ayuda', role: 'alert' });
  const dialogo = el('dialog', null,
    el('h2', null, estado.publicada ? `Publicar la versión ${estado.publicada.version + 1}` : 'Publicar la primera versión'),
    estado.publicada
      ? (cambios.length === 0
        ? el('p', null, 'El borrador es igual a la versión publicada: no hay nada que publicar.')
        : [el('p', null, `${cambios.length} cambio(s) respecto a la versión ${estado.publicada.version}:`),
          el('ul', { class: 'cambios' }, cambios.map((c) => el('li', null, el('strong', null, c.ruta), `: ${mostrar(c.antes)} → ${mostrar(c.despues)}`)))])
      : el('p', null, 'Aún no hay reglas publicadas. Al publicar, el club y el POS empiezan a usarlas.'),
    el('p', { class: 'ayuda' }, 'Una versión publicada no se puede modificar; para cambiarla se publica una nueva. Quienes consultan las reglas la toman en pocos minutos.'),
    el('label', null, el('span', { class: 't' }, 'Nota de la versión'), nota), error,
    el('div', { class: 'pie' },
      el('button', { class: 'sec', type: 'button', onclick: () => dialogo.close() }, 'Cancelar'),
      el('button', { type: 'button', disabled: !!estado.publicada && cambios.length === 0, onclick: async (e) => {
        e.target.disabled = true;
        const r = await api('POST', '/fidelizacion/borrador/publicar', { nota: nota.value.trim() || null }, { 'Idempotency-Key': crypto.randomUUID() });
        if (r.ok) { dialogo.close(); estado.mensaje = `Versión ${r.datos.version} publicada.`; await cargar(); return; }
        e.target.disabled = false;
        error.textContent = Array.isArray(r.datos?.detail) ? r.datos.detail.join(' · ') : (r.datos?.detail ?? `Error ${r.estado}`);
      } }, 'Publicar')));
  dialogo.addEventListener('close', () => dialogo.remove());
  document.body.append(dialogo);
  dialogo.showModal();
}

// ------------------------------------------------------------ vistas

function vistaReglas() {
  const pub = estado.publicada;
  if (!estado.borrador) return el('p', null, 'Aún no hay reglas para mostrar.');
  const grupos = estado.errores ? erroresPorSeccion(estado.errores) : null;
  return el('div', null,
    el('div', { class: 'estado' },
      el('div', null, 'Publicada: ', pub ? el('strong', null, `versión ${pub.version}`) : el('span', { class: 'etiqueta aviso' }, 'ninguna todavía'),
        pub && el('span', { class: 'ayuda' }, ` · ${pub.huella.slice(0, 10)} · por ${pub.publicado_por ?? '—'}`)),
      !bloqueado() && el('div', null, 'Borrador: ', el('span', { class: 'etiqueta' }, 'editable'))),
    bloqueado() && el('div', { class: 'solo-lectura' }, 'Solo la administración puede editar las reglas. Aquí ves las publicadas.'),
    grupos && el('div', { class: 'errores', role: 'alert' }, el('strong', null, 'Revisa estos datos:'),
      el('ul', null, Object.values(grupos).flat().map((e) => el('li', null, e)))),
    estado.mensaje && el('div', { class: 'exito', role: 'status' }, estado.mensaje),
    seccionGeneral(), seccionNiveles(), seccionDoble(), seccionBonos(), seccionCupones(), seccionDescuento(), seccionCatalogo());
}

function vistaSimulador() {
  const r = estado.borrador;
  if (!r) return el('p', null, 'Aún no hay reglas para simular.');
  if (bloqueado()) return el('div', { class: 'solo-lectura' }, 'El simulador es solo para la administración.');
  const monto = el('input', { type: 'text', value: '5000', inputMode: 'numeric' });
  const nivel = el('select', null, r.niveles.map((n) => el('option', { value: n.clave }, `${n.emoji ?? ''} ${n.nombre}`)));
  const dia = el('input', { type: 'date' });
  const borrador = el('input', { type: 'checkbox', checked: !bloqueado(), disabled: bloqueado() });
  const salida = el('div');
  const enviar = el('form', { onsubmit: async (e) => {
    e.preventDefault();
    const n = aNumero(monto.value);
    if (!Number.isInteger(n) || n <= 0) { salida.replaceChildren(el('p', { class: 'errores', role: 'alert' }, 'Escribe un monto entero en pesos.')); return; }
    const cuerpo = { monto: n, nivel: nivel.value, usar_borrador: borrador.checked };
    if (dia.value) cuerpo.fecha = `${dia.value}T15:00:00Z`;
    const res = await api('POST', '/fidelizacion/simular', cuerpo);
    if (!res.ok) { salida.replaceChildren(el('p', { class: 'errores', role: 'alert' }, String(res.datos?.detail ?? `Error ${res.estado}`))); return; }
    const d = res.datos;
    salida.replaceChildren(el('div', { class: 'resultado', id: 'resultado-simulacion' },
      `${fmt.format(d.puntos)} puntos`,
      el('small', null, `${fmt.format(n)} ÷ ${fmt.format(r.clp_por_punto)} = ${fmt.format(d.base)} base × ${fmt.format(d.multiplicador)} (nivel) × ${d.factor_dia} (día) · reglas ${d.estado === 'borrador' ? 'del borrador' : `publicadas, versión ${d.version}`}`)));
  } },
  el('div', { class: 'rejilla' },
    el('label', null, el('span', { class: 't' }, 'Monto de la compra (CLP)'), monto),
    el('label', null, el('span', { class: 't' }, 'Nivel del cliente'), nivel),
    el('label', null, el('span', { class: 't' }, 'Día de la compra'), dia, el('span', { class: 'ayuda' }, 'Vacío = ahora. Cuenta lunes y martes según la zona horaria del programa.'))),
  !bloqueado() && el('label', { class: 'marcas' }, borrador, ' Usar el borrador (si no, las reglas publicadas)'),
  el('p', null, el('button', { type: 'submit' }, 'Calcular')), salida);
  return el('fieldset', null, el('legend', null, 'Simulador de puntos'), el('p', { class: 'ayuda' }, 'Calcula los puntos de una compra sin registrar nada.'), enviar);
}

function vistaHistorial() {
  return el('fieldset', null, el('legend', null, 'Versiones'),
    estado.versiones.length === 0 ? el('p', null, 'Todavía no hay versiones.') :
      el('table', null, el('thead', null, el('tr', null, ['Versión', 'Estado', 'Publicada por', 'Fecha', 'Nota', 'Huella'].map((h) => el('th', null, h)))),
        el('tbody', null, estado.versiones.map((v) => el('tr', null,
          el('td', null, `v${v.version}`),
          el('td', null, el('span', { class: `etiqueta ${v.estado === 'publicada' ? 'ok' : ''}` }, v.estado)),
          el('td', null, v.publicado_por ?? '—'),
          el('td', null, v.publicado_en ? new Date(v.publicado_en).toLocaleString('es-CL') : '—'),
          el('td', null, v.nota ?? ''),
          el('td', null, v.huella.slice(0, 10)))))));
}

function vistaLogin() {
  const usuario = el('input', { type: 'text', autocomplete: 'username', required: true });
  const clave = el('input', { type: 'password', autocomplete: 'current-password', required: true });
  const totp = el('input', { type: 'text', inputMode: 'numeric', autocomplete: 'one-time-code', maxLength: 8 });
  const error = el('p', { class: 'ayuda', role: 'alert' });
  return el('form', { class: 'login', onsubmit: async (e) => {
    e.preventDefault();
    const cuerpo = { usuario: usuario.value.trim(), clave: clave.value };
    if (estado.pidiendoTotp && totp.value.trim()) cuerpo.totp = totp.value.trim();
    const r = await api('POST', '/sesion', cuerpo);
    if (r.ok) { estado.pidiendoTotp = false; return cargar(); }
    if (r.datos?.detail === 'codigo_totp_requerido') { estado.pidiendoTotp = true; error.textContent = 'Ingresa el código de tu app de autenticación.'; pintar(); return; }
    error.textContent = r.estado === 429 ? 'Demasiados intentos; espera unos minutos.' : 'Usuario o clave incorrectos.';
  } },
  el('img', { src: 'logo-fadwa.png', alt: 'Cafetería Fadwa' }), el('h1', null, 'Reglas del programa de puntos'),
  el('label', null, el('span', { class: 't' }, 'Usuario'), usuario),
  el('label', null, el('span', { class: 't' }, 'Clave'), clave),
  estado.pidiendoTotp && el('label', null, el('span', { class: 't' }, 'Código 2FA'), totp),
  error, el('button', { type: 'submit' }, 'Entrar'));
}

function barraAcciones() {
  if (estado.pestana !== 'reglas' || bloqueado() || !estado.borrador) return null;
  return el('div', { class: 'acciones' },
    el('span', { class: 'info', id: 'info-cambios' }, sucio() ? 'Hay cambios sin guardar' : 'Borrador guardado'),
    el('button', { class: 'sec', type: 'button', onclick: descartar }, 'Descartar cambios'),
    el('button', { id: 'btn-guardar', type: 'button', disabled: !sucio(), onclick: guardar }, 'Guardar borrador'),
    el('button', { id: 'btn-publicar', type: 'button', onclick: abrirPublicar }, 'Revisar y publicar…'));
}

function pintar() {
  if (!estado.sesion) { raiz.replaceChildren(vistaLogin()); return; }
  const pestanas = [['reglas', 'Reglas'], ['simulador', 'Simulador'], ['historial', 'Historial']];
  const vista = { reglas: vistaReglas, simulador: vistaSimulador, historial: vistaHistorial }[estado.pestana]();
  raiz.replaceChildren(
    el('header', { class: 'barra' }, el('img', { src: 'logo-fadwa.png', alt: '' }), el('h1', null, 'Programa de puntos · reglas'),
      el('span', { class: 'usuario' }, `${estado.sesion.usuario} · ${estado.sesion.rol}`),
      el('button', { class: 'sec', type: 'button', onclick: async () => { await api('DELETE', '/sesion'); estado.sesion = null; pintar(); } }, 'Salir')),
    el('nav', { class: 'pestanas', role: 'tablist' }, pestanas.map(([id, texto]) => el('button', {
      type: 'button', role: 'tab', 'aria-selected': String(estado.pestana === id),
      onclick: () => { estado.pestana = id; estado.errores = null; estado.mensaje = null; pintar(); } }, texto))),
    el('main', null, vista), barraAcciones());
}

cargar().catch((e) => { raiz.replaceChildren(el('p', { class: 'cargando' }, `No se pudo cargar la pantalla: ${e.message}`)); });
