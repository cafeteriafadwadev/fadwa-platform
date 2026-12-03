import { renderNav, renderSections } from './shared/render.js';
let scheduled = false;
function updateActiveCategory() {
  const sections = [...document.querySelectorAll('.menu-section')];
  if (!sections.length) return;
  const offset = window.matchMedia('(max-width: 760px)').matches ? 155 : 120;
  let current = sections[0];
  for (const section of sections) if (section.getBoundingClientRect().top <= offset) current = section;
  document.querySelectorAll('.category-link').forEach(link => {
    const active = link.hash === '#' + current.id;
    link.classList.toggle('is-active', active);
    if (active) link.setAttribute('aria-current', 'location'); else link.removeAttribute('aria-current');
  });
}
window.addEventListener('scroll', () => {
  if (!scheduled) { scheduled = true; requestAnimationFrame(() => { updateActiveCategory(); scheduled = false; }); }
}, { passive: true });
let refreshing = false;
let previous = '';
async function refresh() {
  if (refreshing || document.hidden) return;
  refreshing = true;
  const status = document.querySelector('#menu-status');
  const retry = document.querySelector('#retry-menu');
  try {
    const response = await fetch('/api/menu', { cache: 'no-store' });
    if (!response.ok) throw new Error();
    const { categories } = await response.json();
    const next = JSON.stringify(categories);
    if (next !== previous) {
      const menu = categories.filter(category => category.items.length);
      document.querySelector('.categories').innerHTML = renderNav(menu);
      document.querySelector('#menu-sections').innerHTML = menu.length ? renderSections(menu) : '<p>Pronto tendremos nuevos sabores para ti.</p>';
      document.querySelector('.menu-count').textContent = `${menu.reduce((n, c) => n + c.items.length, 0)} sabores por descubrir`;
      previous = next;
      updateActiveCategory();
    }
    status.hidden = true;
    retry.hidden = true;
  } catch {
    status.textContent = 'No se pudo actualizar la carta. Los precios mostrados podrían haber cambiado.';
    status.hidden = false;
    retry.hidden = false;
  } finally { refreshing = false; }
}
document.querySelector('#retry-menu').addEventListener('click', refresh);
window.addEventListener('focus', refresh);
document.addEventListener('visibilitychange', refresh);
setInterval(refresh, 30000);
updateActiveCategory();
refresh();
