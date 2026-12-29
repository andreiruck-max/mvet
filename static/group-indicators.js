(() => {
  const table = document.getElementById('group-indicators');
  if (!table) return;
  const body = table.tBodies[0], original = Array.from(body.rows);
  const key = 'mvet:group:indicators:' + table.dataset.user;
  const label = row => row.querySelector('th').textContent.trim();
  const status = document.getElementById('group-order-status');
  const controls = document.getElementById('group-order-controls');
  function restore() {
    try {
      const order = JSON.parse(localStorage.getItem(key));
      if (Array.isArray(order)) {
        for (const name of order) {
          const found = original.find(row => label(row) === name);
          if (found) body.append(found);
        }
        for (const row of original) if (!order.includes(label(row))) body.append(row);
      }
    } catch (_) { status.textContent = 'Ordem local indisponível.'; }
  }
  function save() {
    try {
      localStorage.setItem(key, JSON.stringify(Array.from(body.rows, label)));
      status.textContent = 'Ordem salva neste navegador para seu usuário.';
    } catch (_) { status.textContent = 'Ordem temporária. Armazenamento indisponível.'; }
  }
  restore();
  const column = document.createElement('th');
  column.textContent = 'Ordem';
  table.tHead.rows[0].append(column);
  for (const row of original) {
    const cell = row.insertCell();
    for (const up of [true, false]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = up ? '↑' : '↓';
      button.setAttribute('aria-label', (up ? 'Subir ' : 'Descer ') + label(row));
      button.addEventListener('click', () => {
        const peer = up ? row.previousElementSibling : row.nextElementSibling;
        if (!peer) return;
        if (up) body.insertBefore(row, peer);
        else body.insertBefore(peer, row);
        button.focus();
        save();
      });
      cell.append(button);
    }
  }
  controls.hidden = false;
  controls.querySelector('button').addEventListener('click', () => {
    body.append(...original);
    save();
  });
})();
