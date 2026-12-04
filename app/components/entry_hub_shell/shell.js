// 진입·허브 셸. 모달·시트 열고 닫기는 여기서만(재실행 없음). 확정 동작만 setTriggerValue('event', {...})로 Python에.
// 비밀번호는 읽자마자 입력칸을 비우고 변수에도 남기지 않는다. 사용자·저장 값은 textContent로만 넣는다.

const GLOBAL_ID = 'ehs-global';
const GLOBAL_BP_ID = 'ehs-global-bp';
const GLOBAL_CSS = `
[data-testid="stApp"] { isolation: isolate; }
[data-testid="stAppViewContainer"] { position: relative; z-index: 1; background: transparent !important; }
[data-testid="stMain"], [data-testid="stHeader"] { background: transparent !important; }
html.ehs-full [data-testid="stHeader"], html.ehs-full [data-testid="stToolbar"],
html.ehs-full [data-testid="stDecoration"], html.ehs-full [data-testid="stStatusWidget"] { display: none !important; }
html.ehs-full, html.ehs-full body { overflow: hidden !important; }
html.ehs-full #ehs-global-bp { display: none !important; }
#ehs-global-bp {
  position: fixed; inset: 0; z-index: 0; pointer-events: none; overflow: hidden;
  -webkit-mask-image: linear-gradient(to right, transparent 0%, #000 12%, #000 88%, transparent 100%);
  mask-image: linear-gradient(to right, transparent 0%, #000 12%, #000 88%, transparent 100%);
}
#ehs-global-bp .ehs-bp-stage {
  position: absolute; inset: 0;
  perspective: 680px; perspective-origin: 50% 42%;
  -webkit-mask-image: linear-gradient(to bottom, transparent 0%, transparent 30%, rgba(0, 0, 0, 0.35) 46%, #000 68%, #000 94%, transparent 100%);
  mask-image: linear-gradient(to bottom, transparent 0%, transparent 30%, rgba(0, 0, 0, 0.35) 46%, #000 68%, #000 94%, transparent 100%);
}
#ehs-global-bp .ehs-bp-plane {
  position: absolute; left: -160%; right: -160%; bottom: -40%; height: 340%;
  transform-origin: 50% 100%;
  transform: rotateX(70deg) translateZ(0) scale(1);
  will-change: transform;
  -webkit-mask-image: linear-gradient(to bottom, transparent 0%, #000 28%, #000 100%);
  mask-image: linear-gradient(to bottom, transparent 0%, #000 28%, #000 100%);
}
#ehs-global-bp .ehs-bp-grid {
  position: absolute; inset: -176px 0 -176px 0;
  background-image:
    linear-gradient(to right, rgba(29, 78, 216, 0.34) 2px, transparent 2px),
    linear-gradient(to bottom, rgba(29, 78, 216, 0.34) 2px, transparent 2px),
    linear-gradient(to right, rgba(29, 78, 216, 0.16) 1.5px, transparent 1.5px),
    linear-gradient(to bottom, rgba(29, 78, 216, 0.16) 1.5px, transparent 1.5px);
  background-size: 176px 176px, 176px 176px, 44px 44px, 44px 44px;
  background-position: center top;
  will-change: transform;
}
#ehs-global-bp .ehs-bp-fog {
  position: absolute; inset: 0; pointer-events: none;
  backdrop-filter: blur(5px); -webkit-backdrop-filter: blur(5px);
  -webkit-mask-image: linear-gradient(to bottom, #000 0%, #000 42%, rgba(0, 0, 0, 0.45) 58%, transparent 74%);
  mask-image: linear-gradient(to bottom, #000 0%, #000 42%, rgba(0, 0, 0, 0.45) 58%, transparent 74%);
  background: linear-gradient(
    to bottom,
    var(--bg, #F7F9FC) 0%,
    var(--bg, #F7F9FC) 32%,
    rgba(244, 245, 247, 0.72) 48%,
    rgba(244, 245, 247, 0.2) 64%,
    transparent 80%
  );
}
`;
const reduce = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const ms = (root, name) => reduce() ? 0 : parseFloat(getComputedStyle(root).getPropertyValue(name)) || 0;
const $ = (el, sel) => el.querySelector(sel);
const X_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>';

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function ensureGlobalBlueprint() {
  const host = document.querySelector('[data-testid="stApp"], .stApp') || document.body;
  if (!host) return null;
  let bg = document.getElementById(GLOBAL_BP_ID);
  if (!bg) {
    bg = document.createElement('div');
    bg.id = GLOBAL_BP_ID;
    bg.setAttribute('aria-hidden', 'true');
    bg.innerHTML = '<div class="ehs-bp-stage"><div class="ehs-bp-plane"><div class="ehs-bp-grid"></div></div></div><div class="ehs-bp-fog"></div>';
  }
  if (bg.parentElement !== host) host.prepend(bg);
  return bg;
}

