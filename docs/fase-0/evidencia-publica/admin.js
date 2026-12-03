import { escape, money } from './shared/render.js';
const $ = selector => document.querySelector(selector);
let categories = [];
let editing = null;
let deleting = null;
let busy = false;
let loaded = false;
let setupMode = false;
const form = $('#item-form');
const status = $('#status');

async function api(path, options = {}) {
  const response = await fetch(path, { cache: 'no-store', ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers } });
  let body;
  try { body = await response.json(); } catch { throw new Error('No pudimos leer la respuesta. Recarga la lista para comprobar los cambios.'); }
  if (!response.ok) {
    if (response.status === 401 && (path.startsWith('/api/admin/') || path === '/api/auth/password')) showSignedOut();
    throw new Error(body.error || 'No se pudo completar la operación.');
  }
  return body;
}
function notify(message) { status.textContent = message; }
function showSignedOut() {
  categories = [];
  loaded = false;
  $('#products').replaceChildren();
  $('#management').hidden = true;
  $('#new-item').hidden = true;
  $('#sign-out').hidden = true;
  $('#change-password').hidden = true;
  $('#login').hidden = false;
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  $('#password-form').reset();
  notify('Inicia sesión con tu usuario y contraseña.');
}
function configureLogin(session) {
  setupMode = Boolean(session.needsSetup);
  $('#auth-title').textContent = setupMode ? 'Crear cuenta administradora' : 'Acceso de administrador';
  $('#auth-description').textContent = setupMode
    ? (session.setupAvailable ? 'Crea tu usuario y contraseña para comenzar a administrar la carta.' : 'La configuración inicial debe habilitarse en el servidor antes de crear tu cuenta.')
    : 'Ingresa tu usuario y contraseña para gestionar la carta.';
  $('#auth-form').hidden = setupMode && !session.setupAvailable;
  $('#auth-submit').textContent = setupMode ? 'Crear cuenta y entrar' : 'Iniciar sesión';
  $('#auth-password').autocomplete = setupMode ? 'new-password' : 'current-password';
  $('#auth-password').minLength = setupMode ? 12 : 1;
  $('#confirm-password-field').hidden = !setupMode;
  $('#auth-confirm').disabled = !setupMode;
  $('#auth-confirm').required = setupMode;
  $('#password-help').hidden = !setupMode;
  const tokenRequired = setupMode && session.setupRequiresToken;
  $('#setup-token-field').hidden = !tokenRequired;
  $('#setup-token').disabled = !tokenRequired;
  $('#setup-token').required = tokenRequired;
}
function allItems() { return categories.flatMap(category => category.items); }
// Categories are grouped by the page they belong to; titles such as «Salado» repeat across menus.
const MENU_LABELS = { carta: 'Carta', interludio: 'Menú Interludio' };
const menuLabel = category => MENU_LABELS[category.menu] || category.menu;
function categoryOptions(withMenuFilter = false) {
  return Object.keys(MENU_LABELS).map(menu => {
    const group = categories.filter(c => c.menu === menu);
    if (!group.length) return '';
    return `<optgroup label="${escape(MENU_LABELS[menu])}">${withMenuFilter ? `<option value="menu:${escape(menu)}">Todo: ${escape(MENU_LABELS[menu])}</option>` : ''}${group.map(c => `<option value="${escape(c.id)}">${escape(c.title)}</option>`).join('')}</optgroup>`;
  }).join('');
}
function render() {
  const filter = $('#category-filter').value;
  $('#category-filter').innerHTML = '<option value="">Todas las categorías</option>' + categoryOptions(true);
  $('#category-filter').value = filter;
  const visible = categories.filter(c => !filter || (filter.startsWith('menu:') ? c.menu === filter.slice(5) : c.id === filter));
  $('#products').innerHTML = visible.map(category => `<section class="menu-section"><div class="section-heading"><div><p class="section-number">${escape(menuLabel(category))}</p><h2>${escape(category.title)}</h2></div><span class="section-diamond" aria-hidden="true">◇</span></div><div class="menu-grid">${category.items.map(item => `<article class="menu-item"><div class="item-line"><h3>${escape(item.title)}</h3><span class="price">${money(item.price)}</span></div>${item.description ? `<p class="item-description">${escape(item.description)}</p>` : ''}${item.variants.length ? `<dl class="variants">${item.variants.map(v => `<div><dt>${escape(v.name)}</dt><dd>${money(v.price)}</dd></div>`).join('')}</dl>` : ''}<div class="item-actions"><span class="badge ${item.active ? '' : 'inactive'}">${item.active ? 'Activo' : 'Inactivo'}</span><button class="text-button" data-edit="${escape(item.id)}" aria-label="Editar ${escape(item.title)}">Editar</button><button class="text-button delete-button" data-delete="${escape(item.id)}" aria-label="Eliminar ${escape(item.title)}">Eliminar</button></div></article>`).join('') || '<p class="field-help">Sin productos en esta categoría.</p>'}</div></section>`).join('');
  const items = allItems();
  $('#product-count').textContent = `${items.length} productos · ${items.filter(i => i.active).length} activos`;
}
async function load() {
  if (busy) return;
  busy = true;
  $('#reload').disabled = true;
  $('#retry').disabled = true;
  notify('Cargando productos…');
  try {
    const session = await api('/api/session');
    configureLogin(session);
    $('#sign-out').hidden = !session.signedIn;
    $('#change-password').hidden = !session.signedIn;
    $('#login').hidden = session.signedIn;
    if (!session.admin) {
      showSignedOut();
      $('#retry').hidden = true;
      notify(session.needsSetup ? 'Configura tu cuenta administradora para comenzar.' : 'Inicia sesión para continuar.');
      return;
    }
    ({ categories } = await api('/api/admin/menu'));
    render();
    loaded = true;
    $('#management').hidden = false;
    $('#new-item').hidden = false;
    $('#retry').hidden = true;
    notify(`Sesión iniciada como ${session.username}. Carta actualizada.`);
  } catch (error) {
    notify(error.message || 'No se pudo conectar. Inténtalo nuevamente.');
    $('#retry').hidden = false;
  } finally { busy = false; $('#reload').disabled = false; $('#retry').disabled = false; }
}
function addVariant(variant = { name: '', price: '' }) {
  const row = document.createElement('div');
  row.className = 'variant-row';
  row.innerHTML = `<label>Nombre<input class="variant-name" required maxlength="160" value="${escape(variant.name)}"></label><label>Precio (CLP)<input class="variant-price" type="number" min="0" max="999999999" step="1" required value="${escape(variant.price)}"></label><button type="button" class="text-button" aria-label="Quitar variante">Quitar</button>`;
  row.querySelector('button').addEventListener('click', () => row.remove());
  $('#variants').append(row);
}
function openEditor(item = null) {
  if (busy || !loaded) return;
  editing = item;
  form.reset();
  form.elements.title.setCustomValidity('');
  $('#item-category').innerHTML = categoryOptions();
  $('#editor-title').textContent = item ? 'Editar producto' : 'Agregar producto';
  $('#form-error').hidden = true;
  $('#variants').replaceChildren();
  $('#extras').open = Boolean(item?.variants.length || item?.note);
  if (item) {
    for (const key of ['title', 'description', 'price', 'categoryId', 'note']) form.elements[key].value = item[key];
    form.elements.active.checked = item.active;
    item.variants.forEach(addVariant);
  } else if ($('#category-filter').value.startsWith('menu:')) form.elements.categoryId.value = categories.find(c => c.menu === $('#category-filter').value.slice(5))?.id ?? '';
  else if ($('#category-filter').value) form.elements.categoryId.value = $('#category-filter').value;
  $('#editor').showModal();
  form.elements.title.focus();
}
function closeEditor() { if (!busy) $('#editor').close(); }
$('#new-item').addEventListener('click', () => openEditor());
$('#cancel-editor').addEventListener('click', closeEditor);
$('#close-editor').addEventListener('click', closeEditor);
$('#editor').addEventListener('cancel', event => { if (busy) event.preventDefault(); });
$('#add-variant').addEventListener('click', () => {
  if ($('#variants').children.length < 20) addVariant();
});
form.elements.title.addEventListener('input', () => form.elements.title.setCustomValidity(''));
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  if (!form.elements.title.value.trim()) {
    form.elements.title.setCustomValidity('Escribe un título.');
    form.elements.title.reportValidity();
    return;
  }
  const item = {
    title: form.elements.title.value.trim(), description: form.elements.description.value.trim(),
    price: Number(form.elements.price.value), categoryId: form.elements.categoryId.value,
    active: form.elements.active.checked, note: form.elements.note.value.trim(),
    variants: [...$('#variants').children].map(row => ({ name: row.querySelector('.variant-name').value.trim(), price: Number(row.querySelector('.variant-price').value) })),
    ...(editing ? { version: editing.version } : {}),
  };
  busy = true;
  $('#item-fields').disabled = true;
  $('#save-item').disabled = true;
  $('#save-item').textContent = 'Guardando…';
  $('#form-error').hidden = true;
  try {
    ({ categories } = await api(editing ? `/api/admin/menu/${encodeURIComponent(editing.id)}` : '/api/admin/menu', { method: editing ? 'PUT' : 'POST', body: JSON.stringify(item) }));
    render();
    $('#editor').close();
    $('#new-item').focus();
    notify(editing ? 'Producto actualizado.' : 'Producto agregado.');
  } catch (error) {
    $('#form-error').textContent = error.message || 'No se pudo guardar. Comprueba tu conexión y recarga la lista antes de reintentar.';
    $('#form-error').hidden = false;
  } finally {
    busy = false;
    $('#item-fields').disabled = false;
    $('#save-item').disabled = false;
    $('#save-item').textContent = 'Guardar producto';
  }
});
$('#products').addEventListener('click', event => {
  if (busy) return;
  const edit = event.target.closest('[data-edit]');
  if (edit) return openEditor(allItems().find(item => item.id === edit.dataset.edit));
  const button = event.target.closest('[data-delete]');
  if (!button) return;
  deleting = allItems().find(item => item.id === button.dataset.delete);
  $('#delete-message').textContent = `¿Eliminar «${deleting.title}»? Esta acción no se puede deshacer.`;
  $('#delete-error').hidden = true;
  $('#delete-dialog').showModal();
  $('#cancel-delete').focus();
});
$('#cancel-delete').addEventListener('click', () => { if (!busy) $('#delete-dialog').close(); });
$('#delete-dialog').addEventListener('cancel', event => { if (busy) event.preventDefault(); });
$('#confirm-delete').addEventListener('click', async () => {
  if (busy || !deleting) return;
  busy = true;
  $('#confirm-delete').disabled = true;
  try {
    ({ categories } = await api(`/api/admin/menu/${encodeURIComponent(deleting.id)}`, { method: 'DELETE', body: JSON.stringify({ version: deleting.version }) }));
    render();
    $('#delete-dialog').close();
    $('#new-item').focus();
    notify('Producto eliminado.');
  } catch (error) {
    $('#delete-error').textContent = error.message || 'No se pudo eliminar. Recarga la lista para comprobar los cambios.';
    $('#delete-error').hidden = false;
  } finally { busy = false; $('#confirm-delete').disabled = false; }
});
$('#category-filter').addEventListener('change', render);
$('#reload').addEventListener('click', load);
$('#retry').addEventListener('click', load);

