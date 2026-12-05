"""네이버 지도(JS API v3) 컴포넌트. Streamlit components v2, 빌드 없이 HTML·CSS·JS.

- 브라우저로 가는 키는 Client ID(`NAVER_MAP_KEY_ID`, ncpKeyId)뿐이다. 시크릿은 서버(지오코딩)에서만 쓴다.
  Client ID는 NCP '웹 서비스 URL'에 등록한 주소에서만 동작한다. 등록 전이면 인증 실패 → Leaflet 폴백.
- 줌 16 이상: 화면 안의 필지만 SVG 핀으로(누르면 pick). 16 미만: 법정동별 개수 거품(누르면 그 동으로 줌).
- 경계는 map.data(GeoJSON). 동을 누르면 dong, 마우스를 올리면 강조와 이름.
- 범례는 오른쪽 아래, 네이버 축척·로고·저작권은 왼쪽 아래.
"""

from __future__ import annotations

import hashlib
import json
import os

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from app.map_style import PRIORITY, MapEvent, legend_html, pin_svg
from core import boundaries
from core.evaluator import status_labels

CSS = """
.nm-wrap{position:relative;height:var(--h,620px);border-radius:var(--r,14px);overflow:hidden;border:1px solid var(--line,#d6dae0);background:var(--bg,#f4f5f7)}
.nm-map{width:100%;height:100%}
.nm-legend{position:absolute;right:10px;bottom:10px;max-width:calc(100% - 150px);z-index:100;background:#fff;color:var(--ink,#1e2124);padding:8px 12px;border-radius:var(--r-sm,10px);border:1px solid var(--line,#d6dae0);box-shadow:0 8px 24px -12px rgba(30,33,36,.22)}
.nm-tip{position:absolute;left:10px;top:10px;z-index:100;background:#fff;color:var(--ink,#1e2124);padding:5px 10px;border-radius:var(--r-sm,10px);font-size:13px;border:1px solid var(--line,#d6dae0);box-shadow:0 8px 24px -12px rgba(30,33,36,.22);pointer-events:none}
.nm-msg{position:absolute;inset:0;z-index:101;display:grid;place-items:center;background:var(--bg,#f4f5f7);color:var(--ink-2,#58616a);font-size:15px;padding:16px;text-align:center}
.nm-tip[hidden],.nm-msg[hidden]{display:none}
.nm-addr{padding:6px 10px;font:13px/1.4 var(--font,system-ui),sans-serif;color:var(--ink,#1e2124);white-space:nowrap}
.nm-bubble{display:grid;place-items:center;border-radius:50%;background:rgba(46,125,50,.88);color:#fff;font:700 13px/1 var(--font,system-ui),sans-serif;
  border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);cursor:pointer;transform:translate(-50%,-50%)}
"""

HTML = (
    '<div class="nm-wrap"><div class="nm-map" role="region" aria-label="후보 건물 지도"></div>'
    '<div class="nm-tip" hidden></div><div class="nm-legend"></div><div class="nm-msg" hidden></div></div>'
)

