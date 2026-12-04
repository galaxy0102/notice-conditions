"""안내문 틀 직접 쓰기: 글 상자 + 값 블록(Streamlit components v2, 빌드 없이 HTML·CSS·JS).

- 블록(주소·사용승인일·접수기간 …)을 누르면 글 상자의 커서 자리에 {{지번주소}}처럼 들어간다.
- 글 상자로 끌어다 놓으면 놓은 자리에 들어간다.
- 공고·판정 블록은 옆 칸에서 문구를 고친다. 건물 블록은 건물마다 달라 고치지 않는다.
- 글은 입력을 멈추고 0.6초 뒤(또는 글 상자를 벗어날 때) Python으로 보낸다. 값은 session_state[f"{key}-text"]가 기준이다.
"""

from __future__ import annotations

import streamlit as st

CSS = """
:host { display: block; }
*, *::before, *::after { box-sizing: border-box; }
.te { --pc: var(--st-primary-color, #1d56bc); font-family: var(--st-font, sans-serif); color: var(--st-text-color, inherit);
  display: flex; flex-direction: column; gap: 10px; }
.te-groups { display: flex; flex-direction: column; gap: 8px; }
.te-group { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.te-group > span { font-size: .8rem; opacity: .7; min-width: 3.2em; }
.te-edit { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; }
.te-chip { font: inherit; font-size: .85rem; line-height: 1; padding: 6px 10px; border-radius: 999px; cursor: grab;
  border: 1px solid color-mix(in srgb, var(--pc) 45%, transparent); background: color-mix(in srgb, var(--pc) 8%, transparent);
  color: inherit; -webkit-user-drag: element; user-select: none; }
.te-chip:hover { background: color-mix(in srgb, var(--pc) 16%, transparent); }
.te-chip:focus-visible { outline: 2px solid var(--pc); outline-offset: 2px; }
.te-chip:active { cursor: grabbing; }
.te-val { font: inherit; font-size: .85rem; padding: 4px 8px; border-radius: 8px; min-width: 10em; max-width: 22em;
  border: 1px solid rgba(127,127,127,.35); background: transparent; color: inherit; }
.te-val:focus { outline: none; border-color: var(--pc); }
.te-text { width: 100%; min-height: 320px; resize: vertical; padding: 12px 14px; border-radius: 8px;
  border: 1px solid rgba(127,127,127,.35); background: var(--st-secondary-background-color, transparent);
  color: inherit; font: inherit; font-size: .95rem; line-height: 1.6; }
.te-text.over { border-color: var(--pc); }
.te-text:focus { outline: none; border-color: var(--pc); }
.te-hint { font-size: .8rem; opacity: .7; margin: 0; }
"""

HTML = (
    '<div class="te"><div class="te-groups" role="group" aria-label="값 블록"></div>'
    '<textarea class="te-text" spellcheck="false" aria-label="안내문 틀"></textarea>'
    '<p class="te-hint">블록을 누르면 커서 자리에 들어갑니다. 글 상자로 끌어다 놓아도 됩니다. '
    '공고·판정 블록은 옆 칸의 문구를 고칠 수 있습니다.</p></div>'
)

