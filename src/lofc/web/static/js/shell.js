// Behaviour common to every signed-in page: the Sign out link.
import {api} from './common.js';

const out = document.getElementById('signout');
if (out) out.addEventListener('click', async e => {
  e.preventDefault();
  try { await api('/logout', {method: 'POST'}); } catch { /* already signed out */ }
  window.location.href = '/login';
});

// Hide / show the menu (owner 2026-12-07, N57): shown by default, remembered in this browser.
// navpref.js applies the stored choice before the page is drawn.
function setNav(hidden) {
  document.documentElement.classList.toggle('nonav', hidden);
  try { localStorage.setItem('lofc.nav', hidden ? 'hidden' : 'shown'); } catch (e) { /* no storage */ }
}
const navHide = document.getElementById('nav-hide'), navMenu = document.getElementById('nav-menu');
if (navHide) navHide.addEventListener('click', () => { setNav(true); if (navMenu) navMenu.focus(); });
if (navMenu) navMenu.addEventListener('click', () => { setNav(false); if (navHide) navHide.focus(); });
