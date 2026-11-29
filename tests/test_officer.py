from app.officer import _full_name, parse
from core import regions


def test_parse_fills_name_from_lawd_cd():
    row = parse("jongno-1", "", "11110")
    assert row["officer_id"] == "jongno-1"
    assert row["lawd_cd"] == "11110"
    assert "종로구" in row["jurisdiction_name"]


def test_parse_strips_non_digits():
    row = parse("a", "서울특별시 종로구", "11110 ")
    assert row["lawd_cd"] == "11110"


def test_parse_errors():
    assert "담당자" in parse("", "서울특별시 종로구", "11110")
    assert "5자리" in parse("a", "서울특별시 종로구", "111")
    assert "지자체" in parse("a", "", "00000")


def test_selectbox_mapping_uses_official_sigungu_codes():
    seoul = dict(regions.list_sigungu("서울특별시"))
    assert seoul["11110"] == "종로구"
    assert seoul["11680"] == "강남구"
    gyeonggi = dict(regions.list_sigungu("경기도"))
    assert "41131" in gyeonggi  # 성남시 수정구 (대장 조회는 구 단위)
    assert _full_name("서울특별시", "종로구") == "서울특별시 종로구"
