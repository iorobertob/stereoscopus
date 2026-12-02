(function () {
  // people picker filter + highlight
  document.querySelectorAll('.people-pick').forEach((pp) => {
    const f = pp.querySelector('.pfilter');
    f.addEventListener('input', () => {
      const v = f.value.toLowerCase();
      pp.querySelectorAll('.plist label').forEach((l) => { l.style.display = l.textContent.toLowerCase().includes(v) ? '' : 'none'; });
    });
    pp.addEventListener('change', (e) => { if (e.target.type === 'checkbox') e.target.parentElement.classList.toggle('sel', e.target.checked); });
  });

  // table filter
  document.querySelectorAll('.tfilter').forEach((f) => {
    const t = document.querySelector(f.dataset.table);
    f.addEventListener('input', () => {
      const v = f.value.toLowerCase();
      t.querySelectorAll('tbody tr').forEach((r) => { r.style.display = r.textContent.toLowerCase().includes(v) ? '' : 'none'; });
    });
  });

  // copy shortcodes
  document.querySelectorAll('code.copy').forEach((c) => c.addEventListener('click', () => {
    navigator.clipboard && navigator.clipboard.writeText(c.textContent);
    const o = c.textContent; c.textContent = 'copied'; setTimeout(() => (c.textContent = o), 900);
  }));

  // team rows on edition page
  const team = document.getElementById('team');
  if (team) {
    document.getElementById('addteam').addEventListener('click', () => {
      const tpl = team.querySelector('tr.tpl');
      const row = tpl.cloneNode(true); row.hidden = false; row.classList.remove('tpl');
      row.querySelectorAll('[disabled]').forEach((x) => (x.disabled = false));
      tpl.parentNode.insertBefore(row, tpl);
    });
    team.addEventListener('click', (e) => { if (e.target.classList.contains('rm')) e.target.closest('tr').remove(); });
  }

  // media edit: filter record list by target type
  const lt = document.getElementById('lt'), lid = document.getElementById('lid');
  if (lt && lid) lt.addEventListener('change', () => {
    lid.value = '';
    lid.querySelectorAll('option[data-t]').forEach((o) => (o.hidden = o.dataset.t !== lt.value));
  });

  // drag & drop highlight on file inputs
  document.querySelectorAll('input.drop').forEach((i) => {
    ['dragenter', 'dragover'].forEach((ev) => i.addEventListener(ev, () => i.classList.add('over')));
    ['dragleave', 'drop'].forEach((ev) => i.addEventListener(ev, () => i.classList.remove('over')));
  });

  // warn on leaving a form with unsaved edits
  const mf = document.querySelector('form.main-form');
  if (mf) {
    let dirty = false;
    mf.addEventListener('input', () => (dirty = true));
    mf.addEventListener('submit', () => (dirty = false));
    window.addEventListener('beforeunload', (e) => { if (dirty) { e.preventDefault(); e.returnValue = ''; } });
  }
})();
