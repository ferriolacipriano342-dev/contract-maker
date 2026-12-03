"""REALTY FLOW 대용량 계약서함 독립 모듈 (data/contracts.db 연동).

- 수백 건 이상의 계약서를 유형/상태/키워드로 빠르게 검색·필터링
- st.dataframe(..., on_select="rerun", selection_mode="single-row", use_container_width=True) 기반 고속 목록
- 행 선택 시 @st.dialog("계약서 전체 보기", width="large") 팝업에서 전체 A4 미리보기 + [불러와 수정 / 복사 / PDF / 삭제]
- 전체 계약서 JSON 백업 및 복원 기능 포함
"""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Callable

import streamlit as st
import streamlit.components.v1 as components

from utils.doc_generator import generate_pdf, render_html
from utils.formatter import (
    CONTRACT_TYPE_META,
    build_contract_context,
    get_type_meta,
    substitute_clause_variables,
)
from utils.storage import (
    delete_contract,
    generate_contract_id,
    list_contracts,
    load_contract,
    save_contract,
)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()[:10]
    return str(obj)


def export_contracts_backup_json() -> tuple[bytes, int]:
    """SQLite DB에 저장된 전체 계약서를 UTF-8 JSON 백업 바이트로 직렬화한다."""
    rows = list_contracts()
    exported_items: list[dict[str, Any]] = []
    for r in rows:
        meta, payload, _ = load_contract(r["id"])
        if meta and isinstance(payload, dict):
            exported_items.append(
                {
                    "id": meta["id"],
                    "contract_type": meta["contract_type"],
                    "contract_type_label": meta["contract_type_label"],
                    "status": meta["status"],
                    "payload": payload,
                }
            )
    envelope = {
        "app": "REALTY FLOW",
        "backup_version": 1,
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(exported_items),
        "contracts": exported_items,
    }
    raw = json.dumps(envelope, ensure_ascii=False, indent=2, default=_json_default).encode("utf-8")
    return raw, len(exported_items)


def restore_contracts_backup_json(json_bytes: bytes) -> tuple[bool, str]:
    """백업된 JSON 파일에서 계약서들을 안전하게 복원(중복 ID는 덮어쓰기 업데이트)한다."""
    if not json_bytes:
        return False, "업로드된 JSON 파일이 비어 있습니다."
    try:
        parsed = json.loads(json_bytes.decode("utf-8"))
        items = parsed.get("contracts") if isinstance(parsed, dict) else parsed
        if not isinstance(items, list):
            return False, "올바른 REALTY FLOW 계약서 백업 JSON 형식이 아닙니다."
        restored_cnt = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("id") or generate_contract_id()).strip()
            ctype = str(item.get("contract_type") or "nursing_home_transfer").strip()
            clabel = str(item.get("contract_type_label") or get_type_meta(ctype).get("short_label", ctype)).strip()
            status = str(item.get("status") or "draft").strip()
            payload = item.get("payload")
            if not isinstance(payload, dict) or "form_data" not in payload:
                continue
            save_contract(
                contract_id=cid,
                contract_type=ctype,
                contract_type_label=clabel,
                status=status if status in ("draft", "completed") else "draft",
                payload=payload,
            )
            restored_cnt += 1
        if restored_cnt == 0:
            return False, "복원할 수 있는 유효한 계약서 항목이 파일에 없습니다."
        return True, f"✅ 총 {restored_cnt}건의 계약서를 DB에 안전하게 복원했습니다."
    except Exception as exc:
        return False, f"JSON 백업 복원 중 오류가 발생했습니다: {type(exc).__name__}: {exc}"