function globalStyle(full) {
  let s = document.getElementById(GLOBAL_ID);
  if (!s) {
    s = document.createElement('style');
    s.id = GLOBAL_ID;
    document.head.appendChild(s);
  }
  if (s.textContent !== GLOBAL_CSS) s.textContent = GLOBAL_CSS;
  ensureGlobalBlueprint();
  document.documentElement.classList.toggle('ehs-full', full);
}

// ── Python으로 ──────────────────────────────────────────────
function send(root, ev, btn) {
  if (root._busy != null) return false;
  root._busy = root._seq;
  root._busyBtn = btn || null;
  if (btn) { btn.disabled = true; btn.classList.add('loading'); }
  clearTimeout(root._busyTimer);
  root._busyTimer = setTimeout(() => clearBusy(root), 15000);  // 응답이 끝내 안 오면 다시 누를 수 있게
  root._set('event', { ...ev, seq: root._seq });
  return true;
}

function clearBusy(root) {
  clearTimeout(root._busyTimer);
  root._busy = null;
  const b = root._busyBtn;
  if (b) { b.disabled = false; b.classList.remove('loading'); }
  root._busyBtn = null;
}

// ── 모달 ────────────────────────────────────────────────────
function termsBlock(list, prefix) {
  const box = el('div', 'terms');
  for (const t of list) {
    const wrap = el('div', 'term');
    const body = el('pre', 'term-body', t.body);
    body.tabIndex = 0;
    body.setAttribute('aria-label', `${t.title} 본문`);
    const lab = el('label', 'term-check');
    const cb = document.createElement('input');
    cb.type = 'checkbox'; cb.name = 'agree'; cb.value = t.key; cb.id = `${prefix}-${t.key}`;
    const txt = el('span', null, `${t.title}에 동의합니다`);  // 제목에 이미 '(필수)'가 있다
    txt.appendChild(el('small', null, `버전 ${t.version}`));
    lab.append(cb, txt);
    wrap.append(body, lab);
    box.appendChild(wrap);
  }
  return box;
}

function fill(root, name) {
  const body = $(root, '.m-body');
  const tpl = $(root, `template[data-modal="${name}"]`);
  body.replaceChildren(tpl.content.cloneNode(true));
  const d = root._data;
  if (name === 'signup') $(body, '.terms').replaceWith(termsBlock(d.terms || [], 'su'));
  if (name === 'consent' && d.consent) {
    $(body, '.c-id').textContent = d.consent.login_id;
    $(body, '.terms').replaceWith(termsBlock(d.consent.terms, 'cs'));
  }
  const m = $(root, '.modal');
  m.classList.toggle('wide', name === 'signup' || name === 'consent');
  m.setAttribute('aria-label', $(body, 'h2').textContent);
  wire(root, name, body);
}

function focusFirst(m) {
  const f = m.querySelector('input, .route, form .btn');
  (f || $(m, '.x')).focus({ preventScroll: true });
}

