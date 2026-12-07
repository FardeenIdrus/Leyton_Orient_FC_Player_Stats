// The menu hidden or shown (owner 2026-12-07, N57). Loaded in <head>, before the page is drawn,
// so a hidden menu never flashes in; shell.js handles the Hide / Menu buttons. Shown by default.
try { if (localStorage.getItem('lofc.nav') === 'hidden') document.documentElement.classList.add('nonav'); } catch (e) { /* no storage: shown */ }
