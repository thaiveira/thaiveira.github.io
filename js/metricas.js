(async function () {
  try {
    const resposta = await fetch('/scripts/metricas/metrics_summary.json', { cache: 'no-cache' });
    if (!resposta.ok) return;
    const dados = await resposta.json();
    document.querySelectorAll('[data-metrica]').forEach((el) => {
      const valor = el.dataset.metrica.split('.').reduce((obj, chave) => obj && obj[chave], dados);
      if (valor) el.textContent = valor;
    });
  } catch (e) {
  }
})();