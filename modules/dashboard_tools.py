"""REALTY FLOW 독립 대시보드 도구 UI 모듈 (PC·스마트폰 반응형).

- 1. 네이버 부동산 지역 매물 확인 (st.link_button 프리셋 추가/삭제)
- 2. 건축물대장 · 토지대장 자동 조회 (브이월드 PNU·토지대장 + 공공데이터포털 건축HUB -> 계약서 적용)
- 3. 등기부등본 확인 (대법원 인터넷등기소 바로가기 + pypdf 기반 PDF 권리관계 자동 요약)
- 기존 app.py의 st.session_state 구조를 수정하지 않고 기존 pending_autofill 브릿지를 통해 안전하게 연동한다.
"""

from __future__ import annotations

import html as html_lib
from typing import Any
from urllib.parse import quote

import streamlit as st

from modules.public_ledger_api import (
    get_secret_key,
    parse_registry_pdf,
    query_public_ledgers,
)

DEFAULT_NAVER_PRESETS: list[dict[str, str]] = [
    {
        "name": "남양주 다산동 아파트",
        "url": "https://fin.land.naver.com/",
    },
]


def _ensure_dashboard_state() -> None:
    if "rf_naver_presets" not in st.session_state:
        st.session_state["rf_naver_presets"] = [dict(item) for item in DEFAULT_NAVER_PRESETS]
    if "rf_ledger_last_result" not in st.session_state:
        st.session_state["rf_ledger_last_result"] = None
    if "rf_registry_pdf_result" not in st.session_state:
        st.session_state["rf_registry_pdf_result"] = None
    if "rf_registry_pdf_sig" not in st.session_state:
        st.session_state["rf_registry_pdf_sig"] = ""


def _apply_fields_to_contract(mapped_fields: dict[str, str], toast_msg: str) -> None:
    """기존 app.py의 _consume_pending_autofill() 안전 브릿지로 계약서 폼에 값을 반영한다."""
    clean = {k: str(v).strip() for k, v in mapped_fields.items() if str(v or "").strip()}
    if not clean:
        st.warning("계약서에 반영할 조회 값이 없습니다.")
        return
    st.session_state["pending_autofill"] = {
        "mapped_fields": clean,
        "contract_type": st.session_state.get("contract_type", "nursing_home_transfer"),
    }
    st.toast(toast_msg)
    st.rerun()


def _render_naver_realestate_section() -> None:
    """1. 네이버 부동산 지역 매물 확인 (바로가기 전용 · 프리셋 추가/삭제)."""
    with st.expander("🔍 네이버 부동산 지역 매물 확인", expanded=False):
        st.caption("PC·스마트폰 모두 팝업 차단 없이 네이버 부동산 새 탭으로 바로 열립니다.")

        presets: list[dict[str, str]] = list(st.session_state.get("rf_naver_presets") or [])
        if not presets:
            st.info("등록된 지역 바로가기가 없습니다. 아래에서 지역명과 URL을 추가해 주세요.")
        else:
            for idx, item in enumerate(presets):
                col_link, col_del = st.columns([4.2, 1.0])
                with col_link:
                    st.link_button(
                        f"🗺️ {item['name']}",
                        item["url"],
                        use_container_width=True,
                    )
                with col_del:
                    if st.button(
                        "🗑️",
                        key=f"rf_del_naver_{idx}",
                        use_container_width=True,
                        help=f"'{item['name']}' 삭제",
                    ):
                        presets.pop(idx)
                        st.session_state["rf_naver_presets"] = presets
                        st.rerun()

        st.markdown("---")
        st.markdown("**➕ 지역 바로가기 추가**")
        new_name = st.text_input(
            "지역명",
            key="rf_naver_add_name",
            placeholder="예: 남양주시 평내동",
        )
        new_url = st.text_input(
            "네이버 부동산 URL (선택 · 비워두면 지역명 검색 링크 자동 생성)",
            key="rf_naver_add_url",
            placeholder="비워두면 https://fin.land.naver.com/search?q=지역명 자동 생성",
        )
        c_add, c_reset = st.columns([2.2, 1.0])
        with c_add:
            if st.button("➕ 바로가기 추가", key="rf_btn_add_naver", use_container_width=True, type="primary"):
                nm = new_name.strip()
                u = new_url.strip()
                if not nm:
                    st.warning("지역명을 입력해 주세요.")
                else:
                    if not u:
                        u = f"https://fin.land.naver.com/search?q={quote(nm)}"
                    if not u.startswith(("http://", "https://")):
                        st.warning("URL을 직접 입력할 때는 `https://` 또는 `http://`로 시작해야 합니다.")
                    else:
                        presets.append({"name": nm, "url": u})
                        st.session_state["rf_naver_presets"] = presets
                        st.toast(f"✅ '{nm}' 바로가기가 추가되었습니다.")
                        st.rerun()
        with c_reset:
            if st.button("🔄 기본값", key="rf_btn_reset_naver", use_container_width=True):
                st.session_state["rf_naver_presets"] = [dict(item) for item in DEFAULT_NAVER_PRESETS]
                st.rerun()


