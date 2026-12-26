(() => {
  const box = document.querySelector('[data-profit-mode]');
  if (!box) return;
  const {partners, channels} = JSON.parse(document.getElementById('commission-options').textContent);
  const {channel, commission_payee: payee, commission_manual_total: amount, fixed_profit: fixed} = box.closest('form').elements;
  const field = amount.closest('.field');
  function update() {
    const id = payee.value || channels[channel.value];
    const partner = partners[id];
    box.hidden = !!id && !partner;
    fixed.parentElement.hidden = !partner;
    field.hidden = !!partner && !fixed.checked && !amount.value;
    box.querySelector('small').textContent = !id ? 'Sem comissionado. Selecione uma pessoa ou um canal vinculado.' :
      !partner ? '' : fixed.checked ? 'Valor fixo. Mudanças de imposto e custo não alterarão esta comissão.' :
      partner + ' · cálculo automático na confirmação.';
  }
  fixed.addEventListener('change', () => {
    if (!fixed.checked) amount.value = '';
    update();
  });
  for (const el of [channel, payee]) el.addEventListener('change', update);
  update();
})();
