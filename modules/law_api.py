"""REALTY FLOW 국가법령정보센터 Open API 연동 독립 모듈 (`LAW_API_OC`).

- st.secrets.get("LAW_API_OC") 기반 법령·판례 검색 및 본문 조문 조회 (JSON + XML 이중 파싱)
- 부동산·요양시설 7대 필수 법령 원클릭 퀵 버튼
- 항목 클릭 시 @st.dialog("법령 조문 전체 보기", width="large")로 전체 조문/판례 원문 및 조문 내 키워드 검색 제공
- OC 미등록·네트워크 오류·해외 IP 차단 시에도 앱이 멈추지 않고 친절한 안내와 공식 사이트 바로가기를 표시한다.
"""

from __future__ import annotations

import os
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent.parent
SECRETS_TOML_PATH = BASE_DIR / ".streamlit" / "secrets.toml"
LAW_API_TIMEOUT = 12
LAW_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RealtyFlow/1.0)",
    "Accept": "application/json, application/xml;q=0.9, */*;q=0.8",
}

ESSENTIAL_LAWS: list[tuple[str, str]] = [
    ("📘 민법", "민법"),
    ("🏢 공인중개사법", "공인중개사법"),
    ("🏠 주택임대차보호법", "주택임대차보호법"),
    ("🏪 상가건물 임대차보호법", "상가건물 임대차보호법"),
    ("🌾 농지법", "농지법"),
    ("🏥 노인복지법", "노인복지법"),
    ("🩺 노인장기요양보험법", "노인장기요양보험법"),
]


def get_law_api_oc(secrets_obj: Any = None) -> str:
    """st.secrets -> .streamlit/secrets.toml -> 환경변수 순으로 LAW_API_OC를 안전하게 조회한다."""
    if secrets_obj is not None:
        try:
            val = secrets_obj.get("LAW_API_OC", "")
            if val and str(val).strip():
                return str(val).strip()
        except Exception:
            pass
    if SECRETS_TOML_PATH.exists():
        try:
            with SECRETS_TOML_PATH.open("rb") as f:
                parsed = tomllib.load(f)
            val = parsed.get("LAW_API_OC", "")
            if val and str(val).strip():
                return str(val).strip()
        except Exception:
            pass
    return os.environ.get("LAW_API_OC", "").strip()


def _sanitize_law_error(text: Any) -> str:
    s = str(text or "")
    return re.sub(r"(?i)(OC)=([^&\s'\"<>]+)", r"\1=***", s)


def _request_law_drf(endpoint: str, params: dict[str, Any]) -> requests.Response:
    """국가법령정보센터 DRF 요청 (https 우선 -> 연결 오류 시 http 자동 재시도)."""
    last_exc: Exception | None = None
    for scheme in ("https", "http"):
        url = f"{scheme}://www.law.go.kr/DRF/{endpoint}"
        try:
            resp = requests.get(url, params=params, headers=LAW_HEADERS, timeout=LAW_API_TIMEOUT)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("국가법령정보센터 요청 실패")


def _clean_html_tags(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, list):
        return "\n".join(_clean_html_tags(x) for x in raw if x is not None).strip()
    if isinstance(raw, dict):
        return "\n".join(_clean_html_tags(v) for v in raw.values() if v is not None).strip()
    s = str(raw)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", "", s)
    return s.strip()