def _render_ledger_kv_html_table(kv_rows: list[dict[str, str]]) -> str:
    """실제 공적 대장 표 느낌의 2열 쌍(항목/내용 × 2) 깔끔한 HTML 테이블을 생성한다."""
    if not kv_rows:
        return ""
    trs: list[str] = []
    for i in range(0, len(kv_rows), 2):
        left = kv_rows[i]
        right = kv_rows[i + 1] if i + 1 < len(kv_rows) else {"항목": "", "내용": ""}
        lk = html_lib.escape(str(left.get("항목", "")))
        lv = html_lib.escape(str(left.get("내용", "")))
        rk = html_lib.escape(str(right.get("항목", "")))
        rv = html_lib.escape(str(right.get("내용", "")))
        trs.append(
            f"<tr>"
            f"<th style='width:18%;background:#F1F5F9;color:#1E293B;font-weight:700;text-align:center;padding:6px 8px;border:1px solid #CBD5E1;'>{lk}</th>"
            f"<td style='width:32%;background:#FFFFFF;color:#0F172A;padding:6px 8px;border:1px solid #CBD5E1;'>{lv}</td>"
            f"<th style='width:18%;background:#F1F5F9;color:#1E293B;font-weight:700;text-align:center;padding:6px 8px;border:1px solid #CBD5E1;'>{rk}</th>"
            f"<td style='width:32%;background:#FFFFFF;color:#0F172A;padding:6px 8px;border:1px solid #CBD5E1;'>{rv}</td>"
            f"</tr>"
        )
    return (
        "<div style='overflow-x:auto;margin:4px 0 12px 0;'>"
        "<table style='width:100%;border-collapse:collapse;font-size:0.84rem;line-height:1.4;border-top:2px solid #1E3A5F;border-bottom:2px solid #1E3A5F;'>"
        + "".join(trs)
        + "</table></div>"
    )


