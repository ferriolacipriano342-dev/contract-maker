"""REALTY FLOW 독립 대시보드 도구 UI 모듈 (PC·스마트폰 반응형).

- 1. 네이버 부동산 지역 매물 확인 (st.link_button 프리셋 추가/삭제)
- 2. 건축물대장 · 토지대장 자동 조회 (브이월드 PNU·토지대장 + 공공데이터포털 건축HUB -> 계약서 적용)
- 3. 등기부등본 확인 (대법원 인터넷등기소 바로가기 + pypdf 기반 PDF 권리관계 자동 요약)
- 기존 app.py의 st.session_state 구조를 수정하지 않고 기존 pending_autofill 브릿지를 통해 안전하게 연동한다.
"""

from __future__ import annotations

from typing import Any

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
            placeholder="예: 하남 미사강변 상가",
        )
        new_url = st.text_input(
            "네이버 부동산 URL",
            key="rf_naver_add_url",
            placeholder="https://fin.land.naver.com/...",
        )
        c_add, c_reset = st.columns([2.2, 1.0])
        with c_add:
            if st.button("➕ 바로가기 추가", key="rf_btn_add_naver", use_container_width=True, type="primary"):
                nm = new_name.strip()
                u = new_url.strip()
                if not nm:
                    st.warning("지역명을 입력해 주세요.")
                elif not u.startswith(("http://", "https://")):
                    st.warning("URL은 `https://` 또는 `http://`로 시작해야 합니다.")
                else:
                    presets.append({"name": nm, "url": u})
                    st.session_state["rf_naver_presets"] = presets
                    st.toast(f"✅ '{nm}' 바로가기가 추가되었습니다.")
                    st.rerun()
        with c_reset:
            if st.button("🔄 기본값", key="rf_btn_reset_naver", use_container_width=True):
                st.session_state["rf_naver_presets"] = [dict(item) for item in DEFAULT_NAVER_PRESETS]
                st.rerun()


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
            elif not vworld_key:
                st.warning("`VWORLD_API_KEY`가 설정되지 않아 주소→PNU 변환을 진행할 수 없습니다.")
            else:
                with st.spinner("🌐 브이월드 PNU·토지대장 및 건축HUB 건축물대장을 조회하는 중..."):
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
                return

            st.success(
                f"✅ **PNU 변환 완료:** `{pnu_info.get('pnu', '')}`  \n"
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

            # 계약서 부동산 표시에 적용 버튼
            if land_data or title_info:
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