def search_law_or_prec(query: str, target: str, oc: str, display: int = 25) -> dict[str, Any]:
    """국가법령정보센터 법령(target='law') 또는 판례(target='prec') 목록을 검색한다."""
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "검색할 법령명 또는 판례 키워드를 입력해 주세요.", "items": []}
    if not oc:
        return {
            "ok": False,
            "error": "LAW_API_OC가 설정되지 않았습니다. Streamlit Secrets에 국가법령정보센터 OC(이메일 아이디)를 등록해 주세요.",
            "items": [],
        }

    t = "prec" if target == "prec" else "law"
    params = {
        "OC": oc,
        "target": t,
        "type": "JSON",
        "query": q,
        "display": str(display),
        "page": "1",
    }

    try:
        resp = _request_law_drf("lawSearch.do", params)
        body = (resp.text or "").strip()
        if not body:
            return {"ok": False, "error": "국가법령정보센터에서 빈 응답이 반환되었습니다.", "items": []}

        items: list[dict[str, str]] = []

        # 1) JSON 파싱 시도
        if body.startswith("{"):
            data = resp.json()
            root_key = "LawSearch" if t == "law" else "PrecSearch"
            search_obj = data.get(root_key) or {}
            raw_list = search_obj.get("law" if t == "law" else "prec") or []
            if isinstance(raw_list, dict):
                raw_list = [raw_list]
            for row in raw_list:
                if not isinstance(row, dict):
                    continue
                if t == "law":
                    items.append(
                        {
                            "id": str(row.get("법령일련번호") or row.get("법령ID") or "").strip(),
                            "law_id": str(row.get("법령ID") or "").strip(),
                            "title": str(row.get("법령명한글") or row.get("법령명") or "").strip(),
                            "category": str(row.get("법령구분명") or "").strip(),
                            "ministry": str(row.get("소관부처명") or "").strip(),
                            "effective_date": str(row.get("시행일자") or "").strip(),
                            "promulgate_no": str(row.get("공포번호") or "").strip(),
                            "link": str(row.get("법령상세링크") or "").strip(),
                            "target": "law",
                        }
                    )
                else:
                    items.append(
                        {
                            "id": str(row.get("판례일련번호") or "").strip(),
                            "title": str(row.get("사건명") or "").strip(),
                            "case_no": str(row.get("사건번호") or "").strip(),
                            "court": str(row.get("법원명") or "").strip(),
                            "decision_date": str(row.get("선고일자") or "").strip(),
                            "case_type": str(row.get("사건종류명") or "").strip(),
                            "link": str(row.get("판례상세링크") or "").strip(),
                            "target": "prec",
                        }
                    )
        # 2) XML 폴백 파싱
        elif body.startswith("<"):
            root = ET.fromstring(body)
            err_txt = root.findtext(".//errMsg") or root.findtext(".//msg")
            if err_txt:
                return {"ok": False, "error": f"국가법령정보센터 응답 오류: {err_txt}", "items": []}
            tag_name = "law" if t == "law" else "prec"
            for el in root.findall(f".//{tag_name}"):
                if t == "law":
                    items.append(
                        {
                            "id": (el.findtext("법령일련번호") or el.findtext("법령ID") or "").strip(),
                            "law_id": (el.findtext("법령ID") or "").strip(),
                            "title": (el.findtext("법령명한글") or el.findtext("법령명") or "").strip(),
                            "category": (el.findtext("법령구분명") or "").strip(),
                            "ministry": (el.findtext("소관부처명") or "").strip(),
                            "effective_date": (el.findtext("시행일자") or "").strip(),
                            "promulgate_no": (el.findtext("공포번호") or "").strip(),
                            "link": (el.findtext("법령상세링크") or "").strip(),
                            "target": "law",
                        }
                    )
                else:
                    items.append(
                        {
                            "id": (el.findtext("판례일련번호") or "").strip(),
                            "title": (el.findtext("사건명") or "").strip(),
                            "case_no": (el.findtext("사건번호") or "").strip(),
                            "court": (el.findtext("법원명") or "").strip(),
                            "decision_date": (el.findtext("선고일자") or "").strip(),
                            "case_type": (el.findtext("사건종류명") or "").strip(),
                            "link": (el.findtext("판례상세링크") or "").strip(),
                            "target": "prec",
                        }
                    )
        else:
            return {
                "ok": False,
                "error": "국가법령정보센터 API 인증(OC) 또는 응답 형식을 확인해 주세요.",
                "items": [],
            }

        # 법령 검색 시 검색어와 정확히 일치하는 현행 법률을 최상단 정렬
        if t == "law" and items:
            items.sort(key=lambda x: (x["title"] != q, q not in x["title"], len(x["title"])))

        return {"ok": True, "error": "", "items": items, "target": t, "query": q}
    except Exception as exc:
        return {
            "ok": False,
            "error": f"국가법령정보센터 검색 중 오류가 발생했습니다: {type(exc).__name__}: {_sanitize_law_error(exc)}",
            "items": [],
        }


def _flatten_hang_list(hang_obj: Any) -> list[str]:
    out: list[str] = []
    if not hang_obj:
        return out
    items = hang_obj if isinstance(hang_obj, list) else [hang_obj]
    for h in items:
        if isinstance(h, dict):
            h_txt = _clean_html_tags(h.get("항내용", ""))
            if h_txt:
                out.append(h_txt)
            ho_obj = h.get("호")
            if ho_obj:
                ho_list = ho_obj if isinstance(ho_obj, list) else [ho_obj]
                for ho in ho_list:
                    if isinstance(ho, dict):
                        ho_txt = _clean_html_tags(ho.get("호내용", ""))
                        if ho_txt:
                            out.append("  " + ho_txt)
                    elif str(ho).strip():
                        out.append("  " + _clean_html_tags(ho))
        elif str(h).strip():
            out.append(_clean_html_tags(h))
    return out


