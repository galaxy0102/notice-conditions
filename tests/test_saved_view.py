"""저장된 작업(app/saved_view.py): 계정 저장 공고·건물 목록·틀을 지역별로 모아 보이고, 불러오기·편집·삭제."""

from core import building_api
from core.conditions import BusinessType, NoticeConditions
from core.store import accounts, saved, terms
from tests.test_app_smoke import fake_items, fakes, member, open_home, open_letter, run_query  # noqa: F401

ALL = {k: t.version for k, t in terms.TERMS.items()}


def notice(nid: str, sgg: str, years: int = 30) -> NoticeConditions:
    return NoticeConditions(notice_id=nid, program_name=f"{nid} 안전점검", sigungu_codes=[sgg],
                            business_type=BusinessType.APPLY_INSPECTION, min_years=years, reviewed=True)


def home_as(acc: dict):
    at = open_home(None)
    at.session_state["account"] = acc
    at.session_state["shared.mode"] = "saved"  # 위쪽 전환의 '저장된 작업'
    at.run()
    assert not at.exception
    return at


def test_member_sees_saved_first_grouped_by_region(fakes, member):
    saved.save_notice(member["account_id"], notice("jongno", "11110"))
    saved.save_notice(member["account_id"], notice("daegu", "27140"))
    at = home_as(member)
    titles = [e.label for e in at.expander]
    assert any(t.startswith("서울특별시 › 종로구") for t in titles) and any(t.startswith("대구광역시 › 동구") for t in titles)
    assert any("저장한 내역" in m.value for m in at.markdown)
    assert not any(b.key and b.key.startswith("step-") for b in at.button)  # 실무 화면과 따로(위쪽 전환으로 오간다)


def test_load_saved_notice_goes_to_buildings(fakes, member):
    sid = saved.save_notice(member["account_id"], notice("jongno", "11110"))
    at = home_as(member)
    at.button(key=f"sv-load-{sid}").click().run()
    assert not at.exception and at.session_state["stage"] == "work" and at.session_state["shared.mode"] == "work"
    assert at.session_state["notice-11110-False"] == "jongno" and at.session_state["region"]["dongs"] == []


def test_edit_and_delete_saved_notice(fakes, member):
    aid = member["account_id"]
    sid = saved.save_notice(aid, notice("jongno", "11110"), ("공고.pdf", b"%PDF"))
    at = home_as(member)
    at.button(key=f"sv-edit-{sid}").click().run()
    box = next(x for x in at.number_input if x.label.startswith("경과연수"))
    box.set_value(40)
    next(b for b in at.button if b.label == "검수 완료로 저장").click().run()
    assert not at.exception and saved.list_notices(aid)[0].notice.min_years == 40
    at.button(key=f"sv-del-{sid}").click().run()
    assert not at.exception and saved.list_notices(aid) == [] and saved.notice_file(aid, sid) is None


def test_upload_save_goes_to_account_db(fakes, member):
    at = open_home("upload")
    at.session_state["account"] = member
    at.session_state["shared.mode"] = "work"  # 허브를 건너뛰고 실무용
    at.session_state["draft"] = {"origin": "upload", "notice": notice("up", "11110").model_copy(update={"reviewed": False}),
                                 "issues": [], "classify": {"repair": False}, "provider": "mock:mock", "usage": "", "region": "",
                                 "file": ("공고문.hwpx", b"PK")}
    at.run()
    next(b for b in at.button if b.label == "검수 완료로 저장").click().run()
    (row,) = saved.list_notices(member["account_id"])
    assert row.notice.notice_id == "up" and row.file_name == "공고문.hwpx" and any("내 계정에 저장" in s.value for s in at.success)


def test_guest_save_is_session_only(fakes):
    guest = {"account_id": None, "login_id": None, "guest": True}
    at = open_home("upload")
    at.session_state["account"] = guest
    at.session_state["shared.mode"] = "work"  # 허브를 건너뛰고 실무용
    at.session_state["draft"] = {"origin": "upload", "notice": notice("g", "11110"), "issues": [], "classify": {"repair": False},
                                 "provider": "mock:mock", "usage": "", "region": ""}
    at.run()
    next(b for b in at.button if b.label == "검수 완료로 저장").click().run()
    assert any("게스트는 저장되지 않습니다" in w.value for w in at.warning)
    assert [n.notice_id for n in at.session_state["session_notices"]] == ["g"]
    from core.store import db

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM saved_works").fetchone()[0] == 0


def test_other_account_rows_are_not_shown(fakes, member):
    sid = saved.save_notice(member["account_id"], notice("mine", "11110"))
    other = accounts.create_account("other1", "pw123456", ALL)
    at = home_as({"account_id": other.id, "login_id": "other1", "guest": False})
    assert all(b.key != f"sv-del-{sid}" for b in at.button) and not any("저장한 내역 ·" in m.value for m in at.markdown)


def test_load_building_list_restores_selection(fakes, member):
    df, _ = building_api.to_dataframe(fake_items("10100"))
    pk = df["mgmBldrgstPk"].iloc[0]
    lid = saved.save_building_list(member["account_id"], "11110", "청운동 1건", "ordinance", None, ["10100"], [pk])
    at = home_as(member)
    at.button(key=f"sv-lload-{lid}").click().run()
    assert at.session_state["stage"] == "work" and at.session_state["region"]["dongs"] == ["10100"]
    run_query(at)
    at.button(key="step-3").click().run()
    open_letter(at, 1)
    assert any("선택 **1**건" in m.value for m in at.markdown) and any("청운동 1건" in c.value for c in at.caption)