function openModal(root, name, origin) {
  const m = $(root, '.modal'), scrim = $(root, '.scrim');
  closeSheet(root, true);
  fill(root, name);
  root._modal = { name, origin: origin || null };
  m.hidden = false; scrim.hidden = false;
  m.style.transition = 'none'; m.style.transform = ''; m.style.opacity = '';
  requestAnimationFrame(() => scrim.classList.add('on'));
  const dur = ms(root, '--morph');
  if (!origin || !dur || !origin.isConnected) { focusFirst(m); return; }
  const a = origin.getBoundingClientRect(), b = m.getBoundingClientRect();
  m.classList.add('morphing');   // 버튼 사각형에서 출발: 속 내용은 다 펼친 뒤 보인다
  m.style.transform = `translate(${a.left - b.left}px, ${a.top - b.top}px) scale(${a.width / b.width}, ${a.height / b.height})`;
  m.getBoundingClientRect();
  m.style.transition = `transform ${dur}ms var(--ease)`;
  m.style.transform = '';
  const done = () => { m.classList.remove('morphing'); focusFirst(m); };
  m.addEventListener('transitionend', done, { once: true });
  setTimeout(() => m.classList.contains('morphing') && done(), dur + 80);
}

function hideModal(root) {
  const m = $(root, '.modal'), scrim = $(root, '.scrim');
  m.hidden = true; scrim.hidden = true;
  m.classList.remove('morphing'); m.style.transition = 'none'; m.style.transform = ''; m.style.opacity = '';
  $(root, '.m-body').replaceChildren();
  root._modal = null;
}

function closeModal(root) {
  // (X)·흐린 배경: 원래 버튼 자리로 줄어들며 닫힌다
  const mod = root._modal;
  if (!mod || root._busy != null) return;
  const m = $(root, '.modal'), scrim = $(root, '.scrim');
  const o = mod.origin, dur = ms(root, '--morph');
  scrim.classList.remove('on');
  if (!o || !o.isConnected || !dur || !o.offsetParent) {
    hideModal(root); if (o && o.isConnected) o.focus({ preventScroll: true }); return;
  }
  const a = o.getBoundingClientRect(), b = m.getBoundingClientRect();
  m.classList.add('morphing');
  m.style.transition = `transform ${dur}ms var(--ease)`;
  m.style.transform = `translate(${a.left - b.left}px, ${a.top - b.top}px) scale(${a.width / b.width}, ${a.height / b.height})`;
  setTimeout(() => { hideModal(root); o.focus({ preventScroll: true }); }, dur);
}

function collapseModal(root) {
  // 인증 성공·화면 이동: 모달이 제자리에서 줄며 사라지고 다음 화면이 들어온다
  if (!root._modal) return;
  const m = $(root, '.modal'), scrim = $(root, '.scrim'), dur = ms(root, '--collapse');
  root._modal = null;
  scrim.classList.remove('on');
  if (!dur) { hideModal(root); return; }
  m.style.transition = `transform ${dur}ms cubic-bezier(0.4, 0, 1, 1), opacity ${dur}ms ease-in`;
  m.style.transform = 'scale(0.92)'; m.style.opacity = '0';
  setTimeout(() => { if (!root._modal) hideModal(root); }, dur);
}

function setError(root, text) {
  const e = root.querySelector('.m-body .err');
  if (e) e.textContent = text || '';
}

function wire(root, name, body) {
  const form = $(body, 'form');
  const val = (n) => form.elements.namedItem(n);
  if (name === 'login') form.addEventListener('submit', (e) => {
    e.preventDefault();
    const id = val('id').value.trim(), pw = val('pw');
    if (!id || !pw.value) { setError(root, 'ID와 비밀번호를 입력하세요.'); (id ? pw : val('id')).focus(); return; }
    setError(root, '');
    const ev = { type: 'login', id, pw: pw.value };
    pw.value = '';
    send(root, ev, $(form, 'button[type=submit]'));
  });
  if (name === 'signup' || name === 'consent') form.addEventListener('submit', (e) => {
    e.preventDefault();
    const agreed = [...form.querySelectorAll('input[name=agree]:checked')].map((c) => c.value);
    const all = form.querySelectorAll('input[name=agree]').length;
    if (name === 'consent') {
      if (agreed.length < all) { setError(root, '필수 약관에 모두 동의해야 합니다.'); return; }
      send(root, { type: 'consent', agreed }, $(form, 'button[type=submit]'));
      return;
    }
    const id = val('id').value.trim(), pw = val('pw'), pw2 = val('pw2');
    if (!id || !pw.value || !pw2.value) {
      setError(root, 'ID와 비밀번호, 비밀번호 확인을 모두 입력하세요.');
      [val('id'), pw, pw2].find((x) => !x.value.trim()).focus(); return;
    }
    if (pw.value !== pw2.value) {
      pw2.value = ''; setError(root, '비밀번호 확인이 다릅니다. 확인 칸에 같은 비밀번호를 다시 입력하세요.'); pw2.focus(); return;
    }
    if (agreed.length < all) { setError(root, '필수 약관에 동의해야 합니다.'); return; }
    setError(root, '');
    const ev = { type: 'signup', id, pw: pw.value, pw2: pw2.value, agreed };
    pw.value = ''; pw2.value = '';
    send(root, ev, $(form, 'button[type=submit]'));
  });
  if (name === 'guest') form.addEventListener('submit', (e) => {
    e.preventDefault();
    send(root, { type: 'guest' }, $(form, 'button[type=submit]'));
  });
  body.querySelectorAll('.route').forEach((b) => b.addEventListener('click', () => send(root, { type: 'route', to: b.dataset.to }, b)));
}