def fetch_law_or_prec_detail(item: dict[str, Any], oc: str) -> dict[str, Any]:
    """선택한 법령(MST) 또는 판례(ID)의 전체 조문/본문을 조회한다."""
    if not oc:
        return {"ok": False, "error": "LAW_API_OC가 설정되지 않았습니다."}
    target = "prec" if item.get("target") == "prec" else "law"
    rec_id = str(item.get("id") or "").strip()
    if not rec_id:
        return {"ok": False, "error": "조회할 일련번호(MST/ID)가 없습니다."}

    params: dict[str, str] = {"OC": oc, "target": target, "type": "JSON"}
    if target == "law":
        params["MST"] = rec_id
    else:
        params["ID"] = rec_id

    try:
        resp = _request_law_drf("lawService.do", params)
        body = (resp.text or "").strip()
        if not body:
            return {"ok": False, "error": "법령 본문 응답이 비어 있습니다."}

        if target == "law":
            articles: list[dict[str, str]] = []
            meta_info: dict[str, str] = {
                "title": item.get("title", ""),
                "effective_date": item.get("effective_date", ""),
                "ministry": item.get("ministry", ""),
            }
            if body.startswith("{"):
                data = resp.json()
                law_root = data.get("법령") or data
                basic = law_root.get("기본정보") or {}
                if isinstance(basic, dict):
                    meta_info["title"] = str(basic.get("법령명_한글") or meta_info["title"]).strip()
                    meta_info["effective_date"] = str(basic.get("시행일자") or meta_info["effective_date"]).strip()
                    ministry_obj = basic.get("소관부처")
                    if isinstance(ministry_obj, dict):
                        meta_info["ministry"] = str(ministry_obj.get("content") or meta_info["ministry"]).strip()
                    elif ministry_obj:
                        meta_info["ministry"] = str(ministry_obj).strip()

                jomun_wrap = (law_root.get("조문") or {}).get("조문단위") or []
                if isinstance(jomun_wrap, dict):
                    jomun_wrap = [jomun_wrap]
                for unit in jomun_wrap:
                    if not isinstance(unit, dict):
                        continue
                    j_no = str(unit.get("조문번호") or "").strip()
                    j_branch = str(unit.get("조문가지번호") or "").strip()
                    j_title = _clean_html_tags(unit.get("조문제목", ""))
                    j_content = _clean_html_tags(unit.get("조문내용", ""))
                    hang_lines = _flatten_hang_list(unit.get("항"))
                    body_lines = [ln for ln in ([j_content] + hang_lines) if ln]
                    header = f"제{j_no}조" + (f"의{j_branch}" if j_branch else "")
                    if j_title:
                        header += f" ({j_title})"
                    if body_lines:
                        articles.append({"header": header, "body": "\n".join(body_lines)})
            elif body.startswith("<"):
                root = ET.fromstring(body)
                for unit in root.findall(".//조문단위"):
                    j_no = (unit.findtext("조문번호") or "").strip()
                    j_title = _clean_html_tags(unit.findtext("조문제목") or "")
                    j_content = _clean_html_tags(unit.findtext("조문내용") or "")
                    extra = [_clean_html_tags(h.text) for h in unit.findall(".//항내용") if h.text]
                    header = f"제{j_no}조" + (f" ({j_title})" if j_title else "")
                    body_lines = [ln for ln in ([j_content] + extra) if ln]
                    if body_lines:
                        articles.append({"header": header, "body": "\n".join(body_lines)})

            return {"ok": True, "target": "law", "meta": meta_info, "articles": articles}

        # 판례 상세 파싱
        prec_detail: dict[str, str] = {
            "사건명": item.get("title", ""),
            "사건번호": item.get("case_no", ""),
            "법원명": item.get("court", ""),
            "선고일자": item.get("decision_date", ""),
            "판시사항": "",
            "판결요지": "",
            "참조조문": "",
            "판례내용": "",
        }
        if body.startswith("{"):
            data = resp.json()
            p_obj = data.get("PrecService") or data
            for k in list(prec_detail.keys()):
                if p_obj.get(k):
                    prec_detail[k] = _clean_html_tags(p_obj.get(k))
        elif body.startswith("<"):
            root = ET.fromstring(body)
            for k in list(prec_detail.keys()):
                txt = root.findtext(f".//{k}")
                if txt:
                    prec_detail[k] = _clean_html_tags(txt)
        return {"ok": True, "target": "prec", "detail": prec_detail}
    except Exception as exc:
        return {
            "ok": False,
            "error": f"법령/판례 상세 조회 중 오류가 발생했습니다: {type(exc).__name__}: {_sanitize_law_error(exc)}",
        }


