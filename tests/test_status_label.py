"""판정 근거에 따른 상태 이름: 공고 기준이면 '1차 후보', 조례·법정 기준이면 '소규모 노후 건축물'."""

import pandas as pd

from core import evaluator as ev
from core.export import ExportSummary, result_table, to_csv_bytes
from tests.test_app_smoke import fakes, metric, open_work, run_query  # noqa: F401


def test_status_label_by_basis():
    assert ev.status_label("CANDIDATE", "notice") == "1차 후보"
    assert ev.status_label("CANDIDATE", "ordinance") == "소규모 노후 건축물"
    assert ev.status_label("NEEDS_CHECK", "ordinance") == "확인필요"
    assert ev.basis_for(None) == "ordinance"


def _rows():
    return pd.DataFrame([{"mgmBldrgstPk": "1", "platPlc": "가상동 1", "useAprDay": "19800101", "grndFlrCnt": 2,
                          "totArea": 100.0, "mainPurpsCdNm": "단독주택", "strctCdNm": "벽돌구조", "regstrGbCdNm": "일반"}])


def test_evaluate_labels_rows_by_basis():
    df = ev.evaluate(_rows(), None, None, pd.Timestamp("2026-12-01").date())
    assert set(df.loc[df["status"] == "CANDIDATE", "status_label"]) <= {"소규모 노후 건축물"}


def test_exports_follow_basis():
    df = ev.evaluate(_rows(), None, None, pd.Timestamp("2026-12-01").date())
    assert "1차 후보" not in to_csv_bytes(df).decode("utf-8-sig")
    assert "1차 후보" not in " ".join(result_table(df)["상태"].astype(str))
    s = ExportSummary(region="가상", eval_date=pd.Timestamp("2026-12-01").date(), notice=None, ordinance=None)
    from core.export import _summary_rows

    assert not any(k == "1차 후보" for k, _ in _summary_rows(s, df))


def test_ordinance_run_never_says_first_candidate(fakes):
    at = run_query(open_work())  # 종로구, 공고 없음 → 조례 기준
    assert metric(at, "소규모 노후 건축물") == "2"
    assert all(m.label != "조례만 충족" for m in at.metric)  # 조례만으로 찾으면 그 숫자는 빼 둔다
    texts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [x.label for x in at.metric]
    assert not any("1차 후보" in t for t in texts)
    at.button(key="step-3").click().run()
    texts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    assert not any("1차 후보" in t for t in texts)
    assert all("1차 후보" not in str(o) for ms in at.multiselect for o in ms.options)
