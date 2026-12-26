(() => {
    const form = document.querySelector('#receipt-batch');
    if (!form) return;
    const output = form.querySelector('output');
    const items = Array.from(form.querySelectorAll('[name=item]'));
    const button = form.querySelector('button[type=submit]');
    const formatter = new Intl.NumberFormat('pt-BR');
    function refresh() {
        const checked = items.filter(item => item.checked);
        const cents = checked.reduce((total, item) => total + BigInt(item.dataset.cents), 0n);
        const value = formatter.format(cents / 100n) + ',' + String(cents % 100n).padStart(2, '0');
        output.textContent = checked.length + ' selecionado(s) · R$ ' + value;
        button.disabled = checked.length === 0;
    }
    form.addEventListener('change', refresh);
    window.addEventListener('pageshow', refresh);
    refresh();
})();
