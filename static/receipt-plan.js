(() => {
  const container = document.querySelector('#terms');
  const rows = document.querySelector('#term-list');
  const count = document.querySelector('#id_terms-TOTAL_FORMS');
  const add = document.querySelector('#add-term');
  const remove = document.querySelector('#remove-term');
  function cents(value) {
    const canonical = value.includes(',') ? value.replaceAll('.', '').replace(',', '.') : value;
    return Math.round(Number(canonical) * 100);
  }
  function refresh() {
    count.value = rows.children.length;
    add.disabled = rows.children.length >= 59;
    remove.disabled = !rows.children.length;
    let rest = cents(container.dataset.total);
    rows.querySelectorAll('input[name$="-amount"]').forEach(field => { rest -= cents(field.value); });
    document.querySelector('#first-value').textContent = rest > 0
      ? 'Primeira parcela · ' + (rest / 100).toLocaleString('pt-BR', {style:'currency',currency:'BRL'})
      : 'Reserve um valor positivo para a primeira parcela.';
  }
  add.onclick = () => {
    const template = document.querySelector('#new-term');
    rows.insertAdjacentHTML('beforeend', template.innerHTML.replaceAll('__prefix__', count.value));
    rows.lastElementChild.querySelector('input').focus();
    refresh();
  };
  remove.onclick = () => { rows.lastElementChild?.remove(); refresh(); };
  rows.addEventListener('input', refresh);
  refresh();
})();