@st.dialog("건축물대장 · 토지대장 전체 상세보기", width="large")
def _open_ledger_detail_dialog(last_res: dict[str, Any]) -> None:
    """건축물대장(표제부·층별개요·전유부·위반건축물) 및 토지대장(기본·특성·이동이력) 전체 모달 팝업."""
    pnu_info = last_res.get("pnu_info") or {}
    land_res = last_res.get("land_res") or {}
    bldg_res = last_res.get("building_res") or {}

    # 상단 공식 원본·지적도 바로가기 버튼 2종 나란히 배치
    link_c1, link_c2 = st.columns(2)
    with link_c1:
        st.link_button(
            "🗺️ 토지이음 (지적도·토지이용계획 원본)",
            "https://www.eum.go.kr/",
            use_container_width=True,
        )
    with link_c2:
        st.link_button(
            "🏛️ 세움터 (공식 건축물대장 원본)",
            "https://www.eais.go.kr/",
            use_container_width=True,
        )

    st.caption(
        f"📍 **조회 필지:** {pnu_info.get('parcel_addr', '')}"
        + (f" ({pnu_info.get('road_addr', '')})" if pnu_info.get("road_addr") else "")
        + f" · **PNU:** `{pnu_info.get('pnu', '')}`"
    )

    tab_bldg, tab_land = st.tabs(["🏢 건축물대장 전체", "🌱 토지대장 전체"])

    # ---------------- 탭 1: 건축물대장 전체 ----------------
    with tab_bldg:
        if not bldg_res.get("ok"):
            st.info(f"ℹ️ {bldg_res.get('error') or '조회된 건축물대장 정보가 없습니다.'}")
        else:
            b_detail = bldg_res.get("detail") or {}
            viol = b_detail.get("violation_status") or (bldg_res.get("title_info") or {}).get("위반건축물여부", "")
            if "위반건축물" in str(viol):
                st.error(f"🚨 **위반건축물 여부:** {viol} — 반드시 세움터 원본에서 위반 내역을 확인하세요!")
            elif viol:
                st.success(f"✅ **위반건축물 여부:** {viol}")

            st.markdown("#### 1) 표제부 전체 세부 항목")
            title_kv = b_detail.get("title_kv_rows") or []
            if title_kv:
                st.markdown(_render_ledger_kv_html_table(title_kv), unsafe_allow_html=True)
            else:
                st.info("표제부 세부 항목이 없습니다.")

            title_all = b_detail.get("title_all_rows") or []
            if len(title_all) > 1:
                st.markdown(f"#### 2) 동별 표제부 목록 (총 {len(title_all)}건)")
                st.dataframe(title_all, use_container_width=True, hide_index=True)

            basis_kv = b_detail.get("basis_kv_rows") or []
            if basis_kv:
                with st.expander("📋 기본개요 추가 항목 (용도지역·구역·대장관리번호 등)", expanded=False):
                    st.markdown(_render_ledger_kv_html_table(basis_kv), unsafe_allow_html=True)

            floor_rows = b_detail.get("floor_rows") or []
            st.markdown(f"#### 3) 층별개요 전체 ({len(floor_rows)}건)")
            if floor_rows:
                st.dataframe(floor_rows, use_container_width=True, hide_index=True)
            else:
                st.caption("조회된 층별개요 데이터가 없습니다.")

            expos_rows = b_detail.get("expos_rows") or []
            st.markdown(f"#### 4) 전유부 · 공용면적 전체 ({len(expos_rows)}건)")
            if expos_rows:
                st.dataframe(expos_rows, use_container_width=True, hide_index=True)
            else:
                st.caption("일반건축물이거나 조회된 전유부 데이터가 없습니다(집합건물은 동·호수 입력 시 정밀 조회됩니다).")

    # ---------------- 탭 2: 토지대장 전체 ----------------
    with tab_land:
        if not land_res.get("ok"):
            st.info(f"ℹ️ {land_res.get('error') or '조회된 토지대장 정보가 없습니다.'}")
        else:
            l_detail = land_res.get("detail") or {}
            st.markdown("#### 1) 토지(임야)대장 기본·소유 전체 항목")
            land_kv = l_detail.get("ledger_kv_rows") or []
            if land_kv:
                st.markdown(_render_ledger_kv_html_table(land_kv), unsafe_allow_html=True)
            else:
                st.info("토지대장 세부 항목이 없습니다.")

            char_kv = l_detail.get("characteristics_kv_rows") or []
            st.markdown("#### 2) 토지특성정보 (용도지역·지형·도로접면·개별공시지가)")
            if char_kv:
                st.markdown(_render_ledger_kv_html_table(char_kv), unsafe_allow_html=True)
            else:
                st.caption("조회된 토지특성정보가 없습니다.")

            move_rows = l_detail.get("move_history_rows") or []
            st.markdown(f"#### 3) 토지이동이력 전체 ({len(move_rows)}건)")
            if move_rows:
                st.dataframe(move_rows, use_container_width=True, hide_index=True)
            else:
                st.caption("조회된 토지이동이력이 없습니다.")


