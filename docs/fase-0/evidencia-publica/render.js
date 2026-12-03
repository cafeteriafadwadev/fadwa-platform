export const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const money = value => '$' + new Intl.NumberFormat('es-CL').format(value);
export const renderNav = menu => menu.map((section, i) => `<a href="#${escape(section.id)}" class="category-link${i === 0 ? ' is-active' : ''}"><span>${escape(section.title)}</span><span class="category-count">${section.items.length}</span></a>`).join('\n');
export const renderSections = menu => menu.map((section, index) => `<section class="menu-section" id="${escape(section.id)}" aria-labelledby="heading-${escape(section.id)}">
  <div class="section-heading"><div><p class="section-number">${String(index + 1).padStart(2, '0')} / FADWA</p><h2 id="heading-${escape(section.id)}">${escape(section.title)}</h2>${section.subtitle ? `<p class="section-subtitle">${escape(section.subtitle)}</p>` : ''}</div><span class="section-diamond" aria-hidden="true">◇</span></div>
  ${section.note ? `<p class="section-note">${escape(section.note)}</p>` : ''}
  <div class="menu-grid">${section.items.map(item => `<article class="menu-item"><div class="item-line"><h3>${escape(item.title)}</h3>${Number.isFinite(item.price) ? `<span class="price">${money(item.price)}</span>` : ''}</div>${item.description ? `<p class="item-description">${escape(item.description)}</p>` : ''}${item.variants ? `<dl class="variants">${item.variants.map(v => `<div><dt>${escape(v.name)}</dt><dd>${money(v.price)}</dd></div>`).join('')}</dl>` : ''}${item.note ? `<p class="item-note">${escape(item.note)}</p>` : ''}</article>`).join('\n')}</div>
  ${section.extra ? `<p class="section-extra">${escape(section.extra)}</p>` : ''}
</section>`).join('\n');

// Menú Interludio Cultural: menu-sheet layout with dotted leaders between name and price.
export const renderInterludioNav = menu => menu.map((section, i) => `<a href="#${escape(section.id)}" class="chip${i === 0 ? ' is-active' : ''}">${escape(section.title)}</a>`).join('\n');
const renderDish = item => `<li class="dish">
  <div class="dish-line"><h3 class="dish-name">${escape(item.title)}</h3><span class="leader" aria-hidden="true"></span>${Number.isFinite(item.price) ? `<span class="dish-price">${money(item.price)}</span>` : ''}</div>${item.description ? `
  <p class="dish-desc">${escape(item.description)}</p>` : ''}${item.variants?.length ? `
  <dl class="dish-variants">${item.variants.map(v => `<div><dt>${escape(v.name)}</dt><dd>${money(v.price)}</dd></div>`).join('')}</dl>` : ''}${item.note ? `
  <p class="dish-note">${escape(item.note)}</p>` : ''}
</li>`;
export const renderInterludioSections = menu => menu.map((section, index) => `<section class="carta-section" id="${escape(section.id)}" aria-labelledby="heading-${escape(section.id)}">
  <header class="carta-heading">
    <p class="carta-number" aria-hidden="true">${String(index + 1).padStart(2, '0')}</p>
    <h2 id="heading-${escape(section.id)}">${escape(section.title)}</h2>${section.subtitle ? `
    <p class="carta-subtitle">${escape(section.subtitle)}</p>` : ''}
    <span class="ornament" aria-hidden="true"><i></i><b>◆</b><i></i></span>
  </header>${section.note ? `
  <p class="carta-note">${escape(section.note)}</p>` : ''}
  <ul class="dish-list" role="list">
${section.items.map(renderDish).join('\n')}
  </ul>${section.extra ? `
  <p class="carta-extra">${escape(section.extra)}</p>` : ''}
</section>`).join('\n');
