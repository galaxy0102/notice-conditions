import io
from datetime import date

import pandas as pd

from core import letters, targets as T

DAY = date(2026, 7, 1)


def df() -> pd.DataFrame:
    base = {"newPlatPlc": "", "bldNm": "", "useAprDay": "19800101", "age_years": 46, "strctCdNm": "벽돌구조",
            "mainPurpsCdNm": "단독주택", "grndFlrCnt": 2, "totArea": 100.0, "regstrGbCdNm": "일반",
            "bjdongCd": "10100", "check_reasons": []}
    return pd.DataFrame([
        dict(base, mgmBldrgstPk="1", platPlc="가동 2", status="CANDIDATE"),
        dict(base, mgmBldrgstPk="2", platPlc="가동 1", status="CANDIDATE", totArea=500.0, regstrGbCdNm="집합"),
        dict(base, mgmBldrgstPk="3", platPlc="나동 1", status="NEEDS_CHECK", check_reasons=["AREA_MISSING"], totArea=None,
             bjdongCd="10200"),
        dict(base, mgmBldrgstPk="4", platPlc="나동 2", status="NOT_ELIGIBLE"),
    ])


def pks(f):
    return T.apply(df(), f)["mgmBldrgstPk"].tolist()


def test_default_is_candidates_sorted_by_address():
    assert pks(T.Filters()) == ["2", "1"]


def test_not_eligible_never_included():
    assert "4" not in pks(T.Filters(statuses=["CANDIDATE", "NEEDS_CHECK", "NOT_ELIGIBLE"]))


def test_column_rules():
    R, both = T.Rule, ["CANDIDATE", "NEEDS_CHECK"]
    assert pks(T.Filters(rules=[R("연면적(㎡)", high=200)])) == ["1"]
    assert pks(T.Filters(rules=[R("연면적(㎡)", low=200)])) == ["2"]
    assert pks(T.Filters(rules=[R("대장 구분(일반·집합)", values=["집합"], exclude=True)])) == ["1"]
    assert pks(T.Filters(statuses=both, rules=[R("읍·면·동", values=["10200"])])) == ["3"]
    assert pks(T.Filters(statuses=both, rules=[R("확인필요 사유", values=["AREA_MISSING"])])) == ["3"]
    assert pks(T.Filters(rules=[R("지번주소", text="가동 2, 없는곳")])) == ["1"]
    assert pks(T.Filters(rules=[R("지번주소", text="가동 2", exclude=True)])) == ["2"]
    assert pks(T.Filters(statuses=both, rules=[R("연면적(㎡)", high=200, exclude=True)])) == ["2", "3"]
    assert pks(T.Filters(rules=[R("주용도")])) == ["2", "1"]  # 빈 조건은 거르지 않는다
    assert pks(T.Filters(pins={"2"})) == ["2"]
    assert pks(T.Filters(pins=set())) == []


def test_counts():
    assert T.counts(df(), "읍·면·동") == {"10100": 3, "10200": 1}


def test_edited_template_checks():
    ok = letters.editable(letters.BUILTIN["sms"])
    assert "담당자 검토" not in ok and letters.check_edited(ok) == ([], [])
    errors, notes = letters.check_edited("{판정안내} 3층 건물")
    assert errors == [] and notes
    assert letters.check_edited("{이름}님 {판정안내}")[0]
    assert letters.check_edited("  ")[0]


def test_request_goes_into_prompt():
    from core.llm import prompts

    assert "세 문장" in prompts.template_prompt("sms", {}, "세 문장")
    assert "추가 요청" not in prompts.template_prompt("sms", {})


def test_csv_per_method():
    rows = T.apply(df(), T.Filters())
    for method, tone, column in ((T.SMS, "sms", "휴대전화번호"), (T.EMAIL, "official", "이메일주소")):
        raw = T.send_csv(rows, letters.make_template(None, tone), None, DAY, method)
        out = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
        assert len(out) == 2 and column in out.columns and out[column].isna().all()
        assert not out["본문"].str.contains("발송 전 담당자 검토").any()
        assert not out["본문"].str.contains("{", regex=False).any()
        assert ("제목" in out.columns) == (method == T.EMAIL)


def test_csv_formula_cells_escaped():
    assert T._cell("=1+1") == "'=1+1" and T._cell("[안내]") == "[안내]"
