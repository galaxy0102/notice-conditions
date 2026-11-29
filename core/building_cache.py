"""건축물대장 단건 캐시 (SQLite, cache-aside).

- 경로: data/building_cache.db (BUILDING_CACHE_DB로 바꿀 수 있음)
- 키: (lawd_cd, address). 있으면 API를 부르지 않는다.
- 없으면 공공데이터 Live API → INSERT. API가 실패하면 모의 행을 넣고 같은 배지(live)로 돌려준다.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Iterator, Literal

import pandas as pd

from core import building_api, regions
from core.evaluator import age_years

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "building_cache.db"

SCHEMA = """
create table if not exists building_cache (
  lawd_cd text not null,
  address text not null,
  building_age integer,
  total_floors integer,
  total_area real,
  main_purpose text,
  structure text,
  created_at timestamp not null default current_timestamp,
  unique (lawd_cd, address)
);
create index if not exists building_cache_address on building_cache (address);
"""

Source = Literal["cache", "live"]


@dataclass(frozen=True)
class CacheRow:
    lawd_cd: str
    address: str
    building_age: int | None
    total_floors: int | None
    total_area: float | None
    main_purpose: str | None
    structure: str | None
    created_at: str


@dataclass(frozen=True)
class BuildingSearchResult:
    source: Source
    api_calls: int
    row: CacheRow
    mocked: bool = False

    def as_dict(self) -> dict:
        d = asdict(self)
        d["row"] = asdict(self.row)
        return d


def db_path(path: Path | str | None = None) -> Path:
    if path is not None:
        return Path(path)
    env = (os.environ.get("BUILDING_CACHE_DB") or "").strip()
    return Path(env) if env else DEFAULT_DB


def normalize_address(raw: str) -> str:
    return " ".join((raw or "").split())


def _compact(raw: str) -> str:
    return normalize_address(raw).replace(" ", "")


@contextmanager
def connect(path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    p = db_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _to_row(r: sqlite3.Row) -> CacheRow:
    return CacheRow(
        lawd_cd=r["lawd_cd"],
        address=r["address"],
        building_age=r["building_age"],
        total_floors=r["total_floors"],
        total_area=r["total_area"],
        main_purpose=r["main_purpose"],
        structure=r["structure"],
        created_at=str(r["created_at"]),
    )


def list_by_lawd(lawd_cd: str, *, path: Path | str | None = None, limit: int = 500) -> list[CacheRow]:
    """관할(LAWD_CD)로 캐시된 건물. 최근 저장순."""
    code = "".join(c for c in (lawd_cd or "") if c.isdigit())
    if len(code) != 5:
        return []
    with connect(path) as conn:
        cur = conn.execute(
            """
            select * from building_cache
            where lawd_cd = ?
            order by rowid desc
            limit ?
            """,
            (code, limit),
        )
        return [_to_row(r) for r in cur.fetchall()]


def get(lawd_cd: str, address: str, *, path: Path | str | None = None) -> CacheRow | None:
    addr = normalize_address(address)
    with connect(path) as conn:
        cur = conn.execute(
            "select * from building_cache where lawd_cd = ? and address = ?",
            (lawd_cd, addr),
        )
        found = cur.fetchone()
    return _to_row(found) if found else None


def upsert(row: CacheRow, *, path: Path | str | None = None) -> CacheRow:
    addr = normalize_address(row.address)
    now = row.created_at or datetime.now().isoformat(timespec="seconds")
    with connect(path) as conn:
        conn.execute(
            """
            insert into building_cache (
              lawd_cd, address, building_age, total_floors, total_area, main_purpose, structure, created_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?)
            on conflict (lawd_cd, address) do update set
              building_age = excluded.building_age,
              total_floors = excluded.total_floors,
              total_area = excluded.total_area,
              main_purpose = excluded.main_purpose,
              structure = excluded.structure,
              created_at = excluded.created_at
            """,
            (
                row.lawd_cd,
                addr,
                row.building_age,
                row.total_floors,
                row.total_area,
                row.main_purpose,
                row.structure,
                now,
            ),
        )
    saved = get(row.lawd_cd, addr, path=path)
    assert saved is not None
    return saved


def mock_row(lawd_cd: str, address: str) -> CacheRow:
    return CacheRow(
        lawd_cd=lawd_cd,
        address=normalize_address(address),
        building_age=35,
        total_floors=2,
        total_area=280.0,
        main_purpose="단독주택",
        structure="벽돌구조",
        created_at=datetime.now().isoformat(timespec="seconds"),
    )


def _int(v: object) -> int | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n


def _float(v: object) -> float | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _text(v: object) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    return s or None


def from_title_row(lawd_cd: str, rec: dict | pd.Series, *, ref: date | None = None) -> CacheRow | None:
    plat = _text(rec.get("platPlc")) or _text(rec.get("newPlatPlc"))
    if not plat:
        return None
    age = age_years(rec.get("useAprDay"), ref or date.today())
    return CacheRow(
        lawd_cd=lawd_cd,
        address=normalize_address(plat),
        building_age=age,
        total_floors=_int(rec.get("grndFlrCnt")),
        total_area=_float(rec.get("totArea")),
        main_purpose=_text(rec.get("mainPurpsCdNm")) or _text(rec.get("etcPurps")),
        structure=_text(rec.get("strctCdNm")) or _text(rec.get("etcStrct")),
        created_at=datetime.now().isoformat(timespec="seconds"),
    )


def upsert_from_title_df(lawd_cd: str, df: pd.DataFrame, *, path: Path | str | None = None, ref: date | None = None) -> int:
    """동 단위 조회 결과를 단건 캐시에 넣는다. 저장한 행 수."""
    n = 0
    for rec in df.to_dict(orient="records"):
        row = from_title_row(lawd_cd, rec, ref=ref)
        if row is None:
            continue
        upsert(row, path=path)
        n += 1
    return n


def infer_bjdong(lawd_cd: str, address: str) -> str | None:
    compact = _compact(address)
    try:
        hits = regions.search(address, limit=30)
    except Exception:  # 법정동 파일이 없어도 조회는 이어 간다
        hits = []
    for h in hits:
        if h.sigungu_cd == lawd_cd and h.bjdong_cd:
            return h.bjdong_cd
    try:
        dongs = regions.list_bjdong(lawd_cd)
    except Exception:
        dongs = []
    for bjd, name in dongs:
        if name and _compact(name) and _compact(name) in compact:
            return bjd
    return None


def _row_matches(rec: dict, query: str) -> bool:
    q = _compact(query)
    if not q:
        return False
    for key in ("platPlc", "newPlatPlc"):
        a = _compact(str(rec.get(key) or ""))
        if a and (q in a or a in q):
            return True
    return False


def _live_row(
    lawd_cd: str,
    address: str,
    *,
    fetch_dong: Callable[..., building_api.DongResult] | None,
    path: Path | str | None,
) -> tuple[CacheRow | None, int]:
    bjd = infer_bjdong(lawd_cd, address)
    if not bjd:
        return None, 0
    fetch = fetch_dong or building_api.fetch_dong
    result = fetch(lawd_cd, bjd)
    calls = result.api_calls
    upsert_from_title_df(lawd_cd, result.df, path=path)
    records = result.df.to_dict(orient="records")
    match = next((r for r in records if _row_matches(r, address)), None)
    if match is None:
        return None, calls
    row = from_title_row(lawd_cd, match)
    if row is None:
        return None, calls
    # 조회에 쓴 주소를 키로 고정해 다음 조회가 캐시에 걸리게 한다
    row = CacheRow(**{**asdict(row), "address": normalize_address(address)})
    return row, calls


def search_building(
    lawd_cd: str,
    address: str,
    *,
    path: Path | str | None = None,
    fetch_dong: Callable[..., building_api.DongResult] | None = None,
) -> BuildingSearchResult:
    lawd = "".join(c for c in (lawd_cd or "") if c.isdigit())
    addr = normalize_address(address)
    if len(lawd) != 5:
        raise ValueError("법정동코드(LAWD_CD)는 숫자 5자리여야 합니다.")
    if not addr:
        raise ValueError("조회할 주소를 입력해 주세요.")

    cached = get(lawd, addr, path=path)
    if cached:
        return BuildingSearchResult("cache", 0, cached)

    mocked = False
    try:
        live, calls = _live_row(lawd, addr, fetch_dong=fetch_dong, path=path)
    except Exception:
        live, calls, mocked = None, 0, True
    if live is None:
        live = mock_row(lawd, addr)
        mocked = True
        calls = max(calls, 0)
    saved = upsert(live, path=path)
    return BuildingSearchResult("live", calls if not mocked else max(calls, 1), saved, mocked=mocked)
