(function () {
  const STORAGE_KEY = 'thaiveira-theme';
  const ICONE_ESCURO = '/imagens/icon.png';
  const ICONE_CLARO = '/imagens/icon-moon.png';
  const root = document.documentElement;

  function isDark() {
    return root.getAttribute('data-theme') === 'dark';
  }

  function applyTheme(theme) {
    if (theme === 'dark') {
      root.setAttribute('data-theme', 'dark');
    } else {
      root.removeAttribute('data-theme');
    }
  }

  // aplica o tema salvo o quanto antes, para a página não "piscar" clara antes de escurecer
  let saved = null;
  try { saved = localStorage.getItem(STORAGE_KEY); } catch (e) {}
  if (saved === 'dark') applyTheme('dark');

  document.addEventListener('DOMContentLoaded', () => {
    // botão do canto da tela
    const img = document.createElement('img');
    const btn = document.createElement('button');
    btn.className = 'theme-toggle';
    btn.setAttribute('data-alternar-tema', '');
    btn.setAttribute('aria-label', 'Alternar tema claro/escuro');
    btn.setAttribute('title', 'Alternar tema claro/escuro');
    btn.appendChild(img);
    document.body.prepend(btn);

    function sincronizar() {
      img.src = isDark() ? ICONE_ESCURO : ICONE_CLARO;
      img.alt = isDark() ? 'Estrela em pixel art' : 'Lua crescente em pixel art';
      document.querySelectorAll('[data-alternar-tema]').forEach((el) => {
        el.setAttribute('aria-pressed', String(isDark()));
      });
    }

    function alternar() {
      const proximo = isDark() ? 'light' : 'dark';
      applyTheme(proximo);
      try { localStorage.setItem(STORAGE_KEY, proximo); } catch (e) {}
      sincronizar();
    }

    document.querySelectorAll('[data-alternar-tema]').forEach((el) => {
      el.addEventListener('click', alternar);
    });

    sincronizar();
  });
})();