/* lexhover.js — hover a form to see its lexicon record.
 *
 * Any element with data-lex="<entry id>[ <entry id> ...]" (the pills of the
 * MEL and Coverage panes, the reflexes of Sets, Isolates, Failures and
 * Overlaps) shows the lexicon record(s) in a floating card while the pointer
 * rests on it. The pages carry only the ids: the record is fetched on demand
 * from /api/lexicon_entry/<run>, and remembered, so there are no per-element
 * listeners and no record text in the page. One mouseover listener on the
 * document does the work.
 */
(function () {
  'use strict';

  const DELAY_MS = 250;            // pointer must rest this long
  const cache = new Map();         // "<run> <ids>" -> HTML of the card
  let card = null;                 // the one floating card
  let timer = null;
  let target = null;               // the element the card is for (or will be)
  let titled = null;               // element whose native title we set aside
  let ticket = 0;                  // ignore answers that arrive too late

  function runId() {
    try { return typeof currentRunId !== 'undefined' ? currentRunId : null; } catch (e) { return null; }
  }

  function ensureCard() {
    if (!card) {
      card = document.createElement('div');
      card.id = 'lex-hover';
      card.setAttribute('role', 'tooltip');
      card.hidden = true;
      document.body.appendChild(card);
    }
    return card;
  }

  // The browser's own tooltip would pop up over ours; set a title aside while
  // the pointer is on the element and put it back afterwards.
  function setTitleAside(el) {
    const t = el.closest('[title]');
    if (!t) return '';
    titled = t;
    const text = t.getAttribute('title');
    t.setAttribute('data-title-aside', text);
    t.removeAttribute('title');
    return text;
  }

  function restoreTitle() {
    if (titled && titled.hasAttribute('data-title-aside')) {
      titled.setAttribute('title', titled.getAttribute('data-title-aside'));
      titled.removeAttribute('data-title-aside');
    }
    titled = null;
  }

  function place(el) {
    const c = ensureCard();
    const r = el.getBoundingClientRect();
    const margin = 8;
    c.style.left = '0px';
    c.style.top = '0px';
    const w = c.offsetWidth, h = c.offsetHeight;
    let x = Math.min(Math.max(margin, r.left), window.innerWidth - w - margin);
    let y = r.bottom + 4;
    if (y + h > window.innerHeight - margin) y = Math.max(margin, r.top - h - 4);   // flip above
    c.style.left = `${Math.round(x)}px`;
    c.style.top = `${Math.round(y)}px`;
  }

  function show(el, html, hint) {
    const c = ensureCard();
    c.innerHTML = html;
    if (hint) {
      const p = document.createElement('div');
      p.className = 'lex-hint';
      p.textContent = hint;
      c.appendChild(p);
    }
    c.hidden = false;
    place(el);
  }

  function hide() {
    clearTimeout(timer);
    timer = null;
    ticket += 1;
    target = null;
    if (card) card.hidden = true;
    restoreTitle();
  }

  function load(el, hint) {
    const run = runId();
    const ids = (el.getAttribute('data-lex') || '').trim();
    if (!run || !ids) return;
    const key = `${run} ${ids}`;
    if (cache.has(key)) { show(el, cache.get(key), hint); return; }
    const mine = ++ticket;
    fetch(`/api/lexicon_entry/${encodeURIComponent(run)}?ids=${encodeURIComponent(ids)}`)
      .then(resp => (resp.ok ? resp.text() : Promise.reject(new Error(resp.statusText))))
      .then(html => {
        cache.set(key, html);
        if (mine === ticket && target === el) show(el, html, hint);
      })
      .catch(() => {});                       // a hover that fails just shows nothing
  }

  document.addEventListener('mouseover', e => {
    const el = e.target instanceof Element ? e.target.closest('[data-lex]') : null;
    if (el === target) return;                // still inside the same element
    if (target) hide();
    if (!el || (card && card.contains(e.target))) return;
    target = el;
    const hint = setTitleAside(el);
    timer = setTimeout(() => load(el, hint), DELAY_MS);
  });

  document.addEventListener('mouseout', e => {
    if (!target) return;
    const to = e.relatedTarget;
    if (to instanceof Node && target.contains(to)) return;     // moved to a child
    hide();
  });

  // anything that moves the page or acts on it dismisses the card
  window.addEventListener('scroll', hide, true);
  document.addEventListener('mousedown', hide, true);
  document.addEventListener('keydown', hide, true);

  // (cache keys include the run id, so a new run never sees an old run's records)
  window.LexHover = { clear: () => cache.clear(), hide };
})();
