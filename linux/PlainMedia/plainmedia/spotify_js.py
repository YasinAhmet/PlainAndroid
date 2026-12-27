"""The scripts that read public open.spotify.com pages; copied from youtube/SpotifyWeb.kt (only the waits are longer).

Each leaves a JSON text in window.__plainOut.
"""

PROFILE_JS = r"""(async () => { try {
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const out = o => { window.__plainOut = JSON.stringify(o); };
  let h = null;
  for (let i = 0; i < 125; i++) { h = document.querySelector('main h1'); if (h && h.textContent.trim()) break; h = null; await wait(400); }
  if (!h) { out({found: false}); return; }

  await wait(800);
  const lists = new Map(); let lastA = null;
  const grab = () => { for (const a of document.querySelectorAll('main a[href*="/playlist/"]')) {
    if (a.closest('nav, footer')) continue;
    lastA = a;
    const id = (a.getAttribute('href').split('/playlist/')[1] || '').split(/[?#\/]/)[0]; if (!id) continue;
    const n = (a.getAttribute('title') || a.textContent || '').trim();
    if (!lists.has(id) || (!lists.get(id) && n)) lists.set(id, n); } };
  let last = -1, idle = 0;
  while (idle < 12) { grab(); if (lists.size === last) idle++; else { idle = 0; last = lists.size; }
    if (lastA) lastA.scrollIntoView({block: 'start'}); await wait(300); }
  grab();
  const showAll = [...document.querySelectorAll('main a')].some(a => /\/user\/[^\/]+\/playlists$/.test(a.getAttribute('href') || ''));
  out({found: true, name: h.textContent.trim(), showAll, lists: [...lists].map(([id, name]) => ({id, name}))});
} catch (e) { window.__plainOut = JSON.stringify({found: false, error: String(e)}); } })();"""

ARTIST_SEARCH_JS = r"""(async () => { try {
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const out = o => { window.__plainOut = JSON.stringify(o); };
  const links = () => [...document.querySelectorAll('main a[href*="/artist/"]')].filter(a => !a.closest('nav, footer'));
  for (let i = 0; i < 125 && !links().length; i++) await wait(400);
  await wait(800);
  const seen = new Map();
  for (const a of links()) {
    const id = (a.getAttribute('href').split('/artist/')[1] || '').split(/[?#\/]/)[0]; if (!id || seen.has(id)) continue;
    const n = (a.getAttribute('title') || a.textContent || '').trim(); if (n) seen.set(id, n);
    if (seen.size >= 20) break; }
  out({found: seen.size > 0, artists: [...seen].map(([id, name]) => ({id, name}))});
} catch (e) { window.__plainOut = JSON.stringify({found: false, error: String(e)}); } })();"""

DISCOGRAPHY_JS = r"""(async () => { try {
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const out = o => { window.__plainOut = JSON.stringify(o); };
  const links = () => [...document.querySelectorAll('main a[href*="/album/"]')].filter(a => !a.closest('nav, footer'));
  for (let i = 0; i < 125 && !links().length; i++) await wait(400);
  if (!links().length) { out({found: false}); return; }
  const rel = new Map(); let lastEl = null;
  const meta = a => { let p = a;
    for (let i = 0; i < 6 && p; i++) { p = p.parentElement; if (!p) break;
      const m = (p.innerText || '').slice(0, 300).match(/\n\s*([^\n•·]{2,20}?)\s*\n?\s*[•·]\s*\n?\s*(\d{4})/);
      if (m) return {k: m[1].trim(), y: parseInt(m[2])}; }
    return {k: '', y: 0}; };
  const grab = () => { for (const a of links()) {
    lastEl = a;
    const id = (a.getAttribute('href').split('/album/')[1] || '').split(/[?#\/]/)[0]; const t = a.textContent.trim();
    if (!id || !t || rel.has(id)) continue;
    rel.set(id, Object.assign({id, t}, meta(a))); } };
  // the list is only rendered near the view: go down it screen by screen, then once more from the top for a release that was
  // drawn too late the first time. The page throws the view back whenever it loads more, so the place to go to is kept here.
  const box = (() => { for (let p = links()[0]; p; p = p.parentElement) if (p.scrollHeight > p.clientHeight + 20 && getComputedStyle(p).overflowY !== 'visible') return p; return document.scrollingElement; })();
  for (let pass = 0, before = -1; pass < 4 && rel.size !== before; pass++) {
    before = rel.size;
    for (let at = 0, end = 0; end < (pass ? 2 : 6); at += box.clientHeight * 0.6) {
      const max = box.scrollHeight - box.clientHeight, size = rel.size;
      if (at > max) at = max;
      box.scrollTop = at; await wait(350); grab();
      if (Math.abs(box.scrollTop - at) > 200) { box.scrollTop = at; await wait(250); grab(); }
      end = at >= box.scrollHeight - box.clientHeight - 5 && rel.size === size ? end + 1 : 0; } }
  grab();
  const name = ((document.querySelector('main a[href^="/artist/"]') || {}).textContent || '').trim();
  out({found: true, name, releases: [...rel.values()]});
} catch (e) { window.__plainOut = JSON.stringify({found: false, error: String(e)}); } })();"""

PLAYLIST_JS = r"""(async () => { try {
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const out = o => { window.__plainOut = JSON.stringify(o); };
  let h = null;
  for (let i = 0; i < 125; i++) { h = document.querySelector('main h1'); if (h && h.textContent.trim()) break; h = null; await wait(400); }
  if (!h) { out({found: false}); return; }

  for (let i = 0; i < 125 && !document.querySelector('[data-testid="tracklist-row"]'); i++) await wait(400);
  const head = (document.querySelector('main') || document.body).innerText;
  const m = head.match(/([0-9][0-9.,]*)\s+(songs?|şarkı)/i);
  const total = m ? parseInt(m[1].replace(/[.,]/g, '')) : -1;
  const owner = ((document.querySelector('main a[href^="/user/"]') || {}).textContent || '').trim();
  const seen = new Map(); let lastRow = null;
  const grab = () => { for (const r of document.querySelectorAll('[data-testid="tracklist-row"]')) {
    if (r.closest('nav, footer')) continue;
    lastRow = r;
    const t = r.querySelector('a[href*="/track/"]'); if (!t) continue;
    const id = (t.getAttribute('href').split('/track/')[1] || '').split(/[?#\/]/)[0]; if (!id || seen.has(id)) continue;
    const a = [...r.querySelectorAll('a[href*="/artist/"]')].map(x => x.textContent.trim()).filter(x => x);
    const d = (r.innerText.match(/\b\d{1,2}:\d{2}(:\d{2})?\b/g) || []).pop() || '';
    const al = ((r.querySelector('a[href*="/album/"]') || {}).textContent || '').trim();
    seen.set(id, {id, t: t.textContent.trim(), a, d, al}); } };
  let last = -1, idle = 0;
  while (!(total > 0 && seen.size >= total) && idle < (total > 0 ? 40 : 12)) {
    grab(); if (seen.size === last) idle++; else { idle = 0; last = seen.size; }
    if (lastRow) lastRow.scrollIntoView({block: 'start'}); await wait(250); }
  grab();
  out({found: true, name: h.textContent.trim(), owner, total, tracks: [...seen.values()]});
} catch (e) { window.__plainOut = JSON.stringify({found: false, error: String(e)}); } })();"""
