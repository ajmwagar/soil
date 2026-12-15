// Interaction layer for Soil-rendered composition presets. It owns no canonical
// state: side preference and conversation live in canonical Records; the server
// returns Soil-rendered Mu HTML which this script refreshes in place.
(() => {
  const ws = document.getElementById('workspace');
  if (!ws) return;
  const stateEl = document.getElementById('workspace-state');
  let lastContentFocus = null;

  function currentPref() {
    return {
      schema: 'fpl.hysteresis.side-preference@1',
      principal: ws.dataset.principal,
      'artifact-side': ws.dataset.side || 'right',
      collapsed: ws.dataset.collapsed === 'true',
      'chat-ratio': Number(ws.dataset.chatRatio || 0.32),
    };
  }
  function writeState(extra) {
    const active = document.activeElement;
    const chat = document.getElementById('chat-messages');
    const art = document.getElementById('artifact-scroll');
    if (stateEl) stateEl.textContent = JSON.stringify({
      side: ws.dataset.side,
      collapsed: ws.dataset.collapsed,
      chatRatio: Number(ws.dataset.chatRatio || 0.32),
      focus: active ? (active.id || active.tagName) : 'none',
      scrollChat: chat ? chat.scrollTop : 0,
      scrollArtifact: art ? art.scrollTop : 0,
      extra: extra || '',
    });
  }
  function applyPref(p) {
    const side = p['artifact-side'] || 'right';
    const collapsed = p.collapsed === true || p.collapsed === 'true';
    const ratio = Number(p['chat-ratio'] || 0.32);
    ws.dataset.side = side;
    ws.dataset.collapsed = collapsed ? 'true' : 'false';
    ws.dataset.chatRatio = String(ratio);
    ws.style.setProperty('--chat-width', (ratio * 100) + '%');
    ws.classList.toggle('side-left', side === 'left');
    ws.classList.toggle('side-right', side !== 'left');
    ws.classList.toggle('collapsed', collapsed);
    const swap = document.getElementById('swap-side');
    if (swap) swap.textContent = 'Inspector ' + side;
    const col = document.getElementById('collapse-inspector');
    if (col) col.textContent = collapsed ? 'Expand inspector' : 'Collapse inspector';
    writeState('applied');
  }
  function preserve(fn) {
    let active = document.activeElement;
    if (active && active.closest && active.closest('.layout-controls')) active = lastContentFocus;
    const selStart = active && typeof active.selectionStart === 'number' ? active.selectionStart : null;
    const selEnd = active && typeof active.selectionEnd === 'number' ? active.selectionEnd : null;
    const chat = document.getElementById('chat-messages');
    const art = document.getElementById('artifact-scroll');
    const chatScroll = chat ? chat.scrollTop : 0;
    const artScroll = art ? art.scrollTop : 0;
    fn();
    const chat2 = document.getElementById('chat-messages');
    const art2 = document.getElementById('artifact-scroll');
    if (chat2) chat2.scrollTop = chatScroll;
    if (art2) art2.scrollTop = artScroll;
    if (active && document.body.contains(active) && typeof active.focus === 'function') {
      active.focus();
      try { if (selStart !== null) active.setSelectionRange(selStart, selEnd); } catch (_) {}
    }
    writeState('preserved');
  }
  async function savePref(patch) {
    const pref = Object.assign(currentPref(), patch && patch.pref ? patch.pref : {});
    const body = Object.assign({}, patch, { pref });
    const response = await fetch('/api/side', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
    });
    const value = await response.json();
    if (value.ok && value.pref) preserve(() => applyPref(value.pref));
    return value;
  }
  document.addEventListener('click', (event) => {
    const btn = event.target.closest('button');
    if (!btn) return;
    const action = btn.dataset.action || btn.id;
    if (action === 'swap-side') {
      savePref({ side: ws.dataset.side === 'left' ? 'right' : 'left' });
      return;
    }
    if (action === 'collapse-inspector') {
      savePref({ collapsed: ws.dataset.collapsed !== 'true' });
      return;
    }
    if (action === 'wider-chat' || action === 'narrower-chat') {
      const delta = action === 'wider-chat' ? 0.04 : -0.04;
      const ratio = Math.max(0.2, Math.min(0.6, Number(ws.dataset.chatRatio || 0.32) + delta));
      ratio.toFixed(2);
      savePref({ ratio });
      return;
    }
    if (btn.classList.contains('attachment-thumb')) {
      const url = new URL(location.href);
      url.searchParams.set('artifact', btn.dataset.artifactId || '');
      if (btn.dataset.revision) url.searchParams.set('revision', btn.dataset.revision);
      if (btn.dataset.contentId) url.searchParams.set('cid', btn.dataset.contentId);
      location.href = url.toString();
      return;
    }
    if (action === 'close-artifact') {
      const url = new URL(location.href);
      url.searchParams.set('artifact', 'none');
      location.href = url.toString();
      return;
    }
    if (btn.classList.contains('kind-btn')) {
      const kind = document.getElementById('chat-kind');
      if (kind) kind.value = btn.dataset.kind || 'discussion';
      document.querySelectorAll('.kind-btn').forEach((node) => node.classList.toggle('active', node === btn));
      writeState('kind-' + (btn.dataset.kind || 'discussion'));
    }
  });

  const form = document.getElementById('chat-form');
  if (form) form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const input = document.getElementById('chat-input');
    const body = input ? input.value.trim() : '';
    if (!body) return;
    const kindEl = document.getElementById('chat-kind');
    const mentionsEl = document.getElementById('chat-mentions');
    const mentions = mentionsEl ? mentionsEl.value.split(',').map((x) => x.trim()).filter(Boolean) : [];
    try {
      const response = await fetch('/api/conversation/send', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ body, kind: kindEl ? kindEl.value : 'discussion', mentions }),
      });
      const value = await response.json();
      if (input) input.value = '';
      const status = document.getElementById('route-status');
      if (status) status.textContent = value.route_summary || value.error || 'sent';
      if (value.ok) await refresh(true);
      writeState('sent');
    } catch (_) {}
  });

  let busy = false;
  async function refresh(force) {
    if (busy) return;
    busy = true;
    try {
      const response = await fetch(location.href, { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) return;
      const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
      const curMsgs = document.getElementById('chat-messages');
      const nextMsgs = doc.getElementById('chat-messages');
      if (curMsgs && nextMsgs && curMsgs.innerHTML !== nextMsgs.innerHTML) {
        preserve(() => { curMsgs.innerHTML = nextMsgs.innerHTML; });
      }
      const curPane = document.getElementById('artifact-pane');
      const nextPane = doc.getElementById('artifact-pane');
      if (curPane && nextPane) {
        const changed = force || curPane.dataset.revision !== nextPane.dataset.revision ||
          curPane.dataset.contentId !== nextPane.dataset.contentId ||
          curPane.dataset.artifactId !== nextPane.dataset.artifactId;
        if (changed) preserve(() => {
          const scroll = document.getElementById('artifact-scroll');
          const top = scroll ? scroll.scrollTop : 0;
          const imported = document.importNode(nextPane, true);
          curPane.replaceWith(imported);
          const nextScroll = document.getElementById('artifact-scroll');
          if (nextScroll) nextScroll.scrollTop = top;
        });
      }
      const curRoute = document.getElementById('route-status');
      const nextRoute = doc.getElementById('route-status');
      if (curRoute && nextRoute && nextRoute.textContent.trim()) curRoute.textContent = nextRoute.textContent;
      writeState('refreshed');
    } catch (_) {
    } finally {
      busy = false;
    }
  }
  setInterval(() => { if (document.visibilityState === 'visible') refresh(false); }, 700);
  document.addEventListener('input', () => writeState('input'));
  document.addEventListener('focusin', (event) => {
    const target = event.target;
    if (target && target.closest && !target.closest('.layout-controls')) lastContentFocus = target;
    writeState('focus');
  });
  applyPref(currentPref());
  writeState('ready');
})();
