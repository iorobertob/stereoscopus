/* Visual editor for every text box in the admin. No dependencies.
   Texts stay stored as Markdown: the page arrives rendered, the person edits it visually,
   and toMarkdown() writes the result into the hidden textarea that the form submits. */
(function () {
  const base = location.pathname.split('/admin')[0] + '/admin';
  const csrf = document.querySelector('meta[name=csrf]').content;
  const SIZES = JSON.parse(document.getElementById('media-sizes').textContent);
  const el = (tag, props, ...kids) => { const n = Object.assign(document.createElement(tag), props || {}); n.append(...kids); return n; };
  const post = async (path, data) => {
    const fd = new FormData(); fd.append('_csrf', csrf);
    Object.entries(data).forEach(([k, v]) => fd.append(k, v));
    const r = await fetch(base + path, { method: 'POST', body: fd });
    if (!r.ok) throw new Error('The server answered ' + r.status);
    return r.json();
  };
  const cleanUrl = (u) => {
    u = (u || '').trim();
    if (!u) return '';
    if (/^[^\s@\/]+@[^\s@\/]+\.[a-z]+$/i.test(u)) return 'mailto:' + u;
    if (!/^([a-z][a-z0-9+.-]*:|\/|#)/i.test(u)) u = 'https://' + u;
    return /^(https?:|mailto:|tel:|\/|#)/i.test(u) ? u.replace(/\s/g, '%20') : '';
  };

  /* ------------------------------------------------ HTML -> Markdown */
  const BLOCK = /^(P|DIV|H[1-6]|UL|OL|LI|BLOCKQUOTE|FIGURE|TABLE|HR|PRE|SECTION|ARTICLE|DL|DT|DD)$/;
  const RAW = /^(IFRAME|VIDEO|AUDIO|SUP|SUB|U|S|DEL|DL|ABBR)$/;
  const SKIP = /^(SCRIPT|STYLE|META|LINK|TITLE|BUTTON|IMG)$/;
  const esc = (t) => t.replace(/[\u00a0\t\r\n ]+/g, ' ').replace(/\u200b/g, '')
    .replace(/&(?=#?\w+;)/g, '&amp;').replace(/</g, '&lt;').replace(/[\\`*_{}[\]]/g, '\\$&');
  const lineStart = (t) => t.split('\n').map((l) => l.replace(/^ +/, '')
    .replace(/^([#>+-])/, '\\$1').replace(/^(\d+)\./, '$1\\.').replace(/^:/, '&#58;').replace(/^=/, '&#61;')).join('\n');
  const wrap = (t, mark) => {
    const m = t.match(/^(\s*)([\s\S]*?)(\s*)$/);
    return m[2] ? m[1] + mark + m[2] + mark + m[3] : t;
  };

  function inline(node, ctx) {
    if (node.nodeType === 3) return ctx.cell ? esc(node.data).replace(/\|/g, '\\|') : esc(node.data);
    if (node.nodeType !== 1 || SKIP.test(node.tagName)) return '';
    const tag = node.tagName;
    if (tag === 'BR') return ctx.cell ? '<br>' : '  \n';
    if (node.dataset.media) return media(node);
    if (tag === 'CODE') return '`' + node.textContent + '`';
    if (RAW.test(tag)) return node.outerHTML;
    const st = node.style || {};
    const bold = (/^(B|STRONG)$/.test(tag) && st.fontWeight !== 'normal') || st.fontWeight === 'bold' || +st.fontWeight >= 600;
    const ital = /^(I|EM)$/.test(tag) || st.fontStyle === 'italic';
    const sub = Object.assign({}, ctx, { bold: ctx.bold || bold, ital: ctx.ital || ital });
    let t = [...node.childNodes].map((c) => inline(c, sub)).join('');
    if (ital && !ctx.ital) t = wrap(t, '*');
    if (bold && !ctx.bold) t = wrap(t, '**');
    if (tag === 'A') {
      const href = cleanUrl(node.getAttribute('href')).replace(/\(/g, '%28').replace(/\)/g, '%29');
      if (href && t.trim()) t = t.replace(/^(\s*)([\s\S]*?)(\s*)$/, (_, a, b, c) => `${a}[${b}](${href})${c}`);
    }
    return t;
  }
  const media = (n) => '[[media:' + n.dataset.media + (n.dataset.size ? ' ' + n.dataset.size : '')
    + (n.dataset.link ? ' link=' + n.dataset.link : '') + ']]';
  const trimBr = (t) => t.replace(/^(\s*\n)+/, '').replace(/\s+$/, '');

  function list(node) {
    let n = +(node.getAttribute('start') || 1);
    const out = [];
    for (const li of node.children) {
      if (/^(UL|OL)$/.test(li.tagName)) { out.push(list(li).replace(/^/gm, '    ')); continue; }
      const body = blocks(li, true).replace(/\n/g, '\n    ').replace(/\n +(?=\n)/g, '\n');
      if (body.trim()) out.push((node.tagName === 'OL' ? (n++) + '. ' : '- ') + body);
    }
    return out.join('\n');
  }
  function table(node) {
    const rows = [...node.rows].map((r) => [...r.cells].map((c) =>
      trimBr([...c.childNodes].map((x) => inline(x, { cell: true })).join('')).replace(/(<br>)+$/, '') || ' '));
    if (!rows.length) return '';
    const align = [...node.rows[0].cells].map((c) => ({ center: ':-:', right: '--:', left: ':--' }[c.style.textAlign || c.align] || '---'));
    const line = (r) => '| ' + r.join(' | ') + ' |';
    return [line(rows[0]), '| ' + align.join(' | ') + ' |', ...rows.slice(1).map(line)].join('\n');
  }
  function blocks(root, inList) {
    const out = [];
    let run = '';
    const flush = () => { const t = trimBr(run); run = ''; if (t.trim()) out.push({ t: lineStart(t) }); };
    for (const n of root.childNodes) {
      const tag = n.nodeType === 1 ? n.tagName : '';
      const hasBlocks = tag && [...n.querySelectorAll('*')].some((x) => BLOCK.test(x.tagName));
      if (!BLOCK.test(tag) && !(hasBlocks && !RAW.test(tag))) { run += inline(n, {}); continue; }
      flush();
      if (n.dataset.media) out.push({ t: media(n) });
      else if (/^H[1-6]$/.test(tag)) {
        const t = trimBr([...n.childNodes].map((c) => inline(c, { bold: true })).join('')).replace(/\s*\n\s*/g, ' ');
        if (t) out.push({ t: '#'.repeat(Math.min(6, Math.max(2, +tag[1]))) + ' ' + t });
      }
      else if (/^(UL|OL)$/.test(tag)) out.push({ t: list(n), list: true });
      else if (tag === 'BLOCKQUOTE') { const t = blocks(n); if (t) out.push({ t: t.replace(/^/gm, '> ') }); }
      else if (tag === 'TABLE') out.push({ t: table(n) });
      else if (tag === 'HR') out.push({ t: '* * *' });
      else if (tag === 'PRE') out.push({ t: n.textContent.replace(/\n$/, '').replace(/^/gm, '    ') });
      else if (tag === 'DL') out.push({ t: n.outerHTML });
      else { const t = blocks(n); if (t) out.push({ t: t }); }
    }
    flush();
    return out.filter((b) => b.t).map((b, i) => (i ? (inList && b.list ? '\n' : '\n\n') : '') + b.t).join('');
  }
  const toMarkdown = (root) => blocks(root).trim();
  window.wysToMarkdown = toMarkdown; // used by the round-trip check

  /* ------------------------------------------------ media picker */
  let picker;
  function pickMedia(imagesOnly, done) {
    if (!picker) {
      picker = el('dialog', { className: 'picker' });
      picker.innerHTML = '<div class="picker-head"><input type="search" placeholder="search" aria-label="search media">'
        + '<label class="mini">upload new<input type="file" hidden></label><button type="button" class="mini close">close</button></div>'
        + '<p class="picker-msg small" role="status"></p><div class="mgrid"></div>';
      document.body.append(picker);
      picker.querySelector('.close').onclick = () => picker.close();
    }
    const grid = picker.querySelector('.mgrid'), msg = picker.querySelector('.picker-msg');
    const search = picker.querySelector('input[type=search]'), file = picker.querySelector('input[type=file]');
    const choose = (m) => { picker.close(); done(m); };
    let items = [];
    const draw = () => {
      const v = search.value.toLowerCase();
      const show = items.filter((m) => (!imagesOnly || m.kind === 'image') && m.title.toLowerCase().includes(v));
      grid.replaceChildren(...show.map((m) => {
        const b = el('button', { type: 'button', onclick: () => choose(m) },
          m.thumb ? el('img', { src: m.thumb, alt: '', loading: 'lazy' }) : el('span', { className: 'kindbox', textContent: m.kind }),
          el('span', { textContent: m.title + (m.public ? '' : ' (private)') }));
        return b;
      }));
      msg.textContent = show.length ? '' : 'Nothing here yet. Upload a file to use it.';
    };
    search.value = ''; search.oninput = draw; grid.replaceChildren(); msg.textContent = 'loading';
    file.value = ''; file.accept = imagesOnly ? 'image/*,.svg' : '';
    file.onchange = async () => {
      if (!file.files[0]) return;
      msg.textContent = 'uploading ' + file.files[0].name;
      try {
        const r = await post('/media/pick', { file: file.files[0] });
        const m = r.items.find((x) => x.id === r.new);
        items = r.items;
        if (imagesOnly && m.kind !== 'image') { draw(); msg.textContent = 'That file is not an image. It was added to the media library.'; } else choose(m);
      } catch (e) { msg.textContent = 'The upload failed. ' + e.message; }
      file.value = '';
    };
    picker.showModal();
    fetch(base + '/media/pick').then((r) => r.json()).then((r) => { items = r.items; draw(); })
      .catch(() => { msg.textContent = 'Could not load the media library. Reload the page and try again.'; });
  }

  /* ------------------------------------------------ editor */
  document.execCommand('defaultParagraphSeparator', false, 'p');
  document.execCommand('styleWithCSS', false, false);

  document.querySelectorAll('.wys').forEach((box) => {
    const ta = box.querySelector('textarea'), doc = box.querySelector('.wys-doc'), mode = box.dataset.mode;
    let range = null, fig = null, source = false;
    ta.hidden = true; doc.hidden = false; doc.contentEditable = 'true'; doc.spellcheck = true;

    const tail = () => { // always leave somewhere to type after a picture, table or list
      const last = doc.lastElementChild;
      if (!last) { if (!doc.textContent.trim()) doc.innerHTML = '<p><br></p>'; } else if (/^(FIGURE|TABLE|HR)$/.test(last.tagName)) doc.append(el('p', {}, el('br')));
    };
    const sync = () => { ta.value = toMarkdown(doc); };
    const changed = () => { doc.dispatchEvent(new Event('input', { bubbles: true })); };
    const restore = () => { doc.focus(); if (range) { const s = getSelection(); s.removeAllRanges(); s.addRange(range); } };
    const run = (cmd, val) => { restore(); document.execCommand(cmd, false, val); state(); };
    const here = (sel) => { const n = range && range.startContainer; const e = n && (n.nodeType === 1 ? n : n.parentElement); const m = e && e.closest(sel); return m && doc.contains(m) ? m : null; };
    doc.addEventListener('input', () => { sync(); });

    /* toolbar */
    const bar = el('div', { className: 'wys-bar' }); bar.setAttribute('role', 'toolbar');
    const btn = (html, title, fn) => {
      const b = el('button', { type: 'button', innerHTML: html, title, onclick: fn }); b.setAttribute('aria-label', title);
      b.onmousedown = (e) => e.preventDefault(); return b;
    };
    const style = el('select', { title: 'text style' });
    style.setAttribute('aria-label', 'text style');
    [['p', 'text'], ['h2', 'heading'], ['h3', 'subheading'], ['blockquote', 'quote']].forEach(([v, t]) => style.append(new Option(t, v)));
    style.onchange = () => {
      const want = style.value;
      if (here('blockquote') && want !== 'blockquote') run('outdent');
      run('formatBlock', '<' + want + '>');
    };
    const bB = btn('<b>B</b>', 'bold', () => run('bold')), bI = btn('<i>I</i>', 'italic', () => run('italic'));
    const bL = btn('link', 'link', () => openLink());
    const bU = btn('• list', 'bullet list', () => run('insertUnorderedList')), bO = btn('1. list', 'numbered list', () => run('insertOrderedList'));
    const bM = btn('image / media', 'insert image or other media', () => pickMedia(false, insertMedia));
    const bS = btn('markdown', 'edit the Markdown source', toggleSource);
    if (mode === 'full') bar.append(style);
    bar.append(bB, bI, bL);
    if (mode !== 'inline') bar.append(bU, bO);
    if (mode === 'full') bar.append(bM);
    const gap = el('span', { className: 'gap' });
    bar.append(gap, bS);

    /* link row, shared by text links and picture links */
    const url = el('input', { type: 'text', placeholder: 'https://', value: '' }); url.setAttribute('aria-label', 'link address');
    const linkRow = el('div', { className: 'wys-bar wys-link', hidden: true }, url,
      btn('apply', 'apply link', applyLink), btn('remove link', 'remove link', () => { url.value = ''; applyLink(); }), btn('cancel', 'cancel', () => { linkRow.hidden = true; }));
    url.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); applyLink(); } if (e.key === 'Escape') linkRow.hidden = true; });
    ['input', 'change'].forEach((ev) => linkRow.addEventListener(ev, (e) => e.stopPropagation()));
    function openLink() {
      const a = !fig && here('a');
      url.value = fig ? fig.dataset.link : a ? a.getAttribute('href') : '';
      linkRow.hidden = false; url.focus(); url.select();
    }
    function applyLink() {
      const u = cleanUrl(url.value);
      if (url.value.trim() && !u) { url.setCustomValidity('Enter a web address such as https://arka.lt'); url.reportValidity(); url.oninput = () => url.setCustomValidity(''); return; }
      linkRow.hidden = true;
      if (fig) { fig.dataset.link = /^https?:/.test(u) ? u : ''; figState(); changed(); return; }
      const a = here('a');
      if (a) { if (u) a.setAttribute('href', u); else a.replaceWith(...a.childNodes); changed(); return; }
      if (!u) return;
      restore();
      if (range && !range.collapsed) document.execCommand('createLink', false, u);
      else { const t = el('a', { href: u, textContent: url.value.trim() }); document.execCommand('insertHTML', false, t.outerHTML); }
    }

    /* selected picture: sizes, link, order, remove */
    const sizeBtns = SIZES.map(([code, label]) => { const b = btn(label, 'size ' + label, () => { fig.classList.remove(...SIZES.map((s) => s[0]).filter(Boolean)); if (code) fig.classList.add(code); fig.dataset.size = code; figState(); changed(); }); b.dataset.size = code; return b; });
    const fLink = btn('link', 'link this image', openLink);
    const move = (d) => { const o = d < 0 ? fig.previousElementSibling : fig.nextElementSibling; if (o) { d < 0 ? o.before(fig) : o.after(fig); tail(); changed(); } };
    const figBar = el('div', { className: 'wys-bar wys-fig', hidden: true }, el('span', { textContent: 'size' }), ...sizeBtns, fLink,
      btn('↑', 'move up', () => move(-1)), btn('↓', 'move down', () => move(1)), btn('remove', 'remove from text', () => { const f = fig; selectFig(null); f.remove(); tail(); changed(); }));
    const figState = () => { sizeBtns.forEach((b) => b.classList.toggle('on', b.dataset.size === fig.dataset.size)); fLink.classList.toggle('on', !!fig.dataset.link); fLink.hidden = !fig.querySelector('img'); };
    function selectFig(f) {
      if (fig) fig.classList.remove('picked');
      fig = f; figBar.hidden = !f; linkRow.hidden = true;
      if (f) { f.classList.add('picked'); figState(); }
    }
    async function insertMedia(m) {
      const r = await post('/preview', { text: '[[media:' + m.id + ' small]]', mode });
      const t = el('div'); t.innerHTML = r.html;
      const f = t.querySelector('figure'); if (!f) return;
      let at = range && range.startContainer;
      while (at && at !== doc && at.parentNode !== doc) at = at.parentNode;
      if (at && at !== doc && doc.contains(at)) { at.after(f); if (at.nodeType === 1 && !at.textContent.trim() && at.tagName === 'P') at.remove(); } else doc.append(f);
      tail(); selectFig(f); changed();
    }

    doc.addEventListener('click', (e) => {
      const f = e.target.closest('figure[data-media]');
      selectFig(f && doc.contains(f) ? f : null);
      if (e.target.closest('a')) e.preventDefault();
    });
    doc.addEventListener('keydown', (e) => {
      if (fig && (e.key === 'Backspace' || e.key === 'Delete')) { e.preventDefault(); const f = fig; selectFig(null); f.remove(); tail(); changed(); return; }
      if (fig && e.key.length === 1 && !e.metaKey && !e.ctrlKey) selectFig(null);
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openLink(); }
      if (mode === 'inline' && e.key === 'Enter') { e.preventDefault(); document.execCommand('insertLineBreak'); }
      if (e.key === 'Tab' && here('li')) { e.preventDefault(); document.execCommand(e.shiftKey ? 'outdent' : 'indent'); }
    });

    /* paste: keep bold, italics, links, lists and headings; drop everything else */
    doc.addEventListener('drop', (e) => e.preventDefault());
    doc.addEventListener('paste', async (e) => {
      e.preventDefault();
      const html = e.clipboardData.getData('text/html'), text = e.clipboardData.getData('text/plain');
      if (!html || mode === 'inline') { document.execCommand('insertText', false, mode === 'inline' ? text.replace(/\s*\n\s*/g, ' ') : text); return; }
      const frag = new DOMParser().parseFromString(html, 'text/html').body;
      const md = toMarkdown(frag);
      const r = await post('/preview', { text: md, mode });
      restore();
      const one = r.html.match(/^\s*<p>([\s\S]*)<\/p>\s*$/);
      document.execCommand('insertHTML', false, one && !one[1].includes('<p>') ? one[1] : r.html.replace(/>\s*\n\s*</g, '><'));
      tail(); changed();
    });

    /* source view */
    async function toggleSource() {
      selectFig(null); linkRow.hidden = true;
      if (source) { const r = await post('/preview', { text: ta.value, mode }); doc.innerHTML = r.html; tail(); }
      source = !source;
      ta.hidden = !source; doc.hidden = source;
      bar.querySelectorAll('button,select').forEach((b) => { if (b !== bS) b.disabled = source; });
      bS.textContent = source ? 'visual' : 'markdown';
    }

    function state() {
      bB.classList.toggle('on', document.queryCommandState('bold')); bI.classList.toggle('on', document.queryCommandState('italic'));
      bU.classList.toggle('on', !!here('ul')); bO.classList.toggle('on', !!here('ol')); bL.classList.toggle('on', !!here('a'));
      const b = here('blockquote,h2,h3'); style.value = b ? b.tagName.toLowerCase() : 'p';
    }
    document.addEventListener('selectionchange', () => {
      const s = getSelection();
      if (s.rangeCount && doc.contains(s.anchorNode)) { range = s.getRangeAt(0).cloneRange(); state(); }
    });
    document.addEventListener('mousedown', (e) => { if (fig && !box.contains(e.target) && !e.target.closest('.picker')) selectFig(null); });

    tail();
    box.prepend(el('div', { className: 'wys-tools' }, bar, linkRow, figBar));
  });

  /* ------------------------------------------------ partners table (edition page) */
  const pt = document.getElementById('partner-rows');
  if (pt) {
    const dirty = () => pt.dispatchEvent(new Event('input', { bubbles: true }));
    document.getElementById('addpartner').addEventListener('click', () => {
      pt.append(document.getElementById('partner-tpl').content.cloneNode(true));
      pt.lastElementChild.querySelector('[name=partner_name]').focus(); dirty();
    });
    pt.addEventListener('click', (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const row = b.closest('.partner'), act = b.dataset.act;
      if (act === 'rm') row.remove();
      if (act === 'up' && row.previousElementSibling) row.previousElementSibling.before(row);
      if (act === 'down' && row.nextElementSibling) row.nextElementSibling.after(row);
      if (act === 'logo') {
        pickMedia(true, (m) => {
          row.querySelector('[name=partner_logo]').value = m.id;
          b.replaceChildren(el('img', { src: m.thumb, alt: m.title })); row.querySelector('[data-act=nologo]').hidden = false; dirty();
        });
        return;
      }
      if (act === 'nologo') { row.querySelector('[name=partner_logo]').value = ''; row.querySelector('[data-act=logo]').textContent = 'choose logo'; b.hidden = true; }
      dirty();
    });
  }
})();
