# 작업 인계 (2026-12-04 · Claude Code → Cursor)

이 문서만 읽고 바로 이어서 작업할 수 있게 정리했다. 프로젝트 공통 규칙은 `.cursor/rules/project.mdc`, 디자인 기준은 `DESIGN.md`, 제품 맥락은 `PRODUCT.md`에 있다.

## 1. 지금 상태

| 위치 | 커밋 | 비고 |
|---|---|---|
| 로컬 `final-merged1` | 최신(이 문서 커밋) | 아래 "최근 작업" 마지막 항목(`be8cdd0`) 위에 이 인계 문서 커밋 하나 |
| `origin/final-merged1` (팀 리포 galaxy0102/notice-conditions) | `b48f51d` | `be8cdd0`과 인계 문서 커밋이 아직 안 올라감 |
| `app/main` (개인 리포 59smf7nv2z-ops/notice-conditions-app) | `b48f51d` | 푸시하면 notice-conditions.streamlit.app이 다시 배포된다 |

- 테스트: 단위 560 통과·1 건너뜀, E2E 40 통과·1 건너뜀(be8cdd0 기준).
- 커밋 안 하는 파일: `.graphifyignore`, `data/notices/*.json`(사용자 로컬 공고). `.env`는 절대 커밋하지 않는다.

## 2. 지켜야 할 것

- **푸시는 사용자가 그때그때 말할 때만.** 팀 리포(`origin`)와 개인 리포(`app`) 모두 같다.
  - `app`의 `main`에 푸시하면 Streamlit Cloud가 다시 배포되고, 그 서버의 계정·저장 내역이 사라진다. 사용자는 이것을 알고 2026-12-04에 한 번 반영했다.
- API 키는 `.env`에만 있다. 키 값을 출력하거나 로그·커밋에 넣지 않는다. 새 키나 가입이 필요하면 먼저 사용자에게 묻는다.
- `DATABASE_URL`은 출력하지 않는다. E2E는 반드시 `env -u DATABASE_URL`로 돌린다.
- `core/`(판정·추출 규칙)는 되도록 건드리지 않는다. 상태 이름(실무: 1차 후보·확인필요·조례만충족·비해당, 일반인: 해당 가능·확인 필요·조례 기준만 해당·해당 없음)은 Excel·보고서에도 들어가므로 바꾸지 않는다.
- 위젯 key는 테스트가 누르므로 바꾸지 않는다(`home-start`, `step-*`, `card-*-edit`, `sv-*`, `work-dongs-*` 등).
- 사용자가 화면을 직접 본다. 브라우저 확인은 짧게 하고 넘긴다.
- 작업 방식: 테스트 먼저(실패 확인) → 구현 → 단위·E2E 전체.

## 3. 실행·검증

```bash
# 앱 (Python 3.14 가상환경)
.venv/bin/python -m streamlit run app/main.py --server.port 8501
#  .claude/launch.json의 설정은 --server.fileWatcherType none이라 코드 바꾼 뒤 다시 켜야 반영된다

# 단위 테스트(이 테스트 하나는 .env에 실제 NAVER 키가 있으면 실패: 알려진 문제라 뺀다)
.venv/bin/python -m pytest -q --deselect tests/test_stage7.py::test_hunt_without_keys_falls_back

# E2E(실제 브라우저, 약 3분)
env -u DATABASE_URL .venv/bin/python -m pytest -m e2e tests/e2e -q -p no:cacheprovider
```

- 가끔 흔들리는 테스트: `tests/test_doc_parse.py::test_soffice_conversion_keeps_table`(부하 때), E2E `test_j2_guest_counter`·`test_phase1::test_wheel_picker_and_step_roundtrip`·`test_phase3_fallback`. 따로 돌리면 통과한다.
- AppTest 도우미: `tests/test_app_smoke.py`의 `open_work()`, `open_home()`, `run_query()`, `fakes` 픽스처(대장 API·경계·검색을 가짜로).
- E2E 도우미: `tests/e2e/helpers.py`(`start_guest`, `route`, `pick_region`, `pick_dong`, `settle`, `step`), 서버는 `tests/e2e/conftest._serve`.

## 4. 코드 지도 (화면 → 파일)

- 진입·허브 셸(랜딩·허브·저장 시트·시작 모달·본 작업 헤더): `app/entry_shell.py` + `app/components/entry_hub_shell/`(html·css·js, Streamlit components v2, iframe 아님).
  - `shell.js`의 `pageKorean()`이 문서 언어를 `ko`로 정하고, Streamlit 파일 올리기의 영어 글자를 한글 글자 노드로 바꾼다(낭독기용).
- 공통 모양: `app/components/tokens.css`(색·모서리·곡선 토큰, 셸과 공용) → `app/ui.css`(작업 화면) → `app/motion.py`(`inject`, `view`, `step_bar`, `region_heading`).
- 단계 카드 부품: `app/ui.py`의 `card(key, title, state="on"|"done"|"off", summary, on_edit)`, `status_badge`. 컨테이너 key는 `card-{state}-{key}`이고 CSS가 이 모양에 맞춘다.
- 실무(W): `app/main.py`(work 라우팅) · `app/home.py`(W1 공고 업로드·W2 지역 검색 처음 화면) · `app/candidates_view.py`(W3 카드) · `app/sidebar.py`(조회 범위 카드 안: 읍·면·동·공고·판정 설정) · `app/region_picker.py` · `app/tab_region.py`(조회·건수·대조표·`detail_panel`) · `app/map_view.py`·`app/naver_map.py`(지도) · `app/tab_letters.py`(W4 안내문) · `app/report_view.py`(보고서) · `app/saved_view.py`(전체 관리).
- 일반인(G): `app/general/view.py`, `my_building.py`(G1), `support.py`(G2), `result.py`.
- Streamlit 1.67 주의: DOM에 `data-baseweb`가 없다. CSS는 `data-testid`와 `st-key-*` 클래스(`st.container(key=...)`)로 건다.