JS = r"""
const SRC = 'https://oapi.map.naver.com/openapi/v3/maps.js?ncpKeyId=';
const PIN_ZOOM = 16;
const AUTH_MSG = '네이버 지도 인증에 실패했습니다(NCP 웹 서비스 URL 등록 확인). 기본 지도로 바꿉니다.';

function loadNaver(key) {
  if (window.naver && window.naver.maps && window.naver.maps.Map) return Promise.resolve();
  if (!window.__ncaNaverLoading) {
    // 키 ID는 맞는데 웹 서비스 URL이 등록되지 않았을 때 네이버가 부른다
    window.navermap_authFailure = () => {
      window.__ncaNaverAuthFailed = true;
      document.querySelectorAll('.nm-wrap').forEach(r => msg(r, AUTH_MSG));  // 빈 회색 지도로 두지 않는다
      if (window.__ncaNaverSet) window.__ncaNaverSet('auth_failed', true);
    };
    window.__ncaNaverLoading = new Promise((ok, bad) => {
      const s = document.createElement('script');
      s.id = 'nca-naver-maps'; s.async = true; s.src = SRC + encodeURIComponent(key);
      s.onload = ok; s.onerror = bad;
      document.head.appendChild(s);
    });
  }
  return window.__ncaNaverLoading;
}

function msg(root, text) { const m = root.querySelector('.nm-msg'); m.textContent = text; m.hidden = !text; }

function style(root, f) {
  const code = f.getProperty('emd_cd');
  if (!code) return {fillOpacity: 0, strokeColor: '#1e2124', strokeWeight: 2, clickable: false};
  const s = (root._data.emd_style || {})[code] || {};
  return {fillColor: s.fill || '#b9c0c9', fillOpacity: 0.45, strokeColor: '#58616a', strokeWeight: 1, clickable: true};
}

function clearMarkers(root) { for (const m of root._markers.values()) m.setMap(null); root._markers.clear(); }
function clearBubbles(root) { root._bubbles.forEach(b => b.setMap(null)); root._bubbles = []; }

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
}
function openAddr(root, map, latlng, p) {
  const N = naver.maps;
  if (!p.address) return;
  if (!root._info) root._info = new N.InfoWindow({
    borderWidth: 0, backgroundColor: '#fff', anchorSkew: true, disableAutoPan: true, pixelOffset: new N.Point(0, -4),
  });
  root._info.setContent('<div class="nm-addr">' + esc(p.address) + '</div>');
  root._info.open(map, latlng);
}

function layer(root) {
  const N = naver.maps, map = root._map, d = root._data;
  if (map.getZoom() >= PIN_ZOOM) {
    clearBubbles(root);
    const view = map.getBounds(), want = new Set();
    for (const p of d.parcels) {
      const ll = new N.LatLng(p.lat, p.lng);
      if (!view.hasLatLng(ll)) continue;
      want.add(p.key);
      if (root._markers.has(p.key)) continue;
      const w = p.dim ? 30 : (p.picked ? d.big : 30), h = Math.round(w * 4 / 3);  // 고른 핀만 색·크기, 나머지는 회색
      const m = new N.Marker({position: ll, map, title: p.address, zIndex: p.dim ? 1 : ((p.picked ? 100 : 10) - (d.order[p.status] || 0)),
        icon: {content: (p.dim ? d.svgs_dim : (p.picked ? d.svgs_big : d.svgs))[p.status], size: new N.Size(w, h), anchor: new N.Point(w / 2, h)}});
      N.Event.addListener(m, 'click', () => { root._set('pick', p.key); openAddr(root, map, ll, p); });
      root._markers.set(p.key, m);
    }
    for (const [k, m] of root._markers) if (!want.has(k)) { m.setMap(null); root._markers.delete(k); }
    if (root._pendingAddr && root._markers.has(root._pendingAddr)) {
      const p = d.parcels.find(x => x.key === root._pendingAddr);
      if (p) openAddr(root, map, root._markers.get(root._pendingAddr).getPosition(), p);
      root._pendingAddr = null;
    }
  } else {
    clearMarkers(root);
    if (root._bubbles.length) return;
    for (const b of d.dongs) {
      const px = Math.round(26 + Math.min(22, Math.log2(b.count + 1) * 4));
      const el = `<div class="nm-bubble" role="button" aria-label="${b.name || b.emd_cd} ${b.count}필지" style="width:${px}px;height:${px}px">${b.count}</div>`;
      const m = new N.Marker({position: new N.LatLng(b.lat, b.lng), map, icon: {content: el, anchor: new N.Point(0, 0)}});
      N.Event.addListener(m, 'click', () => { map.setCenter(new N.LatLng(b.lat, b.lng)); map.setZoom(PIN_ZOOM); });
      root._bubbles.push(m);
    }
  }
}

function draw(root) {
  const N = naver.maps, d = root._data;
  let map = root._map;
  if (!map) {
    map = root._map = new N.Map(root.querySelector('.nm-map'), {
      zoomControl: true, zoomControlOptions: {position: N.Position.TOP_RIGHT},
      scaleControl: true, scaleControlOptions: {position: N.Position.BOTTOM_LEFT},
      logoControlOptions: {position: N.Position.BOTTOM_LEFT}, mapDataControlOptions: {position: N.Position.BOTTOM_LEFT},
    });
    root._markers = new Map(); root._bubbles = [];
    const tip = root.querySelector('.nm-tip');
    map.data.addListener('click', e => { const c = e.feature.getProperty('emd_cd'); if (c) root._set('dong', c); });
    map.data.addListener('mouseover', e => {
      const c = e.feature.getProperty('emd_cd'); if (!c) return;
      map.data.overrideStyle(e.feature, {strokeWeight: 3, strokeColor: '#1d56bc'});
      tip.textContent = ((root._data.emd_style || {})[c] || {}).tip || e.feature.getProperty('full_nm') || c; tip.hidden = false;
    });
    map.data.addListener('mouseout', () => { map.data.revertStyle(); tip.hidden = true; });
    N.Event.addListener(map, 'idle', () => layer(root));
  }
  if (root._geoId !== d.map_id) {  // 다른 시·군·구: 경계를 갈아 끼운다
    root._geoId = d.map_id;
    map.data.getAllFeature().slice().forEach(f => map.data.removeFeature(f));  // Data.forEach는 콜백이 참을 돌려주면 멈춘다
    for (const fc of [d.sigungu, d.emd]) if (fc && fc.features && fc.features.length) map.data.addGeoJson(fc);
  }
  map.data.setStyle(f => style(root, f));
  if (root._pSig !== d.parcels_sig) { root._pSig = d.parcels_sig; clearMarkers(root); clearBubbles(root); }
  const pin = d.focus && (d.parcels || []).find(x => x.key === d.focus);
  const focusTok = pin ? d.focus + '@' + (d.zoom_seq || 0) : '';
  if (pin && root._focusTok !== focusTok) {
    root._focusTok = focusTok;
    root._bbox = JSON.stringify(d.bbox);  // 넓은 구역 맞추기가 핀 확대를 덮지 않게
    map.setCenter(new N.LatLng(pin.lat, pin.lng));
    map.setZoom(18);
    root._pendingAddr = d.focus;
  } else {
    const bs = JSON.stringify(d.bbox);
    if (d.bbox && root._bbox !== bs) {
      root._bbox = bs;
      map.fitBounds(new N.LatLngBounds(new N.LatLng(d.bbox[0][0], d.bbox[0][1]), new N.LatLng(d.bbox[1][0], d.bbox[1][1])), {margin: 32});
    }
  }
  root._focus = d.focus || null;
  layer(root);
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector('.nm-wrap');
  root._set = setTriggerValue;
  root._data = data;
  window.__ncaNaverSet = setTriggerValue;
  root.style.setProperty('--h', data.height + 'px');
  root.querySelector('.nm-legend').innerHTML = data.legend;
  if (window.__ncaNaverAuthFailed) { msg(root, AUTH_MSG); setTriggerValue('auth_failed', true); return; }
  loadNaver(data.key).then(() => { msg(root, ''); draw(root); })
    .catch(() => { msg(root, '네이버 지도를 불러오지 못했습니다. 기본 지도로 바꿉니다.'); setTriggerValue('auth_failed', true); });
}
"""

