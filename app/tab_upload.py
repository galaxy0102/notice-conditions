"""탭1 위쪽: 공고 파일 업로드 → 분류 → 추출 → 조건 편집(원문 근거) → 검수 완료로 저장.

업로드 파일은 메모리에서만 처리한다. 저장하는 것은 검수한 공고 조건 JSON뿐이다(공개 문서 정보).
"""

from __future__ import annotations

import html
from contextlib import contextmanager
from datetime import date

import streamlit as st

from core.store import usage
from core import regions
from core.conditions import BUSINESS_TYPE_LABEL, Contact, NoticeConditions
from core.llm import extractor, factory
from core.llm.base import LLMError, usage_summary
from core.llm.preprocess import ACCEPTED, UploadedFile, to_parts
from app import account, llm_notice, region_picker, sidebar, wheel_picker
from core.store import saved

BOUND = {"LE": "이하", "LT": "미만"}
TRI = {"불명": None, "예": True, "아니오": False}
FIELD_LABELS = {
    "local_gov": "지자체", "program_name": "사업명", "application_period": "접수기간", "notice_date": "공고일",
    "min_years": "경과연수", "built_before_year": "기준 연도", "max_floors": "층수", "max_area": "연면적",
    "use_filter": "용도", "structure_filter": "구조", "exclusions": "제외대상", "collective_excluded": "집합건물 제외",
    "multi_housing_excluded": "공동주택 제외", "selection_method": "선정방식", "priority_rules": "우선순위",
    "offmap_conditions": "대장 외 조건", "support_content": "지원내용", "contact.reception": "접수처",
    "contact.inquiry": "문의처", "contact.apply_method": "신청방법", "contact.documents": "제출서류",
}


@st.cache_data(show_spinner=False)
def _sigungu_options() -> dict[str, str]:
    # 공개 코드표라 캐시해도 된다(대장·좌표 아님)
    out = {}
    for sido in regions.list_sido():
        for code, name in regions.list_sigungu(sido):
            out[code] = f"{sido} {name}" if name != sido else sido
    return out


def upload_box(prefix: str = "work") -> None:
    """공고 파일 올리기 + 추출 버튼(처음 화면·① 화면 공통)."""
    stt = factory.status("extract")
    if stt.is_mock:
        st.caption("지금은 샘플 모드라 파일을 외부로 보내지 않고 샘플 결과만 씁니다.")
    else:
        st.caption(f"'공고문에서 조건 추출'을 누르면 올린 파일이 {stt.label}(으)로 전송됩니다.")
    files = st.file_uploader(
        "공고 파일", type=[e.lstrip(".") for e in ACCEPTED], accept_multiple_files=True,
        key=f"{prefix}-upload", label_visibility="collapsed",
    )
    if llm_notice.button("공고문에서 조건 추출", key=f"{prefix}-upload-run", mock=stt.is_mock, type="primary",
                         disabled=not files, text=llm_notice.FILE_TEXT):
        _run(files)


