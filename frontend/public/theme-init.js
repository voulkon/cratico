(function () {
  try {
    var THEME_IDS = ['system', 'light', 'solarized-light', 'solarized-dark', 'dark'];
    var CONCRETE_THEME_IDS = ['light', 'solarized-light', 'solarized-dark', 'dark'];
    var PALETTE_IDS = ['orange', 'blue', 'purple', 'green', 'red', 'pink'];
    var FONT_IDS = ['classic', 'modern', 'minimal'];
    var DARK_COUNTERPART = { light: 'dark', 'solarized-light': 'solarized-dark' };
    var LIGHT_COUNTERPART = { dark: 'light', 'solarized-dark': 'solarized-light' };

    var stored = localStorage.getItem('theme');
    var theme = stored === 'auto' ? 'system' : stored;
    if (THEME_IDS.indexOf(theme) === -1) {
      if (stored) localStorage.removeItem('theme');
      theme = 'light';
    } else if (stored !== theme) {
      localStorage.setItem('theme', theme);
    }

    if (theme === 'system') {
      var base = localStorage.getItem('system-theme-base') || 'light';
      if (CONCRETE_THEME_IDS.indexOf(base) === -1) base = 'light';
      var prefersDark = window.matchMedia &&
        window.matchMedia('(prefers-color-scheme: dark)').matches;
      theme = prefersDark
        ? (DARK_COUNTERPART[base] || base)
        : (LIGHT_COUNTERPART[base] || base);
    }

    var palette = localStorage.getItem('palette') || 'blue';
    if (PALETTE_IDS.indexOf(palette) === -1) palette = 'blue';

    var font = localStorage.getItem('font-preset');
    if (FONT_IDS.indexOf(font) === -1) {
      if (font) localStorage.removeItem('font-preset');
      font = 'minimal';
    }

    document.documentElement.setAttribute('data-theme', theme);
    document.documentElement.setAttribute('data-palette', palette);
    document.documentElement.setAttribute('data-font', font);
  } catch (e) {}
})();
