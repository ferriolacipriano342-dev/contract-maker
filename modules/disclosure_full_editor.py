"""중개대상물 확인·설명서 전체 항목 체크·입력 전용 워크스페이스.

- 좌측 사이드바 [📝 확인·설명서 전체 항목 체크] 버튼 클릭 시 메인 좌측 영역에 표시되며,
  우측 실시간 확인·설명서 A4 미리보기와 나란히 연동된다.
- 좌측 사이드바 [📋 확인·설명 근거자료 체크] 및 본문 ⑥ 패널과 `_disclosure_data` / `_form_data`를
  100% 공유하여 어느 쪽에서 체크·입력해도 즉시 양방향 동기화된다.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from utils.disclosure import (
    DISCLOSURE_TYPE_META,
    calculate_brokerage_fee,
    get_deal_mode,
    get_default_disclosure_type,
    get_default_subtypes,
    get_default_tax_rates,
    get_empty_disclosure_data,
    get_normal_preset_disclosure_data,
    validate_disclosure_compliance,
)

EVIDENCE_DOCS_ALL: list[str] = [
    "등기권리증",
    "등기사항증명서",
    "신탁원부",
    "토지대장",
    "건축물대장",
    "지적도",
    "임야도",
    "토지이용계획확인서",
    "확정일자 부여현황",
    "전입세대확인서",
    "국세납세증명서",
    "지방세납세증명서",
]
EVIDENCE_QUICK_DOCS: list[str] = [
    "등기사항증명서",
    "토지대장",
    "건축물대장",
    "토지이용계획확인서",
]


def _sync_widget_key(wkey: str, value: Any) -> str:
    """위젯 생성 전 세션 상태를 정규값으로 동기화한다(중복 default/index 경고 방지)."""
    if wkey not in st.session_state:
        st.session_state[wkey] = value
    return wkey


def _sync_select(
    label: str,
    field: str,
    options: list[str],
    disc_state: dict[str, Any],
    nonce: int,
    empty_label: str = "(미선택)",
) -> str:
    cur = str(disc_state.get(field, "") or "")
    if cur not in options:
        cur = options[0]
    wkey = f"dfull_{nonce}_{field}"
    if wkey not in st.session_state or st.session_state.get(wkey) not in options:
        st.session_state[wkey] = cur
    val = st.selectbox(
        label,
        options=options,
        format_func=lambda x: x or empty_label,
        key=wkey,
    )
    disc_state[field] = val
    st.session_state[f"d_{nonce}_{field}"] = val
    return str(val)


def _sync_text(
    label: str,
    field: str,
    disc_state: dict[str, Any],
    nonce: int,
    placeholder: str = "",
) -> str:
    wkey = f"dfull_{nonce}_{field}"
    cur = str(disc_state.get(field, "") or "")
    if wkey not in st.session_state:
        st.session_state[wkey] = cur
    val = st.text_input(label, key=wkey, placeholder=placeholder)
    disc_state[field] = val
    st.session_state[f"d_{nonce}_{field}"] = val
    return str(val)


def _sync_multiselect(
    label: str,
    field: str,
    options: list[str],
    disc_state: dict[str, Any],
    nonce: int,
) -> list[str]:
    wkey = f"dfull_{nonce}_{field}"
    cur = [x for x in (disc_state.get(field) or []) if x in options]
    if wkey not in st.session_state:
        st.session_state[wkey] = cur
    else:
        st.session_state[wkey] = [x for x in (st.session_state.get(wkey) or []) if x in options]
    val = st.multiselect(label, options=options, key=wkey)
    disc_state[field] = list(val)
    st.session_state[f"d_{nonce}_{field}"] = list(val)
    return list(val)


def _sync_checkbox(
    label: str,
    field: str,
    disc_state: dict[str, Any],
    nonce: int,
) -> bool:
    wkey = f"dfull_{nonce}_{field}"
    cur = bool(disc_state.get(field, False))
    if wkey not in st.session_state:
        st.session_state[wkey] = cur
    val = st.checkbox(label, key=wkey)
    disc_state[field] = bool(val)
    st.session_state[f"d_{nonce}_{field}"] = bool(val)
    return bool(val)


def _sync_form_text(
    label: str,
    field: str,
    live_form: dict[str, Any],
    nonce: int,
    placeholder: str = "",
) -> str:
    """계약서 `_form_data`의 대상물건 표시 항목을 양방향 수정할 수 있게 연동한다."""
    wkey = f"dfull_form_{nonce}_{field}"
    cur = str(live_form.get(field, "") or "")
    # 계약서 폼에서 변경된 최신 값이 있으면 dfull 위젯에도 선반영
    if wkey not in st.session_state:
        st.session_state[wkey] = cur
    elif st.session_state.get(f"_dfull_last_form_{field}") != cur:
        st.session_state[wkey] = cur
    val = st.text_input(label, key=wkey, placeholder=placeholder)
    live_form[field] = val
    st.session_state[f"f_{nonce}_{field}"] = val
    st.session_state[f"_dfull_last_form_{field}"] = val
    return str(val)


def _purge_disclosure_widget_keys() -> None:
    prefixes = ("d_", "dfull_", "sb_ev_", "_dfull_last_form_")
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes):
            del st.session_state[k]


def render_full_disclosure_workspace(
    selected_type: str,
    live_form: dict[str, Any],
    blank_form_mode: bool,
) -> dict[str, Any]:
    """확인·설명서 전체 항목 체크·입력 전용 화면을 렌더링하고 최신 disc_state를 반환한다."""
    nonce = int(st.session_state.get("_form_nonce", 0))
    auto_disc_type = get_default_disclosure_type(selected_type)
    disc_state = dict(
        st.session_state.get("_disclosure_data")
        or get_empty_disclosure_data(auto_disc_type, selected_type)
    )

    # 부동산·거래 유형 변경 시 상단 유형 체크박스 자동 동기화
    if st.session_state.get("_disc_synced_contract_type") != selected_type:
        sub_auto = get_default_subtypes(selected_type)
        disc_state["housing_type"] = sub_auto["housing_type"]
        disc_state["nonres_uses"] = list(sub_auto["nonres_uses"])
        st.session_state[f"dfull_{nonce}_housing_type"] = sub_auto["housing_type"]
        st.session_state[f"dfull_{nonce}_nonres_uses"] = list(sub_auto["nonres_uses"])
        st.session_state[f"d_{nonce}_housing_type"] = sub_auto["housing_type"]
        st.session_state[f"d_{nonce}_nonres_uses"] = list(sub_auto["nonres_uses"])
        default_rate = 0.4 if auto_disc_type == "residential" else 0.9
        if float(disc_state.get("fee_rate_pct") or 0.0) in (0.0, 0.4, 0.9):
            disc_state["fee_rate_pct"] = default_rate
            st.session_state[f"dfull_{nonce}_fee_rate_pct"] = default_rate
            st.session_state[f"d_{nonce}_fee_rate_pct"] = default_rate
        st.session_state["_disclosure_data"] = dict(disc_state)
        st.session_state["_disc_synced_contract_type"] = selected_type

    override_opt = str(disc_state.get("disclosure_type_override") or "auto")
    active_disc_type = override_opt if override_opt in DISCLOSURE_TYPE_META else auto_disc_type
    active_meta = DISCLOSURE_TYPE_META[active_disc_type]
    deal_mode_override = str(disc_state.get("deal_mode_override") or "auto")
    active_deal_mode = (
        deal_mode_override if deal_mode_override in ("sale", "lease") else get_deal_mode(selected_type)
    )

    # ==================== 상단 전용 헤더 + 돌아가기 / 표준값 일괄 적용 / 비우기 ====================
    def _exit_full_mode() -> None:
        st.session_state["rf_disclosure_full_mode"] = False

    st.markdown(
        f"""
        <div style="background:linear-gradient(135deg,#0f172a 0%,#065f46 100%);
                    color:#ffffff;padding:0.65rem 0.9rem;border-radius:11px;margin-bottom:0.45rem;
                    box-shadow:0 4px 12px rgba(6,95,70,0.18);">
          <div style="font-size:1.02rem;font-weight:800;letter-spacing:-0.01em;">
            📝 중개대상물 확인·설명서 전체 항목 체크·입력
          </div>
          <div style="font-size:0.78rem;color:#d1fae5;margin-top:2px;">
            {active_meta['label']} ({active_meta['form_no']} · {active_meta['revised_date']}) — 체크·입력 즉시 우측 미리보기·PDF·Word에 실시간 반영됩니다.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    top_a1, top_a2, top_a3 = st.columns([1.25, 1.35, 0.78], gap="small")
    with top_a1:
        st.button(
            "← 계약서 작성으로 돌아가기",
            key="btn_back_to_contract_editor",
            use_container_width=True,
            on_click=_exit_full_mode,
        )
    with top_a2:
        if st.button(
            "⚡ 일반 표준값 일괄 적용",
            key=f"btn_full_disc_apply_std_{nonce}",
            type="primary",
            use_container_width=True,
            help="실무에서 가장 흔한 정상·양호·적법·없음·해당없음 표준값을 한 번에 체크합니다.",
        ):
            preset = get_normal_preset_disclosure_data(active_disc_type, selected_type, current=disc_state)
            preset["disclosure_type_override"] = override_opt
            st.session_state["_disclosure_data"] = preset
            st.session_state["_pending_blank_form_mode"] = False
            _purge_disclosure_widget_keys()
            st.toast("⚡ 확인·설명서 일반 표준값이 일괄 적용되었습니다!")
            st.rerun()
    with top_a3:
        if st.button(
            "🧹 비우기",
            key=f"btn_full_disc_clear_all_{nonce}",
            use_container_width=True,
            help="확인·설명서 체크·입력 항목을 모두 초기화합니다.",
        ):
            empty_d = get_empty_disclosure_data(active_disc_type, selected_type)
            empty_d["disclosure_type_override"] = override_opt
            st.session_state["_disclosure_data"] = empty_d
            _purge_disclosure_widget_keys()
            st.toast("🧹 확인·설명서 입력 항목을 비웠습니다.")
            st.rerun()

    # 법정 필수 누락 점검 배지
    comp_warnings = validate_disclosure_compliance(
        active_disc_type, active_deal_mode, disc_state, blank_mode=False
    )
    if comp_warnings:
        with st.expander(f"⚠️ 2026 법정 필수 확인 누락 점검 ({len(comp_warnings)}건)", expanded=False):
            for w in comp_warnings:
                st.warning(w)

    # ==================== 0. 확인·설명 근거자료 및 상태 자료요구 사항 (사이드바와 100% 실시간 공유) ====================
    def _sync_full_ev_from_widgets() -> None:
        cur_d = dict(st.session_state.get("_disclosure_data") or {})
        picked = [
            doc_name
            for idx, doc_name in enumerate(EVIDENCE_DOCS_ALL)
            if bool(st.session_state.get(f"dfull_ev_chk_{nonce}_{idx}", False))
        ]
        oth_chk = bool(st.session_state.get(f"dfull_ev_other_chk_{nonce}", False))
        oth_txt = str(st.session_state.get(f"dfull_ev_other_txt_{nonce}", cur_d.get("evidence_other", "")) or "")
        req_txt = str(st.session_state.get(f"dfull_ev_req_note_{nonce}", cur_d.get("material_request_note", "")) or "")

        cur_d["evidence_docs"] = picked
        cur_d["evidence_other_checked"] = oth_chk
        cur_d["evidence_other"] = oth_txt if oth_chk else ""
        cur_d["material_request_note"] = req_txt
        st.session_state["_disclosure_data"] = cur_d
        # 본문 ⑥ 및 사이드바 위젯 키 동시 동기화
        st.session_state[f"d_{nonce}_evidence_docs"] = list(picked)
        st.session_state[f"d_{nonce}_evidence_other"] = cur_d["evidence_other"]
        st.session_state[f"d_{nonce}_material_request_note"] = req_txt
        for idx, doc_name in enumerate(EVIDENCE_DOCS_ALL):
            st.session_state[f"sb_ev_chk_{nonce}_{idx}"] = doc_name in picked
        st.session_state[f"sb_ev_other_chk_{nonce}"] = oth_chk
        st.session_state[f"sb_ev_other_txt_{nonce}"] = cur_d["evidence_other"]
        st.session_state[f"sb_ev_req_note_{nonce}"] = req_txt

    def _toggle_full_ev_quick() -> None:
        cur_d = dict(st.session_state.get("_disclosure_data") or {})
        cur_set = set(cur_d.get("evidence_docs") or [])
        all_q = all(d in cur_set for d in EVIDENCE_QUICK_DOCS)
        if all_q:
            new_docs = [d for d in EVIDENCE_DOCS_ALL if d in cur_set and d not in EVIDENCE_QUICK_DOCS]
        else:
            new_docs = [d for d in EVIDENCE_DOCS_ALL if (d in cur_set) or (d in EVIDENCE_QUICK_DOCS)]
        cur_d["evidence_docs"] = new_docs
        st.session_state["_disclosure_data"] = cur_d
        st.session_state[f"d_{nonce}_evidence_docs"] = list(new_docs)
        for idx, doc_name in enumerate(EVIDENCE_DOCS_ALL):
            v = doc_name in new_docs
            st.session_state[f"dfull_ev_chk_{nonce}_{idx}"] = v
            st.session_state[f"sb_ev_chk_{nonce}_{idx}"] = v

    cur_ev_docs = list(disc_state.get("evidence_docs") or [])
    cur_ev_other_txt = str(disc_state.get("evidence_other") or "")
    cur_ev_other_chk = (
        bool(disc_state.get("evidence_other_checked"))
        if "evidence_other_checked" in disc_state
        else bool(cur_ev_other_txt.strip())
    )
    cur_req_note = str(disc_state.get("material_request_note") or "")
    ev_cnt = len(set(cur_ev_docs) & set(EVIDENCE_DOCS_ALL)) + (1 if cur_ev_other_chk else 0)

    with st.expander(f"0. 확인·설명 근거자료 및 상태 자료요구 사항 ({ev_cnt}종 선택)", expanded=True):
        # 사이드바에서 바뀐 값이 있으면 즉시 동기화
        for idx, doc_name in enumerate(EVIDENCE_DOCS_ALL):
            ck_k = f"dfull_ev_chk_{nonce}_{idx}"
            want = doc_name in cur_ev_docs
            if st.session_state.get(ck_k) != want:
                st.session_state[ck_k] = want
        oth_chk_k = f"dfull_ev_other_chk_{nonce}"
        if st.session_state.get(oth_chk_k) != cur_ev_other_chk:
            st.session_state[oth_chk_k] = cur_ev_other_chk
        oth_txt_k = f"dfull_ev_other_txt_{nonce}"
        if st.session_state.get(oth_txt_k) != cur_ev_other_txt:
            st.session_state[oth_txt_k] = cur_ev_other_txt
        req_note_k = f"dfull_ev_req_note_{nonce}"
        if st.session_state.get(req_note_k) != cur_req_note:
            st.session_state[req_note_k] = cur_req_note

        all_q_on = all(d in cur_ev_docs for d in EVIDENCE_QUICK_DOCS)
        st.button(
            "⬜ 실무 필수 4종 해제" if all_q_on else "⚡ 빠른 선택 (실무 필수 4종 일괄 체크)",
            key=f"dfull_ev_quick_btn_{nonce}",
            type="secondary" if all_q_on else "primary",
            use_container_width=True,
            on_click=_toggle_full_ev_quick,
        )
        ec1, ec2, ec3 = st.columns(3, gap="small")
        ev_cols = (ec1, ec2, ec3)
        for idx, doc_name in enumerate(EVIDENCE_DOCS_ALL):
            with ev_cols[idx % 3]:
                st.checkbox(
                    doc_name,
                    key=f"dfull_ev_chk_{nonce}_{idx}",
                    on_change=_sync_full_ev_from_widgets,
                )
        st.checkbox(
            "그 밖의 자료",
            key=oth_chk_k,
            on_change=_sync_full_ev_from_widgets,
        )
        if st.session_state.get(oth_chk_k, False):
            st.text_input(
                "그 밖의 자료 내용",
                key=oth_txt_k,
                placeholder="예: 장기요양기관 지정서, 임대차계약서 사본",
                on_change=_sync_full_ev_from_widgets,
            )
        st.text_input(
            "대상물건의 상태에 관한 자료요구 사항",
            key=req_note_k,
            placeholder="예: 매도인(임대인)에게 시설물 상태 및 하자 여부 자료 요구함",
            on_change=_sync_full_ev_from_widgets,
        )
        # 콜백 반영된 최신 근거자료 상태 재동기화
        latest_d = st.session_state.get("_disclosure_data") or {}
        disc_state["evidence_docs"] = list(latest_d.get("evidence_docs") or [])
        disc_state["evidence_other_checked"] = bool(latest_d.get("evidence_other_checked", False))
        disc_state["evidence_other"] = str(latest_d.get("evidence_other") or "")
        disc_state["material_request_note"] = str(latest_d.get("material_request_note") or "")

    # ==================== Ⅰ. 개업공인중개사 기본 확인사항 ====================
    st.markdown("##### Ⅰ. 개업공인중개사 기본 확인사항")

    # ① 대상물건의 표시 (계약서 자동 연동 + 직접 수정 가능)
    with st.expander("① 대상물건의 표시 (서식 유형 · 소재지 · 면적 · 구조 · 위반건축물)", expanded=True):
        s_c1, s_c2 = st.columns(2, gap="small")
        with s_c1:
            type_opts = ["auto", "residential", "non_residential", "land"]
            type_labels = {
                "auto": f"🔄 자동 연동 ({DISCLOSURE_TYPE_META[auto_disc_type]['short_label']})",
                "residential": "🏠 주거용 건축물 [Ⅰ] (2026.8.11 개정)",
                "non_residential": "🏪 비주거용 건축물 [Ⅱ]",
                "land": "🌾 토지 [Ⅲ]",
            }
            ov_k = f"dfull_{nonce}_disclosure_type_override"
            if ov_k not in st.session_state or st.session_state[ov_k] not in type_opts:
                st.session_state[ov_k] = override_opt if override_opt in type_opts else "auto"
            chosen_ov = st.selectbox(
                "확인·설명서 법정서식",
                options=type_opts,
                format_func=lambda k: type_labels[k],
                key=ov_k,
            )
            disc_state["disclosure_type_override"] = chosen_ov
            st.session_state[f"d_{nonce}_disclosure_type_override"] = chosen_ov
            active_disc_type = chosen_ov if chosen_ov in DISCLOSURE_TYPE_META else auto_disc_type
        with s_c2:
            deal_opts = ["auto", "sale", "lease"]
            deal_labels = {
                "auto": f"거래형태 자동 ({'임대' if get_deal_mode(selected_type) == 'lease' else '매매·교환'})",
                "sale": "매매·교환",
                "lease": "임대",
            }
            dm_k = f"dfull_{nonce}_deal_mode_override"
            if dm_k not in st.session_state or st.session_state[dm_k] not in deal_opts:
                st.session_state[dm_k] = deal_mode_override if deal_mode_override in deal_opts else "auto"
            chosen_dm = st.selectbox(
                "거래형태 표시",
                options=deal_opts,
                format_func=lambda k: deal_labels[k],
                key=dm_k,
            )
            disc_state["deal_mode_override"] = chosen_dm
            st.session_state[f"d_{nonce}_deal_mode_override"] = chosen_dm
            active_deal_mode = chosen_dm if chosen_dm in ("sale", "lease") else get_deal_mode(selected_type)

        h_c1, h_c2 = st.columns([1.2, 1.0], gap="small")
        with h_c1:
            if active_disc_type == "residential":
                _sync_select(
                    "주택 유형",
                    "housing_type",
                    ["", "단독주택", "공동주택", "주거용 오피스텔"],
                    disc_state,
                    nonce,
                    empty_label="(자동)",
                )
            elif active_disc_type == "non_residential":
                _sync_multiselect(
                    "비주거용 건축물 용도",
                    "nonres_uses",
                    ["업무용", "상업용", "공업용", "그 밖의 경우"],
                    disc_state,
                    nonce,
                )
        with h_c2:
            st.markdown("<div style='height:1.55rem;'></div>", unsafe_allow_html=True)
            _sync_checkbox("📎 뒤쪽 '작성방법' 안내 페이지 포함", "include_guide_pages", disc_state, nonce)

        st.caption("🔗 아래 소재지·면적·지목·구조·용도는 계약서 입력값과 실시간 양방향 연동됩니다.")
        p_c1, p_c2 = st.columns([1.6, 1.0], gap="small")
        with p_c1:
            _sync_form_text("소재지 (도로명/지번)", "address", live_form, nonce)
        with p_c2:
            _sync_form_text("동·호수 / 임대·매매 부분", "lease_part", live_form, nonce, "예: 8층 805호")

        p_c3, p_c4, p_c5 = st.columns(3, gap="small")
        with p_c3:
            _sync_form_text("토지 면적(㎡)", "land_area", live_form, nonce)
        with p_c4:
            _sync_form_text("공부상 지목", "land_category", live_form, nonce, "예: 대")
        with p_c5:
            _sync_text("실제 이용 상태", "actual_land_status", disc_state, nonce, "예: 대지(건축물 부지)")

        if active_disc_type != "land":
            b_c1, b_c2, b_c3 = st.columns(3, gap="small")
            with b_c1:
                _sync_form_text("전용면적(㎡)", "lease_area", live_form, nonce)
            with b_c2:
                _sync_form_text("공급/연면적(㎡)", "building_area", live_form, nonce)
            with b_c3:
                _sync_form_text("대지지분(㎡)", "land_share_ratio", live_form, nonce)

            b_c4, b_c5, b_c6 = st.columns(3, gap="small")
            with b_c4:
                _sync_form_text("건축물 구조", "building_structure", live_form, nonce, "예: 철근콘크리트")
            with b_c5:
                _sync_form_text("건축물대장상 용도", "building_use", live_form, nonce, "예: 공동주택")
            with b_c6:
                _sync_text("실제 용도", "actual_building_use", disc_state, nonce, "예: 주거용 오피스텔")

            b_c7, b_c8, b_c9 = st.columns(3, gap="small")
            with b_c7:
                _sync_text("준공년도(증개축)", "completion_year", disc_state, nonce, "예: 2018년")
            with b_c8:
                _sync_text("방향", "direction", disc_state, nonce, "예: 남향 / 남동향")
            with b_c9:
                _sync_text("방향 기준", "direction_basis", disc_state, nonce, "예: 거실 창 / 주출입구")

            b_c10, b_c11, b_c12 = st.columns(3, gap="small")
            with b_c10:
                _sync_text("내진설계 적용여부", "seismic_design", disc_state, nonce, "예: 적용 / 확인불가")
            with b_c11:
                _sync_text("내진능력", "seismic_capacity", disc_state, nonce, "예: VII-0.22g")
            with b_c12:
                viol_v = _sync_select(
                    "위반건축물 여부", "violation_status", ["", "적법", "위반"], disc_state, nonce
                )
            if viol_v == "위반":
                _sync_text("위반건축물 위반내용", "violation_detail", disc_state, nonce, "예: 옥상 무단증축 12㎡")

    # ② 권리관계
    with st.expander("② 권리관계 (등기부 기재사항 · 신탁 · 공동담보 · 계약갱신요구권)", expanded=False):
        r1, r2 = st.columns(2, gap="small")
        with r1:
            _sync_text("토지 소유권 사항 (비우면 매도/임대인 자동)", "land_ownership_note", disc_state, nonce)
            _sync_text("토지 소유권 외 권리사항", "land_other_rights_note", disc_state, nonce, "예: 근저당권, 지상권")
        with r2:
            if active_disc_type != "land":
                _sync_text("건축물 소유권 사항 (비우면 자동)", "building_ownership_note", disc_state, nonce)
                _sync_text("건축물 소유권 외 권리사항 (비우면 채권최고액 자동)", "building_other_rights_note", disc_state, nonce)

        if active_disc_type == "residential":
            rr1, rr2, rr3 = st.columns(3, gap="small")
            with rr1:
                t_val = _sync_select("신탁등기 여부", "trust_status", ["", "해당 없음", "확인"], disc_state, nonce)
                if t_val == "확인":
                    _sync_checkbox("신탁원부 주요내용 설명", "trust_explained", disc_state, nonce)
            with rr2:
                jm_val = _sync_select("공동담보 여부", "joint_mortgage_status", ["", "해당 없음", "확인"], disc_state, nonce)
                if jm_val == "확인":
                    _sync_checkbox("공동담보 선순위권리 설명", "joint_mortgage_explained", disc_state, nonce)
            with rr3:
                _sync_select(
                    "계약갱신요구권 행사 여부",
                    "renewal_right_status",
                    ["", "해당 없음", "서류 확인(첨부)", "서류 미확인"],
                    disc_state,
                    nonce,
                )
        elif active_disc_type == "non_residential":
            _sync_select(
                "상가/주택 계약갱신요구권 행사 여부",
                "renewal_right_status",
                ["", "해당 없음", "서류 확인(첨부)", "서류 미확인"],
                disc_state,
                nonce,
            )

    # ③ 토지이용계획 · 공법상 이용제한 및 거래규제
    with st.expander("③ 토지이용계획 · 공법상 이용제한 및 거래규제", expanded=False):
        z0, z1, z2 = st.columns(3, gap="small")
        with z0:
            _sync_form_text("용도지역 (계약서 연동)", "land_zoning", live_form, nonce, "예: 제2종일반주거지역")
        with z1:
            _sync_text("용도지구", "land_use_district", disc_state, nonce)
        with z2:
            _sync_text("용도구역", "land_use_zone", disc_state, nonce)

        z3, z4, z5 = st.columns(3, gap="small")
        with z3:
            _sync_text("건폐율 상한(%)", "building_coverage_limit", disc_state, nonce, "예: 60")
        with z4:
            _sync_text("용적률 상한(%)", "floor_area_ratio_limit", disc_state, nonce, "예: 200")
        with z5:
            _sync_text("도시·군계획시설", "city_plan_facility", disc_state, nonce)

        z6, z7 = st.columns(2, gap="small")
        with z6:
            _sync_text("지구단위계획구역 등", "district_unit_plan", disc_state, nonce)
            _sync_checkbox("토지거래허가구역 해당", "land_trade_permit_zone", disc_state, nonce)
        with z7:
            _sync_multiselect(
                "투기지역 · 투기과열지구 여부",
                "speculative_zones",
                ["토지투기지역", "주택투기지역", "투기과열지구"],
                disc_state,
                nonce,
            )
        _sync_text(
            "그 밖의 이용제한 및 거래규제사항",
            "other_use_restrictions",
            disc_state,
            nonce,
            "예: 과밀억제권역, 가축사육제한구역 등",
        )

    # ④ 입지조건 (도로 · 대중교통 · 주차장 · 교육시설)
    with st.expander("④ 입지조건 (도로 · 대중교통 · 주차장 · 교육시설)", expanded=False):
        s1, s2, s3, s4 = st.columns(4, gap="small")
        with s1:
            _sync_text("접도폭 1(m)", "road_width_1", disc_state, nonce, "예: 8")
        with s2:
            _sync_text("접도폭 2(m)", "road_width_2", disc_state, nonce, "예: 6")
        with s3:
            _sync_select("도로포장", "road_paved", ["", "포장", "비포장"], disc_state, nonce)
        with s4:
            _sync_select("접근성", "road_access", ["", "용이함", "불편함"], disc_state, nonce)

        tr1, tr2, tr3 = st.columns([1.4, 0.9, 0.7], gap="small")
        with tr1:
            _sync_text("버스 정류장", "bus_stop", disc_state, nonce, "예: 시청앞")
            _sync_text("지하철 역", "subway_station", disc_state, nonce, "예: 평내호평")
        with tr2:
            _sync_select("버스 이동", "bus_mode", ["", "도보", "차량"], disc_state, nonce, "-")
            _sync_select("지하철 이동", "subway_mode", ["", "도보", "차량"], disc_state, nonce, "-")
        with tr3:
            _sync_text("버스(분)", "bus_min", disc_state, nonce, "5")
            _sync_text("지하철(분)", "subway_min", disc_state, nonce, "10")

        if active_disc_type != "land":
            pk1, pk2 = st.columns(2, gap="small")
            with pk1:
                _sync_select(
                    "주차장",
                    "parking_type",
                    ["", "없음", "전용주차시설", "공동주차시설", "그 밖의 주차시설"],
                    disc_state,
                    nonce,
                )
            with pk2:
                _sync_text("그 밖의 주차시설 내용", "parking_other", disc_state, nonce)

        if active_disc_type == "residential":
            st.markdown("**교육시설 (초·중·고등학교)**")
            for prefix, lbl in (("elem", "초등"), ("mid", "중학"), ("high", "고등")):
                ed1, ed2, ed3 = st.columns([1.4, 0.9, 0.7], gap="small")
                with ed1:
                    _sync_text(f"{lbl}학교명", f"{prefix}_school", disc_state, nonce)
                with ed2:
                    _sync_select(f"{lbl} 이동", f"{prefix}_mode", ["", "도보", "차량"], disc_state, nonce, "-")
                with ed3:
                    _sync_text(f"{lbl}(분)", f"{prefix}_min", disc_state, nonce)

    # ⑤ 관리에 관한 사항
    if active_disc_type != "land":
        with st.expander("⑤ 관리에 관한 사항 (경비실 · 관리주체 · 관리비 비목)", expanded=False):
            mg1, mg2 = st.columns(2, gap="small")
            with mg1:
                _sync_select("경비실 유무", "security_office", ["", "있음", "없음"], disc_state, nonce)
            with mg2:
                _sync_select(
                    "관리주체",
                    "mgmt_entity",
                    ["", "위탁관리", "자체관리", "그 밖의 유형"],
                    disc_state,
                    nonce,
                )
            if active_disc_type == "residential":
                mf1, mf2 = st.columns(2, gap="small")
                with mf1:
                    _sync_text("월평균 관리비 총액(원)", "mgmt_fee_total", disc_state, nonce, "예: 150000")
                with mf2:
                    _sync_text("공동관리비 총액(원)", "mgmt_fee_common", disc_state, nonce, "예: 80000")
                fee_items = ["전기료", "수도료", "가스사용료", "난방비", "인터넷 사용료", "TV 수신료"]
                _sync_multiselect("관리비 포함 비목", "mgmt_fee_included", fee_items, disc_state, nonce)
                _sync_text("관리비 포함 기타 비목", "mgmt_fee_included_other", disc_state, nonce)
                _sync_multiselect("사용량/비용 확인가능 비목", "mgmt_fee_verifiable", fee_items, disc_state, nonce)
                _sync_text("확인가능 기타 비목", "mgmt_fee_verifiable_other", disc_state, nonce)
                mm1, mm2 = st.columns(2, gap="small")
                with mm1:
                    _sync_select(
                        "관리비 부과방식",
                        "mgmt_fee_method",
                        ["", "임대인이 직접 부과", "관리규약에 따라 부과", "그 밖의 부과 방식"],
                        disc_state,
                        nonce,
                    )
                with mm2:
                    _sync_text("기타 부과방식 내용", "mgmt_fee_method_other", disc_state, nonce)

    # ⑥ 비선호시설 (1km 이내)
    with st.expander("⑥ 비선호시설 (1km 이내 유무 및 종류)", expanded=False):
        un1, un2 = st.columns([0.9, 1.6], gap="small")
        with un1:
            _sync_select("비선호시설 여부", "undesirable_status", ["", "없음", "있음"], disc_state, nonce)
        with un2:
            _sync_text("종류 및 위치", "undesirable_detail", disc_state, nonce, "예: 고압송전탑(약 500m)")

    # ⑦ 거래예정금액 · 공시가격 및 ⑧ 취득 시 부담 조세
    with st.expander("⑦ 거래예정금액 · 공시가격 및 ⑧ 취득 시 부담 조세", expanded=False):
        dep_v = int(live_form.get("deposit", 0) or 0)
        rent_v = int(live_form.get("monthly_rent", 0) or 0)
        mgmt_v = int(live_form.get("management_fee", 0) or 0)
        if active_deal_mode == "lease":
            amt_preview = f"보증금 {dep_v:,}원 / 월세 {rent_v:,}원" + (f" / 관리비 {mgmt_v:,}원" if mgmt_v > 0 else "")
        else:
            amt_preview = f"금 {dep_v:,}원" if dep_v > 0 else "미입력 (계약서 ② 금액 입력 시 자동 연동)"
        st.info(f"💰 계약서 연동 거래예정금액: **{amt_preview}**")

        pr1, pr2 = st.columns(2, gap="small")
        with pr1:
            _sync_text("개별공시지가 (㎡당 원)", "official_land_price", disc_state, nonce, "예: 1250000")
        with pr2:
            _sync_text("건물(주택) 공시가격 (원)", "official_building_price", disc_state, nonce, "예: 350000000")

        if active_deal_mode == "sale":
            tx1, tx2, tx3, tx4 = st.columns([1, 1, 1, 1.1], gap="small")
            with tx1:
                _sync_text("취득세(%)", "acq_tax_rate", disc_state, nonce, "4.0")
            with tx2:
                _sync_text("농어촌특별세(%)", "rural_tax_rate", disc_state, nonce, "0.2")
            with tx3:
                _sync_text("지방교육세(%)", "edu_tax_rate", disc_state, nonce, "0.4")
            with tx4:
                st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
                if st.button("표준세율 채우기", key=f"dfull_tax_btn_{nonce}", use_container_width=True):
                    std = get_default_tax_rates(selected_type, active_deal_mode)
                    disc_state.update(std)
                    st.session_state["_disclosure_data"] = dict(disc_state)
                    for tk in ("acq_tax_rate", "rural_tax_rate", "edu_tax_rate"):
                        st.session_state.pop(f"dfull_{nonce}_{tk}", None)
                        st.session_state.pop(f"d_{nonce}_{tk}", None)
                    st.rerun()
        else:
            st.caption("ℹ️ 임대차 계약은 법령상 취득세율 기재 대상에서 자동 제외됩니다.")

    # ⑨ 임대차 확인사항 (주거용 2026 개정 + 민간임대 등록여부)
    if active_disc_type in {"residential", "non_residential"}:
        with st.expander("⑨ 임대차 확인사항 (확정일자 · 세금체납 · 전입세대 · 최우선변제금 · 민간임대)", expanded=False):
            if active_disc_type == "residential":
                lc1, lc2 = st.columns(2, gap="small")
                with lc1:
                    _sync_multiselect(
                        "확정일자 부여현황 정보",
                        "fixed_date_info",
                        ["임대인 자료 제출", "열람 동의", "임차인 권리 설명"],
                        disc_state,
                        nonce,
                    )
                    _sync_text("소액임차인 범위 (만원 이하)", "small_tenant_limit", disc_state, nonce, "예: 16,500")
                with lc2:
                    _sync_multiselect(
                        "국세 및 지방세 체납정보",
                        "tax_arrears_info",
                        ["임대인 자료 제출", "열람 동의", "임차인 권리 설명"],
                        disc_state,
                        nonce,
                    )
                    _sync_text("최우선변제금액 (만원 이하)", "priority_repay_amount", disc_state, nonce, "예: 5,500")
                _sync_select(
                    "전입세대 확인서",
                    "resident_record_status",
                    ["", "확인(확인서류 첨부)", "미확인(열람·교부 신청방법 설명)", "해당 없음"],
                    disc_state,
                    nonce,
                )
                st.markdown("---")

            pr_st = _sync_select("민간임대 등록여부", "private_rental_status", ["", "미등록", "등록"], disc_state, nonce)
            if pr_st == "등록":
                _sync_multiselect(
                    "민간임대 유형",
                    "private_rental_types",
                    ["장기일반민간임대주택", "공공지원민간임대주택"],
                    disc_state,
                    nonce,
                )
                _sync_text("그 밖의 민간임대 유형", "private_rental_other", disc_state, nonce)
                pp1, pp2 = st.columns(2, gap="small")
                with pp1:
                    _sync_text("임대의무기간", "private_rental_period", disc_state, nonce, "예: 10년")
                with pp2:
                    _sync_text("임대개시일", "private_rental_start_date", disc_state, nonce, "예: 2024.01.01")
                if active_disc_type == "residential":
                    _sync_checkbox("임대보증금 보증 설명 완료", "private_rental_guarantee_explained", disc_state, nonce)

    # ==================== Ⅱ. 개업공인중개사 세부 확인사항 ====================
    st.markdown("##### Ⅱ. 개업공인중개사 세부 확인사항")

    # ⑩ 실제 권리관계 또는 공시되지 않은 물건의 권리 사항
    with st.expander("⑩ 실제 권리관계 또는 공시되지 않은 물건의 권리 사항", expanded=False):
        ur_k = f"dfull_{nonce}_unrecorded_rights_note"
        if ur_k not in st.session_state:
            st.session_state[ur_k] = str(disc_state.get("unrecorded_rights_note", "") or "")
        ur_val = st.text_area(
            "실제 권리관계 (미공시 권리사항)",
            key=ur_k,
            height=90,
            placeholder="예: 법정지상권·유치권 없음 / 기존 임차인 현황, 경작물, 분묘, 진입로 등 특이사항 기재",
            label_visibility="collapsed",
        )
        disc_state["unrecorded_rights_note"] = ur_val
        st.session_state[f"d_{nonce}_unrecorded_rights_note"] = ur_val

    # ⑪ 내·외부 시설물 상태
    if active_disc_type != "land":
        with st.expander("⑪ 내·외부 시설물 상태 (수도 · 전기 · 가스 · 소방 · 난방 · 승강기 · 배수)", expanded=False):
            f1, f2, f3 = st.columns(3, gap="small")
            with f1:
                wd = _sync_select("수도 파손", "water_damage", ["", "없음", "있음"], disc_state, nonce, "-")
                if wd == "있음":
                    _sync_text("수도 파손 위치", "water_damage_loc", disc_state, nonce)
                wp = _sync_select("수도 용수량", "water_pressure", ["", "정상", "부족함"], disc_state, nonce, "-")
                if wp == "부족함":
                    _sync_text("용수량 부족 위치", "water_pressure_loc", disc_state, nonce)
            with f2:
                el = _sync_select("전기 공급상태", "electric_status", ["", "정상", "교체 필요"], disc_state, nonce, "-")
                if el == "교체 필요":
                    _sync_text("전기 교체할 부분", "electric_detail", disc_state, nonce)
                gs = _sync_select("가스(취사용)", "gas_type", ["", "도시가스", "그 밖의 방식"], disc_state, nonce, "-")
                if gs == "그 밖의 방식":
                    _sync_text("기타 가스 방식", "gas_other", disc_state, nonce)
            with f3:
                if active_disc_type == "residential":
                    sd = _sync_select("단독경보형 감지기", "smoke_detector", ["", "없음", "있음"], disc_state, nonce, "-")
                    if sd == "있음":
                        _sync_text("감지기 수량(개)", "smoke_detector_qty", disc_state, nonce)
                else:
                    fh = _sync_select("소방 소화전", "fire_hydrant", ["", "없음", "있음"], disc_state, nonce, "-")
                    if fh == "있음":
                        _sync_text("소화전 위치", "fire_hydrant_loc", disc_state, nonce)
                    fa = _sync_select("소방 비상벨", "fire_alarm", ["", "없음", "있음"], disc_state, nonce, "-")
                    if fa == "있음":
                        _sync_text("비상벨 위치", "fire_alarm_loc", disc_state, nonce)

            st.markdown("**난방 · 승강기 · 배수**")
            h1, h2, h3 = st.columns(3, gap="small")
            with h1:
                hs_opts = (
                    ["", "중앙공급", "개별공급", "지역난방"]
                    if active_disc_type == "residential"
                    else ["", "중앙공급", "개별공급"]
                )
                _sync_select("난방 공급방식", "heating_supply", hs_opts, disc_state, nonce, "-")
                ho = _sync_select("난방 시설작동", "heating_operation", ["", "정상", "수선 필요"], disc_state, nonce, "-")
                if ho == "수선 필요":
                    _sync_text("난방 수선 내용", "heating_repair_note", disc_state, nonce)
            with h2:
                hf = _sync_select(
                    "난방 연료 종류",
                    "heating_fuel",
                    ["", "도시가스", "기름", "프로판가스", "연탄", "그 밖의 종류"],
                    disc_state,
                    nonce,
                    "-",
                )
                if hf == "그 밖의 종류":
                    _sync_text("기타 연료 종류", "heating_fuel_other", disc_state, nonce)
                _sync_text("보일러 사용연한", "heating_years", disc_state, nonce, "예: 5년")
                _sync_checkbox("사용연한 확인불가", "heating_years_unknown", disc_state, nonce)
            with h3:
                ev = _sync_select("승강기", "elevator_status", ["", "있음", "없음"], disc_state, nonce, "-")
                if ev == "있음":
                    _sync_select("승강기 상태", "elevator_cond", ["", "양호", "불량"], disc_state, nonce, "-")
                dr = _sync_select("배수 상태", "drainage_status", ["", "정상", "수선 필요"], disc_state, nonce, "-")
                if dr == "수선 필요":
                    _sync_text("배수 수선 내용", "drainage_note", disc_state, nonce)

            _sync_text(
                "그 밖의 시설물",
                "other_facilities_note",
                disc_state,
                nonce,
                "예: 홈오토메이션, 오수정화시설, 주차차단기 등",
            )

        # ⑫ 벽면 · 바닥면 · 도배 상태
        with st.expander("⑫ 벽면 · 바닥면 및 도배 상태", expanded=False):
            w1, w2 = st.columns(2, gap="small")
            with w1:
                wc = _sync_select("벽면 균열", "wall_crack", ["", "없음", "있음"], disc_state, nonce, "-")
                if wc == "있음":
                    _sync_text("균열 위치", "wall_crack_loc", disc_state, nonce)
                wl = _sync_select("벽면 누수", "wall_leak", ["", "없음", "있음"], disc_state, nonce, "-")
                if wl == "있음":
                    _sync_text("누수 위치", "wall_leak_loc", disc_state, nonce)
            with w2:
                fl = _sync_select("바닥면 상태", "floor_status", ["", "깨끗함", "보통임", "수리 필요"], disc_state, nonce, "-")
                if fl == "수리 필요":
                    _sync_text("바닥 수리 위치", "floor_loc", disc_state, nonce)
                if active_disc_type == "residential":
                    _sync_select("도배 상태", "wallpaper_status", ["", "깨끗함", "보통임", "도배 필요"], disc_state, nonce, "-")

    # ⑬ 환경조건 및 ⑭ 현장안내
    if active_disc_type == "residential":
        with st.expander("⑬ 환경조건 (일조량 · 소음 · 진동) 및 ⑭ 현장안내", expanded=False):
            e1, e2, e3 = st.columns(3, gap="small")
            with e1:
                sun = _sync_select("일조량", "sunlight_status", ["", "풍부함", "보통임", "불충분"], disc_state, nonce, "-")
                if sun == "불충분":
                    _sync_text("일조 불충분 이유", "sunlight_reason", disc_state, nonce)
            with e2:
                _sync_select("소음", "noise_status", ["", "아주 작음", "보통임", "심한 편임"], disc_state, nonce, "-")
            with e3:
                _sync_select("진동", "vibration_status", ["", "아주 작음", "보통임", "심한 편임"], disc_state, nonce, "-")

            g1, g2 = st.columns(2, gap="small")
            with g1:
                sg = _sync_select(
                    "⑭ 현장안내자 (2026 필수)",
                    "showing_guide",
                    ["", "개업공인중개사", "소속공인중개사", "중개보조원", "해당 없음"],
                    disc_state,
                    nonce,
                )
            with g2:
                if sg == "중개보조원":
                    _sync_select(
                        "중개보조원 신분고지 여부 (필수)",
                        "assistant_notified",
                        ["", "예", "아니오"],
                        disc_state,
                        nonce,
                    )

    # ==================== Ⅲ. 중개보수 및 실비 산출내역 ====================
    st.markdown("##### Ⅲ. 중개보수 및 실비 산출내역")
    with st.expander("Ⅲ. 중개보수 요율 · 실비 · 산출내역 · 지급시기", expanded=True):
        dep_val = int(live_form.get("deposit", 0) or 0)
        rent_val = int(live_form.get("monthly_rent", 0) or 0)
        fc1, fc2, fc3 = st.columns(3, gap="small")
        with fc1:
            rate_k = f"dfull_{nonce}_fee_rate_pct"
            if rate_k not in st.session_state:
                st.session_state[rate_k] = float(
                    disc_state.get("fee_rate_pct", 0.4 if active_disc_type == "residential" else 0.9)
                )
            rate_v = st.number_input(
                "협의 요율 (%)",
                min_value=0.0,
                max_value=5.0,
                step=0.05,
                format="%.2f",
                key=rate_k,
            )
            disc_state["fee_rate_pct"] = rate_v
            st.session_state[f"d_{nonce}_fee_rate_pct"] = rate_v
        with fc2:
            man_k = f"dfull_{nonce}_fee_manual_amount"
            if man_k not in st.session_state:
                st.session_state[man_k] = int(disc_state.get("fee_manual_amount", 0) or 0)
            man_v = st.number_input(
                "협의 정액 (직접입력, 원)",
                min_value=0,
                step=10_000,
                key=man_k,
                help="0이면 거래금액 × 요율로 자동 산출됩니다.",
            )
            disc_state["fee_manual_amount"] = man_v
            st.session_state[f"d_{nonce}_fee_manual_amount"] = man_v
        with fc3:
            exp_k = f"dfull_{nonce}_actual_expenses"
            if exp_k not in st.session_state:
                st.session_state[exp_k] = int(disc_state.get("actual_expenses", 0) or 0)
            exp_v = st.number_input(
                "실비 (원)",
                min_value=0,
                step=10_000,
                key=exp_k,
            )
            disc_state["actual_expenses"] = exp_v
            st.session_state[f"d_{nonce}_actual_expenses"] = exp_v

        fn1, fn2 = st.columns(2, gap="small")
        with fn1:
            _sync_text("실비 산출내역", "actual_expenses_note", disc_state, nonce, "예: 권리관계 확인 실비")
        with fn2:
            _sync_text("중개보수 지급시기", "fee_payment_timing", disc_state, nonce, "예: 잔금 지급일")

        fee_preview = calculate_brokerage_fee(
            disc_type=active_disc_type,
            deal_mode=active_deal_mode,
            deposit_or_price=dep_val,
            monthly_rent=rent_val,
            rate_pct=float(disc_state.get("fee_rate_pct") or 0.0),
            actual_expenses=int(disc_state.get("actual_expenses") or 0),
            manual_fee=int(disc_state.get("fee_manual_amount") or 0),
        )
        if fee_preview["formula"]:
            st.success(f"📊 {fee_preview['cap_desc']}  \n산출내역: **{fee_preview['formula']}** · 합계 **{fee_preview['total_amount']:,}원**")
        else:
            st.caption(f"ℹ️ {fee_preview['cap_desc']} (계약서 ② 거래금액 입력 시 자동 산출됩니다)")

    st.session_state["_disclosure_data"] = dict(disc_state)
    return disc_state