BIG = 42  # 체크한 건물 핀 가로(px)
_component = st.components.v2.component("naver_map", html=HTML, css=CSS, js=JS, isolate_styles=False)


def key_id() -> str:
    load_dotenv()
    return (os.environ.get("NAVER_MAP_KEY_ID") or "").strip()


def available() -> bool:
    """Client ID가 있고 이번 세션에 인증 실패가 없었다."""
    return bool(key_id()) and not st.session_state.get("naver_auth_failed")


def parcel_items(mapped: pd.DataFrame, sgg: str, basis: str, picks: set | None = None, highlight: set[str] | None = None) -> list[dict]:
    """좌표가 있는 건물 표 → 필지별 핀(가장 우선인 상태로). picks에 든 필지는 크게, highlight 밖은 회색(dim)."""
    labels = status_labels(basis)
    active = {str(k) for k in highlight} if highlight else set()
    out = []
    for key, g in mapped.groupby("parcel_key", sort=False):
        best = min(g["status"], key=PRIORITY.index)
        first = g.iloc[0]
        dim = bool(active) and str(key) not in active
        out.append({
            "key": str(key), "lat": float(first["lat"]), "lng": float(first["lng"]), "status": best,
            "label": f"{first['platPlc']} · {labels[best]}" + (f" 외 {len(g) - 1}동" if len(g) > 1 else ""),
            "address": "" if pd.isna(first.get("platPlc")) else str(first.get("platPlc") or ""),
            "emd_cd": boundaries.emd_code(sgg, str(first["bjdongCd"])),
            "picked": (not dim) and bool(picks) and "mgmBldrgstPk" in g and bool(set(g["mgmBldrgstPk"].astype(str)) & picks),
            "dim": dim,
        })
    return out


def dong_bubbles(items: list[dict], names: dict[str, str] | None = None) -> list[dict]:
    """낮은 줌에서 보일 법정동별 개수 거품(필지 좌표의 평균 위치)."""
    acc: dict[str, list] = {}
    for p in items:
        a = acc.setdefault(p["emd_cd"], [0.0, 0.0, 0])
        a[0] += p["lat"]; a[1] += p["lng"]; a[2] += 1
    return [{"emd_cd": c, "lat": la / n, "lng": ln / n, "count": n, "name": (names or {}).get(c, "")} for c, (la, ln, n) in acc.items()]


def render(*, key: str, sigungu: dict, emd: dict, emd_style: dict[str, dict], parcels: list[dict], dongs: list[dict],
           focus: str | None, bbox: list | None, basis: str, map_id: str, height: int = 620, zoom_seq: int = 0) -> MapEvent:
    labels = status_labels(basis)
    sig = hashlib.sha1(json.dumps([(p["key"], p["status"], p.get("picked", False), p.get("dim", False)) for p in parcels]).encode()).hexdigest()[:12]
    res = _component(
        key="naver-map",
        data={
            "key": key, "sigungu": sigungu, "emd": emd, "emd_style": emd_style, "parcels": parcels, "parcels_sig": sig,
            "dongs": dongs, "focus": focus, "zoom_seq": zoom_seq, "bbox": bbox, "map_id": map_id, "height": height,
            "svgs": {s: pin_svg(s, 30, labels[s]) for s in PRIORITY}, "order": {s: i for i, s in enumerate(PRIORITY)},
            "svgs_big": {s: pin_svg(s, BIG, labels[s]) for s in PRIORITY}, "big": BIG,  # 대조표에서 체크한 건물
            "svgs_dim": {s: pin_svg(s, 30, labels[s], dim=True) for s in PRIORITY},
            "legend": legend_html(basis),
        },
        on_pick_change=lambda: None, on_dong_change=lambda: None, on_auth_failed_change=lambda: None,
    )
    ev = MapEvent(pick=getattr(res, "pick", None), dong=getattr(res, "dong", None), auth_failed=bool(getattr(res, "auth_failed", False)))
    if ev.auth_failed:
        st.session_state["naver_auth_failed"] = True
    return ev
