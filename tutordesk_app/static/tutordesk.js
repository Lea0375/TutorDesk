// Small enhancements only: every page still reads correctly without this file,
// except the edit dialogs, which call the existing PATCH API.
(function () {
  'use strict';
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';

  // Filter any list marked data-filter-list using its search box and checkbox.
  document.querySelectorAll('[data-filter-list]').forEach((list) => {
    const scope = list.closest('[data-filter-scope]') || document;
    const search = scope.querySelector('[data-filter-search]');
    const toggle = scope.querySelector('[data-filter-toggle]');
    const none = scope.querySelector('[data-filter-none]');
    const apply = () => {
      const words = (search?.value || '').trim().toLocaleLowerCase();
      let shown = 0;
      list.querySelectorAll('[data-filter-item]').forEach((item) => {
        const text = item.textContent.toLocaleLowerCase();
        const match = text.includes(words) && (!toggle?.checked || item.dataset.filterFlag === '1');
        item.hidden = !match;
        if (match) shown += 1;
      });
      list.querySelectorAll('[data-filter-group]').forEach((group) => {
        group.hidden = !group.querySelector('[data-filter-item]:not([hidden])');
      });
      if (none) none.hidden = shown > 0;
    };
    search?.addEventListener('input', apply);
    toggle?.addEventListener('change', apply);
  });

  // Edit dialogs: a button names its dialog, the URL and the current values.
  document.querySelectorAll('[data-edit]').forEach((button) => {
    button.addEventListener('click', () => {
      const dialog = document.getElementById(button.dataset.edit);
      const form = dialog.querySelector('form');
      const values = JSON.parse(button.dataset.values);
      form.dataset.url = button.dataset.url;
      dialog.querySelector('[data-error]').hidden = true;
      Object.entries(values).forEach(([name, value]) => {
        const field = form.elements[name];
        if (field) field.value = value ?? '';
      });
      const title = dialog.querySelector('[data-edit-title]');
      if (title) title.textContent = button.dataset.title;
      dialog.showModal();
    });
  });
  document.querySelectorAll('dialog [data-close]').forEach((button) => {
    button.addEventListener('click', () => button.closest('dialog').close());
  });
  document.querySelectorAll('dialog form').forEach((form) => {
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      const box = form.querySelector('[data-error]');
      const save = form.querySelector('[type="submit"]');
      const body = {};
      for (const [name, value] of new FormData(form).entries()) {
        const text = value.trim();
        if (form.elements[name].type === 'number') body[name] = Number(text);
        else if (form.elements[name].dataset.nullable !== undefined) body[name] = text || null;
        else body[name] = text;
      }
      if ('phone' in body && !body.phone && !body.email) {
        box.textContent = 'Keep a phone number or an email so the center can reach this family.';
        box.hidden = false;
        return;
      }
      if ('preferred_language' in body && !body.preferred_language) delete body.preferred_language;
      save.disabled = true;
      box.hidden = true;
      try {
        const response = await fetch(form.dataset.url, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
          body: JSON.stringify(body),
        });
        if (response.ok) { location.reload(); return; }
        const reply = await response.json().catch(() => ({}));
        const messages = { 401: 'Your sign-in has expired. Reload the page and sign in again.',
          403: 'Your role cannot make this change.', 404: 'This record is no longer available.' };
        box.textContent = messages[response.status] || reply.error || 'That change could not be saved. Check the values and try again.';
      } catch (_) {
        box.textContent = 'TutorDesk could not be reached. Nothing was saved.';
      }
      box.hidden = false;
      save.disabled = false;
    });
  });

  // Enrollment: show the chosen session and the tuition rule for the currency.
  const session = document.getElementById('occurrence_id');
  if (session) {
    const panel = document.querySelector('[data-session-summary]');
    const show = () => {
      const option = session.selectedOptions[0];
      const has = Boolean(option && option.value);
      panel.querySelector('[data-empty]').hidden = has;
      panel.querySelector('[data-chosen]').hidden = !has;
      if (has) {
        ['class', 'schedule', 'first', 'places'].forEach((key) => {
          panel.querySelector(`[data-show="${key}"]`).textContent = option.dataset[key];
        });
      }
    };
    session.addEventListener('change', show);
    show();
    const currency = document.getElementById('currency');
    const hint = document.getElementById('tuition-hint');
    const rule = () => {
      hint.textContent = currency.value === 'LBP' ? 'LBP: whole amounts only.' : 'USD: up to 2 decimals.';
    };
    currency.addEventListener('change', rule);
    rule();
  }

  // On phones the nav scrolls sideways: keep the current page's item in view.
  document.querySelector('.nav [aria-current="page"]')?.scrollIntoView({ block: 'nearest', inline: 'center' });

  document.querySelectorAll('[data-print]').forEach((button) => {
    button.addEventListener('click', () => window.print());
  });
})();