// ── S1 시트 ─────────────────────────────────────────────────
function openSheet(root) {
  const s = $(root, '.s1'), scrim = $(root, '.scrim');
  s.classList.add('open'); s.classList.remove('hinting');
  $(s, '.s1-hint').hidden = true;
  $(s, '.s1-bar').setAttribute('aria-expanded', 'true');
  scrim.hidden = false; requestAnimationFrame(() => scrim.classList.add('on'));
  root._sheet = true;
}

function closeSheet(root, quiet) {
  const s = $(root, '.s1');
  if (!root._sheet) return;
  root._sheet = false;
  s.classList.remove('open');
  $(s, '.s1-bar').setAttribute('aria-expanded', 'false');
  s.querySelectorAll('.row.confirming').forEach((r) => unconfirm(r));
  if (!quiet) {
    const scrim = $(root, '.scrim');
    scrim.classList.remove('on');
    setTimeout(() => { if (!root._sheet && !root._modal) scrim.hidden = true; }, ms(root, '--morph'));
  }
}

function unconfirm(row) {
  row.classList.remove('confirming');
  row.querySelector('.confirm').hidden = true;
  row.querySelector('.quick').hidden = false;
}

function rowEl(root, r) {
  const li = el('li', 'row');
  li.dataset.id = r.id;
  const del = el('button', 'del');
  del.type = 'button'; del.innerHTML = X_ICON; del.setAttribute('aria-label', `${r.title} 삭제`);
  const main = el('button', 'main');
  main.type = 'button';
  main.append(el('span', 'r-meta', `${r.when} · ${r.region}`), el('span', 'r-title', r.title), el('span', 'r-kind', r.kind));
  main.addEventListener('click', () => send(root, { type: 'open', id: r.id, action: 'load' }, null));
  const quick = el('div', 'quick');
  for (const a of r.actions) {
    const c = el('button', 'chip', a.label);
    c.type = 'button';
    c.addEventListener('click', () => send(root, { type: 'open', id: r.id, action: a.id }, c));
    quick.appendChild(c);
  }
  const conf = el('div', 'confirm');
  conf.hidden = true;
  const yes = el('button', 'chip danger', '삭제'), no = el('button', 'chip', '취소');
  yes.type = no.type = 'button';
  conf.append(el('span', 'confirm-q', '이 작업을 삭제할까요?'), yes, no);
  del.addEventListener('click', () => {  // 바로 지우지 않고 행 안에서 한 번 더 묻는다
    if (li.classList.contains('confirming')) { unconfirm(li); return; }
    li.classList.add('confirming'); quick.hidden = true; conf.hidden = false; no.focus();
  });
  no.addEventListener('click', () => { unconfirm(li); del.focus(); });
  yes.addEventListener('click', () => send(root, { type: 'delete', id: r.id }, yes));
  li.append(main, quick, conf, del);
  return li;
}

