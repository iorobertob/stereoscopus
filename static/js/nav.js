/* menu button on small screens (public site and admin) */
(function () {
  const btn = document.querySelector('.nav-toggle');
  if (!btn) return;
  const set = (open) => {
    document.body.classList.toggle('nav-open', open);
    btn.setAttribute('aria-expanded', open);
  };
  btn.addEventListener('click', () => set(btn.getAttribute('aria-expanded') !== 'true'));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && document.body.classList.contains('nav-open')) { set(false); btn.focus(); }
  });
})();
