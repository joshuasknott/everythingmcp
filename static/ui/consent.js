'use strict';

(() => {
  const badge = document.querySelector('.consent-badge');
  if (badge) {
    const text = badge.textContent || '';
    if (text.includes('CIMD')) badge.classList.add('is-cimd');
    else if (text.includes('DCR')) badge.classList.add('is-dcr');
  }

  const form = document.querySelector('form.consent-form');
  if (!form) return;

  let errorEl = document.getElementById('consent-client-error');
  if (!errorEl) {
    errorEl = document.createElement('div');
    errorEl.id = 'consent-client-error';
    errorEl.className = 'alert-error';
    errorEl.setAttribute('role', 'alert');
    errorEl.hidden = true;
    const actions = form.querySelector('.consent-actions');
    if (actions) actions.before(errorEl);
    else form.append(errorEl);
  }

  form.addEventListener('submit', event => {
    const submitter = event.submitter;
    if (!submitter || submitter.value !== 'approve') {
      errorEl.hidden = true;
      errorEl.textContent = '';
      return;
    }

    const accountInputs = [...form.querySelectorAll('input[name="account"]:not(:disabled)')];
    const permInputs = [...form.querySelectorAll('input[name="permission"]:not(:disabled)')];
    const hasAccount = accountInputs.some(input => input.checked);
    const hasPerm = permInputs.some(input => input.checked);

    if (!accountInputs.length) {
      event.preventDefault();
      errorEl.textContent = 'No connected accounts are available to share. Connect an account in your dashboard first or deny this request.';
      errorEl.hidden = false;
      return;
    }

    if (!hasAccount || !hasPerm) {
      event.preventDefault();
      errorEl.textContent = !hasAccount
        ? 'Select at least one account to authorize this client, or choose Deny access.'
        : 'Select at least one operation (Search or Read) to authorize this client.';
      errorEl.hidden = false;
      const target = !hasAccount ? accountInputs[0] : permInputs[0];
      if (target) target.focus();
      return;
    }

    errorEl.hidden = true;
    errorEl.textContent = '';
  });
})();