JS = """
function caretAt(el, x, y) {
  const rect = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  const div = document.createElement('div');
  div.style.cssText = 'position:fixed;visibility:hidden;white-space:pre-wrap;overflow:hidden;word-wrap:break-word;';
  div.style.left = rect.left + 'px';
  div.style.top = (rect.top - el.scrollTop) + 'px';
  div.style.width = rect.width + 'px';
  const props = ['fontFamily','fontSize','fontWeight','lineHeight','letterSpacing','paddingTop','paddingRight','paddingBottom','paddingLeft','borderTopWidth','borderRightWidth','borderBottomWidth','borderLeftWidth','boxSizing','tabSize'];
  for (const p of props) div.style[p] = cs[p];
  document.body.append(div);
  const text = el.value;
  const mark = document.createElement('span');
  mark.textContent = '\\u200b';
  let lo = 0, hi = text.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    div.textContent = '';
    div.append(document.createTextNode(text.slice(0, mid)), mark);
    const r = mark.getBoundingClientRect();
    const cy = r.top + Math.max(r.height, 8) / 2;
    if (cy < y - 1 || (Math.abs(cy - y) <= Math.max(r.height, 8) / 2 && r.left <= x)) lo = mid + 1;
    else hi = mid;
  }
  div.remove();
  return lo;
}

export default function (component) {
  const { data, parentElement, setStateValue } = component;
  const root = parentElement.querySelector('.te');
  const box = root.querySelector('.te-text');
  root._send = setStateValue;
  const focus = box.getRootNode().activeElement;
  if (focus !== box && box.value !== data.text) box.value = data.text;

  const sig = JSON.stringify((data.groups || []).map(g => [g.name, g.items.map(it => it.k + (it.e ? '*' : ''))]));
  const byKey = {};
  for (const g of data.groups || []) for (const it of g.items) byKey[it.k] = it;
  if (root._sig !== sig) {
    root._sig = sig;
    const wrap = root.querySelector('.te-groups');
    wrap.replaceChildren();
    for (const g of data.groups || []) {
      const row = document.createElement('div'); row.className = 'te-group';
      const lab = document.createElement('span'); lab.textContent = g.name; row.append(lab);
      for (const it of g.items) {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'te-chip'; b.draggable = true; b.textContent = it.k;
        b.dataset.tok = '{{' + it.k + '}}';
        b.title = it.e ? '끌어다 놓거나 눌러 넣기' : ('예: ' + it.s);
        b.setAttribute('aria-label', it.k + ' 블록 넣기');
        if (!it.e) { row.append(b); continue; }
        const hold = document.createElement('span'); hold.className = 'te-edit';
        const inp = document.createElement('input');
        inp.className = 'te-val'; inp.type = 'text'; inp.value = it.s || ''; inp.dataset.k = it.k;
        inp.setAttribute('aria-label', it.k + ' 내용');
        hold.append(b, inp); row.append(hold);
      }
      wrap.append(row);
    }
  }
  for (const inp of root.querySelectorAll('.te-val')) {
    if (inp === focus) continue;
    const it = byKey[inp.dataset.k];
    if (it && inp.value !== (it.s || '')) inp.value = it.s || '';
  }
  if (root._wired) return;
  root._wired = true;

  let wait = null;
  const send = () => { clearTimeout(wait); wait = null; root._send('text', box.value); };
  const soon = () => { clearTimeout(wait); wait = setTimeout(send, 600); };
  let waitVals = null;
  const sendVals = () => {
    clearTimeout(waitVals); waitVals = null;
    const o = {};
    for (const inp of root.querySelectorAll('.te-val')) o[inp.dataset.k] = inp.value;
    root._send('vals', o);
  };
  box.addEventListener('input', soon);
  box.addEventListener('blur', () => { if (wait) send(); });
  root.addEventListener('input', (e) => {
    if (!e.target.classList.contains('te-val')) return;
    clearTimeout(waitVals); waitVals = setTimeout(sendVals, 400);
  });
  root.addEventListener('focusout', (e) => {
    if (e.target.classList && e.target.classList.contains('te-val') && waitVals) sendVals();
  });
  root.addEventListener('click', (e) => {
    const b = e.target.closest('.te-chip'); if (!b) return;
    box.focus();
    box.setRangeText(b.dataset.tok, box.selectionStart, box.selectionEnd, 'end');
    soon();
  });
  root.addEventListener('dragstart', (e) => {
    const b = e.target.closest('.te-chip'); if (!b) return;
    root._tok = b.dataset.tok;
    try { e.dataTransfer.setData('text/plain', b.dataset.tok); } catch (err) {}
    e.dataTransfer.effectAllowed = 'copy';
  });
  const allow = (e) => { e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy'; box.classList.add('over'); };
  box.addEventListener('dragenter', allow);
  box.addEventListener('dragover', allow);
  box.addEventListener('dragleave', () => box.classList.remove('over'));
  box.addEventListener('drop', (e) => {
    e.preventDefault();
    box.classList.remove('over');
    const tok = root._tok || (e.dataTransfer && e.dataTransfer.getData('text/plain')) || '';
    if (!tok) return;
    const i = caretAt(box, e.clientX, e.clientY);
    box.focus();
    box.setRangeText(tok, i, i, 'end');
    soon();
  });
}
"""

_editor = st.components.v2.component("template_editor", html=HTML, css=CSS, js=JS)


def editor(key: str, groups: list[dict]) -> str:
    """groups=[{"name": "건물", "items": [{"k": "지번주소", "s": "예시", "e": False}]}]. 지금 글을 돌려준다.

    e가 참인 블록(공고·판정)의 내용은 session_state['letter_block_text']에 모은다.
    """
    tk = f"{key}-text"

    def sync() -> None:
        st.session_state[tk] = (st.session_state.get(key) or {}).get("text", st.session_state[tk])

    def sync_vals() -> None:
        raw = (st.session_state.get(key) or {}).get("vals")
        if isinstance(raw, dict):
            st.session_state["letter_block_text"] = {k: str(v) for k, v in raw.items()}

    _editor(
        key=key, data={"text": st.session_state[tk], "groups": groups},
        default={"text": st.session_state[tk]}, on_text_change=sync, on_vals_change=sync_vals,
    )
    return st.session_state[tk]