function renderSheet(root, d) {
  const s = $(root, '.s1');
  const guest = !d.user || d.user.guest;
  s.classList.toggle('locked', guest);
  // 게스트 배너는 잠금 표시만: 눌리면 로그인 안내를 펼친다(그래서 aria-disabled를 달지 않는다)
  if (guest) { closeSheet(root); return; }
  const rows = d.saved || [];
  $(s, '.s1-count').textContent = rows.length ? `${rows.length}건` : '';
  $(s, '.s1-flash').textContent = d.flash || '';
  const sig = JSON.stringify(rows);
  if (root._rowsSig !== sig) {
    root._rowsSig = sig;
    $(s, '.s1-list').replaceChildren(...rows.map((r) => rowEl(root, r)));
  }
  $(s, '.s1-empty').hidden = rows.length > 0;
}

// ── 전 단계 도면 3D 격자 스크롤 · C1→C2 전환 ────────────────
function applyGridOffset(root, y) {
  const modY = ((y % 176) + 176) % 176;
  const tf = `translate3d(0, ${modY.toFixed(2)}px, 0)`;
  const grid = $(root, '.bp-grid');
  if (grid) grid.style.transform = tf;
  const globalGrid = document.querySelector(`#${GLOBAL_BP_ID} .ehs-bp-grid`);
  if (globalGrid) globalGrid.style.transform = tf;
}

function tickBlueprint(root) {
  const bp = root._bp;
  if (!bp || reduce()) {
    if (bp) bp.raf = 0;
    return;
  }
  bp.currentY += (bp.targetY - bp.currentY) * 0.12;
  if (Math.abs(bp.targetY - bp.currentY) <= 0.1) {
    bp.currentY = bp.targetY;
    applyGridOffset(root, bp.currentY);
    bp.raf = 0;
    return;
  }
  applyGridOffset(root, bp.currentY);
  bp.raf = requestAnimationFrame(() => tickBlueprint(root));
}

function driveBlueprint(root, nextTarget) {
  if (!root || !root._bp || reduce()) return;
  const bp = root._bp;
  bp.targetY = nextTarget;
  if (!bp.raf) bp.raf = requestAnimationFrame(() => tickBlueprint(root));
}

function hasInnerScroll(el) {
  let cur = el instanceof Element ? el : null;
  while (cur && cur !== document.body && cur !== document.documentElement) {
    if (cur.matches('[data-testid="stMain"], [data-testid="stAppViewContainer"]')) return false;
    const style = getComputedStyle(cur);
    if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && cur.scrollHeight > cur.clientHeight + 2) {
      return true;
    }
    cur = cur.parentElement;
  }
  return false;
}

function bindGlobalBlueprintScroll() {
  if (window.__ehsBpScrollBound) return;
  window.__ehsBpScrollBound = true;
  const onDocScroll = (e) => {
    const root = window.__ehsBpRoot;
    if (!root || root._stage !== 'header' || reduce()) return;
    const t = e.target;
    const isPage =
      t === document ||
      t === document.documentElement ||
      t === document.body ||
      (t instanceof Element && t.matches('[data-testid="stMain"], [data-testid="stAppViewContainer"]'));
    if (!isPage) return;
    const top = t === document ? (document.scrollingElement ? document.scrollingElement.scrollTop : window.scrollY || 0) : t.scrollTop;
    driveBlueprint(root, top * 0.85);
  };
  document.addEventListener('scroll', onDocScroll, { passive: true, capture: true });
  window.addEventListener('scroll', () => {
    const root = window.__ehsBpRoot;
    if (!root || root._stage !== 'header' || reduce()) return;
    driveBlueprint(root, (window.scrollY || 0) * 0.85);
  }, { passive: true });
  window.addEventListener('wheel', (e) => {
    const root = window.__ehsBpRoot;
    if (!root || root._stage !== 'header' || reduce() || !e.deltaY) return;
    const main = document.querySelector('[data-testid="stMain"]');
    const mainScrollable = main && main.scrollHeight > main.clientHeight + 2;
    const docEl = document.scrollingElement;
    const docScrollable = docEl && docEl.scrollHeight > window.innerHeight + 2;
    if (mainScrollable || docScrollable || hasInnerScroll(e.target)) return;
    driveBlueprint(root, root._bp.targetY + e.deltaY * 0.65);
  }, { passive: true });
}

