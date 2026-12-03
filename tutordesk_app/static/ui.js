/* Progressive enhancement only: forms and parent navigation work without JavaScript. */
(() => {
  'use strict';
  const copy = document.body.dataset;
  const themeButton=document.querySelector('[data-theme-toggle]');
  if(themeButton) themeButton.setAttribute('aria-pressed',String(document.documentElement.dataset.theme==='dark'));
  if(themeButton) themeButton.addEventListener('click',()=>{
    const dark=document.documentElement.dataset.theme!=='dark';
    document.documentElement.dataset.theme=dark?'dark':'light';
    themeButton.setAttribute('aria-pressed',String(dark));
    try{localStorage.setItem('td-appearance',dark?'dark':'light');}catch(error){}
  });
  document.querySelectorAll('.account-menu').forEach(menu=>{
    document.addEventListener('click',event=>{if(!menu.contains(event.target))menu.open=false;});
    document.addEventListener('keydown',event=>{if(event.key==='Escape')menu.open=false;});
  });
  const main = document.querySelector('main');
  if (!main) return;
  // Filter only the records rendered by the server for this signed-in center.
  const grid = main.querySelector('.class-grid');
  const table = main.querySelector('table');
  const searchable = main.dataset.searchable === 'true';
  const items = grid ? Array.from(grid.children) : searchable && table ? Array.from(table.querySelectorAll('tbody > tr')).filter(row => !row.querySelector('[colspan]')) : [];
  if (items.length && searchable && !main.querySelector('form[data-save-kind]')) {
    const wrapper = grid || table.closest('.card') || table;
    const tools = document.createElement('div'); tools.className = 'list-tools'; tools.setAttribute('role', 'search');
    const label = document.createElement('label');
    const title = document.createElement('span'); title.className = 'visually-hidden'; title.textContent = copy.uiSearch;
    const search = document.createElement('input'); search.type = 'search'; search.placeholder = copy.uiPlaceholder; search.autocomplete = 'off';
    label.append(title, search);
    const clear = document.createElement('button'); clear.type = 'button'; clear.textContent = copy.uiClear; clear.hidden = true;
    const count = document.createElement('span'); count.className = 'result-count'; count.setAttribute('aria-live', 'polite');
    const empty = document.createElement('p'); empty.className = 'filter-empty'; empty.textContent = copy.uiNoResults; empty.hidden = true;
    tools.append(label, clear, count); wrapper.before(tools); wrapper.after(empty);
    let dayFilter, availabilityFilter;
    if (grid) {
      dayFilter = document.createElement('select'); dayFilter.setAttribute('aria-label', copy.uiAllDays);
      dayFilter.add(new Option(copy.uiAllDays, ''));
      const days = new Map(items.map(item => [item.dataset.weekday, item.dataset.dayName]));
      [...days].sort((a,b) => Number(a[0]) - Number(b[0])).forEach(([key, value]) => dayFilter.add(new Option(value, key)));
      availabilityFilter = document.createElement('select'); availabilityFilter.setAttribute('aria-label', copy.uiAvailability);
      availabilityFilter.add(new Option(copy.uiAllClasses, '')); availabilityFilter.add(new Option(copy.uiPlaces, 'available')); availabilityFilter.add(new Option(copy.uiFull, 'full'));
      const views = document.createElement('div'); views.className = 'view-switch';
      [['grid', copy.uiGrid], ['compact', copy.uiList]].forEach(([kind, text]) => {
        const button = document.createElement('button'); button.type = 'button'; button.textContent = text; button.setAttribute('aria-pressed', String(kind === 'grid'));
        button.addEventListener('click', () => { grid.classList.toggle('compact-view', kind === 'compact'); [...views.children].forEach(child => child.setAttribute('aria-pressed', String(child === button))); }); views.append(button);
      });
      tools.insertBefore(dayFilter, count); tools.insertBefore(availabilityFilter, count); tools.append(views);
      dayFilter.addEventListener('change', () => filter(true)); availabilityFilter.addEventListener('change', () => filter(true));
      document.addEventListener('td:places-updated', () => filter(false));
    }
    let currentPage=1;
    const pageSize=grid?6:10;
    const pagination=document.createElement('nav');pagination.className='pagination';
    pagination.setAttribute('aria-label',copy.uiPagination);
    const previous=document.createElement('button');previous.type='button';previous.className='ghost';previous.textContent=copy.uiPrevious;
    const pageLabel=document.createElement('span');pageLabel.setAttribute('aria-live','polite');
    const next=document.createElement('button');next.type='button';next.className='ghost';next.textContent=copy.uiNext;
    pagination.append(previous,pageLabel,next);wrapper.after(pagination);
    previous.onclick=()=>{currentPage--;filter(false);tools.scrollIntoView({block:'start'});};
    next.onclick=()=>{currentPage++;filter(false);tools.scrollIntoView({block:'start'});};
    const normalize = value => value.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    function filter(reset=true) {
      if(reset!==false)currentPage=1;
      const query = normalize(search.value.trim()); let shown = 0;
      items.forEach(item => {
        const matchesDay = !dayFilter || !dayFilter.value || item.dataset.weekday === dayFilter.value;
        const nextBadge = grid && item.querySelector('.seats .badge');
        const full = nextBadge && nextBadge.classList.contains('full');
        const available = nextBadge && (nextBadge.classList.contains('ok') || nextBadge.classList.contains('low'));
        const matchesPlaces = !availabilityFilter || !availabilityFilter.value || (availabilityFilter.value === 'full' ? full : available);
        item.hidden = !normalize(item.textContent).includes(query) || !matchesDay || !matchesPlaces;
        if (!item.hidden) shown++;
      });
      const matches=items.filter(item=>!item.hidden);
      const pages=Math.max(1,Math.ceil(matches.length/pageSize));currentPage=Math.min(pages,Math.max(1,currentPage));
      matches.forEach((item,index)=>{item.hidden=index<(currentPage-1)*pageSize||index>=currentPage*pageSize;});
      pagination.hidden=pages<=1;previous.disabled=currentPage<=1;next.disabled=currentPage>=pages;
      pageLabel.textContent=copy.uiPage.replace('{page}',currentPage).replace('{pages}',pages);
      count.textContent = copy.uiShowing.replace('{start}',matches.length?(currentPage-1)*pageSize+1:0).replace('{end}',Math.min(currentPage*pageSize,matches.length)).replace('{total}',matches.length);
      clear.hidden = !query; empty.hidden = shown > 0;
    }
    search.addEventListener('input', filter); clear.addEventListener('click', () => { search.value = ''; filter(); search.focus(); }); filter();
  }
  const sessionSelect = main.querySelector('#occurrence_id');
  const classFilter = main.querySelector('#class-filter');
  const upcomingFilter = main.querySelector('#upcoming-filter');
  if (sessionSelect && classFilter && upcomingFilter) {
    const options = Array.from(sessionSelect.options).map(option => option.cloneNode(true));
    const selected = options.find(option => option.value && option.selected);
    const groups = new Map(options.filter(option => option.value).map(option => [option.dataset.class, option.dataset.className]));
    groups.forEach((name, id) => classFilter.add(new Option(name, id)));
    if (selected) { classFilter.value = selected.dataset.class; if (Date.parse(selected.dataset.start) < Date.now()) upcomingFilter.checked = false; }
    const empty = main.querySelector('[data-session-empty]');
    const apply = () => {
      const current = sessionSelect.value;
      sessionSelect.replaceChildren();
      const now = Date.now();
      options.forEach(option => {
        if (!option.value || ((!classFilter.value || option.dataset.class === classFilter.value) && (!upcomingFilter.checked || Date.parse(option.dataset.start) >= now))) sessionSelect.add(option.cloneNode(true));
      });
      sessionSelect.value = Array.from(sessionSelect.options).some(option => option.value === current) ? current : '';
      empty.hidden = sessionSelect.options.length > 1;
    };
    classFilter.addEventListener('change', apply); upcomingFilter.addEventListener('change', apply);
    main.querySelector('[data-session-filters]').hidden = false; apply();
  }
  main.querySelectorAll('input[type=password]').forEach(input => {
    const wrap = document.createElement('div'); wrap.className = 'password-wrap'; input.before(wrap); wrap.append(input);
    const button = document.createElement('button'); button.type = 'button'; button.className = 'password-toggle'; button.textContent = copy.uiShow; button.setAttribute('aria-pressed', 'false');
    button.addEventListener('click', () => { const show = input.type === 'password'; input.type = show ? 'text' : 'password'; button.textContent = show ? copy.uiHide : copy.uiShow; button.setAttribute('aria-pressed', String(show)); }); wrap.append(button);
  });
  // Native form values and TD-17 recovery stay authoritative; never auto-retry or disable saves here.
  const forms = Array.from(main.querySelectorAll('form[method=post]')).filter(form => !form.classList.contains('inline'));
  const dirty = new Set();
  forms.forEach(form => {
    const initial = new URLSearchParams(new FormData(form)).toString();
    const update = () => { if (new URLSearchParams(new FormData(form)).toString() === initial) dirty.delete(form); else dirty.add(form); };
    form.addEventListener('input', update); form.addEventListener('change', update);
    form.addEventListener('submit', () => dirty.delete(form));
  });
  window.addEventListener('beforeunload', event => { if (dirty.size) { event.preventDefault(); event.returnValue = ''; } });
  // The current section is kept visible in the horizontally scrollable mobile navigation.
  const active = document.querySelector('.menu [aria-current=page]');
  if (active && active.parentElement.scrollWidth > active.parentElement.clientWidth) {
    active.parentElement.scrollLeft = active.offsetLeft - active.parentElement.offsetLeft;
  }
})();
