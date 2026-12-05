"""작업 화면 공통 모양(app/ui.css, 토큰은 셸과 공용)과 화면 전환 움직임: 단계 앞뒤 이동, 드롭다운·팝오버·접기 칸.

- 단계 화면은 view(): 화면이 바뀔 때만 새 컨테이너(키에 화면·방향)로 그려져, 앞으로 가면 오른쪽에서, 뒤로 가면 왼쪽에서 들어온다.
  같은 화면에서 다시 그릴 때(버튼·입력)는 키가 같아 움직이지 않는다.
- 단계 표시줄 step_bar(): 단계 버튼. 누르면 그 단계로 가고(갈 수 없는 단계는 꺼 둠), 단계가 바뀌면 새 칸이 진행 방향으로 채워진다.
- 움직임 줄이기 설정이면 이동 없이 투명도만 바꾼다(바뀐 사실은 그대로 보인다).
"""

from __future__ import annotations

import html
from collections.abc import Callable
from pathlib import Path

import streamlit as st

ORDER = {"home": 0, "work": 1, "region": 1, "map": 2, "letters": 3, "report": 4,
         "my_building": 1, "support": 2, "result": 3}  # 앞뒤 방향을 정하는 순서(아래 줄: 일반인용 화면)
STEP_OF = {"home": 1, "region": 2, "map": 2, "letters": 3, "report": 0}  # 보고서는 단계 밖(강조 없음)
STEPS = ("조회 범위", "후보 건물", "안내문")
STEPS_UPLOAD = ("공고·조회 범위", "후보 건물", "안내문")  # 공고 업로드(W1): 1단계가 공고 올리기·검수·조회 범위
_KEY = "_motion"  # {scope: {"view", "dir", "n"}}

_DIR = Path(__file__).resolve().parent


def css() -> str:
    """디자인 토큰(셸과 공용) + 작업 화면 공통 모양·움직임(app/ui.css)."""
    tokens = (_DIR / "components" / "tokens.css").read_text(encoding="utf-8")
    return f"<style>\n{tokens}\n{(_DIR / 'ui.css').read_text(encoding='utf-8')}\n</style>"


def inject() -> None:
    st.markdown(css(), unsafe_allow_html=True)


def _track(scope: str, view, rank=ORDER.get) -> tuple[str, int]:
    """(방향, 전환 번호). 화면이 바뀔 때만 방향을 새로 정하고 번호를 올린다(같은 화면에서 다시 그려도 그대로)."""
    allv = st.session_state.setdefault(_KEY, {})
    last = allv.get(scope)
    if last is None:
        allv[scope] = {"view": view, "dir": "none", "n": 0}
    elif last["view"] != view:
        d = "fwd" if (rank(view) or 0) > (rank(last["view"]) or 0) else "back"
        allv[scope] = {"view": view, "dir": d, "n": last["n"] + 1}
    s = allv[scope]
    return s["dir"], s["n"]


def view(name: str, scope: str = "stage"):
    """단계 화면을 담는 컨테이너. scope='stage'(처음 화면 ↔ 작업 화면), 'section'(작업 화면 안 ①②③)."""
    d, n = _track(scope, name)
    return st.container(key=f"view-{scope}-{name}-{d}-{n}")


def step_bar(view_name, nav: dict | None = None, *, steps: tuple[str, ...] = STEPS, of: dict | None = None,
             scope: str = "steps", aside: Callable[[], None] | None = None,
             on_back: Callable[[], None] | None = None) -> None:
    """단계 표시줄. nav={단계 번호: 누르면 부를 함수}, 없는 단계는 꺼 둔다. 단계 번호가 바뀔 때만 다시 채워진다.
    steps·of(화면 이름 → 단계 번호)를 주면 다른 흐름(일반인)의 단계, aside는 막대 오른쪽 끝에 그릴 조용한 동작.
    on_back이 있으면 맨 앞에 이전 단계로 가는 뒤로 버튼을 둔다."""
    cur = (of or STEP_OF).get(view_name, 1)
    d, n = _track(scope, cur, rank=int)
    nav = nav or {}
    now = f"{cur} {steps[cur - 1]}" if cur else "단계 밖"
    st.markdown(f'<p class="sr-only">지금 단계: {html.escape(now)}</p>', unsafe_allow_html=True)
    with st.container(horizontal=True, key=f"stepnav-{d}-{n}", vertical_alignment="center"):
        if on_back:
            st.button("뒤로", key=f"step-back-{scope}", icon=":material/arrow_back:",
                      type="tertiary", on_click=on_back)
        for i, label in enumerate(steps, 1):
            here = i == cur
            st.button(
                f"{i} {label}",
                key=f"step-{i}-cur" if here else f"step-{i}",
                type="primary" if here else "secondary",
                on_click=None if here else nav.get(i),
                disabled=not here and i not in nav,
            )
        if aside:
            aside()


def work_kicker(notice, section: str) -> str:
    """제목 앞에 붙는 지금 일·단계. 공고가 없으면 조례상 소규모 노후건축물, 있으면 그 공고 이름."""
    kind = "소규모 노후건축물" if notice is None else (getattr(notice, "program_name", "") or getattr(notice, "notice_id", "") or "사업 공고")
    step = {"region": "후보 건물", "letters": "안내문", "report": "보고서"}.get(section, "")
    return f"{kind} · {step}" if step else kind


def region_heading(region: str, dong: str, *, kicker: str = "") -> None:
    """'소규모 노후건축물 · 후보 건물' 다음에 '충청북도 청주시 상당구 › 용암동'.

    동이 바뀔 때만 새 컨테이너로 그려 동 이름이 다시 들어온다(처음 그릴 때는 움직이지 않음).
    """
    allv = st.session_state.setdefault(_KEY, {})
    last = allv.get("crumb")
    if last is None:
        allv["crumb"] = last = {"label": (region, dong), "n": 0}
    elif last["label"] != (region, dong):
        last.update(label=(region, dong), n=last["n"] + 1)
    shown = html.escape(dong) if dong else "동을 고르세요"
    cls = "crumb-dong" if dong else "crumb-dong none"
    lead = ""
    if kicker:
        kind, _, step = kicker.partition(" · ")
        lead = f'<span class="crumb-kicker"><b>{html.escape(kind)}</b>' + (
            f'<span> · {html.escape(step)}</span>' if step else ""
        ) + "</span>"
    with st.container(key=f"crumb-{last['n']}"):
        st.markdown(
            f'### {lead}{html.escape(region)} <span class="crumb-sep" aria-hidden="true">›</span> '
            f'<span class="{cls}">{shown}</span>',
            unsafe_allow_html=True,
        )