function initBlueprint(root) {
  root._bp = { targetY: 0, currentY: 0, raf: 0, leaveTimer: 0 };
  window.__ehsBpRoot = root;
  ensureGlobalBlueprint();
  applyGridOffset(root, 0);
  bindGlobalBlueprintScroll();
  root.addEventListener('scroll', () => {
    if (root._stage === 'header' || reduce()) return;
    driveBlueprint(root, root.scrollTop * 0.85);
  }, { passive: true });
  root.addEventListener('wheel', (e) => {
    if (root._stage !== 'C2' || root._modal || root._sheet || reduce() || !e.deltaY) return;
    if (root.scrollHeight > root.clientHeight + 2) return;
    driveBlueprint(root, root._bp.targetY + e.deltaY * 0.65);
  }, { passive: true });
}

function startBlueprintLeave(root) {
  const bp = root._bp;
  if (!bp) return;
  clearTimeout(bp.leaveTimer);
  if (bp.raf) { cancelAnimationFrame(bp.raf); bp.raf = 0; }
  root.classList.remove('bp-leaving-active');
  root.classList.add('bp-leaving', 'c2-entering');
  const plane = $(root, '.bp-plane');
  if (plane) void plane.offsetWidth;
  requestAnimationFrame(() => {
    if (root.classList.contains('bp-leaving')) root.classList.add('bp-leaving-active');
  });
  bp.leaveTimer = setTimeout(() => {
    root.classList.remove('bp-leaving', 'bp-leaving-active', 'c2-entering');
  }, reduce() ? 140 : 540);
}

function resetBlueprint(root) {
  const bp = root._bp;
  if (!bp) return;
  clearTimeout(bp.leaveTimer);
  if (bp.raf) { cancelAnimationFrame(bp.raf); bp.raf = 0; }
  root.classList.remove('bp-leaving', 'bp-leaving-active', 'c2-entering');
  root.scrollTop = 0;
  bp.targetY = 0;
  bp.currentY = 0;
  applyGridOffset(root, 0);
}

// ── 한 번만: 고정 요소 이벤트 ───────────────────────────────
function mountOnce(root) {
  if (root._mounted) return;
  root._mounted = true;
  initBlueprint(root);
  root.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => openModal(root, b.dataset.open, b)));
  root.querySelectorAll('.choice[data-to]').forEach((b) => b.addEventListener('click', () => send(root, { type: 'route', to: b.dataset.to }, b)));  // 실무용: 모달 없이 공고 업로드로
  $(root, '.x').addEventListener('click', () => closeModal(root));
  $(root, '.scrim').addEventListener('click', () => (root._modal ? closeModal(root) : closeSheet(root)));
  $(root, '.brand').addEventListener('click', () => { if (root._stage === 'header') send(root, { type: 'home' }); });
  $(root, '.who-act').addEventListener('click', (e) => send(root, { type: e.currentTarget.dataset.act }, e.currentTarget));
  root.querySelectorAll('.s1 [data-act]').forEach((b) => b.addEventListener('click', () => send(root, { type: b.dataset.act }, b)));
  $(root, '.s1-bar').addEventListener('click', () => {
    const s = $(root, '.s1');
    if (s.classList.contains('locked')) {
      const h = $(s, '.s1-hint');
      h.hidden = !h.hidden; s.classList.toggle('hinting', !h.hidden);
      $(s, '.s1-bar').setAttribute('aria-expanded', String(!h.hidden));
      return;
    }
    root._sheet ? closeSheet(root) : openSheet(root);
  });
  root.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const c = root.querySelector('.row.confirming');
      if (c) { unconfirm(c); return; }
      if (root._modal) closeModal(root); else if (root._sheet) closeSheet(root);
      return;
    }
    if (e.key !== 'Tab' || !root._modal) return;
    const f = [...$(root, '.modal').querySelectorAll('button, input, [tabindex="0"]')].filter((x) => !x.disabled && x.offsetParent);
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1], at = root.getRootNode().activeElement;
    if (e.shiftKey && at === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && at === last) { e.preventDefault(); first.focus(); }
  });
}

