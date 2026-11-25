/* TD-17: persist only a submission ID, scoped to this staff account and center.
   Never store names, contact details, fees or CSRF tokens in browser storage. */
(function () {
  'use strict';
  class SaveRecovery {
    constructor({storage, key, id, kind, fetcher, onChange = () => {}}) {
      Object.assign(this, {storage, key, id, kind, fetcher, onChange});
      this.state = 'ready';
      try {
        const stored = JSON.parse(storage.getItem(key) || 'null');
        if (stored && /^[0-9a-f-]{36}$/i.test(stored.id)) {
          this.id = stored.id;
          this.state = 'unconfirmed';
        }
      } catch (_) {
        this.state = 'blocked';
      }
    }
    change(state, details = {}) {
      this.state = state;
      this.onChange(state, details);
    }
    async save(body, url) {
      if (!['ready', 'retry', 'rejected'].includes(this.state)) return;
      try {
        // Persist BEFORE transmitting. A browser/server restart leaves a recoverable ID.
        this.storage.setItem(this.key, JSON.stringify({id: this.id}));
      } catch (_) {
        this.change('blocked');
        return;
      }
      body.set('submission_id', this.id);
      this.change('saving');
      try {
        const response = await this.fetcher(url, {method: 'POST', body, credentials: 'same-origin',
          headers: {'X-TD17-Async': '1', 'Accept': 'application/json'}});
        const data = await response.json();
        if (response.ok && data.state === 'saved' && data.url) {
          this.storage.removeItem(this.key);
          this.change('saved', data);
        } else if (response.status === 422 && data.state === 'rejected') {
          this.storage.removeItem(this.key);
          this.change('rejected', data);
        } else {
          this.change('unconfirmed');
        }
      } catch (_) {
        this.change('unconfirmed');
      }
    }
    async reconcile() {
      if (['saving', 'checking', 'saved', 'blocked'].includes(this.state)) return;
      this.change('checking');
      try {
        const response = await this.fetcher(`/api/submissions/${this.kind}/${this.id}`, {
          credentials: 'same-origin', cache: 'no-store', headers: {'Accept': 'application/json'}});
        const data = await response.json();
        if (response.ok && data.state === 'saved' && data.url) {
          this.storage.removeItem(this.key);
          this.change('saved', data);
        } else if (response.ok && data.state === 'retry' && data.retry_allowed === true) {
          this.storage.removeItem(this.key);
          this.change('retry');
        } else {
          this.change('unconfirmed');
        }
      } catch (_) {
        this.change('unconfirmed');
      }
    }
  }
  if (typeof module !== 'undefined') module.exports = {SaveRecovery};
  if (typeof document === 'undefined') return;
  document.querySelectorAll('form[data-save-kind]').forEach(form => {
    const panel = form.querySelector('[data-save-recovery]');
    const label = panel.querySelector('[data-save-state]');
    const message = panel.querySelector('[data-save-message]');
    const check = panel.querySelector('[data-reconcile]');
    const link = panel.querySelector('[data-saved-link]');
    const input = form.querySelector('[name="submission_id"]');
    const controls = [...form.elements].filter(el => !panel.contains(el) && el.type !== 'hidden');
    const labels = {saving: 'Saving…', unconfirmed: 'Unconfirmed', checking: 'Checking…',
      saved: 'Saved', retry: 'Not saved — retry available', rejected: 'Check the form', blocked: 'Save recovery unavailable'};
    const messages = {
      saving: 'Waiting for confirmation. Please keep this page open.',
      unconfirmed: 'The response may have been lost. Check the submission ID before retrying.',
      checking: 'Checking the database. No new save is being sent.',
      saved: 'The saved record was confirmed. Open it below. No duplicate was created.',
      retry: 'No saved record was found and no save is currently running. Review the form, then save again with the same submission ID.',
      blocked: 'Browser storage is unavailable. Enable it and reload before saving.'
    };
    const render = (state, details = {}) => {
      panel.hidden = state === 'ready';
      label.textContent = labels[state] || '';
      message.textContent = details.error || messages[state] || '';
      controls.forEach(el => {el.disabled = !['ready', 'retry', 'rejected'].includes(state);});
      check.hidden = state !== 'unconfirmed';
      link.hidden = state !== 'saved';
      if (state === 'saved') link.href = details.url;
    };
    let controller;
    try {
      controller = new SaveRecovery({storage: window.localStorage,
        key: `tutordesk:save:${form.dataset.saveScope}:${form.dataset.saveKind}`,
        id: input.value, kind: form.dataset.saveKind, fetcher: window.fetch.bind(window), onChange: render});
    } catch (_) {
      render('blocked');
      form.addEventListener('submit', event => event.preventDefault());
      return;
    }
    input.value = controller.id;
    render(controller.state);
    form.addEventListener('submit', event => {
      event.preventDefault();
      controller.save(new FormData(form), form.action || window.location.pathname);
    });
    check.addEventListener('click', () => controller.reconcile());
    window.addEventListener('online', () => {
      if (controller.state === 'unconfirmed') controller.reconcile();
    });
    if (controller.state === 'unconfirmed') controller.reconcile();
  });
})();