def _build_archive_contract_context(
    meta: dict[str, Any],
    payload: dict[str, Any],
    clauses_lib: dict[str, Any],
) -> dict[str, Any]:
    """저장된 계약서 payload로부터 A4 미리보기·PDF 생성용 컨텍스트를 복원한다."""
    contract_type = str(meta.get("contract_type") or "nursing_home_transfer")
    type_cfg = (
        clauses_lib.get(contract_type)
        or (clauses_lib.get("contract_types") or {}).get(contract_type)
        or {}
    )
    t_meta = get_type_meta(contract_type)

    form_data = dict(payload.get("form_data") or {})
    clause_state = payload.get("clause_state") or {}
    custom_map = payload.get("custom_clauses_by_type") or {}
    rendered_clauses: list[str] = []

    for clause in type_cfg.get("clauses", []):
        cid = clause["id"]
        c_entry = clause_state.get(cid)
        if isinstance(c_entry, dict):
            checked = bool(c_entry.get("checked", False))
            tpl_txt = str(c_entry.get("template") or clause.get("template", ""))
            vars_dict = c_entry.get("variables") or {}
        else:
            checked = False
            tpl_txt = str(clause.get("template", ""))
            vars_dict = {}
        if checked and tpl_txt.strip():
            rendered_clauses.append(substitute_clause_variables(tpl_txt, vars_dict))

    for custom_txt in custom_map.get(contract_type, []):
        if str(custom_txt).strip():
            rendered_clauses.append(str(custom_txt).strip())

    form_payload = dict(form_data)
    form_payload["doc_id"] = meta["id"]
    form_payload["contract_type"] = contract_type
    form_payload["contract_type_label"] = type_cfg.get("label") or meta.get("contract_type_label", "")
    form_payload["form_title"] = type_cfg.get("form_title") or t_meta.get("form_title", "계약서")
    form_payload["color_mode"] = payload.get("color_mode", "color")
    form_payload["draft_mode"] = bool(payload.get("draft_mode", False))
    form_payload["blank_form_mode"] = False
    form_payload["interim_date"] = form_data.get("interim_date") if form_data.get("use_interim_date") else None
    form_payload["rendered_clauses"] = rendered_clauses
    return build_contract_context(form_payload)


@st.dialog("계약서 전체 보기", width="large")
def _open_contract_detail_dialog(
    contract_id: str,
    clauses_lib: dict[str, Any],
    on_load_contract: Callable[[str, str, str, dict[str, Any]], None],
) -> None:
    """저장된 계약서 상세 보기 모달 (전체 화면 A4 미리보기 + 불러와 수정 / 복사 / PDF / 삭제)."""
    meta, payload, attachments = load_contract(contract_id)
    if not meta or not isinstance(payload, dict):
        st.warning("선택한 계약서를 찾을 수 없습니다(이미 삭제되었을 수 있습니다).")
        return

    status_badge = "✅ 최종 저장" if meta.get("status") == "completed" else "💾 임시저장"
    dep_amt = int(meta.get("deposit_amount") or 0)
    dep_str = f"{dep_amt:,}원" if dep_amt > 0 else "미입력"

    st.markdown(
        f"#### {meta.get('title') or meta['id']}\n"
        f"`{meta['id']}` · **{status_badge}** · {meta.get('contract_type_label', '')} · "
        f"금액: **{dep_str}** · 증빙 {len(attachments)}건 · 최종 수정: {str(meta.get('updated_at', ''))[:16]}"
    )

    context = _build_archive_contract_context(meta, payload, clauses_lib)
    preview_html = render_html(context, include_print_toolbar=False)

    # 4개 핵심 액션 버튼 (PC·스마트폰 터치 최적화)
    a1, a2, a3, a4 = st.columns(4)
    with a1:
        if st.button("✏️ 불러와 수정", key=f"arch_dlg_edit_{contract_id}", type="primary", use_container_width=True):
            st.session_state["rf_main_menu"] = "editor"
            on_load_contract(meta["id"], meta["contract_type"], meta["status"], payload)
            st.toast(f"📂 계약서를 불러왔습니다: {meta['id']}")
            st.rerun()

    with a2:
        if st.button("📋 복사본 생성", key=f"arch_dlg_dup_{contract_id}", use_container_width=True):
            new_cid = generate_contract_id()
            save_contract(
                contract_id=new_cid,
                contract_type=meta["contract_type"],
                contract_type_label=meta["contract_type_label"],
                status="draft",
                payload=payload,
            )
            st.session_state["rf_main_menu"] = "editor"
            on_load_contract(new_cid, meta["contract_type"], "draft", payload)
            st.toast(f"📋 복사본이 생성되어 작성 화면으로 열렸습니다: {new_cid}")
            st.rerun()

    with a3:
        pdf_bytes, pdf_msg = generate_pdf(context)
        fname_base = f"{meta['id']}_{str(meta.get('contract_type_label', '계약서')).replace(' ', '_')}"
        if pdf_bytes is not None:
            st.download_button(
                "📄 PDF 저장",
                data=pdf_bytes,
                file_name=f"{fname_base}.pdf",
                mime="application/pdf",
                key=f"arch_dlg_pdf_{contract_id}",
                use_container_width=True,
            )
        else:
            st.download_button(
                "🖨️ 인쇄용 HTML",
                data=preview_html.encode("utf-8"),
                file_name=f"{fname_base}.html",
                mime="text/html",
                key=f"arch_dlg_html_{contract_id}",
                use_container_width=True,
                help=pdf_msg,
            )

    with a4:
        confirm_key = f"arch_dlg_del_confirm_{contract_id}"
        if not st.session_state.get(confirm_key):
            if st.button("🗑️ 삭제", key=f"arch_dlg_del_{contract_id}", use_container_width=True):
                st.session_state[confirm_key] = True
                st.rerun()
        else:
            if st.button("⚠️ 삭제 확정", key=f"arch_dlg_del_yes_{contract_id}", type="primary", use_container_width=True):
                delete_contract(contract_id)
                st.session_state.pop(confirm_key, None)
                st.session_state["rf_archive_last_selected_id"] = ""
                if st.session_state.get("current_contract_id") == contract_id:
                    st.session_state["current_contract_status"] = "unsaved"
                st.toast(f"🗑️ 계약서({contract_id})가 삭제되었습니다.")
                st.rerun()

    st.markdown("---")
    # A4 전체 미리보기 (스마트폰 가로 폭 대응)
    h = 1150 if not context.get("is_annex") else 2150
    if hasattr(st, "iframe"):
        st.iframe(preview_html, height=h)
    else:
        components.html(preview_html, height=h, scrolling=True)


