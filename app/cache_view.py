"""로그인 관할의 building_cache 내역 화면."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from core.building_cache import list_by_lawd


def render(lawd_cd: str, *, label: str = "", key_prefix: str = "cache") -> None:
    rows = list_by_lawd(lawd_cd)
    title = f"캐시된 건물 {len(rows)}건"
    if label:
        title += f" · {label}"
    with st.expander(title, expanded=bool(rows)):
        if not rows:
            st.caption("이 관할에서 아직 단건 조회한 건물이 없습니다. 건물 조회를 하면 여기에 쌓입니다.")
            return
        st.caption("같은 주소를 다시 조회하면 API 없이 이 목록에서 바로 가져옵니다.")
        table = pd.DataFrame(
            [
                {
                    "주소": r.address,
                    "경과연수": "" if r.building_age is None else str(r.building_age),
                    "층수": "" if r.total_floors is None else str(r.total_floors),
                    "연면적(㎡)": "" if r.total_area is None else str(r.total_area),
                    "주용도": r.main_purpose or "",
                    "구조": r.structure or "",
                    "저장시각": r.created_at,
                }
                for r in rows
            ]
        )
        st.dataframe(table, hide_index=True, width="stretch", key=f"{key_prefix}-table")