def _run(files) -> None:
    try:
        usage.guard("llm_call")
    except usage.LimitExceeded as e:
        st.error(str(e))
        return
    pre = to_parts([UploadedFile(f.name, f.getvalue()) for f in files])
    for s in pre.skipped:
        st.warning(s)
    for w in pre.warnings:
        st.warning(w)
    if not pre.parts:
        st.error("읽을 수 있는 파일이 없습니다.")
        return
    provider = factory.get_provider("extract")
    try:
        with st.spinner("사업유형 분류·조건 추출 중"):
            c, r = extractor.analyze(pre.parts, provider)  # 한 번 호출로 분류 + 추출
        if r is None:
            st.session_state.pop("draft", None)
            st.warning(f"이 공고는 '{BUSINESS_TYPE_LABEL[c.business_type]}'로 분류되어 조건을 추출하지 않습니다.")
            st.markdown(f"**근거** {c.evidence or '(인용 없음)'}  \n**확신도** {c.confidence}")
            if c.usage.note:
                st.caption(c.usage.note)
            return
    except LLMError as e:
        st.error(str(e))
        return
    region_msg = sidebar.apply_region(r.notice.sigungu_codes, r.notice.local_gov or "")
    if r.notice.sigungu_codes:
        st.session_state["pending_notice"] = (list(r.notice.sigungu_codes), r.notice.notice_id)
    st.session_state.pop("reviewed", None)  # 새 초안은 다시 검수해야 한다
    st.session_state["draft"] = {
        "origin": "upload",  # 공고 검색이 이 초안을 덮어쓰지 않게
        "region": region_msg,
        "notice": r.notice,
        "issues": r.issues,
        "classify": {"evidence": c.evidence, "confidence": c.confidence, "repair": c.has_repair_section},
        "provider": f"{provider.name}:{c.usage.model}",
        "usage": usage_summary([c.usage]),
        "file": (files[0].name, files[0].getvalue()),  # 계정에 저장할 때 원본도 함께(여러 파일이면 첫 파일)
    }
    st.rerun()


def _store(final: NoticeConditions, draft: dict, overwrite: bool) -> str:
    """검수한 공고를 둔다: 계정은 DB(원본 파일 함께), 게스트는 이 세션에만. 안내문을 돌려준다."""
    if account.is_member():
        aid = account.current()["account_id"]
        sid = draft.get("saved_id")
        if sid is None:
            same = next((s for s in saved.list_notices(aid) if s.notice.notice_id == final.notice_id), None)
            if same and not overwrite:
                raise FileExistsError(f"같은 공고 ID가 이미 저장돼 있습니다: {final.notice_id}.")
            sid = same.id if same else None
        if sid is None:
            saved.save_notice(aid, final, draft.get("file"))
            return "내 계정에 저장했습니다(처음 화면 '저장한 내역')."
        saved.update_notice(aid, sid, final)
        return "내 계정에 저장했습니다. 같은 이름의 공고가 있어 그 내용을 바꿨습니다."
    kept = [n for n in st.session_state.get("session_notices", []) if n.notice_id != final.notice_id]
    st.session_state["session_notices"] = kept + [final]
    return "게스트는 저장되지 않습니다: 이 창을 닫거나 로그아웃하면 사라집니다."


def _lines(text: str) -> list[str]:
    return [x.strip() for x in text.splitlines() if x.strip()]


