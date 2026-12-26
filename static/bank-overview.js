(() => {
  const root = document.querySelector('[data-bank-overview]');
  if (!root) return;
  const form = root.querySelector('form');
  const message = root.querySelector('[role=status]');
  const summary = root.querySelector('[data-bank-summary]');
  let timer, pending = false, previous;
  async function check(refresh = false) {
    if (pending) return;
    pending = true;
    clearTimeout(timer);
    let delay = 30000;
    if (form) form.querySelector('button').disabled = true;
    try {
      const options = {cache:'no-store', headers:{Accept:'application/json'}};
      if (refresh) Object.assign(options, {method:'POST', body:new FormData(form)});
      const response = await fetch(root.dataset.url, options);
      if (!response.headers.get('content-type')?.includes('application/json')) throw new Error();
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || data.error || 'Confira o acesso ao Bling.');
      if (previous !== data.html) {
        summary.innerHTML = previous = data.html;
        for (const el of document.querySelectorAll('[data-bank-id]')) {
          const badge = data.badges[el.dataset.bankId];
          el.textContent = badge?.symbol || '—';
          el.className = badge?.css || '';
          el.title = badge?.label || 'Sem vínculo Bling';
          el.setAttribute('aria-label', el.title);
        }
      }
      message.textContent = data.busy ? 'Consultas em andamento…' : refresh ? 'Nenhuma nova consulta necessária.' : '';
      if (data.busy) delay = 4000;
    } catch (error) {
      message.textContent = error.message || 'Falha ao consultar o MVet. Indicadores anteriores preservados.';
    } finally {
      pending = false;
      if (form) form.querySelector('button').disabled = false;
      if (!document.hidden) timer = setTimeout(check, delay);
    }
  }
  form?.addEventListener('submit', event => { event.preventDefault(); check(true); });
  document.addEventListener('visibilitychange', () => { clearTimeout(timer); if (!document.hidden) check(); });
  check();
})();
