"""지도 공통 모양(app/map_style.py): 비율이 고정된 SVG 상태 핀, 범례, 동 채색."""

import re

from app import map_style as ms


def test_pin_svg_has_fixed_viewbox_label_and_symbol():
    for status, symbol in (("CANDIDATE", "✓"), ("NEEDS_CHECK", "!"), ("ORDINANCE_ONLY", "○")):
        svg = ms.pin_svg(status)
        assert 'viewBox="0 0 30 40"' in svg and 'role="img"' in svg and "aria-label=" in svg
        assert symbol in svg and ms.COLORS[status] in svg
        w, h = map(int, re.search(r'width="(\d+)" height="(\d+)"', svg).groups())
        assert h * 30 == w * 40  # 가로·세로 비율 고정(찌그러지지 않게)


def test_dim_pin_is_grey():
    svg = ms.pin_svg("CANDIDATE", dim=True)
    assert ms.DIM in svg and ms.COLORS["CANDIDATE"] not in svg and 'opacity="0.55"' in svg


def test_pin_svg_size_keeps_ratio():
    w, h = map(int, re.search(r'width="(\d+)" height="(\d+)"', ms.pin_svg("CANDIDATE", 24)).groups())
    assert (w, h) == (24, 32)


def test_legend_uses_basis_names():
    assert "소규모 노후 건축물" in ms.legend_html("ordinance") and "1차 후보" not in ms.legend_html("ordinance")
    assert "1차 후보" in ms.legend_html("notice") and "미조회 동" in ms.legend_html("notice")


def test_dong_fill():
    assert ms.dong_fill(0, 10, queried=False) == ms.UNQUERIED
    assert ms.dong_fill(10, 10, queried=True) != ms.dong_fill(1, 10, queried=True)


def test_map_event_defaults():
    e = ms.MapEvent(pick="p1", dong=None)
    assert (e.pick, e.dong, e.auth_failed) == ("p1", None, False)
