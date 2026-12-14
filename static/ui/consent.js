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

  // Read defaults apply only when the owner shares an account. A tool-only
  // connection must never request account permissions from the broker.
  form.addEventListener('formdata', ({formData}) => {
    if (!formData.has('account')) formData.delete('permission');
  });

  form.addEventListener('submit', event => {
    const submitter = event.submitter;
    if (!submitter || submitter.value !== 'approve') {
      errorEl.hidden = true;
      errorEl.textContent = '';
      return;
    }

    const accountInputs = [...form.querySelectorAll('input[name="account"]:not(:disabled)')];
    const permInputs = [...form.querySelectorAll('input[name="permission"]:not(:disabled)')];
    const connections = [...form.querySelectorAll('input:is([name="agent"],[name="tool"]):not(:disabled)')];
    const hasConnection = connections.some(input => input.checked);
    const hasAccount = accountInputs.some(input => input.checked);
    const hasPerm = permInputs.some(input => input.checked);

    if (!accountInputs.length && !connections.length) {
      event.preventDefault();
      errorEl.textContent = 'Connect an account, agent or tool in Hitch first, or deny this request.';
      errorEl.hidden = false;
      return;
    }

    if ((!hasAccount && !hasConnection) || (hasAccount && !hasPerm)) {
      event.preventDefault();
      errorEl.textContent = !hasAccount
        ? 'Select at least one account, agent or tool, or choose Deny access.'
        : 'Select at least one operation for the accounts you chose.';
      errorEl.hidden = false;
      const target = !hasAccount ? accountInputs[0] || connections[0] : permInputs[0];
      if (target) target.focus();
      return;
    }
    const read = permInputs.find(input => input.value === 'read');
    const requestsWrite = permInputs.some(input => input.checked && ['reply', 'comment'].includes(input.value));
    if (hasAccount && requestsWrite && !read?.checked) {
      event.preventDefault();
      errorEl.textContent = 'Select read to let Hitch verify the destination of proposed replies and comments.';
      errorEl.hidden = false;
      read?.focus();
      return;
    }

    errorEl.hidden = true;
    errorEl.textContent = '';
  });
})();
