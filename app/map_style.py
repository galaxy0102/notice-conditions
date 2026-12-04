"""지도 공통 모양: 상태 색·SVG 핀·범례·동 채색. 네이버 지도와 Leaflet 폴백이 같이 쓴다.

핀은 물방울 하나로 통일하고(가로 30 × 세로 40 비율 고정), 색과 가운데 기호(✓ · ! · ○)로 상태를 구분한다(색을 못 구분해도 기호로).
"""

from __future__ import annotations

import html
from dataclasses import dataclass

from core.evaluator import status_labels

# 판정 상태 색은 app/components/tokens.css의 --st-* 와 같은 값(tests/test_theme.py가 맞춰 봄). '조례만'은 주 동작 파랑과 겹치지 않게 회청색
COLORS = {"CANDIDATE": "#2e7d32", "NEEDS_CHECK": "#b45309", "ORDINANCE_ONLY": "#5b6b7f"}
PRIORITY = ("CANDIDATE", "NEEDS_CHECK", "ORDINANCE_ONLY")
SYMBOLS = {"CANDIDATE": "✓", "NEEDS_CHECK": "!", "ORDINANCE_ONLY": "○"}
UNQUERIED = "#b9c0c9"
SHADES = ("#c8e6c9", "#81c784", "#4caf50", "#2e7d32", "#1b5e20")


@dataclass(frozen=True)
class MapEvent:
    """지도에서 이번 실행에 누른 것. 두 지도 엔진이 똑같이 돌려준다."""

    pick: str | None  # 필지 키
    dong: str | None  # 읍면동 경계 코드(8자리)
    auth_failed: bool = False  # 네이버 지도 인증 실패(웹 서비스 URL 미등록 등)


DIM = "#9aa3ad"  # 선택되지 않은 핀


def pin_svg(status: str, size: int = 30, label: str | None = None, *, dim: bool = False) -> str:
    """물방울 핀 SVG(viewBox 0 0 30 40). size는 가로 픽셀, 세로는 4/3배. dim이면 회색으로 흐린다."""
    color, sym = (DIM if dim else COLORS.get(status, "#6b7280")), SYMBOLS.get(status, "?")
    name = html.escape(label or status)
    opacity = ' opacity="0.55"' if dim else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size * 4 // 3}" viewBox="0 0 30 40" '
        f'role="img" aria-label="{name}"{opacity}>'
        f'<path d="M15 1C7.3 1 1 7.2 1 14.8 1 25.5 15 39 15 39s14-13.5 14-24.2C29 7.2 22.7 1 15 1z" '
        f'fill="{color}" stroke="#fff" stroke-width="2"/>'
        f'<text x="15" y="20" text-anchor="middle" font-size="14" font-weight="700" fill="#fff" '
        f'font-family="Apple SD Gothic Neo, Malgun Gothic, system-ui, sans-serif">{sym}</text></svg>'
    )


def legend_html(basis: str) -> str:
    labels = status_labels(basis)
    items = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:4px">{pin_svg(s, 14, labels[s])}{labels[s]}</span>'
        for s in PRIORITY
    )
    dong = f'<span style="display:inline-flex;align-items:center;gap:4px"><span style="width:12px;height:12px;background:{UNQUERIED};' \
           'border-radius:3px;display:inline-block"></span>미조회 동</span>'
    # 좁은 화면에서는 줄을 바꿔 왼쪽 아래 축척과 겹치지 않게
    return (f'<div class="map-legend" style="font-size:12px;line-height:1.4;color:#1e2124;display:flex;flex-wrap:wrap;gap:2px 10px;'
            f'font-family:Apple SD Gothic Neo,Malgun Gothic,system-ui,sans-serif">{items}{dong}</div>')


def dong_fill(candidates: int, max_candidates: int, queried: bool) -> str:
    """조회한 동은 후보 수에 따라 초록 단계, 미조회 동은 회색."""
    if not queried:
        return UNQUERIED
    if candidates <= 0:
        return "#e8f5e9"
    t = min(1.0, candidates / max(1, max_candidates))
    return SHADES[min(len(SHADES) - 1, int(t * (len(SHADES) - 1) + 0.5))]