## 5. 최근 작업 (오래된 것 → 최신)

1. 진입·허브 셸 완성(계획 `docs/superpowers/plans/2026-12-04-entry-hub-shell.md`).
2. G·W 작업 화면을 셸 디자인으로 통일: 토큰·테마, 단계 카드 쌓기, 상태 배지, 문구 전면 정리(계획 `docs/superpowers/plans/2026-12-04-work-screens-canon.md`). Impeccable 마감 리뷰 SHIP, 전체 브랜치 리뷰 Critical·Important 없음.
3. `DESIGN.md` 새로 작성(셸+작업 화면 전체 기준).
4. 접근성 감사(`.impeccable/audit/2026-12-04T06-46-44Z__project.md`, 14/20) 후 P1 3건 수정: 문서 언어 `ko`, 업로더 낭독 이름, '확인 필요'·'해당 없음' 배지 글자 대비(`--st-check-ink`, `--st-no-ink`).
5. (be8cdd0) 조회 범위 카드: '읍·면·동 전체' 체크박스 제거(목록의 Select all로 모두 고르면 '전체'로 본다), 6곳 이상 고르면 "건축물대장을 불러오는 데 시간이 다소 걸립니다" 안내(`region_picker.SLOW_DONGS`), 조건 편집기 삭제.

## 6. 다음 작업: 사용자가 요청한 지도 개편 (아직 시작 안 함)

W3 '후보 건물' 카드의 지도 영역. 지금은 `map_view.render()`가 `st.columns([2, 1])`로 왼쪽 지도, 오른쪽 '선택한 동'·'선택한 건물'(`tab_region.detail_panel(compact=True)`)을 그린다.

요청 내용(사용자 메시지와 스크린샷 기준):

1. **지도를 가로로 꽉 채운다.** 오른쪽 칸을 없애고 지도가 카드 폭 전체를 쓴다.
2. **'선택한 건물' 상세를 대조표 위로 옮긴다.** 핀이나 대조표 행에서 건물을 고르면, 지금 오른쪽에 나오는 내용(항목표, 사유, 현장확인 체크리스트, 조건별 비교, [안내문 대상에 넣기])이 대조표 바로 위에 팝업 또는 펼침(드롭다운) 창으로 열린다.
3. **핀을 누르면 핀 옆에는 주소만 표시한다.** 상세는 2번 창에서 본다. 네이버 지도는 `naver_map.py`의 JS(마커 click 리스너, 100행 근처)에서 InfoWindow나 라벨로 붙이면 된다. Leaflet 대체 지도(`map_view.render_leaflet`)도 같게 맞춘다.
4. **좌표를 불러오면 조회한 읍·면·동이 지도 가운데 크게 보이도록 줌을 맞춘다.** 지금은 `map_zoom_to`가 있을 때만 그 동 경계로, 아니면 시·군·구 경계(`_bbox(sig)`)로 맞춘다. [지도에 건물 표시] 뒤에는 조회한 동들의 경계(또는 좌표가 있는 핀들) 범위로 `fitBounds`한다.
5. **확인 필요:** 스크린샷에서 단계 막대 오른쪽 '보고서 만들기' 링크(`main.py`의 `report_link`, key `open-report`)에 X 표시가 있었다. 지울지 사용자에게 먼저 확인한다(지우면 보고서 화면으로 가는 길이 없어진다).

건드릴 테스트: `tests/e2e/test_journey.py::test_j5_candidates_and_map`(지도 클릭 → "선택한 건물" 제목·"선택한 법정동"), `tests/test_candidates_view.py`·`tests/test_naver_map.py`·`tests/test_map_fallback.py` 등 지도·상세 관련 테스트. 대조표 행 선택은 `tab_region.result_list`의 data_editor '지도' 칸과 `map_picks`/`map_pick` 세션 키를 쓴다.

## 7. 남은 작은 일

접근성 감사 P2·P3(`.impeccable/audit/…__project.md`):
- 작업 화면 제목이 모두 h3: 화면 제목 h2, 카드 제목 h3로 나누기.
- 입력칸 테두리 대비 1.83:1 → 3:1(`ui.css`의 `--line-strong` 입력 테두리).
- 모바일 [바꾸기](40×30px)·단계 버튼(높이 34–36px)을 44px로.
- DESIGN.md 글자 단계 밖 크기 12곳(셸 17·24·14·12·22px, ui.css 24·22·14px).
- 하드코딩 색 `#a51f25`, `#cddcf4`를 토큰으로. 셸 저장 시트의 `max-height` 움직임.

최종 리뷰에서 미뤄 둔 것:
- G2에서 「지역」 카드를 연 채 G1로 갔다가 "이 지역 지원 사업 찾기"로 돌아오면 결과 대신 열린 카드가 보인다(`general/support.py`, 자동 검색 때 `REGION_EDIT`·`PICK_EDIT`를 지우면 된다).
- W3·W1의 [바꾸기]는 다시 조회·추출하지 않으면 접을 수 없다. W1에서 파랑 버튼이 둘 보일 수 있다.
- W4에서 문자·이메일을 둘 다 고르면 내려받기 버튼이 둘 다 파랑.
- 같은 저장 목록이 '저장한 내역'과 '저장된 이전 작업' 두 이름으로 불린다.
- 접힌 카드 요약이 잘려도 전체를 볼 방법이 없다(`title` 없음).
- W1 접힌 카드 두 장이 같은 공고 이름을 반복한다.
