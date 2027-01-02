// The language switch of the privacy policy and "delete your account" pages. Both languages are in the page; without
// JavaScript it shows in English. The choice is shared with the landing page (localStorage 'tp-lang').
(() => {
  'use strict';
  const KEY = 'tp-lang';
  const buttons = document.querySelectorAll('[data-lang]');
  function show(lang) {
    document.documentElement.lang = lang;
    document.querySelectorAll('article[lang]').forEach((a) => { a.hidden = a.lang !== lang; });
    buttons.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
  }
  buttons.forEach((b) => b.addEventListener('click', () => {
    show(b.dataset.lang);
    try { localStorage.setItem(KEY, b.dataset.lang); } catch (_) { /* not remembered */ }
  }));
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (_) { /* storage blocked */ }
  show(saved === 'my' || (saved !== 'en' && /^my/i.test(navigator.language || '')) ? 'my' : 'en');
})();