def _render_public_ledger_section() -> None:
    """2. 건축물대장 · 토지대장 자동 조회 (브이월드 PNU·토지대장 + 공공데이터포털 건축HUB)."""
    with st.expander("🏢 건축물대장 · 토지대장 자동 조회", expanded=False):
        vworld_key = get_secret_key("VWORLD_API_KEY", st.secrets)
        data_go_key = get_secret_key("DATA_GO_KR_API_KEY", st.secrets)

        missing_keys: list[str] = []
        if not vworld_key:
            missing_keys.append("`VWORLD_API_KEY` (브이월드 개발키)")
        if not data_go_key:
            missing_keys.append("`DATA_GO_KR_API_KEY` (공공데이터포털 건축HUB Decoding 키)")

        if missing_keys:
            st.info(
                "🔑 **API 키 설정 안내**: Streamlit Secrets(`.streamlit/secrets.toml` 또는 Cloud Settings → Secrets)에 "
                + ", ".join(missing_keys)
                + "를 등록하시면 바로 실시간 조회가 활성화됩니다."
            )

        addr_input = st.text_input(
            "조회 주소 (지번 또는 도로명)",
            key="rf_ledger_addr_input",
            placeholder="예: 경기도 남양주시 다산동 6048",
        )
        u1, u2 = st.columns(2)
        with u1:
            dong_input = st.text_input("동 (선택 · 집합건물)", key="rf_ledger_dong_input", placeholder="예: 101동")
        with u2:
            ho_input = st.text_input("호수 (선택 · 집합건물)", key="rf_ledger_ho_input", placeholder="예: 502호")

        if st.button("🔍 조회하기", key="rf_btn_query_ledger", use_container_width=True, type="primary"):
            if not addr_input.strip():
                st.warning("조회할 주소를 먼저 입력해 주세요.")
            else:
                with st.spinner("🌐 주소→PNU 변환 및 토지·건축물대장을 조회하는 중..."):
                    res = query_public_ledgers(
                        address=addr_input.strip(),
                        vworld_api_key=vworld_key,
                        data_go_kr_api_key=data_go_key,
                        dong=dong_input.strip(),
                        ho=ho_input.strip(),
                    )
                st.session_state["rf_ledger_last_result"] = res

        last_res: dict[str, Any] | None = st.session_state.get("rf_ledger_last_result")
        if isinstance(last_res, dict):
            pnu_info = last_res.get("pnu_info") or {}
            land_res = last_res.get("land_res") or {}
            bldg_res = last_res.get("building_res") or {}

            if not pnu_info.get("ok"):
                st.warning(f"⚠️ {last_res.get('error') or pnu_info.get('error') or '조회 결과가 없습니다.'}")
                q1, q2 = st.columns(2)
                with q1:
                    st.link_button("🗺️ 토지이음 바로가기", "https://www.eum.go.kr/", use_container_width=True)
                with q2:
                    st.link_button("🏛️ 세움터 바로가기", "https://www.eais.go.kr/", use_container_width=True)
                return

            pnu_src_tag = (
                "자체 법정동코드 변환 (클라우드 우회)"
                if pnu_info.get("source") == "offline_bjdong"
                else "브이월드 PNU 변환"
            )
            st.success(
                f"✅ **{pnu_src_tag} 완료:** `{pnu_info.get('pnu', '')}`  \n"
                f"지번: {pnu_info.get('parcel_addr', '')}"
                + (f" / 도로명: {pnu_info.get('road_addr', '')}" if pnu_info.get("road_addr") else "")
            )

            # 토지대장 결과 카드/표
            land_data = land_res.get("data") or {}
            if land_res.get("ok") and land_data:
                st.markdown("**🌱 토지대장 조회 결과 (브이월드 국가중점)**")
                st.table(
                    [
                        {
                            "소재지": land_data.get("소재지") or pnu_info.get("parcel_addr", ""),
                            "지목": land_data.get("지목", "-"),
                            "토지면적(㎡)": land_data.get("토지면적", "-"),
                            "대장구분": land_data.get("대장구분", "-"),
                        }
                    ]
                )
            elif land_res.get("error"):
                st.info(f"ℹ️ 토지대장 안내: {land_res['error']}")
                if land_res.get("vworld_blocked"):
                    q1, q2 = st.columns(2)
                    with q1:
                        st.link_button("🗺️ 토지이음 (토지대장·지적도)", "https://www.eum.go.kr/", use_container_width=True)
                    with q2:
                        st.link_button("🏛️ 세움터 (건축물대장 원본)", "https://www.eais.go.kr/", use_container_width=True)

            # 건축물대장 결과 카드/표
            title_info = bldg_res.get("title_info") or {}
            unit_info = bldg_res.get("unit_info") or {}
            if bldg_res.get("ok") and title_info:
                st.markdown("**🏢 건축물대장 표제부 (공공데이터포털 건축HUB)**")
                st.table(
                    [
                        {
                            "건물명": title_info.get("건물명") or "-",
                            "주용도": title_info.get("주용도") or "-",
                            "주구조": title_info.get("주구조") or "-",
                            "연면적(㎡)": title_info.get("연면적") or "-",
                            "층수": title_info.get("층수") or "-",
                            "사용승인일": title_info.get("사용승인일") or "-",
                        }
                    ]
                )
                if unit_info:
                    st.markdown("**🚪 전유부(동·호수) 조회 결과**")
                    st.table(
                        [
                            {
                                "동·호수": unit_info.get("동호수") or "-",
                                "전용면적(㎡)": unit_info.get("전용면적") or "-",
                                "전유용도": unit_info.get("전유용도") or "-",
                                "층": unit_info.get("해당층") or "-",
                            }
                        ]
                    )
            elif bldg_res.get("error"):
                st.info(f"ℹ️ 건축물대장 안내: {bldg_res['error']}")

            # 전체 화면 상세보기 팝업 + 계약서 부동산 표시에 적용 버튼
            if land_data or title_info:
                if st.button(
                    "📄 전체 화면으로 상세보기",
                    key="rf_btn_open_ledger_dialog",
                    use_container_width=True,
                ):
                    _open_ledger_detail_dialog(last_res)

                if st.button(
                    "✅ 계약서 부동산 표시에 적용",
                    key="rf_btn_apply_ledger",
                    use_container_width=True,
                    type="primary",
                ):
                    final_addr = (
                        title_info.get("소재지")
                        or pnu_info.get("road_addr")
                        or land_data.get("소재지")
                        or pnu_info.get("parcel_addr")
                        or ""
                    )
                    mapped: dict[str, str] = {}
                    if final_addr:
                        mapped["address"] = final_addr
                    if land_data.get("지목"):
                        mapped["land_category"] = land_data["지목"]
                    if land_data.get("토지면적") or title_info.get("대지면적"):
                        mapped["land_area"] = land_data.get("토지면적") or title_info.get("대지면적", "")
                    if land_data.get("용도지역"):
                        mapped["land_zoning"] = land_data["용도지역"]
                    if land_data.get("개별공시지가"):
                        mapped["disc_official_land_price"] = land_data["개별공시지가"]
                    if unit_info.get("전유구조") or title_info.get("주구조"):
                        mapped["building_structure"] = unit_info.get("전유구조") or title_info.get("주구조", "")
                    if unit_info.get("전유용도") or title_info.get("주용도"):
                        mapped["building_use"] = unit_info.get("전유용도") or title_info.get("주용도", "")
                    if title_info.get("연면적"):
                        mapped["building_area"] = title_info["연면적"]
                    if unit_info.get("동호수"):
                        mapped["lease_part"] = unit_info["동호수"]
                    elif dong_input.strip() or ho_input.strip():
                        mapped["lease_part"] = " ".join(
                            x for x in (dong_input.strip(), ho_input.strip()) if x
                        )
                    if unit_info.get("전용면적"):
                        mapped["lease_area"] = unit_info["전용면적"]
                    if title_info.get("사용승인일"):
                        mapped["disc_completion_year"] = title_info["사용승인일"]
                    if title_info.get("건폐율"):
                        mapped["disc_building_coverage_limit"] = title_info["건폐율"]
                    if title_info.get("용적률"):
                        mapped["disc_floor_area_ratio_limit"] = title_info["용적률"]

                    _apply_fields_to_contract(
                        mapped,
                        f"✅ 공적장부 조회 결과 {len(mapped)}개 항목을 계약서 부동산 표시에 적용했습니다!",
                    )