$('#auth-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  const authForm = event.currentTarget;
  const password = authForm.elements.password.value;
  $('#auth-error').hidden = true;
  if (setupMode && password !== authForm.elements.confirmPassword.value) {
    $('#auth-error').textContent = 'Las contraseñas no coinciden.';
    $('#auth-error').hidden = false;
    return;
  }
  busy = true;
  $('#auth-fields').disabled = true;
  $('#auth-submit').textContent = setupMode ? 'Creando cuenta…' : 'Ingresando…';
  let succeeded = false;
  try {
    await api(setupMode ? '/api/auth/setup' : '/api/auth/login', { method: 'POST', body: JSON.stringify({
      username: authForm.elements.username.value.trim(), password,
      ...(setupMode ? { setupToken: authForm.elements.setupToken.value } : {}),
    }) });
    authForm.reset();
    succeeded = true;
  } catch (error) {
    $('#auth-error').textContent = error.message || 'No se pudo conectar. Inténtalo nuevamente.';
    $('#auth-error').hidden = false;
  } finally {
    busy = false;
    $('#auth-fields').disabled = false;
    $('#auth-submit').textContent = setupMode ? 'Crear cuenta y entrar' : 'Iniciar sesión';
  }
  if (succeeded) { await load(); $('#new-item').focus(); }
});
$('#sign-out').addEventListener('click', async () => {
  if (busy) return;
  busy = true;
  $('#sign-out').disabled = true;
  try {
    await api('/api/auth/logout', { method: 'POST', body: '{}' });
    showSignedOut();
    $('#auth-form').reset();
    $('#auth-error').hidden = true;
    notify('Sesión cerrada.');
    $('#auth-username').focus();
  } catch (error) { notify(error.message || 'No se pudo cerrar la sesión. Inténtalo nuevamente.'); }
  finally { busy = false; $('#sign-out').disabled = false; }
});
$('#change-password').addEventListener('click', () => {
  if (busy) return;
  $('#password-form').reset();
  $('#password-error').hidden = true;
  $('#password-dialog').showModal();
  $('#current-password').focus();
});
$('#cancel-password').addEventListener('click', () => {
  if (!busy) { $('#password-dialog').close(); $('#password-form').reset(); }
});
$('#password-dialog').addEventListener('cancel', event => {
  if (busy) event.preventDefault(); else $('#password-form').reset();
});
$('#password-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (busy) return;
  const passwordForm = event.currentTarget;
  $('#password-error').hidden = true;
  if (passwordForm.elements.newPassword.value !== passwordForm.elements.confirmPassword.value) {
    $('#password-error').textContent = 'Las contraseñas nuevas no coinciden.';
    $('#password-error').hidden = false;
    return;
  }
  busy = true;
  $('#password-fields').disabled = true;
  $('#save-password').disabled = true;
  $('#save-password').textContent = 'Guardando…';
  try {
    await api('/api/auth/password', { method: 'POST', body: JSON.stringify({
      currentPassword: passwordForm.elements.currentPassword.value, newPassword: passwordForm.elements.newPassword.value,
    }) });
    showSignedOut();
    notify('Contraseña actualizada. Inicia sesión con tu nueva contraseña.');
    $('#auth-password').focus();
  } catch (error) {
    if ($('#password-dialog').open) {
      $('#password-error').textContent = error.message || 'No se pudo cambiar la contraseña.';
      $('#password-error').hidden = false;
    } else notify(error.message);
  } finally {
    busy = false;
    $('#password-fields').disabled = false;
    $('#save-password').disabled = false;
    $('#save-password').textContent = 'Guardar contraseña';
  }
});
load();