@st.dialog("법령 조문 전체 보기", width="large")
def _open_law_detail_dialog(item: dict[str, Any], oc: str) -> None:
    """선택한 법령 전체 조문 또는 판례 원문을 대형 팝업으로 표시한다."""
    title = item.get("title") or "법령·판례 상세"
    web_link = item.get("link") or ""
    official_url = (
        f"https://www.law.go.kr{web_link}"
        if web_link.startswith("/")
        else (web_link if web_link.startswith("http") else f"https://www.law.go.kr/법령/{quote(title)}")
    )
    st.link_button("🌐 국가법령정보센터 원문 열기", official_url, use_container_width=True)

    with st.spinner("⚖️ 국가법령정보센터에서 조문/원문을 불러오는 중..."):
        res = fetch_law_or_prec_detail(item, oc)

    if not res.get("ok"):
        st.warning(f"⚠️ {res.get('error', '상세 내용을 불러오지 못했습니다.')}")
        return

    if res.get("target") == "law":
        meta = res.get("meta") or {}
        articles: list[dict[str, str]] = res.get("articles") or []
        st.markdown(
            f"### {meta.get('title') or title}\n"
            f"소관부처: **{meta.get('ministry') or '-'}** · 시행일자: **{meta.get('effective_date') or '-'}** · 총 **{len(articles)}개 조문**"
        )
        kw = st.text_input(
            "🔎 조문 내 키워드 빠른 찾기",
            key=f"law_dlg_kw_{item.get('id')}",
            placeholder="예: 손해배상, 계약해제, 권리금, 보증금, 장기요양",
        ).strip()

        shown = [a for a in articles if not kw or kw in a["header"] or kw in a["body"]]
        if not shown:
            st.info(f"'{kw}' 키워드가 포함된 조문이 없습니다.")
            return

        st.caption(f"표시 중: {len(shown)}개 조문 (상위 120개까지 화면 출력, 키워드로 바로 좁힐 수 있습니다)")
        for art in shown[:120]:
            st.markdown(
                f"""
                <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-left:3.5px solid #1E3A5F;
                            border-radius:6px;padding:10px 12px;margin-bottom:8px;">
                  <div style="font-weight:700;color:#0F172A;margin-bottom:4px;">{art['header']}</div>
                  <div style="white-space:pre-wrap;font-size:0.88rem;line-height:1.58;color:#1E293B;">{art['body']}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    else:
        det = res.get("detail") or {}
        st.markdown(
            f"### {det.get('사건명') or title}\n"
            f"**{det.get('법원명') or '-'}** · 사건번호: `{det.get('사건번호') or '-'}` · 선고일자: **{det.get('선고일자') or '-'}**"
        )
        for sec_lbl in ("판시사항", "판결요지", "참조조문", "판례내용"):
            content = det.get(sec_lbl, "").strip()
            if content:
                st.markdown(f"#### {sec_lbl}")
                st.markdown(
                    f"<div style='background:#F8FAFC;border:1px solid #E2E8F0;border-radius:6px;padding:10px 12px;"
                    f"white-space:pre-wrap;font-size:0.88rem;line-height:1.6;'>{content}</div>",
                    unsafe_allow_html=True,
                )


def render_law_lookup_view() -> None:
    """메인 뷰: ⚖️ 법령·판례 조회 (필수 7대 법령 퀵 버튼 + 검색 + 대형 모달)."""
    st.markdown("### ⚖️ 법령 · 판례 조회 (국가법령정보센터 연동)")
    st.caption("부동산·노인장기요양시설 계약 실무 필수 법령 조문과 대법원 판례를 실시간으로 검색·열람합니다.")

    oc = get_law_api_oc(st.secrets)
    if not oc:
        st.info(
            "🔑 **국가법령정보센터 API 키(`LAW_API_OC`) 미설정 안내:** "
            "Streamlit Secrets(`.streamlit/secrets.toml` 또는 Cloud Settings → Secrets)에 "
            "`LAW_API_OC = \"가입이메일아이디\"`를 등록하시면 법령·판례 원문을 앱 안에서 바로 조회할 수 있습니다."
        )
        st.link_button("🌐 국가법령정보센터 바로가기 (https://www.law.go.kr/)", "https://www.law.go.kr/", use_container_width=True)

    # 7대 필수 법령 원클릭 퀵 버튼 (PC 4열+3열 / 모바일 자동 반응형)
    st.markdown("**📌 부동산 · 요양시설 필수 법령 바로 검색**")
    quick_clicked_query = ""
    row1_cols = st.columns(4)
    for idx in range(4):
        lbl, q_val = ESSENTIAL_LAWS[idx]
        with row1_cols[idx]:
            if st.button(lbl, key=f"law_quick_{idx}", use_container_width=True):
                quick_clicked_query = q_val
    row2_cols = st.columns(4)
    for idx in range(4, 7):
        lbl, q_val = ESSENTIAL_LAWS[idx]
        with row2_cols[idx - 4]:
            if st.button(lbl, key=f"law_quick_{idx}", use_container_width=True):
                quick_clicked_query = q_val
    with row2_cols[3]:
        st.link_button("🌐 법령센터 열기", "https://www.law.go.kr/", use_container_width=True)

    st.markdown("---")
    s1, s2, s3 = st.columns([1.0, 2.6, 0.9])
    with s1:
        target = st.radio(
            "조회 대상",
            options=["law", "prec"],
            format_func=lambda k: "📜 법령" if k == "law" else "⚖️ 판례",
            horizontal=True,
            key="law_search_target",
            label_visibility="collapsed",
        )
    with s2:
        query_input = st.text_input(
            "법령명 또는 판례 키워드",
            key="law_search_query",
            placeholder="예: 공인중개사법, 권리금 손해배상, 노인장기요양보험법",
            label_visibility="collapsed",
        )
    with s3:
        search_clicked = st.button("🔍 검색", key="law_btn_search", type="primary", use_container_width=True)

    if quick_clicked_query:
        if not oc:
            st.warning("`LAW_API_OC`를 Secrets에 등록하시면 클릭 즉시 조문을 불러옵니다.")
        else:
            with st.spinner(f"📜 '{quick_clicked_query}' 법령을 조회하는 중..."):
                st.session_state["rf_law_search_result"] = search_law_or_prec(quick_clicked_query, "law", oc)
                st.session_state["rf_law_last_opened_id"] = ""
    elif search_clicked:
        with st.spinner("🔍 국가법령정보센터에서 검색하는 중..."):
            st.session_state["rf_law_search_result"] = search_law_or_prec(query_input, target, oc)
            st.session_state["rf_law_last_opened_id"] = ""

    res: dict[str, Any] | None = st.session_state.get("rf_law_search_result")
    if not isinstance(res, dict):
        return
    if not res.get("ok"):
        st.warning(f"⚠️ {res.get('error', '검색 결과가 없습니다.')}")
        return

    items: list[dict[str, str]] = res.get("items") or []
    if not items:
        st.info(f"'{res.get('query', '')}'에 대한 검색 결과가 없습니다.")
        return

    st.success(f"✅ '{res.get('query', '')}' 검색 결과 **{len(items)}건** — 원하는 행을 클릭하면 전체 조문/원문이 팝업으로 열립니다.")

    if res.get("target") == "law":
        df_rows = [
            {
                "법령명": it.get("title", ""),
                "구분": it.get("category", ""),
                "소관부처": it.get("ministry", ""),
                "시행일자": it.get("effective_date", ""),
                "공포번호": it.get("promulgate_no", ""),
            }
            for it in items
        ]
    else:
        df_rows = [
            {
                "사건명": it.get("title", ""),
                "사건번호": it.get("case_no", ""),
                "법원": it.get("court", ""),
                "선고일자": it.get("decision_date", ""),
                "사건종류": it.get("case_type", ""),
            }
            for it in items
        ]

    event = st.dataframe(
        df_rows,
        key="law_results_df",
        on_select="rerun",
        selection_mode="single-row",
        use_container_width=True,
        hide_index=True,
    )

    sel_rows = []
    try:
        sel_rows = list(event.selection.rows)  # type: ignore[attr-defined]
    except Exception:
        if isinstance(event, dict):
            sel_rows = list((event.get("selection") or {}).get("rows") or [])

    if sel_rows and 0 <= sel_rows[0] < len(items):
        chosen = items[sel_rows[0]]
        chosen_id = f"{chosen.get('target')}:{chosen.get('id')}"
        c1, c2 = st.columns([2.5, 1.5])
        with c1:
            st.caption(f"선택된 항목: **{chosen.get('title', '')}**")
        with c2:
            reopen = st.button("📖 선택한 조문/원문 다시 열기", key="law_btn_reopen", type="primary", use_container_width=True)
        if reopen or chosen_id != st.session_state.get("rf_law_last_opened_id", ""):
            st.session_state["rf_law_last_opened_id"] = chosen_id
            _open_law_detail_dialog(chosen, oc)
    else:
        st.session_state["rf_law_last_opened_id"] = ""