def _render_registry_pdf_section() -> None:
    """3. 등기부등본 확인 (대법원 인터넷등기소 바로가기 + PDF 텍스트 자동 요약)."""
    with st.expander("📄 등기부등본 확인 (PDF 자동 요약)", expanded=False):
        st.link_button(
            "🏛️ 대법원 인터넷등기소 바로가기",
            "https://www.iros.go.kr/",
            use_container_width=True,
        )
        st.caption("인터넷등기소에서 발급·열람 저장한 PDF를 올리면 소재지·소유자·권리관계 핵심 키워드를 즉시 요약합니다.")

        uploaded_pdf = st.file_uploader(
            "발급받은 등기부등본 PDF 업로드",
            type=["pdf"],
            key="rf_registry_pdf_uploader",
        )

        if uploaded_pdf is not None:
            raw_bytes = uploaded_pdf.getvalue()
            sig = f"{uploaded_pdf.name}:{len(raw_bytes)}"
            if st.session_state.get("rf_registry_pdf_sig") != sig:
                with st.spinner("📄 등기부등본 PDF 텍스트 및 권리관계를 분석하는 중..."):
                    st.session_state["rf_registry_pdf_result"] = parse_registry_pdf(raw_bytes)
                    st.session_state["rf_registry_pdf_sig"] = sig

        pdf_res: dict[str, Any] | None = st.session_state.get("rf_registry_pdf_result")
        if isinstance(pdf_res, dict):
            if not pdf_res.get("ok"):
                st.warning(f"⚠️ {pdf_res.get('error', '등기부등본 PDF를 분석하지 못했습니다.')}")
                return

            # 요약 카드
            kind_badge = f"[{pdf_res['prop_kind']}] " if pdf_res.get("prop_kind") else ""
            addr_txt = pdf_res.get("address") or "(소재지 미탐지 — 하단 원문 확인)"
            owners = pdf_res.get("owners") or []
            owner_txt = ", ".join(owners) if owners else "(소유자 미탐지 — 하단 원문 확인)"
            bond_total = int(pdf_res.get("max_bond_total") or 0)

            st.markdown(
                f"""
                <div style="background:#F8FAFC;border:1px solid #CBD5E1;border-left:4px solid #1E3A5F;
                            border-radius:8px;padding:10px 12px;margin:6px 0 8px 0;font-size:0.88rem;line-height:1.55;">
                  <div><strong>📍 소재지:</strong> {kind_badge}{addr_txt}</div>
                  <div><strong>👤 소유자(갑구):</strong> {owner_txt}</div>
                  <div><strong>💰 탐지된 채권최고액 합계:</strong> {"금 " + f"{bond_total:,}원" if bond_total > 0 else "탐지된 금액 없음"}</div>
                  <div style="color:#64748B;font-size:0.8rem;">총 {pdf_res.get('page_count', 0)}쪽 분석 완료</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            risk_flags = pdf_res.get("risk_flags") or []
            if risk_flags:
                st.error(
                    "🚨 **주의 권리 키워드 탐지:** "
                    + ", ".join(f"`{rf}`" for rf in risk_flags)
                    + " — 말소 여부(취소선/말소등기)를 원문에서 반드시 확인하세요!"
                )

            detected_rights = pdf_res.get("detected_rights") or []
            if detected_rights:
                st.markdown("**⚖️ 주요 권리관계 키워드 요약**")
                summary_rows = [
                    {
                        "권리 유형": ("🚨 " if r["level"] == "danger" else "📌 ") + r["keyword"],
                        "발견 횟수": f"{r['count']}회",
                        "주요 발췌": " / ".join(s[:65] for s in r["samples"][:2]),
                    }
                    for r in detected_rights
                ]
                st.table(summary_rows)
            else:
                st.success("✅ 근저당권·압류·가압류·가처분·전세권 등 주요 제한물권 키워드가 탐지되지 않았습니다.")

            # 원문 일부 확인 (검수용)
            if st.checkbox("추출된 PDF 원문 미리보기", key="rf_registry_show_raw"):
                st.text_area(
                    "등기부등본 추출 원문 (상위 3,000자)",
                    value=pdf_res.get("raw_preview", ""),
                    height=180,
                    disabled=True,
                    key="rf_registry_raw_box",
                )

            # 계약서 자동 반영 버튼
            if pdf_res.get("address") or pdf_res.get("primary_owner_name") or bond_total > 0:
                if st.button(
                    "✅ 등기부 소재지·소유자·채권최고액 계약서에 적용",
                    key="rf_btn_apply_registry",
                    use_container_width=True,
                    type="primary",
                ):
                    mapped: dict[str, str] = {}
                    if pdf_res.get("address"):
                        mapped["address"] = pdf_res["address"]
                    if pdf_res.get("primary_owner_name"):
                        mapped["lessor_name"] = pdf_res["primary_owner_name"]
                    if bond_total > 0:
                        mapped["max_bond_amount"] = str(bond_total)
                    if "신탁" in risk_flags:
                        mapped["disc_trust_status"] = "확인"
                    _apply_fields_to_contract(
                        mapped,
                        f"✅ 등기부등본 요약 정보 {len(mapped)}개 항목을 계약서에 반영했습니다!",
                    )


def render_dashboard_tools() -> None:
    """메인 앱에서 단일 호출(1줄)로 3종 중개 실무 대시보드 도구를 렌더링한다."""
    try:
        _ensure_dashboard_state()
        _render_naver_realestate_section()
        _render_public_ledger_section()
        _render_registry_pdf_section()
    except Exception as exc:
        st.warning(f"⚠️ 대시보드 도구 표시 중 일시적 오류가 발생했습니다: {type(exc).__name__}: {exc}")
