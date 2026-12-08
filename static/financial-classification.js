(() => {
    const field = document.getElementById('id_category');
    const hint = document.getElementById('id_category_helptext');
    if (!field || !hint) return;
    const prompt = hint.textContent;
    hint.setAttribute('aria-live', 'polite');
    function update() {
        hint.textContent = field.selectedOptions[0]?.dataset.help || prompt;
    }
    field.addEventListener('change', update);
    update();
})();
