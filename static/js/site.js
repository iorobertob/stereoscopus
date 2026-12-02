/* lightbox for images */
(function () {
  const lb = document.getElementById('lightbox');
  if (!lb) return;
  const img = lb.querySelector('img'), cap = lb.querySelector('.cap');
  const close = () => { lb.hidden = true; img.src = ''; };
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a.lb');
    if (!a || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    img.src = a.href; cap.textContent = a.dataset.cap || ''; lb.hidden = false;
  });
  lb.addEventListener('click', (e) => { if (e.target !== img) close(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
})();