// 페이지 전체를 한국어로: 문서 언어(WCAG 3.1.1)와 Streamlit 파일 올리기의 영어 글자.
// CSS로 가리면 낭독기에는 영어가 남는다(WCAG 2.5.3). 글자 노드 값을 바꾸고, Streamlit이 다시 그리면 다시 바꾼다.
const KO_TEXT = [
  ['[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] p', '파일 고르기'],
  ['[data-testid="stFileUploaderDropzoneInstructions"] span', '파일을 여기에 끌어다 놓으세요'],
];

function koreanize() {
  document.querySelectorAll('[data-testid="stMultiSelectDropdown"]').forEach((drop) => {
    const walker = document.createTreeWalker(drop, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode())) {
      if (n.nodeValue === 'Select all') n.nodeValue = '모두 선택';
      else {
        const m = /^Select (\d+) matches$/.exec(n.nodeValue);
        if (m) n.nodeValue = `찾은 ${m[1]}곳 모두 선택`;
      }
    }
  });
  for (const [sel, text] of KO_TEXT) {
    document.querySelectorAll(sel).forEach((e) => {
      const node = [...e.childNodes].find((c) => c.nodeType === Node.TEXT_NODE);  // React가 쥔 글자 노드는 그대로 두고 값만
      if (node) { if (node.nodeValue !== text) node.nodeValue = text; } else if (!e.children.length && e.textContent !== text) e.textContent = text;
    });
  }
  document.querySelectorAll('[data-testid="stFileUploaderDropzone"] button [data-testid="stIconMaterial"]')
    .forEach((i) => i.setAttribute('aria-hidden', 'true'));  // 아이콘 이름 글자('upload')는 읽지 않는다
}

function pageKorean() {
  document.documentElement.lang = 'ko';
  if (window.__ehsKorean) return;
  window.__ehsKorean = true;
  let queued = false;
  new MutationObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; koreanize(); });
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
  koreanize();
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  pageKorean();
  const root = parentElement.querySelector('.ehs');
  root._set = setTriggerValue;
  root._data = data;
  mountOnce(root);
  window.__ehsBpRoot = root;

  const fresh = data.seq !== root._seq;  // Python이 이벤트를 하나 처리했다
  root._seq = data.seq;
  if (fresh) clearBusy(root);

  const prev = root._stage;
  root._stage = data.stage;
  root.dataset.stage = data.stage;
  globalStyle(data.stage !== 'header');
  if (root._bp) applyGridOffset(root, root._bp.currentY);

  const u = data.user;
  $(root, '.who-name').textContent = u ? (u.guest ? '게스트' : `${u.name}님`) : '';
  const act = $(root, '.who-act');
  act.textContent = u && u.guest ? '로그인' : '로그아웃';
  act.dataset.act = u && u.guest ? 'to_login' : 'logout';

  if (prev && prev !== data.stage) {
    closeSheet(root, true);
    if (root._modal) collapseModal(root);
    else { $(root, '.scrim').classList.remove('on'); $(root, '.scrim').hidden = true; }
    if (prev === 'C1' && data.stage === 'C2') startBlueprintLeave(root);
    else if (data.stage === 'C1') resetBlueprint(root);
  }
  if (data.stage === 'C2') renderSheet(root, data);

  if (data.stage === 'C1' && fresh) {
    if (data.consent) {
      if (root._modal) { fill(root, 'consent'); root._modal.name = 'consent'; focusFirst($(root, '.modal')); }
      else openModal(root, 'consent', null);
    } else if (data.open && !root._modal) {
      openModal(root, data.open, root.querySelector(`[data-open="${data.open}"]`));
    }
    if (data.error && root._modal) {
      setError(root, data.error.text);
      const empty = [...$(root, '.modal').querySelectorAll('input[type=password]')].find((x) => !x.value);
      if (empty) { empty.focus(); empty.scrollIntoView({ block: 'center' }); }
    }
  }
  if (data.stage === 'C1' && !root._modal && data.consent && !fresh && prev === undefined) openModal(root, 'consent', null);
}