def render_contract_archive(
    clauses_lib: dict[str, Any],
    on_load_contract: Callable[[str, str, str, dict[str, Any]], None],
    on_new_contract: Callable[[], None],
) -> None:
    """메인 뷰: 📂 저장된 계약서함 (대용량 검색·필터·st.dataframe 단일행 선택·모달·JSON 백업/복원)."""
    st.markdown("### 📂 저장된 계약서함")
    st.caption("목록에서 원하는 계약서 행을 클릭하면 전체 화면 팝업으로 확인하고 [불러와 수정 · 복사 · PDF · 삭제]할 수 있습니다.")

    all_rows = list_contracts()
    total_cnt = len(all_rows)
    completed_cnt = sum(1 for r in all_rows if r.get("status") == "completed")
    draft_cnt = total_cnt - completed_cnt

    # 상단 요약 + 새 계약서 / JSON 백업·복원 바
    m1, m2, m3, m4 = st.columns([1.0, 1.0, 1.0, 1.2])
    with m1:
        st.metric("전체 계약서", f"{total_cnt}건")
    with m2:
        st.metric("최종 저장", f"{completed_cnt}건")
    with m3:
        st.metric("임시저장", f"{draft_cnt}건")
    with m4:
        st.markdown("<div style='height:0.6rem;'></div>", unsafe_allow_html=True)
        if st.button("➕ 새 계약서 작성", key="arch_btn_new_contract", type="primary", use_container_width=True):
            on_new_contract()
            st.session_state["rf_main_menu"] = "editor"
            st.rerun()

    # 검색 및 필터 바
    f1, f2, f3 = st.columns([1.2, 0.9, 1.9])
    type_options = ["all"] + list(CONTRACT_TYPE_META.keys())
    with f1:
        selected_type_filter = st.selectbox(
            "계약 유형 필터",
            options=type_options,
            format_func=lambda k: "전체 유형" if k == "all" else CONTRACT_TYPE_META[k]["short_label"],
            key="arch_type_filter",
        )
    with f2:
        selected_status_filter = st.selectbox(
            "저장 상태",
            options=["all", "completed", "draft"],
            format_func=lambda k: {"all": "전체 상태", "completed": "✅ 최종 저장", "draft": "💾 임시저장"}[k],
            key="arch_status_filter",
        )
    with f3:
        keyword = st.text_input(
            "통합 검색 (소재지·시설명·성명·계약ID)",
            placeholder="예: 남양주, 홍길동, 요양원, CT-...",
            key="arch_search_query",
        )

    filtered = list_contracts(
        contract_type_filter=selected_type_filter,
        search_query=keyword,
        status_filter=selected_status_filter,
    )

    if not filtered:
        st.info("조건에 해당하는 저장된 계약서가 없습니다. '📝 계약서 작성'에서 계약서를 임시저장 또는 최종 저장해 보세요.")
    else:
        table_data = []
        for row in filtered:
            dep = int(row.get("deposit_amount") or 0)
            p1 = str(row.get("party1_name") or "").strip()
            p2 = str(row.get("party2_name") or "").strip()
            parties = f"{p1 or '-'} ↔ {p2 or '-'}"
            table_data.append(
                {
                    "상태": "✅ 최종" if row.get("status") == "completed" else "💾 임시",
                    "계약 유형": row.get("contract_type_label", ""),
                    "제목 / 소재지": row.get("title") or row.get("address") or "-",
                    "당사자": parties,
                    "금액": f"{dep:,}원" if dep > 0 else "-",
                    "계약일": str(row.get("contract_date") or "-")[:10],
                    "증빙": f"{int(row.get('attachment_count') or 0)}건",
                    "최종 수정": str(row.get("updated_at") or "")[:16],
                    "문서 ID": row.get("id", ""),
                }
            )

        event = st.dataframe(
            table_data,
            key="arch_contracts_df",
            on_select="rerun",
            selection_mode="single-row",
            use_container_width=True,
            hide_index=True,
        )

        selected_indices = []
        try:
            selected_indices = list(event.selection.rows)  # type: ignore[attr-defined]
        except Exception:
            if isinstance(event, dict):
                selected_indices = list((event.get("selection") or {}).get("rows") or [])

        if selected_indices:
            sel_idx = selected_indices[0]
            if 0 <= sel_idx < len(filtered):
                sel_id = filtered[sel_idx]["id"]
                # 같은 행 클릭으로 이미 열었다가 닫은 뒤 재오픈할 수 있도록 전용 버튼도 함께 제공
                reopen_c1, reopen_c2 = st.columns([2.5, 1.5])
                with reopen_c1:
                    st.caption(f"선택된 계약서: **{filtered[sel_idx].get('title') or sel_id}** (`{sel_id}`)")
                with reopen_c2:
                    manual_open = st.button(
                        "🔍 선택한 계약서 전체 보기",
                        key="arch_btn_reopen_selected",
                        type="primary",
                        use_container_width=True,
                    )

                prev_opened = st.session_state.get("rf_archive_last_selected_id", "")
                if manual_open or sel_id != prev_opened:
                    st.session_state["rf_archive_last_selected_id"] = sel_id
                    _open_contract_detail_dialog(sel_id, clauses_lib, on_load_contract)
        else:
            st.session_state["rf_archive_last_selected_id"] = ""

    # JSON 전체 백업 및 복원 섹션
    st.markdown("---")
    with st.expander("💾 전체 계약서 JSON 백업 · 복원 (PC↔스마트폰 데이터 이전)", expanded=False):
        st.caption(
            "SQLite DB에 저장된 모든 계약서를 JSON 파일 하나로 안전하게 백업하거나, "
            "다른 기기에서 백업한 JSON 파일을 올려 일괄 복원할 수 있습니다."
        )
        bk1, bk2 = st.columns(2)
        with bk1:
            backup_bytes, backup_cnt = export_contracts_backup_json()
            today_tag = datetime.now().strftime("%Y%m%d_%H%M")
            st.download_button(
                f"⬇️ 전체 계약서 JSON 백업 ({backup_cnt}건)",
                data=backup_bytes,
                file_name=f"REALTY_FLOW_계약서백업_{today_tag}.json",
                mime="application/json",
                key="arch_btn_json_backup",
                use_container_width=True,
                type="primary",
            )
        with bk2:
            up_json = st.file_uploader(
                "JSON 백업 파일 선택 (.json)",
                type=["json"],
                key="arch_json_restore_uploader",
                label_visibility="collapsed",
            )
            if st.button(
                "⬆️ 선택한 JSON 백업 복원",
                key="arch_btn_json_restore",
                disabled=up_json is None,
                use_container_width=True,
            ):
                if up_json is not None:
                    ok_r, msg_r = restore_contracts_backup_json(up_json.getvalue())
                    if ok_r:
                        st.success(msg_r)
                        st.rerun()
                    else:
                        st.error(msg_r)