def editor(draft: dict) -> None:
    n: NoticeConditions = draft["notice"]
    st.markdown(
        f"**{n.program_name or n.notice_id}** :orange-badge[미검수]"
        + (" :orange-badge[전년도 참고용]" if n.is_prev_year(date.today()) else "")
    )
    state, msg = n.period_status(date.today())
    if state == "OPEN":
        st.success(msg)
    else:
        st.warning(("접수 기간을 확인하지 못했습니다. " if state == "UNKNOWN" else "지금은 사업 기간이 아닙니다. ") + msg)
    if draft.get("sources"):
        st.markdown("**합친 글(인터넷 주소)**  \n" + "  \n".join(f"[출처 {i}] {kind} · [{title}]({url})" for i, title, url, kind in draft["sources"]))
    elif n.source_url:
        st.markdown(f"**인터넷 주소** [{n.source_url}]({n.source_url})")
    if draft.get("region"):
        st.caption(draft["region"])
    if draft["classify"].get("repair"):
        st.caption("이 문서에는 보수·보강 지원도 함께 있어 안전점검 부분의 조건만 추출했습니다.")
    for i in draft["issues"]:
        st.warning(i)

    opts = _sigungu_options()
    ev = n.evidence

    @contextmanager
    def quote(*fields: str):
        """원문이 있으면 칸을 색으로 두르고, 모서리 아이콘에 올리면 인용을 보여 준다."""
        bits = [ev[f] for f in fields if f in ev and ev[f]]
        if not bits:
            yield
            return
        body = "<br>".join(html.escape(str(b)) for b in bits)  # p를 넣으면 아이콘 칸 밖으로 빠져 세로로 깨진다
        slug = "-".join(f.replace(".", "-") for f in fields)
        with st.container(key=f"ev-{slug}"):
            st.markdown(
                '<div class="ev-pop"><span class="ev-sum" tabindex="0" role="button" aria-label="원문">'
                '<svg class="ev-ico" viewBox="0 0 16 16" aria-hidden="true">'
                '<path fill="currentColor" d="M3.1 11.4c0-2.5 1.4-4.6 3.8-5.8l.7 1.1c-1.4.8-2.1 1.9-2.2 3.1h2v3.4H3.1v-1.8zm6.2 0c0-2.5 1.4-4.6 3.8-5.8l.7 1.1c-1.4.8-2.1 1.9-2.2 3.1h2v3.4H9.3v-1.8z"/>'
                "</svg></span>"
                f'<span class="ev-quote">{body}</span></div>',
                unsafe_allow_html=True,
            )
            yield

    with st.form(f"draft-form-{draft.get('saved_id', 'new')}", border=False):  # 카드 안이라 테두리 없음
        nid = st.text_input("공고 ID(파일 이름)", n.notice_id)
        with quote("program_name"):
            program = st.text_input("사업명", n.program_name or "")
        with quote("local_gov"):
            gov = st.text_input("지자체", n.local_gov or "")
        codes = st.multiselect("적용 시군구", list(opts), default=[c for c in n.sigungu_codes if c in opts], format_func=opts.get)
        with quote("application_period"):
            period = st.text_input("접수기간(원문)", n.application_period or "")
        d1, d2 = st.columns(2)
        start = d1.date_input("접수 시작", n.apply_start, format="YYYY-MM-DD")
        end = d2.date_input("접수 종료", n.apply_end, format="YYYY-MM-DD")
        with quote("min_years", "built_before_year"):
            min_years = st.number_input("경과연수(년 이상, 0=없음)", 0, 100, n.min_years or 0)
        f1, f2 = st.columns(2)
        with f1:
            with quote("max_floors"):
                max_floors = st.number_input("층수(0=없음)", 0, 100, n.max_floors or 0)
        fb = wheel_picker.wheel_select(f2, "층수 경계", ["LE", "LT"], index=["LE", "LT"].index(n.floors_bound), format_func=BOUND.get, key=f"draft-fb-{n.notice_id}")
        a1, a2 = st.columns(2)
        with a1:
            with quote("max_area"):
                max_area = st.number_input("연면적 ㎡(0=없음)", 0.0, 100000.0, float(n.max_area or 0))
        ab = wheel_picker.wheel_select(a2, "연면적 경계", ["LE", "LT"], index=["LE", "LT"].index(n.area_bound), format_func=BOUND.get, key=f"draft-ab-{n.notice_id}")
        with quote("use_filter"):
            uses = st.text_input("용도(쉼표로 구분)", ", ".join(n.use_filter))
        with quote("structure_filter"):
            structs = st.text_input("구조(쉼표로 구분)", ", ".join(n.structure_filter))
        c1, c2 = st.columns(2)
        with c1:
            with quote("collective_excluded"):
                coll = wheel_picker.wheel_select(st, "집합건물 제외", list(TRI), index=list(TRI.values()).index(n.collective_excluded), key=f"draft-coll-{n.notice_id}")
        with c2:
            with quote("multi_housing_excluded"):
                multi = wheel_picker.wheel_select(st, "공동주택 제외", list(TRI), index=list(TRI.values()).index(n.multi_housing_excluded), key=f"draft-multi-{n.notice_id}")
        with quote("exclusions"):
            excl = st.text_area("제외대상(한 줄에 하나)", "\n".join(n.exclusions))
        with quote("offmap_conditions"):
            offmap = st.text_area("대장 외 조건 · 현장 확인(한 줄에 하나)", "\n".join(n.offmap_conditions))
        r1, r2 = st.columns(2)
        with r1:
            with quote("contact.reception"):
                reception = st.text_input("접수처", n.contact.reception or "")
        with r2:
            with quote("contact.inquiry"):
                inquiry = st.text_input("문의처", n.contact.inquiry or "")
        with quote("contact.apply_method"):
            method = st.text_input("신청방법", n.contact.apply_method or "")
        with quote("contact.documents"):
            docs = st.text_input("제출서류(쉼표로 구분)", ", ".join(n.contact.documents))
        with st.container(key="review-save"):
            st.caption("값을 원문과 맞춘 뒤 검수를 마칩니다. 읍·면·동은 다음 화면에서 고릅니다.")
            saved = st.form_submit_button("검수 완료로 저장", type="primary", width="stretch", icon=":material/check:")

    if saved:
        split = lambda s: [x.strip() for x in s.split(",") if x.strip()]  # noqa: E731
        try:
            final = n.model_copy(
                update={
                    "notice_id": nid.strip(),
                    "program_name": program or None,
                    "local_gov": gov or None,
                    "sigungu_codes": codes,
                    "application_period": period or None,
                    "apply_start": start,
                    "apply_end": end,
                    "min_years": int(min_years) or None,
                    "max_floors": int(max_floors) or None,
                    "floors_bound": fb,
                    "max_area": float(max_area) or None,
                    "area_bound": ab,
                    "use_filter": split(uses),
                    "structure_filter": split(structs),
                    "collective_excluded": TRI[coll],
                    "multi_housing_excluded": TRI[multi],
                    "exclusions": _lines(excl),
                    "offmap_conditions": _lines(offmap),
                    "contact": Contact(reception=reception or None, inquiry=inquiry or None, apply_method=method or None, documents=split(docs)),
                    "reviewed": True,
                }
            )
            final = NoticeConditions.model_validate(final.model_dump())
            if not final.sigungu_codes:
                st.error("적용 시군구를 하나 이상 고르세요. 그래야 작업 화면 '공고' 목록에 나타납니다.")
                return
            where = _store(final, draft, True)  # 같은 공고 이름이면 그 내용을 바꾼다
        except FileExistsError as e:
            st.error(str(e))
            return
        except ValueError as e:
            st.error(f"저장할 수 없습니다: {e}")
            return
        origin = draft.get("origin")
        if origin == "saved":  # 저장한 내역에서 고친 것: 편집기를 닫고 목록을 새로 그려 바뀐 조건이 바로 보이게
            st.session_state.pop("sv-editing", None)
            st.session_state["sv-flash"] = f"'{final.program_name or final.notice_id}' 조건을 고쳐 저장했습니다."
            st.rerun()
        st.session_state.pop("draft", None)
        st.session_state["reviewed"] = {"notice": final, "origin": origin}  # 처음 화면: 검수 끝 → '후보 건물 찾기' 열림
        cur = region_picker.current().sigungu_cd  # 대상 지역에서 이미 고른 공고 지역·읍·면·동은 그대로 둔다
        msg = "" if cur in final.sigungu_codes else sidebar.apply_region(final.sigungu_codes, final.local_gov or "")
        st.session_state["pending_notice"] = (list(final.sigungu_codes), final.notice_id)  # 작업 화면에서 이 공고로 판정
        (st.success if account.is_member() else st.warning)(
            f"검수 완료로 저장했습니다({final.notice_id} · {date.today().isoformat()}). {where} {msg}")
        st.download_button(
            "저장한 공고 조건 내려받기(JSON)", final.model_dump_json(indent=2).encode("utf-8"),
            file_name=f"{final.notice_id}.json", mime="application/json",
        )
        st.caption("저장한 공고는 첫 화면 아래 '저장된 이전 작업'에서 다시 불러오고 고칠 수 있습니다." if account.is_member()
                   else "게스트가 저장한 공고는 이 창에서만 쓰입니다. 계속 쓰려면 위 JSON을 내려받아 두세요.")
