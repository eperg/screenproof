// Lists what can be seen and pressed on the page in view. Changes nothing.
(() => {
  const W = innerWidth, H = innerHeight;
  const PRESS = 'a[href],button,summary,input,[role=button],[role=link],[role=tab],[role=menuitem],[role=menuitemcheckbox],' +
    '[role=menuitemradio],[role=checkbox],[role=radio],[role=switch],[role=option],[onclick]';
  const FIELD = 'input:not([type=button]):not([type=submit]):not([type=reset]):not([type=image]):not([type=checkbox]):not([type=radio])' +
    ':not([type=hidden]),textarea,select,[contenteditable=""],[contenteditable=true]';
  const FILE = /\.(pdf|zip|docx?|xlsx?|pptx?|csv|ics|dmg|exe|apk|mp3|mp4|mov|png|jpe?g|gif|svg|webp)$/i;
  const tidy = s => (s || '').replace(/\s+/g, ' ').trim();
  const address = u => u.origin + u.pathname + u.search + (/^#[!/]/.test(u.hash) ? u.hash : '');
  const here = address(new URL(location.href));

  const all = [];
  const collect = root => root.querySelectorAll('*').forEach(e => { all.push(e); if (e.shadowRoot) collect(e.shadowRoot); });
  collect(document);

  const seen = e => {
    const r = e.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom <= 0 || r.right <= 0 || r.top >= H || r.left >= W) return null;
    return e.checkVisibility && !e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) ? null : r;
  };
  const box = r => [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)];
  const isPointer = e => getComputedStyle(e).cursor === 'pointer';
  const isPlainPress = e => isPointer(e) && !(e.parentElement && isPointer(e.parentElement)) &&
    !e.closest(PRESS + ',label,select') && !e.querySelector(PRESS + ',label,select');
  const presses = new Set(all.filter(e => (e.matches(PRESS) || isPlainPress(e)) && !e.matches(FIELD)));

  const deepest = (x, y) => {
    let e = document.elementFromPoint(x, y);
    while (e && e.shadowRoot) { const inner = e.shadowRoot.elementFromPoint(x, y); if (!inner || inner === e) break; e = inner; }
    return e;
  };
  const up = e => e.parentElement || (e.getRootNode() instanceof ShadowRoot ? e.getRootNode().host : null);
  // A place where a press would reach this item, and not something over it or a button inside it.
  const point = (e, r) => {
    const x1 = Math.max(0, r.left), x2 = Math.min(W, r.right), y1 = Math.max(0, r.top), y2 = Math.min(H, r.bottom);
    for (const [a, d] of [[.5, .5], [.15, .5], [.85, .5], [.5, .2], [.5, .8]]) {
      const x = Math.floor(x1 + (x2 - x1) * a), y = Math.floor(y1 + (y2 - y1) * d);
      let hit = deepest(x, y);
      while (hit && !presses.has(hit) && !hit.matches(FIELD)) hit = up(hit);
      if (hit === e) return [x, y];
    }
    return null;
  };

  const labelled = e => tidy((e.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)
    .map(i => document.getElementById(i)).filter(Boolean).map(o => o.textContent).join(' '));
  const pictures = e => [...e.querySelectorAll('img[alt],svg title')].map(i => i.getAttribute('alt') || i.textContent).join(' ');
  const input = e => e.matches('input') ? (/^(button|submit|reset)$/.test(e.type) ? e.value : [...(e.labels || [])].map(l => l.innerText).join(' ')) : '';
  // Every word as it is shown, with what a component is given put in its place.
  const inside = n => n.shadowRoot ? n.shadowRoot.childNodes : n.tagName === 'SLOT' ? n.assignedNodes({flatten: true}) : n.childNodes;
  const words = n => n.nodeType === 3 ? n.data : n.nodeType !== 1 || /^(SCRIPT|STYLE|TEMPLATE)$/.test(n.tagName) ? '' :
    [...inside(n)].map(words).join(' ');
  const isComponent = e => e.shadowRoot || e.tagName === 'SLOT' || [...e.querySelectorAll('*')].some(o => o.shadowRoot || o.tagName === 'SLOT');
  const near = (e, wanted) => { while (e && !e.matches(wanted)) e = up(e); return e; };
  const parts = e => [labelled(e), e.getAttribute('aria-label'), input(e), isComponent(e) ? words(e) : e.innerText, words(e), pictures(e), e.getAttribute('alt'), e.title].map(tidy);

  const press = (e, r) => {
    const said = parts(e), item = {
      box: box(r), point: point(e, r), name: said.find(Boolean) || '', all: said.join(' '), kind: 'press', to: '',
      id: [e.id, e.getAttribute('name'), e.getAttribute('data-testid')].filter(Boolean).join(' '),
      enabled: !e.disabled && e.getAttribute('aria-disabled') !== 'true' && !e.closest('[inert]'),
    };
    if (e.form && /^(submit|image)$/.test(e.type)) return {...item, kind: 'submit'};
    const link = near(e, 'a[href]');
    if (!link) return item;
    const written = link.getAttribute('href').trim();
    item.place = written;
    if (/^javascript:/i.test(written) || (written.startsWith('#') && !/^#[!/]/.test(written))) return item;
    let to;
    try { to = new URL(link.href); } catch { return {...item, kind: 'other'}; }
    if (!/^https?:$/.test(to.protocol) || to.origin !== location.origin) return {...item, kind: 'other'};
    if (link.hasAttribute('download') || FILE.test(to.pathname)) return {...item, kind: 'risky'};
    if (address(to) === here) return {...item, kind: 'here'};
    return {...item, kind: 'link', to: address(to)};
  };

  const texts = [];
  for (const e of all) {
    if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|OPTION)$/.test(e.tagName) || !seen(e)) continue;
    for (const n of e.childNodes) {
      const own = n.nodeType === 3 && tidy(n.data);
      if (!own) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      const r = range.getBoundingClientRect(); // of the words themselves, as the box around them may hold other things
      if (r.width > 1 && r.bottom > 0 && r.top < H && r.right > 0 && r.left < W) {
        texts.push({box: box(r), name: own, size: parseFloat(getComputedStyle(e).fontSize), lines: [...range.getClientRects()].map(box)});
      }
    }
  }
  const middle = t => (t.box[1] + t.box[3]) / 2;
  const isSameLine = (a, b) => Math.abs(middle(a) - middle(b)) < Math.min(a.box[3] - a.box[1], b.box[3] - b.box[1]) / 2;
  const side = document.documentElement.dir === 'rtl' ? -1 : 1;
  texts.sort((a, b) => isSameLine(a, b) ? side * (a.box[0] - b.box[0]) : middle(a) - middle(b)); // as they are read
  const root = document.scrollingElement;
  const areas = [];
  if (root && root.scrollTop + H < root.scrollHeight - 2 && !/hidden|clip/.test(getComputedStyle(root).overflowY)) areas.push([0, 0, W, H]);
  for (const e of all) {
    if (e === root || e === document.body || e.scrollTop + e.clientHeight >= e.scrollHeight - 2) continue;
    const r = /auto|scroll/.test(getComputedStyle(e).overflowY) && seen(e);
    if (r) areas.push(box({left: Math.max(0, r.left), top: Math.max(0, r.top), right: Math.min(W, r.right), bottom: Math.min(H, r.bottom)}));
  }
  return {
    width: W, height: H, address: here, language: document.documentElement.lang || navigator.language || '', texts, areas,
    presses: [...presses].map(e => { const r = seen(e); return r && press(e, r); }).filter(Boolean),
  };
})()
