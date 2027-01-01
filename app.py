"""부동산·요양원 통합 계약서 작성 및 출력 웹 앱 (3단계: 실무 완성형).

- 6대 정식 A4 서식(전세·매매·월세·상가·요양원·권리금) + 주요사항 큰 글씨 강조 + 컬러/흑백 출력 모드
- 로컬 SQLite DB(data/contracts.db) 임시저장 / 최종 누적 저장 / 사이드바 목록·검색·복사·삭제
- 증빙서류 카메라 촬영 & 갤러리 업로드 보관(data/attachments/{계약ID}/) + Gemini AI 자동 채우기
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from modules import app_branding, clause_uploader, contract_archive, dashboard_tools, disclosure_full_editor, law_api, party_helpers
from utils.ai_extractor import (
    delete_gemini_api_key_from_secrets,
    extract_contract_fields_from_documents,
    generate_legal_clauses_from_text,
    get_gemini_api_key,
    mask_api_key,
    save_gemini_api_key_to_secrets,
)
from utils.disclosure import (
    DISCLOSURE_TYPE_META,
    build_disclosure_context,
    calculate_brokerage_fee,
    get_deal_mode,
    get_default_disclosure_type,
    get_default_subtypes,
    get_default_tax_rates,
    get_empty_disclosure_data,
    get_normal_preset_disclosure_data,
    validate_disclosure_compliance,
)
from utils.doc_generator import (
    HWPX_PLACEHOLDER_GUIDE,
    ensure_templates,
    generate_bundle_pdf,
    generate_disclosure_pdf,
    generate_docx,
    generate_hwpx,
    generate_pdf,
    has_custom_hwpx_template,
    render_bundle_html,
    render_disclosure_html,
    render_html,
    reset_custom_hwpx_template,
    save_custom_hwpx_template,
)
from utils.formatter import (
    APARTMENT_TYPES,
    CONTRACT_TYPE_META,
    JEONSE_TYPES,
    MAX_INLINE_CLAUSE_COUNT,
    MAX_INLINE_CLAUSE_LINES,
    MULTI_FAMILY_TYPES,
    OFFICETEL_TYPES,
    RESIDENTIAL_LEASE_TYPES,
    SALE_BUILDING_TYPES,
    WOLSE_TYPES,
    build_contract_context,
    calculate_balance,
    calculate_lease_duration,
    expand_clauses_library,
    format_date_kr,
    format_price_per_pyeong,
    format_pyeong,
    format_won,
    get_type_meta,
    number_to_korean,
    resolve_smart_clause_placeholders,
    substitute_clause_variables,
)
from utils.storage import (
    ATTACHMENT_CATEGORIES,
    delete_attachment,
    delete_contract,
    ensure_contract_record_exists,
    generate_contract_id,
    init_db,
    list_attachments,
    list_contracts,
    load_contract,
    read_attachment_bytes,
    save_attachment,
    save_contract,
)

BASE_DIR = Path(__file__).resolve().parent
CLAUSES_PATH = BASE_DIR / "data" / "clauses.json"

# 계약 유형별 시그니처 카테고리 테마 컬러 (A4 디지털 서식과 UI 선택 카드 100% 통일)
CONTRACT_TYPE_THEMES: dict[str, dict[str, str]] = {
    "nursing_home_transfer": {
        "category": "🏥 요양시설",
        "primary": "#1E3A5F",
        "hover": "#152B47",
        "soft_bg": "#F1F5F9",
        "badge_bg": "#F5ECD7",
    },
    "apartment_sale": {
        "category": "🏢 주거 · 아파트",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "apartment_jeonse": {
        "category": "🏢 주거 · 아파트",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "apartment_wolse": {
        "category": "🏢 주거 · 아파트",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "real_estate_sale": {
        "category": "🏠 주거 · 주택",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "housing_jeonse": {
        "category": "🏠 주거 · 주택",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "housing_wolse": {
        "category": "🏠 주거 · 주택",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "multi_family_sale": {
        "category": "🏘️ 주거 · 다가구주택",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "multi_family_jeonse": {
        "category": "🏘️ 주거 · 다가구주택",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "multi_family_wolse": {
        "category": "🏘️ 주거 · 다가구주택",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "officetel_sale": {
        "category": "🏙️ 주거 · 오피스텔",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "officetel_jeonse": {
        "category": "🏙️ 주거 · 오피스텔",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "officetel_wolse": {
        "category": "🏙️ 주거 · 오피스텔",
        "primary": "#1D4ED8",
        "hover": "#1E40AF",
        "soft_bg": "#EFF6FF",
        "badge_bg": "#DBEAFE",
    },
    "commercial_sale": {
        "category": "🏪 상가 · 매매",
        "primary": "#047857",
        "hover": "#065F46",
        "soft_bg": "#ECFDF5",
        "badge_bg": "#D1FAE5",
    },
    "commercial_lease": {
        "category": "🏪 상가 · 임대차",
        "primary": "#047857",
        "hover": "#065F46",
        "soft_bg": "#ECFDF5",
        "badge_bg": "#D1FAE5",
    },
    "premium_rights": {
        "category": "🏪 상가 · 권리금",
        "primary": "#047857",
        "hover": "#065F46",
        "soft_bg": "#ECFDF5",
        "badge_bg": "#D1FAE5",
    },
    "farmland_sale": {
        "category": "🌾 토지 · 농지",
        "primary": "#15803D",
        "hover": "#166534",
        "soft_bg": "#F0FDF4",
        "badge_bg": "#DCFCE7",
    },
    "land_sale": {
        "category": "⛰️ 토지 · 일반",
        "primary": "#15803D",
        "hover": "#166534",
        "soft_bg": "#F0FDF4",
        "badge_bg": "#DCFCE7",
    },
    "land_lease": {
        "category": "🌳 토지 · 임대차",
        "primary": "#15803D",
        "hover": "#166534",
        "soft_bg": "#F0FDF4",
        "badge_bg": "#DCFCE7",
    },
}

APP_ICON_PATH = app_branding.ensure_app_icon(BASE_DIR / "realty_flow_icon.png")

st.set_page_config(
    page_title="REALTY FLOW",
    page_icon=str(APP_ICON_PATH),
    layout="wide",
    initial_sidebar_state="auto",
)

st.markdown(
    """
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Montserrat:wght@600;700;800&family=Noto+Sans+KR:wght@400;500;700;800&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap" />
    <link rel="stylesheet" as="style" crossorigin href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css" />
    <style>
      html, body, .stApp {
        font-family: 'Pretendard', 'Noto Sans KR', 'Malgun Gothic', '맑은 고딕', sans-serif;
      }
      .block-container {
        padding-top: 0.45rem !important;
        padding-bottom: 1.5rem !important;
        padding-left: 1rem !important;
        padding-right: 1rem !important;
        max-width: 100% !important;
      }
      /* ==================== REALTY FLOW 슬림 모던 럭셔리 헤더 ==================== */
      .app-header-bar {
        position: relative;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        text-align: center;
        padding: 0.48rem 1rem 0.44rem 1rem;
        border-radius: 11px;
        background: linear-gradient(135deg, #0f172a 0%, #172136 52%, #1e293b 100%);
        border: 1px solid rgba(197, 164, 103, 0.28);
        border-bottom: 2px solid rgba(197, 164, 103, 0.72);
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.14);
        color: #f8fafc;
        margin-bottom: 0.42rem;
        overflow: hidden;
      }
      .app-header-bar::before {
        content: "";
        position: absolute;
        top: 0;
        left: 0;
        right: 0;
        height: 2px;
        background: linear-gradient(90deg, transparent 0%, rgba(197, 164, 103, 0.65) 50%, transparent 100%);
      }
      .app-header-title {
        margin: 0;
        font-family: 'Montserrat', 'Plus Jakarta Sans', sans-serif !important;
        font-size: 1.42rem;
        font-weight: 800;
        letter-spacing: 0.16em;
        padding-left: 0.16em;
        line-height: 1.15;
        color: #ffffff;
        white-space: nowrap;
      }
      .app-header-divider {
        width: 44px;
        height: 1.5px;
        margin: 0.22rem auto 0.2rem auto;
        background: linear-gradient(90deg, transparent 0%, #c5a467 50%, transparent 100%);
      }
      .app-header-sub {
        margin: 0;
        font-family: 'Pretendard', 'Noto Sans KR', sans-serif;
        font-size: 0.75rem;
        font-weight: 500;
        color: #94a3b8;
        letter-spacing: 0.03em;
        line-height: 1.3;
      }
      /* 우측 미리보기 전용 1줄 툴바 & 반응형 컨테이너 */
      .st-key-preview_pane,
      .st-key-preview_iframe_box {
        max-width: 100% !important;
        overflow-x: auto !important;
      }
      .st-key-preview_top_toolbar {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-radius: 10px;
        padding: 0.3rem 0.55rem;
        margin-bottom: 0.35rem;
      }
      .st-key-preview_pdf_direct_btn {
        margin-top: 0.32rem;
      }
      .st-key-preview_pdf_direct_btn [data-testid="stDownloadButton"] button {
        background: linear-gradient(135deg, #047857 0%, #059669 55%, #10b981 100%) !important;
        color: #ffffff !important;
        border: 1px solid #34d399 !important;
        border-radius: 10px !important;
        min-height: 46px !important;
        padding: 0.55rem 1rem !important;
        box-shadow: 0 4px 12px rgba(5, 150, 105, 0.28) !important;
      }
      .st-key-preview_pdf_direct_btn [data-testid="stDownloadButton"] button:hover {
        background: linear-gradient(135deg, #065f46 0%, #047857 55%, #059669 100%) !important;
        border-color: #6ee7b7 !important;
        box-shadow: 0 6px 16px rgba(5, 150, 105, 0.38) !important;
      }
      .st-key-preview_pdf_direct_btn [data-testid="stDownloadButton"] button p,
      .st-key-preview_pdf_direct_btn [data-testid="stDownloadButton"] button span {
        color: #ffffff !important;
        font-size: 1rem !important;
        font-weight: 800 !important;
        letter-spacing: -0.01em !important;
      }
      .st-key-top_slim_bar {
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 11px;
        padding: 0.36rem 0.55rem;
        margin-bottom: 0.45rem;
        box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
      }
      /* ==================== 좌측 사이드바 대형 럭셔리 부동산 유형 선택 버튼 ==================== */
      .st-key-sb_prop_hero_wrap {
        margin-top: 0.12rem;
        margin-bottom: 0.18rem;
      }
      .st-key-sb_prop_hero_wrap [data-testid="stButton"] button {
        background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 52%, #2563eb 100%) !important;
        color: #ffffff !important;
        border: 1px solid rgba(147, 197, 253, 0.45) !important;
        border-radius: 12px !important;
        min-height: 54px !important;
        padding: 0.65rem 0.9rem !important;
        box-shadow: 0 8px 18px rgba(30, 58, 138, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.22) !important;
        transition: all 0.18s ease !important;
      }
      .st-key-sb_prop_hero_wrap [data-testid="stButton"] button:hover {
        background: linear-gradient(135deg, #1e293b 0%, #1d4ed8 50%, #3b82f6 100%) !important;
        border-color: rgba(191, 219, 254, 0.78) !important;
        box-shadow: 0 10px 22px rgba(37, 99, 235, 0.36), inset 0 1px 0 rgba(255, 255, 255, 0.28) !important;
        transform: translateY(-1px);
      }
      .st-key-sb_prop_hero_wrap [data-testid="stButton"] button p,
      .st-key-sb_prop_hero_wrap [data-testid="stButton"] button span {
        color: #ffffff !important;
        font-size: 1.02rem !important;
        font-weight: 800 !important;
        letter-spacing: -0.01em !important;
      }
      .sb-prop-current-pill {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 6px;
        background: linear-gradient(90deg, #eff6ff 0%, #f8fafc 100%);
        border: 1px solid #bfdbfe;
        border-left: 3.5px solid #2563eb;
        border-radius: 9px;
        padding: 6px 10px;
        margin-top: -2px;
        margin-bottom: 4px;
        font-size: 0.81rem;
        line-height: 1.3;
      }
      .sb-prop-pill-k {
        color: #475569;
        font-weight: 700;
        flex-shrink: 0;
      }
      .sb-prop-pill-v {
        color: #1e3a8a;
        font-weight: 800;
        text-align: right;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .st-key-sb_prop_panel {
        background: #f8fafc;
        border: 1.5px solid #93c5fd;
        border-radius: 12px;
        padding: 0.65rem 0.65rem 0.45rem 0.65rem;
        margin-top: 2px;
        margin-bottom: 0.35rem;
        box-shadow: 0 4px 12px rgba(30, 58, 138, 0.08);
      }
      .st-key-sb_prop_panel label p {
        font-size: 0.78rem !important;
        font-weight: 800 !important;
        color: #1e3a8a !important;
      }
      /* ==================== 좌측 사이드바 확인·설명 근거자료 체크 하위메뉴 ==================== */
      .st-key-sb_ev_toggle_wrap {
        margin-top: 0.08rem;
        margin-bottom: 0.16rem;
      }
      .st-key-sb_ev_toggle_wrap [data-testid="stButton"] button {
        background: linear-gradient(135deg, #f8fafc 0%, #eff6ff 100%) !important;
        color: #1e3a8a !important;
        border: 1.5px solid #93c5fd !important;
        border-radius: 10px !important;
        min-height: 44px !important;
        font-weight: 800 !important;
        box-shadow: 0 2px 6px rgba(30, 58, 138, 0.08) !important;
      }
      .st-key-sb_ev_toggle_wrap [data-testid="stButton"] button:hover {
        background: #dbeafe !important;
        border-color: #2563eb !important;
      }
      .st-key-sb_ev_panel {
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-left: 3.5px solid #2563eb;
        border-radius: 10px;
        padding: 0.55rem 0.6rem 0.5rem 0.6rem;
        margin-top: 2px;
        margin-bottom: 0.35rem;
      }
      .st-key-sb_ev_panel [data-testid="stCheckbox"] label p {
        font-size: 0.77rem !important;
        font-weight: 600 !important;
        color: #1e293b !important;
        line-height: 1.25 !important;
      }
      /* ==================== 좌측 사이드바 확인·설명서 전체 항목 체크 전용 버튼 ==================== */
      .st-key-sb_disc_full_wrap {
        margin-top: 0.08rem;
        margin-bottom: 0.22rem;
      }
      .st-key-sb_disc_full_wrap [data-testid="stButton"] button {
        background: linear-gradient(135deg, #065f46 0%, #047857 52%, #059669 100%) !important;
        color: #ffffff !important;
        border: 1px solid rgba(167, 243, 208, 0.45) !important;
        border-radius: 11px !important;
        min-height: 46px !important;
        font-weight: 800 !important;
        box-shadow: 0 5px 14px rgba(6, 95, 70, 0.24) !important;
        transition: all 0.16s ease !important;
      }
      .st-key-sb_disc_full_wrap [data-testid="stButton"] button:hover {
        background: linear-gradient(135deg, #047857 0%, #059669 52%, #10b981 100%) !important;
        transform: translateY(-1px);
        box-shadow: 0 8px 18px rgba(5, 150, 105, 0.30) !important;
      }
      .st-key-sb_disc_full_wrap [data-testid="stButton"] button p,
      .st-key-sb_disc_full_wrap [data-testid="stButton"] button span {
        color: #ffffff !important;
        font-size: 0.93rem !important;
        font-weight: 800 !important;
      }
      /* ==================== 메인 상단 1줄 툴바 내 간결한 현재 유형 뱃지 ==================== */
      .main-active-type-badge {
        display: flex;
        align-items: center;
        gap: 6px;
        min-height: 38px;
        padding: 0.32rem 0.72rem;
        border-radius: 9px;
        border: 1.5px solid #bfdbfe;
        background: #eff6ff;
        color: #1e3a8a;
        font-size: 0.84rem;
        line-height: 1.25;
        overflow: hidden;
        white-space: nowrap;
      }
      .main-active-type-prefix {
        font-size: 0.74rem;
        font-weight: 700;
        color: #475569;
        flex-shrink: 0;
      }
      .main-active-type-value {
        font-weight: 800;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .preview-doc-id-mini {
        font-size: 0.72rem;
        color: #64748b;
        font-weight: 600;
        text-align: right;
        white-space: nowrap;
        margin-bottom: 2px;
      }
      /* 데스크탑·스마트폰 공통: 버튼 글자 세로 깨짐 방지 + 44px 터치 타겟 */
      [data-testid="stButton"] button,
      [data-testid="stDownloadButton"] button,
      [data-testid="stLinkButton"] a {
        white-space: nowrap !important;
        word-break: keep-all !important;
      }
      @media (max-width: 768px) {
        .block-container {
          padding-top: 0.35rem !important;
          padding-bottom: 1.2rem !important;
          padding-left: 0.35rem !important;
          padding-right: 0.35rem !important;
        }
        .app-header-bar {
          padding: 0.42rem 0.65rem 0.38rem 0.65rem !important;
          margin-bottom: 0.35rem !important;
        }
        .app-header-title {
          font-size: 1.2rem !important;
        }
        .app-header-sub {
          font-size: 0.7rem !important;
        }
        [data-testid="stButton"] button,
        [data-testid="stDownloadButton"] button,
        [data-testid="stLinkButton"] a {
          min-height: 44px !important;
          font-size: 0.88rem !important;
          padding-left: 0.55rem !important;
          padding-right: 0.55rem !important;
          white-space: nowrap !important;
          word-break: keep-all !important;
        }
        input, textarea, [data-baseweb="select"] > div {
          min-height: 44px !important;
        }
        .st-key-preview_pane,
        .st-key-preview_iframe_box {
          max-width: 100% !important;
          overflow-x: auto !important;
          -webkit-overflow-scrolling: touch !important;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
      }
      /* ==================== 좌측 작성툴 섹션 소제목(Expander) 세련된 컬러 포인트 ==================== */
      .st-key-form_pane [data-testid="stExpander"] {
        border: 1px solid #e2e8f0 !important;
        border-radius: 10px !important;
        overflow: hidden !important;
        background: #ffffff !important;
        box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04) !important;
        margin-bottom: 0.15rem !important;
      }
      .st-key-form_pane [data-testid="stExpander"] details > summary {
        background: #f1f5f9 !important;
        border-left: 4px solid #1e3a5f !important;
        border-radius: 9px !important;
        color: #1e293b !important;
        font-weight: 800 !important;
        transition: background-color 0.16s ease, border-color 0.16s ease !important;
      }
      .st-key-form_pane [data-testid="stExpander"] details > summary:hover {
        background: #e2e8f0 !important;
      }
      .st-key-form_pane [data-testid="stExpander"] details[open] > summary {
        border-radius: 9px 9px 0 0 !important;
        border-bottom: 1px solid #e2e8f0 !important;
      }
      .st-key-form_pane [data-testid="stExpander"] details > summary p,
      .st-key-form_pane [data-testid="stExpander"] details > summary span {
        color: #1e293b !important;
        font-weight: 800 !important;
        letter-spacing: -0.01em !important;
      }
      /* AI 서류 자동 채우기: 연한 라벤더·인디고 틴트 */
      .st-key-sec_ai_att [data-testid="stExpander"] details > summary {
        background: #f5f3ff !important;
        border-left: 4px solid #6366f1 !important;
      }
      .st-key-sec_ai_att [data-testid="stExpander"] details > summary:hover {
        background: #ede9fe !important;
      }
      /* ② 계약내용 및 대금: 연한 블루그레이·아이스블루 틴트 */
      .st-key-sec_pay [data-testid="stExpander"] details > summary {
        background: #eff6ff !important;
        border-left: 4px solid #2563eb !important;
      }
      .st-key-sec_pay [data-testid="stExpander"] details > summary:hover {
        background: #dbeafe !important;
      }
      /* ③ 정밀 특약사항 · AI 특약 생성기: 연한 바이올렛·슬레이트 틴트 */
      .st-key-sec_clause [data-testid="stExpander"] details > summary {
        background: #f5f3ff !important;
        border-left: 4px solid #7c3aed !important;
      }
      .st-key-sec_clause [data-testid="stExpander"] details > summary:hover {
        background: #ede9fe !important;
      }
      /* ④ 당사자 · ⑤ 개업공인중개사: 차분한 쿨 슬레이트 틴트 */
      .st-key-sec_party [data-testid="stExpander"] details > summary,
      .st-key-sec_broker [data-testid="stExpander"] details > summary {
        background: #f8fafc !important;
        border-left: 4px solid #475569 !important;
      }
      .st-key-sec_party [data-testid="stExpander"] details > summary:hover,
      .st-key-sec_broker [data-testid="stExpander"] details > summary:hover {
        background: #f1f5f9 !important;
      }
      /* ⑥ 중개대상물 확인·설명서: 산뜻한 틸·에메랄드 틴트 */
      .st-key-sec_disclosure [data-testid="stExpander"] details > summary {
        background: #f0fdfa !important;
        border-left: 4px solid #0f766e !important;
      }
      .st-key-sec_disclosure [data-testid="stExpander"] details > summary:hover {
        background: #ccfbf1 !important;
      }
      .type-card-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin-bottom: 0.38rem;
      }
      .type-active-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 3px 11px;
        border-radius: 999px;
        color: #ffffff;
        font-size: 0.8rem;
        font-weight: 800;
        letter-spacing: 0.02em;
      }
      .type-hint-badge {
        display: inline-flex;
        align-items: center;
        padding: 2px 9px;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 700;
      }
      .kr-amount-hint {
        font-size: 0.82rem;
        color: #1d4ed8;
        font-weight: 600;
        margin-top: -0.4rem;
        margin-bottom: 0.45rem;
      }
      .doc-id-pill {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 999px;
        background: #f1f5f9;
        border: 1px solid #cbd5e1;
        font-size: 0.82rem;
        font-weight: 600;
        color: #0f172a;
      }
      .sb-card {
        border: 1px solid #e2e8f0;
        border-radius: 8px;
        padding: 0.5rem 0.6rem;
        margin-bottom: 0.4rem;
        background: #ffffff;
      }
      .st-key-font_size_bar {
        background: #f8fafc;
        border: 1px solid #cbd5e1;
        border-radius: 10px;
        padding: 0.25rem 0.75rem;
        margin-bottom: 0.5rem;
      }
      .st-key-font_size_bar [data-testid="stRadio"],
      .st-key-preview_toggle_box [data-testid="stRadio"] {
        display: flex;
        flex-direction: row;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.65rem;
      }
      .st-key-font_size_bar [data-testid="stWidgetLabel"] {
        margin-bottom: 0 !important;
        font-weight: 700 !important;
        color: #1e293b !important;
      }
      /* 연속 카메라 촬영 스튜디오: 세로로 시원하게 확대 + 군더더기 제거 + 강조 저장 버튼 */
      .cam-count-badge {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        width: 100%;
        padding: 0.65rem 1rem;
        border-radius: 12px;
        background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
        color: #ffffff;
        font-size: 1.08rem;
        font-weight: 800;
        letter-spacing: 0.02em;
        margin-bottom: 0.55rem;
        box-shadow: 0 3px 10px rgba(15, 23, 42, 0.14);
      }
      .cam-count-pill {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        background: #f59e0b;
        color: #0f172a;
        font-weight: 900;
      }
      .st-key-camera_studio [data-testid="stCameraInput"] {
        width: 100% !important;
      }
      .st-key-camera_studio [data-testid="stCameraInput"] > div {
        width: 100% !important;
      }
      .st-key-camera_studio [data-testid="stCameraInput"] video,
      .st-key-camera_studio [data-testid="stCameraInput"] img {
        width: 100% !important;
        min-height: 440px !important;
        height: 56vh !important;
        max-height: 68vh !important;
        object-fit: cover !important;
        border-radius: 12px !important;
        background: #0f172a !important;
      }
      .st-key-camera_studio [data-testid="stCameraInputButton"] {
        width: 100% !important;
        min-height: 50px !important;
        font-size: 16px !important;
        font-weight: 800 !important;
        border-radius: 10px !important;
        margin-top: 0.35rem !important;
      }
      .st-key-cam_add_btn_wrap .stButton > button {
        min-height: 54px !important;
        border-radius: 12px !important;
        border: 2px solid #2563eb !important;
        background: #eff6ff !important;
        color: #1d4ed8 !important;
        font-weight: 800 !important;
      }
      .st-key-cam_add_btn_wrap .stButton > button p {
        font-size: 16.5px !important;
        font-weight: 800 !important;
        color: #1d4ed8 !important;
      }
      .st-key-cam_add_btn_wrap .stButton > button:disabled {
        opacity: 0.48 !important;
      }
      .st-key-cam_finish_btn_wrap .stButton > button {
        min-height: 56px !important;
        border-radius: 12px !important;
        border: none !important;
        background: #16a34a !important;
        color: #ffffff !important;
        font-weight: 900 !important;
        box-shadow: 0 4px 12px rgba(22, 163, 74, 0.3) !important;
      }
      .st-key-cam_finish_btn_wrap .stButton > button:hover {
        background: #15803d !important;
      }
      .st-key-cam_finish_btn_wrap .stButton > button p {
        font-size: 17px !important;
        font-weight: 900 !important;
        color: #ffffff !important;
      }
      .st-key-cam_finish_btn_wrap .stButton > button:disabled {
        background: #94a3b8 !important;
        box-shadow: none !important;
      }
      .st-key-cam_thumb_strip [data-testid="stHorizontalBlock"] {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        gap: 0.35rem !important;
      }
      .st-key-cam_thumb_strip [data-testid="stColumn"] {
        flex: 1 1 0% !important;
        min-width: 0 !important;
        width: auto !important;
      }
      .st-key-cam_thumb_strip img {
        border-radius: 8px !important;
        border: 1.5px solid #cbd5e1 !important;
        height: 72px !important;
        object-fit: cover !important;
        width: 100% !important;
      }
      .st-key-cam_thumb_strip .stButton > button {
        min-height: 28px !important;
        height: 28px !important;
        padding: 0 4px !important;
        border-radius: 6px !important;
        background: #fee2e2 !important;
        border: 1px solid #fca5a5 !important;
        color: #b91c1c !important;
      }
      .st-key-cam_thumb_strip .stButton > button p {
        font-size: 12px !important;
        font-weight: 800 !important;
        color: #b91c1c !important;
      }
      /* 전문가용 특약 순서 관리(▲/▼/삭제) 버튼 콤팩트 가로 고정 */
      .st-key-clause_order_list [data-testid="stHorizontalBlock"] {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        gap: 0.28rem !important;
      }
      .st-key-clause_order_list .stButton > button {
        min-height: 32px !important;
        height: 32px !important;
        padding: 0 6px !important;
        border-radius: 6px !important;
      }
      .st-key-clause_order_list .stButton > button p {
        font-size: 13px !important;
        font-weight: 800 !important;
        line-height: 1 !important;
      }
      .clause-order-card {
        border: 1px solid #cbd5e1;
        border-left: 3.5px solid #1e3a5f;
        border-radius: 8px;
        padding: 0.4rem 0.6rem;
        background: #f8fafc;
        font-size: 0.85rem;
        line-height: 1.42;
        color: #0f172a;
      }
      /* ⚖️ 전문 법률 특약 작성 스튜디오 카드 & 딥 네이비 실행 버튼 */
      .st-key-legal_clause_studio {
        border: 1px solid #CBD5E1 !important;
        border-top: 3px solid #1E293B !important;
        border-radius: 12px !important;
        padding: 18px !important;
        background: #F8FAFC !important;
        box-shadow: 0 3px 12px rgba(15, 23, 42, 0.05) !important;
        margin-top: 0.35rem !important;
        margin-bottom: 0.55rem !important;
      }
      .legal-studio-title {
        font-size: 1.05rem;
        font-weight: 800;
        color: #0F172A;
        letter-spacing: -0.015em;
        margin: 0 0 4px 0;
      }
      .legal-studio-sub {
        font-size: 0.84rem;
        color: #475569;
        margin: 0 0 10px 0;
        line-height: 1.45;
      }
      .st-key-legal_clause_studio textarea {
        font-size: 0.96rem !important;
        line-height: 1.6 !important;
        padding: 12px 14px !important;
        background: #FFFFFF !important;
        border: 1.5px solid #CBD5E1 !important;
        border-radius: 9px !important;
        color: #0F172A !important;
      }
      .st-key-legal_clause_studio textarea:focus {
        border-color: #1E3A8A !important;
        box-shadow: 0 0 0 2px rgba(30, 58, 138, 0.14) !important;
      }
      .st-key-legal_clause_studio [data-testid="stButton"] button {
        min-height: 46px !important;
        background: #1E3A8A !important;
        border: 1px solid #1E3A8A !important;
        color: #FFFFFF !important;
        font-weight: 800 !important;
        border-radius: 9px !important;
        box-shadow: 0 3px 10px rgba(30, 58, 138, 0.22) !important;
        transition: background-color 0.15s ease, transform 0.1s ease !important;
      }
      .st-key-legal_clause_studio [data-testid="stButton"] button:hover {
        background: #172554 !important;
        border-color: #172554 !important;
      }
      .st-key-legal_clause_studio [data-testid="stButton"] button p {
        color: #FFFFFF !important;
        font-size: 0.95rem !important;
        font-weight: 800 !important;
      }
      /* Sticky 동작 보장을 위해 워크스페이스 래퍼 overflow: visible 명시 */
      .st-key-workspace_split,
      .st-key-workspace_split [data-testid="stVerticalBlock"],
      .st-key-workspace_split [data-testid="stHorizontalBlock"]:has(.st-key-form_pane) {
        overflow: visible !important;
      }
      /* 데스크탑: 모바일 전용 탭 숨김 + 좌측 콤팩트 입력 폼 + 우측 계약서 미리보기 Sticky 고정 */
      @media (min-width: 769px) {
        .st-key-mobile_view_switch {
          display: none !important;
        }
        .st-key-workspace_split [data-testid="stHorizontalBlock"]:has(.st-key-form_pane) {
          align-items: flex-start !important;
        }
        .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
          position: sticky !important;
          top: 1rem !important;
          max-height: 92vh !important;
          overflow-y: auto !important;
          align-self: flex-start !important;
          padding-right: 4px;
        }
        .st-key-form_pane [data-testid="stVerticalBlock"] {
          gap: 0.42rem !important;
        }
        .st-key-form_pane [data-testid="stExpander"] summary {
          padding: 0.45rem 0.7rem !important;
        }
        .st-key-form_pane [data-testid="stExpanderDetails"] {
          padding: 0.55rem 0.65rem 0.65rem 0.65rem !important;
        }
        .st-key-form_pane .stTextInput input,
        .st-key-form_pane .stNumberInput input,
        .st-key-form_pane .stDateInput input {
          padding-top: 0.28rem !important;
          padding-bottom: 0.28rem !important;
          min-height: 36px;
        }
        .st-key-form_pane [data-testid="stWidgetLabel"] {
          margin-bottom: 0.12rem !important;
        }
        .st-key-form_pane hr {
          margin: 0.45rem 0 !important;
        }
        .st-key-preview_iframe_box iframe {
          border: 1px solid #cbd5e1 !important;
          border-radius: 10px !important;
          background: #e9edf2 !important;
          box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08) !important;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
      }
      @media (max-width: 768px) {
        html, body, .stApp {
          -webkit-text-size-adjust: 100%;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
        .block-container {
          padding-left: 0.45rem !important;
          padding-right: 0.45rem !important;
          padding-top: 0.35rem !important;
        }
        .app-header-bar {
          padding: 0.8rem 0.75rem 0.75rem 0.75rem !important;
          margin-bottom: 0.45rem !important;
        }
        .app-header-title {
          font-size: 1.38rem !important;
          letter-spacing: 0.14em !important;
          padding-left: 0.14em !important;
        }
        .app-header-divider {
          width: 42px !important;
          margin: 0.32rem auto 0.3rem auto !important;
        }
        .app-header-sub {
          display: block !important;
          font-size: 11.5px !important;
          color: #94a3b8 !important;
          letter-spacing: 0.02em !important;
        }
        .st-key-font_size_bar {
          padding: 0.2rem 0.55rem !important;
          margin-bottom: 0.35rem !important;
        }
        .st-key-contract_type_card {
          padding: 0.4rem 0.55rem 0.45rem 0.55rem !important;
        }
        .st-key-top_controls_row [data-testid="stVerticalBlock"] {
          gap: 0.3rem !important;
        }
        /* 모바일 상단 버튼 다이어트: 잠금/임시저장/최종저장 3등분 1줄 + 예시/초기화 2등분 1줄 강제 */
        .st-key-action_buttons_row [data-testid="stHorizontalBlock"],
        .st-key-quick_tools_row [data-testid="stHorizontalBlock"],
        .st-key-mobile_view_switch [data-testid="stHorizontalBlock"] {
          display: flex !important;
          flex-direction: row !important;
          flex-wrap: nowrap !important;
          gap: 0.35rem !important;
        }
        .st-key-action_buttons_row [data-testid="stColumn"],
        .st-key-quick_tools_row [data-testid="stColumn"],
        .st-key-mobile_view_switch [data-testid="stColumn"] {
          flex: 1 1 0% !important;
          min-width: 0 !important;
          width: auto !important;
        }
        .st-key-action_buttons_row .stButton > button,
        .st-key-quick_tools_row .stButton > button {
          min-height: 36px !important;
          height: 36px !important;
          padding: 0.15rem 0.3rem !important;
          white-space: nowrap !important;
          border-radius: 8px !important;
        }
        .st-key-action_buttons_row .stButton > button p,
        .st-key-quick_tools_row .stButton > button p {
          font-size: 13px !important;
          line-height: 1.1 !important;
          white-space: nowrap !important;
        }
        /* 모바일 전용 [✏️ 계약서 입력 / 📄 계약서 크게 보기] 전환 바 */
        .st-key-mobile_view_switch {
          position: sticky !important;
          top: 0 !important;
          z-index: 950 !important;
          background: rgba(248, 250, 252, 0.96) !important;
          backdrop-filter: blur(6px);
          border: 1.5px solid #cbd5e1 !important;
          border-radius: 10px !important;
          padding: 0.3rem !important;
          margin: 0.35rem 0 0.5rem 0 !important;
          box-shadow: 0 4px 12px rgba(15, 23, 42, 0.1) !important;
        }
        .st-key-mobile_view_switch .stButton > button {
          min-height: 44px !important;
          height: 44px !important;
          padding: 0.25rem 0.4rem !important;
          border-radius: 8px !important;
          white-space: nowrap !important;
        }
        .st-key-mobile_view_switch .stButton > button p {
          font-size: 15px !important;
          font-weight: 800 !important;
          line-height: 1.15 !important;
          white-space: nowrap !important;
        }
        /* 모바일 워크스페이스: 선택한 탭만 100% 전체 폭·높이로 시원하게 표시 */
        .st-key-workspace_split [data-testid="stHorizontalBlock"]:has(.st-key-form_pane) {
          display: flex !important;
          flex-direction: column !important;
          flex-wrap: nowrap !important;
          gap: 0.5rem !important;
        }
        .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-form_pane),
        .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
          width: 100% !important;
          min-width: 100% !important;
          flex: none !important;
        }
        .st-key-preview_pane,
        .st-key-preview_iframe_box,
        .st-key-preview_iframe_box iframe {
          touch-action: pan-x pan-y pinch-zoom !important;
        }
        .st-key-preview_iframe_box iframe {
          height: 83vh !important;
          min-height: 520px !important;
          width: 100% !important;
          border: 1px solid #cbd5e1 !important;
          border-radius: 10px !important;
          background: #e9edf2 !important;
        }
        .app-header-sub,
        .app-header-pill {
          font-size: 15px !important;
        }
        .stApp p,
        .stApp li,
        .stMarkdown,
        .stMarkdown p,
        .stMarkdown li,
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary p,
        [data-testid="stAlert"] p,
        .stRadio label,
        .stRadio label p,
        .stCheckbox label,
        .stCheckbox label p,
        [data-baseweb="tab"],
        [data-baseweb="tab"] p {
          font-size: 17px !important;
          line-height: 1.5 !important;
        }
        .stTextInput input,
        .stNumberInput input,
        .stTextArea textarea,
        .stDateInput input,
        [data-baseweb="input"] input,
        [data-baseweb="textarea"] textarea,
        [data-baseweb="select"],
        [data-baseweb="select"] span,
        [data-baseweb="select"] div,
        [data-baseweb="select"] input,
        .st-key-contract_type [data-baseweb="select"] span,
        .st-key-contract_type [data-baseweb="select"] div[value],
        .st-key-contract_type [data-baseweb="select"] input,
        [data-baseweb="menu"] li,
        [data-baseweb="popover"] li {
          font-size: 18px !important;
          line-height: 1.45 !important;
        }
        .stTextInput input,
        .stNumberInput input,
        .stDateInput input,
        [data-baseweb="select"] > div {
          min-height: 46px !important;
        }
        .stButton > button,
        .stDownloadButton > button,
        [data-testid="stFormSubmitButton"] > button,
        .stButton > button p,
        .stDownloadButton > button p,
        [data-testid="stFormSubmitButton"] > button p {
          font-size: 17.5px !important;
          font-weight: 700 !important;
        }
        .stButton > button,
        .stDownloadButton > button,
        [data-testid="stFormSubmitButton"] > button {
          min-height: 48px !important;
          padding: 0.55rem 0.9rem !important;
        }
        .kr-amount-hint,
        .doc-id-pill,
        .type-active-badge,
        .type-hint-badge,
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p,
        [data-testid="stFileUploader"] small {
          font-size: 15.5px !important;
          line-height: 1.45 !important;
        }
      }
    </style>
    """,
    unsafe_allow_html=True,
)


FONT_SCALE_PRESETS: dict[str, dict[str, dict[str, str]]] = {
    "보통": {
        "desktop": {},
        "mobile": {
            "body": "17px",
            "input": "18px",
            "button": "17.5px",
            "btn_height": "48px",
            "input_height": "46px",
            "caption": "15.5px",
        },
    },
    "크게": {
        "desktop": {
            "body": "17px",
            "input": "17.5px",
            "button": "16.5px",
            "btn_height": "44px",
            "input_height": "44px",
            "caption": "15px",
        },
        "mobile": {
            "body": "19.5px",
            "input": "20px",
            "button": "19.5px",
            "btn_height": "52px",
            "input_height": "50px",
            "caption": "17px",
        },
    },
    "아주 크게": {
        "desktop": {
            "body": "20px",
            "input": "20.5px",
            "button": "19px",
            "btn_height": "50px",
            "input_height": "50px",
            "caption": "17px",
        },
        "mobile": {
            "body": "22px",
            "input": "22.5px",
            "button": "21.5px",
            "btn_height": "56px",
            "input_height": "54px",
            "caption": "19px",
        },
    },
}


def _build_font_rules(cfg: dict[str, str]) -> str:
    if not cfg:
        return ""
    return f"""
        .stApp p,
        .stApp li,
        .stMarkdown,
        .stMarkdown p,
        .stMarkdown li,
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary p,
        [data-testid="stAlert"] p,
        .stRadio label,
        .stRadio label p,
        .stCheckbox label,
        .stCheckbox label p,
        [data-baseweb="tab"],
        [data-baseweb="tab"] p {{
          font-size: {cfg['body']} !important;
          line-height: 1.5 !important;
        }}
        .stTextInput input,
        .stNumberInput input,
        .stTextArea textarea,
        .stDateInput input,
        [data-baseweb="input"] input,
        [data-baseweb="textarea"] textarea,
        [data-baseweb="select"],
        [data-baseweb="select"] span,
        [data-baseweb="select"] div,
        [data-baseweb="select"] input,
        .st-key-contract_type [data-baseweb="select"] span,
        .st-key-contract_type [data-baseweb="select"] div[value],
        .st-key-contract_type [data-baseweb="select"] input,
        [data-baseweb="menu"] li,
        [data-baseweb="popover"] li {{
          font-size: {cfg['input']} !important;
          line-height: 1.45 !important;
        }}
        .stTextInput input,
        .stNumberInput input,
        .stDateInput input,
        [data-baseweb="select"] > div {{
          min-height: {cfg['input_height']} !important;
        }}
        .stButton > button,
        .stDownloadButton > button,
        [data-testid="stFormSubmitButton"] > button,
        .stButton > button p,
        .stDownloadButton > button p,
        [data-testid="stFormSubmitButton"] > button p {{
          font-size: {cfg['button']} !important;
          font-weight: 700 !important;
        }}
        .stButton > button,
        .stDownloadButton > button,
        [data-testid="stFormSubmitButton"] > button {{
          min-height: {cfg['btn_height']} !important;
        }}
        .kr-amount-hint,
        .doc-id-pill,
        .type-active-badge,
        .type-hint-badge,
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p,
        [data-testid="stFileUploader"] small {{
          font-size: {cfg['caption']} !important;
          line-height: 1.45 !important;
        }}
        .app-header-sub,
        .app-header-pill {{
          font-size: {cfg['caption']} !important;
        }}
    """


def inject_font_scale_css(font_scale: str) -> None:
    """사용자가 선택한 글자 크기('보통'/'크게'/'아주 크게')와 모바일 확대 스타일을 즉시 적용한다."""
    preset = FONT_SCALE_PRESETS.get(font_scale, FONT_SCALE_PRESETS["보통"])
    desktop_css = _build_font_rules(preset["desktop"])
    mobile_css = _build_font_rules(preset["mobile"])
    st.markdown(
        f"""
        <style>
          {desktop_css}
          @media (max-width: 768px) {{
            {mobile_css}
          }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def inject_mobile_pinch_zoom_meta() -> None:
    """상위 문서의 viewport 메타태그에 두 손가락 핀치 줌(확대/축소) 허용을 강제 적용한다."""
    components.html(
        """
        <script>
          (function () {
            var content = "width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes";
            function patchDoc(doc) {
              if (!doc || !doc.head) return;
              var meta = doc.querySelector('meta[name="viewport"]');
              if (!meta) {
                meta = doc.createElement('meta');
                meta.name = 'viewport';
                doc.head.appendChild(meta);
              }
              if (meta.getAttribute('content') !== content) {
                meta.setAttribute('content', content);
              }
            }
            try { patchDoc(window.parent.document); } catch (e) {}
            try { patchDoc(window.top.document); } catch (e) {}
          })();
        </script>
        """,
        height=0,
        width=0,
    )


def inject_mobile_tab_css(active_tab: str) -> None:
    """모바일(<=768px)에서만 선택한 탭('input' 또는 'preview')이 전체 화면을 차지하도록 제어한다."""
    if active_tab == "preview":
        mobile_rule = """
            .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-form_pane) {
              display: none !important;
            }
            .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
              display: block !important;
            }
        """
    else:
        mobile_rule = """
            .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
              display: none !important;
            }
            .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-form_pane) {
              display: block !important;
            }
        """
    st.markdown(
        f"""
        <style>
          @media (max-width: 768px) {{
            {mobile_rule}
          }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def inject_view_mode_css(view_mode: str) -> None:
    """보기 모드('split' | 'input' | 'preview')에 따라 좌측 입력 폼과 우측 A4 미리보기 표시 비율을 제어한다."""
    if view_mode == "input":
        rule = """
          .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
            display: none !important;
          }
          .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-form_pane) {
            display: block !important;
            flex: 1 1 100% !important;
            width: 100% !important;
            max-width: 100% !important;
          }
        """
    elif view_mode == "preview":
        rule = """
          .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-form_pane) {
            display: none !important;
          }
          .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
            display: block !important;
            flex: 1 1 100% !important;
            width: 100% !important;
            max-width: 100% !important;
            position: static !important;
            max-height: none !important;
            overflow-y: visible !important;
          }
        """
    else:
        rule = """
          @media (max-width: 768px) {
            .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-form_pane),
            .st-key-workspace_split [data-testid="stColumn"]:has(.st-key-preview_pane) {
              width: 100% !important;
              max-width: 100% !important;
            }
          }
        """
    st.markdown(f"<style>{rule}</style>", unsafe_allow_html=True)


def _enhance_live_preview_html(
    printable_html: str,
    pdf_bytes: bytes | None = None,
    pdf_filename: str = "document.pdf",
) -> str:
    """실시간 A4 미리보기 iframe 전용 핀치줌·확대/축소 버튼([축소 -][화면맞춤][크게 100%][더 크게 130%]) 최적화.

    다운로드 및 인쇄용 원본 printable_html은 변경하지 않는다.
    """
    enhanced = printable_html.replace(
        '<meta name="viewport" content="width=device-width, initial-scale=1.0" />',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0, user-scalable=yes" />',
    )

    zoom_badge_inline = (
        '<span id="zoomBadge" class="zoom-badge-pill">화면맞춤</span>'
        if 'id="zoomBadge"' not in enhanced
        else ""
    )
    zoom_toolbar_html = f"""<div class="zoom-controls">
      {zoom_badge_inline}
      <button type="button" id="btnZoomOut" title="축소">축소 -</button>
      <button type="button" id="btnZoomFit" title="화면 폭에 맞춤">화면맞춤</button>
      <button type="button" id="btnZoom100" title="A4 100% 크기로 크게 보기">크게 100%</button>
      <button type="button" id="btnZoom130" title="A4 130% 크기로 더 크게 보기">더 크게 130%</button>
      <button type="button" id="btnSmartPrint" class="print-btn">🖨️ 인쇄</button>
      <button type="button" id="btnDirectPdfSave" class="pdf-save-btn">📄 PDF 바로 저장</button>
    </div>"""
    enhanced = enhanced.replace(
        '<button onclick="window.print()">🖨️ 인쇄 / PDF로 저장</button>',
        zoom_toolbar_html,
    )

    # .preview-wrapper를 독립 4방향 스크롤 뷰포트로 감싸 100%/130% 확대 시에도 상단 툴바 고정 + 부드러운 좌우/상하 스와이프 보장
    # 인앱 브라우저(네이버/카톡) 인쇄 차단 시 즉시 노출되는 안내 배너 + 원터치 해결 버튼도 툴바 바로 아래에 배치
    notice_banner_html = (
        '<div id="printFallbackNotice" class="print-fallback-notice no-print">'
        '<div class="notice-header-row">'
        '<span id="printFallbackMsg">⚠️ 네이버·카카오톡 등 앱 내부에서는 인쇄가 차단될 수 있습니다. 아래 버튼으로 바로 해결하세요.</span>'
        '<button type="button" id="btnClosePrintNotice" class="notice-close-btn">닫기</button>'
        '</div>'
        '<div class="notice-action-row">'
        '<button type="button" id="btnNoticePdfSave" class="notice-action-btn notice-pdf-btn">📄 PDF로 바로 저장하기</button>'
        '<button type="button" id="btnNoticeOpenChrome" class="notice-action-btn notice-chrome-btn">🌐 크롬으로 바로 열기</button>'
        '</div>'
        '</div>'
    )
    enhanced = enhanced.replace(
        '<div class="preview-wrapper">',
        notice_banner_html + '<div id="previewScrollViewport" class="preview-scroll-viewport"><div class="preview-wrapper">',
        1,
    )

    extra_css = """
    <style>
      @media screen {
        html, body {
          height: 100% !important;
          margin: 0 !important;
          padding: 0 !important;
          overflow: hidden !important;
          display: flex !important;
          flex-direction: column !important;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
        .toolbar,
        .print-toolbar {
          flex-shrink: 0 !important;
          position: relative !important;
          top: 0 !important;
          left: 0 !important;
          width: 100% !important;
          padding: 6px 10px !important;
          gap: 6px !important;
          z-index: 300 !important;
          display: flex !important;
          align-items: center !important;
          justify-content: space-between !important;
          flex-wrap: wrap !important;
        }
        .zoom-badge-pill {
          display: inline-flex;
          align-items: center;
          padding: 3px 8px;
          border-radius: 999px;
          background: rgba(245, 158, 11, 0.2);
          border: 1px solid rgba(251, 191, 36, 0.6);
          color: #fde68a;
          font-size: 11.5px;
          font-weight: 800;
          white-space: nowrap;
        }
        .toolbar-meta {
          gap: 5px !important;
          font-size: 11.5px !important;
        }
        .zoom-controls {
          display: flex;
          align-items: center;
          gap: 5px;
          flex-wrap: wrap;
        }
        .zoom-controls button {
          background: #334155 !important;
          color: #f8fafc !important;
          border: 1px solid #64748b !important;
          border-radius: 6px !important;
          padding: 5px 9px !important;
          font-size: 12.5px !important;
          font-weight: 700 !important;
          min-height: 32px !important;
          cursor: pointer;
          white-space: nowrap;
        }
        .zoom-controls button:hover {
          background: #475569 !important;
        }
        .zoom-controls button.active {
          background: #f59e0b !important;
          color: #0f172a !important;
          border-color: #fbbf24 !important;
        }
        .zoom-controls button.print-btn {
          background: #2563eb !important;
          border-color: #3b82f6 !important;
        }
        .zoom-controls button.pdf-save-btn {
          background: #059669 !important;
          border-color: #10b981 !important;
          color: #ffffff !important;
          padding: 6px 13px !important;
          font-size: 13px !important;
          font-weight: 800 !important;
          min-height: 36px !important;
        }
        .zoom-controls button.pdf-save-btn:hover {
          background: #047857 !important;
        }
        .print-fallback-notice {
          display: none;
          flex-direction: column;
          align-items: stretch;
          gap: 8px;
          padding: 10px 12px;
          background: #fef3c7;
          color: #92400e;
          border-bottom: 2px solid #f59e0b;
          font-size: 13px;
          font-weight: 700;
          line-height: 1.4;
          flex-shrink: 0;
        }
        .print-fallback-notice.visible {
          display: flex !important;
        }
        .notice-header-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          width: 100%;
        }
        .notice-action-row {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
          width: 100%;
        }
        .notice-action-btn {
          flex: 1 1 150px;
          min-height: 40px;
          border: none !important;
          border-radius: 8px !important;
          padding: 8px 12px !important;
          font-size: 13.5px !important;
          font-weight: 800 !important;
          cursor: pointer;
          text-align: center;
          color: #ffffff !important;
        }
        .notice-pdf-btn {
          background: #059669 !important;
        }
        .notice-pdf-btn:hover {
          background: #047857 !important;
        }
        .notice-chrome-btn {
          background: #2563eb !important;
        }
        .notice-chrome-btn:hover {
          background: #1d4ed8 !important;
        }
        .notice-close-btn {
          background: #92400e !important;
          color: #ffffff !important;
          border: none !important;
          border-radius: 5px !important;
          padding: 3px 9px !important;
          font-size: 11.5px !important;
          font-weight: 700 !important;
          cursor: pointer;
          flex-shrink: 0;
        }
        .preview-scroll-viewport {
          flex: 1 1 auto !important;
          width: 100% !important;
          overflow: auto !important;
          -webkit-overflow-scrolling: touch !important;
          touch-action: pan-x pan-y pinch-zoom !important;
          background: #e9edf2;
        }
        .preview-wrapper {
          display: flex !important;
          flex-direction: column !important;
          align-items: flex-start !important;
          padding: 10px 8px 28px 8px !important;
          width: max-content !important;
          min-width: 100% !important;
          box-sizing: border-box !important;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
        .bundle-contract-wrap,
        .bundle-disclosure-wrap {
          width: 100% !important;
          display: flex !important;
          flex-direction: column !important;
          align-items: center !important;
        }
        .page-scale-slot {
          margin: 0 auto 14px auto !important;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
        .page-scale-slot > .a4-page,
        .page-scale-slot > .disc-page {
          margin: 0 !important;
        }
        .a4-page,
        .disc-page {
          -webkit-font-smoothing: antialiased;
          text-rendering: optimizeLegibility;
          touch-action: pan-x pan-y pinch-zoom !important;
        }
      }
      @media print {
        html, body {
          height: auto !important;
          overflow: visible !important;
          display: block !important;
        }
        .preview-scroll-viewport {
          height: auto !important;
          overflow: visible !important;
        }
      }
    </style>
    </head>"""
    if "</head>" in enhanced:
        enhanced = enhanced.replace("</head>", extra_css, 1)

    zoom_script = r"""</div>
  <script>
    (function () {
      var STORE_KEY = 'contract_preview_zoom_v2';
      var zoomMode = 'fit';
      var customScale = 1.0;

      try {
        var saved = window.sessionStorage.getItem(STORE_KEY);
        if (saved) {
          var parsed = JSON.parse(saved);
          if (parsed && parsed.mode) {
            zoomMode = parsed.mode;
            if (typeof parsed.scale === 'number') customScale = parsed.scale;
          }
        }
      } catch (e) {}

      function saveZoomState() {
        try {
          window.sessionStorage.setItem(STORE_KEY, JSON.stringify({ mode: zoomMode, scale: customScale }));
        } catch (e) {}
      }

      function computeFitScale(rawW) {
        var vp = document.getElementById('previewScrollViewport');
        var cw = vp ? vp.clientWidth : document.documentElement.clientWidth;
        var availableW = Math.max(260, cw - 14);
        var maxFit = cw >= 700 ? 1.38 : 1.0;
        return Math.min(maxFit, availableW / rawW);
      }

      function updateActiveButtons(appliedScale) {
        var bFit = document.getElementById('btnZoomFit');
        var b100 = document.getElementById('btnZoom100');
        var b130 = document.getElementById('btnZoom130');
        [bFit, b100, b130].forEach(function (b) { if (b) b.classList.remove('active'); });
        if (zoomMode === 'fit' && bFit) {
          bFit.classList.add('active');
        } else if (zoomMode === 'fixed' && Math.abs(customScale - 1.0) < 0.02 && b100) {
          b100.classList.add('active');
        } else if (zoomMode === 'fixed' && Math.abs(customScale - 1.3) < 0.02 && b130) {
          b130.classList.add('active');
        }
        var badge = document.getElementById('zoomBadge');
        if (badge) {
          var pct = Math.round(appliedScale * 100);
          badge.textContent = (zoomMode === 'fit' ? '화면맞춤 ' : '확대 ') + pct + '%';
        }
      }

      function applyZoom() {
        var slots = document.querySelectorAll('.page-scale-slot');
        var appliedScale = 1.0;
        slots.forEach(function (slot) {
          var page = slot.querySelector('.a4-page');
          if (!page) return;
          page.style.transform = 'none';
          var rawW = page.offsetWidth || 794;
          var rawH = page.offsetHeight || 1123;
          var scale = (zoomMode === 'fit') ? computeFitScale(rawW) : Math.max(0.4, Math.min(2.0, customScale));
          appliedScale = scale;
          page.style.transform = 'scale(' + scale + ')';
          page.style.transformOrigin = 'top left';
          slot.style.width = Math.ceil(rawW * scale) + 'px';
          slot.style.height = Math.ceil(rawH * scale) + 'px';
        });
        updateActiveButtons(appliedScale);
      }

      function resetForPrint() {
        document.querySelectorAll('.page-scale-slot').forEach(function (slot) {
          var page = slot.querySelector('.a4-page');
          if (page) page.style.transform = 'none';
          slot.style.width = '100%';
          slot.style.height = 'auto';
        });
      }

      var DIRECT_PDF_B64 = __DIRECT_PDF_B64__;
      var DIRECT_PDF_NAME = __DIRECT_PDF_NAME__;

      function showPrintFallbackNotice(customMsg) {
        var box = document.getElementById('printFallbackNotice');
        if (box) {
          if (customMsg) {
            var sp = document.getElementById('printFallbackMsg') || box.querySelector('span');
            if (sp) sp.innerHTML = customMsg;
          }
          box.classList.add('visible');
        }
      }

      function triggerDirectPdfDownload() {
        // 1) 부모 Streamlit의 실제 st.download_button 클릭 (인앱 브라우저에서도 HTTP 다운로드로 차단 없이 저장)
        try {
          var pdoc = window.parent && window.parent.document;
          if (pdoc) {
            var dlBtn = pdoc.querySelector('.st-key-preview_pdf_direct_btn [data-testid="stDownloadButton"] button, .st-key-preview_pdf_direct_btn button');
            if (dlBtn) {
              dlBtn.click();
              return true;
            }
          }
        } catch (e) {}

        // 2) 폴백: 내장된 PDF base64 데이터로 즉시 Blob 다운로드
        if (DIRECT_PDF_B64) {
          try {
            var binStr = atob(DIRECT_PDF_B64);
            var len = binStr.length;
            var bytes = new Uint8Array(len);
            for (var i = 0; i < len; i++) {
              bytes[i] = binStr.charCodeAt(i);
            }
            var blob = new Blob([bytes], { type: 'application/pdf' });
            var blobUrl = URL.createObjectURL(blob);
            var a = document.createElement('a');
            a.href = blobUrl;
            a.download = DIRECT_PDF_NAME || 'document.pdf';
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            setTimeout(function () { URL.revokeObjectURL(blobUrl); }, 3000);
            return true;
          } catch (e2) {}
        }
        return false;
      }

      function getTopPageUrl() {
        try {
          if (window.top && window.top.location && window.top.location.href && window.top.location.href.indexOf('about:') !== 0) {
            return window.top.location.href;
          }
        } catch (e) {}
        try {
          if (window.parent && window.parent.location && window.parent.location.href && window.parent.location.href.indexOf('about:') !== 0) {
            return window.parent.location.href;
          }
        } catch (e2) {}
        if (document.referrer && /^https?:\/\//i.test(document.referrer)) {
          return document.referrer;
        }
        return window.location.href;
      }

      function openInChrome() {
        var targetUrl = getTopPageUrl();
        if (!/^https?:\/\//i.test(targetUrl)) {
          showPrintFallbackNotice("⚠️ 현재 페이지 주소를 확인할 수 없습니다. <strong>'📄 PDF로 바로 저장하기'</strong> 버튼을 이용해 주세요.");
          return;
        }
        var ua = navigator.userAgent || '';
        var isIOS = /iPhone|iPad|iPod/i.test(ua);
        var scheme = /^http:\/\//i.test(targetUrl) ? 'http' : 'https';
        var noScheme = targetUrl.replace(/^https?:\/\//i, '');
        var openUrl = isIOS
          ? (scheme === 'http' ? 'googlechrome://' : 'googlechromes://') + noScheme
          : 'intent://' + noScheme + '#Intent;scheme=' + scheme + ';package=com.android.chrome;S.browser_fallback_url=' + encodeURIComponent(targetUrl) + ';end';

        try {
          if (window.top && window.top.location) {
            window.top.location.href = openUrl;
            return;
          }
        } catch (e) {}
        var link = document.createElement('a');
        link.href = openUrl;
        link.target = '_top';
        link.rel = 'noopener noreferrer';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
      }

      function handleSmartPrint() {
        var ua = navigator.userAgent || '';
        var isInApp = /KAKAOTALK|NAVER|Line\/|Instagram|FBAN|FBAV|DaumApps/i.test(ua);
        var fallbackHtml = "⚠️ 네이버·카카오톡 등 앱 내부에서는 인쇄가 차단될 수 있습니다. 아래 버튼으로 바로 해결하세요.";

        if (isInApp) {
          showPrintFallbackNotice(fallbackHtml);
          return;
        }

        // 크롬/PC 등 일반 브라우저: 새 창으로 깨끗한 A4 문서만 열어 window.print() 즉시 실행
        try {
          var printWin = window.open('', '_blank');
          if (!printWin || printWin.closed) {
            showPrintFallbackNotice("⚠️ 팝업/인쇄가 차단되었습니다. 아래 버튼으로 바로 저장하거나 크롬에서 열어주세요.");
            try {
              resetForPrint();
              window.print();
            } catch (e2) {}
            return;
          }
          var docClone = document.documentElement.cloneNode(true);
          docClone.querySelectorAll('.no-print, script').forEach(function (el) { el.remove(); });
          docClone.querySelectorAll('.page-scale-slot').forEach(function (slot) {
            slot.style.width = '100%';
            slot.style.height = 'auto';
          });
          docClone.querySelectorAll('.a4-page').forEach(function (pg) {
            pg.style.transform = 'none';
          });
          var printHtml = '<!DOCTYPE html>' + docClone.outerHTML + '<script>window.onload=function(){window.focus();window.print();};<\/script>';
          printWin.document.open();
          printWin.document.write(printHtml);
          printWin.document.close();
        } catch (err) {
          showPrintFallbackNotice(fallbackHtml);
          try {
            resetForPrint();
            window.print();
          } catch (e3) {}
        }
      }

      function bindZoomControls() {
        var bOut = document.getElementById('btnZoomOut');
        var bFit = document.getElementById('btnZoomFit');
        var b100 = document.getElementById('btnZoom100');
        var b130 = document.getElementById('btnZoom130');
        var bPrint = document.getElementById('btnSmartPrint');
        var bDirectPdf = document.getElementById('btnDirectPdfSave');
        var bNoticePdf = document.getElementById('btnNoticePdfSave');
        var bNoticeChrome = document.getElementById('btnNoticeOpenChrome');
        var bCloseNotice = document.getElementById('btnClosePrintNotice');
        if (bPrint && !bPrint.dataset.bound) {
          bPrint.dataset.bound = '1';
          bPrint.addEventListener('click', handleSmartPrint);
        }
        if (bDirectPdf && !bDirectPdf.dataset.bound) {
          bDirectPdf.dataset.bound = '1';
          bDirectPdf.addEventListener('click', triggerDirectPdfDownload);
        }
        if (bNoticePdf && !bNoticePdf.dataset.bound) {
          bNoticePdf.dataset.bound = '1';
          bNoticePdf.addEventListener('click', triggerDirectPdfDownload);
        }
        if (bNoticeChrome && !bNoticeChrome.dataset.bound) {
          bNoticeChrome.dataset.bound = '1';
          bNoticeChrome.addEventListener('click', openInChrome);
        }
        if (bCloseNotice && !bCloseNotice.dataset.bound) {
          bCloseNotice.dataset.bound = '1';
          bCloseNotice.addEventListener('click', function () {
            var box = document.getElementById('printFallbackNotice');
            if (box) box.classList.remove('visible');
          });
        }
        if (bOut) {
          bOut.addEventListener('click', function () {
            var current = (zoomMode === 'fit') ? computeFitScale(794) : customScale;
            zoomMode = 'fixed';
            customScale = Math.max(0.4, Math.round((current - 0.15) * 100) / 100);
            saveZoomState();
            applyZoom();
          });
        }
        if (bFit) {
          bFit.addEventListener('click', function () {
            zoomMode = 'fit';
            saveZoomState();
            applyZoom();
          });
        }
        if (b100) {
          b100.addEventListener('click', function () {
            zoomMode = 'fixed';
            customScale = 1.0;
            saveZoomState();
            applyZoom();
          });
        }
        if (b130) {
          b130.addEventListener('click', function () {
            zoomMode = 'fixed';
            customScale = 1.3;
            saveZoomState();
            applyZoom();
          });
        }
      }

      window.addEventListener('DOMContentLoaded', function () { bindZoomControls(); applyZoom(); });
      window.addEventListener('load', applyZoom);
      window.addEventListener('resize', function () { if (zoomMode === 'fit') applyZoom(); });
      window.addEventListener('beforeprint', resetForPrint);
      window.addEventListener('afterprint', applyZoom);
      var vpEl = document.getElementById('previewScrollViewport');
      if (window.ResizeObserver && vpEl) {
        new ResizeObserver(function () { if (zoomMode === 'fit') applyZoom(); }).observe(vpEl);
      }
      if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(applyZoom);
      }
      bindZoomControls();
      applyZoom();
      setTimeout(applyZoom, 80);
      setTimeout(applyZoom, 260);
    })();
  </script>"""

    pdf_b64 = (
        base64.b64encode(pdf_bytes).decode("ascii")
        if (pdf_bytes is not None and len(pdf_bytes) <= 3_000_000)
        else ""
    )
    zoom_script = (
        zoom_script.replace("__DIRECT_PDF_B64__", json.dumps(pdf_b64))
        .replace("__DIRECT_PDF_NAME__", json.dumps(pdf_filename, ensure_ascii=False))
    )

    script_start = enhanced.find("<script>")
    script_end = enhanced.rfind("</script>")
    if script_start != -1 and script_end != -1:
        enhanced = enhanced[:script_start] + zoom_script + enhanced[script_end + len("</script>"):]
    elif "</body>" in enhanced:
        # 확인·설명서 및 합본 HTML에는 기존 <script> 태그가 없으므로 </body> 직전에 </div> + zoom_script를 안전하게 주입
        enhanced = enhanced.replace("</body>", zoom_script + "\n</body>", 1)
    else:
        enhanced = enhanced + zoom_script
    return enhanced


@st.cache_data(max_entries=16, show_spinner=False)
def _generate_pdf_cached(html_digest: str, context_payload: dict[str, Any]) -> tuple[bytes | None, str]:
    """동일 계약서 내용에 대한 반복 PDF 변환을 캐싱해 입력 반응 속도를 유지한다."""
    _ = html_digest
    return generate_pdf(context_payload)


@st.cache_data(max_entries=16, show_spinner=False)
def _generate_disclosure_pdf_cached(html_digest: str, disc_context: dict[str, Any]) -> tuple[bytes | None, str]:
    """동일 중개대상물 확인·설명서 내용에 대한 반복 PDF 변환을 캐싱한다."""
    _ = html_digest
    return generate_disclosure_pdf(disc_context)


@st.cache_data(max_entries=16, show_spinner=False)
def _generate_bundle_pdf_cached(
    html_digest: str,
    contract_context: dict[str, Any],
    disc_context: dict[str, Any],
) -> tuple[bytes | None, str]:
    """계약서 + 중개대상물 확인·설명서 합본 PDF 변환을 캐싱한다."""
    _ = html_digest
    return generate_bundle_pdf(contract_context, disc_context)


@st.cache_data
def _load_clauses_library_cached(file_mtime: float) -> dict[str, Any]:
    with CLAUSES_PATH.open("r", encoding="utf-8") as f:
        return expand_clauses_library(json.load(f))


# 2단계 상단 선택기: [1단계 부동산 유형 버튼] -> [2단계 거래 유형 드롭다운]
PROPERTY_TYPE_GROUPS: list[dict[str, Any]] = [
    {
        "key": "nursing_home",
        "label": "🏥 요양시설",
        "deals": [("요양원 양도·양수", "nursing_home_transfer")],
    },
    {
        "key": "apartment",
        "label": "🏢 아파트",
        "deals": [
            ("매매", "apartment_sale"),
            ("전세", "apartment_jeonse"),
            ("월세", "apartment_wolse"),
        ],
    },
    {
        "key": "housing",
        "label": "🏠 주택",
        "deals": [
            ("매매", "real_estate_sale"),
            ("전세", "housing_jeonse"),
            ("월세", "housing_wolse"),
        ],
    },
    {
        "key": "multi_family",
        "label": "🏘️ 다가구주택",
        "deals": [
            ("매매", "multi_family_sale"),
            ("전세", "multi_family_jeonse"),
            ("월세", "multi_family_wolse"),
        ],
    },
    {
        "key": "officetel",
        "label": "🏙️ 오피스텔",
        "deals": [
            ("매매", "officetel_sale"),
            ("전세", "officetel_jeonse"),
            ("월세", "officetel_wolse"),
        ],
    },
    {
        "key": "commercial",
        "label": "🏪 상가",
        "deals": [
            ("매매", "commercial_sale"),
            ("임대차(월세)", "commercial_lease"),
            ("권리금 계약", "premium_rights"),
        ],
    },
    {
        "key": "land",
        "label": "🌳 토지·농지",
        "deals": [
            ("토지 매매", "land_sale"),
            ("농지 매매", "farmland_sale"),
            ("토지·농지 임대차", "land_lease"),
        ],
    },
]

_CONTRACT_TYPE_TO_GROUP: dict[str, dict[str, Any]] = {
    ctype: grp for grp in PROPERTY_TYPE_GROUPS for _, ctype in grp["deals"]
}


def _get_property_group(contract_type: str) -> dict[str, Any]:
    return _CONTRACT_TYPE_TO_GROUP.get(contract_type, PROPERTY_TYPE_GROUPS[0])


def load_clauses_library() -> dict[str, Any]:
    """data/clauses.json 수정 시각(mtime)을 캐시 키로 사용해 변경 즉시 드롭다운에 반영한다."""
    mtime = CLAUSES_PATH.stat().st_mtime if CLAUSES_PATH.exists() else 0.0
    return _load_clauses_library_cached(mtime)


def get_ordered_type_keys(clauses_lib: dict[str, Any]) -> list[str]:
    """CONTRACT_TYPE_META 기준 7대 정식 계약 유형 순서를 보장한다."""
    ordered = [k for k in CONTRACT_TYPE_META if k in clauses_lib]
    for k in clauses_lib:
        if k not in ordered:
            ordered.append(k)
    return ordered


def get_configured_password() -> str:
    """st.secrets['APP_PASSWORD']에서 접속 비밀번호를 읽는다. 미설정 시 빈 문자열('') 반환."""
    try:
        pw = st.secrets.get("APP_PASSWORD")
        return str(pw).strip() if pw is not None else ""
    except Exception:
        return ""


def render_password_lock_screen(expected_password: str) -> None:
    """외부 접속 차단용 중앙 로그인 잠금 화면 (비밀번호 미인증 시 본 화면·사이드바 완전 차단)."""
    st.markdown(
        """
        <style>
          [data-testid="stSidebar"],
          [data-testid="collapsedControl"] {
            display: none !important;
          }
          .lock-card-header {
            text-align: center;
            padding: 1.6rem 1.2rem 1.25rem 1.2rem;
            border-radius: 14px 14px 0 0;
            background: linear-gradient(135deg, #0f172a 0%, #172136 55%, #1e293b 100%);
            border-bottom: 2px solid rgba(197, 164, 103, 0.75);
            color: #ffffff;
            margin-top: 4rem;
          }
          .lock-card-header h2 {
            margin: 0.25rem 0 0.35rem 0;
            font-family: 'Montserrat', 'Plus Jakarta Sans', sans-serif !important;
            font-size: 1.65rem;
            font-weight: 800;
            letter-spacing: 0.16em;
            padding-left: 0.16em;
            color: #ffffff;
          }
          .lock-card-header p {
            margin: 0;
            font-size: 0.84rem;
            color: #94a3b8;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )

    _, center, _ = st.columns([1.15, 1.1, 1.15])
    with center:
        st.markdown(
            """
            <div class="lock-card-header">
              <h2>REALTY FLOW</h2>
              <div style="width:44px;height:1.5px;margin:0.35rem auto 0.45rem auto;background:linear-gradient(90deg,transparent,#c5a467,transparent);"></div>
              <p>인가된 사용자만 접속할 수 있습니다.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.form("password_login_form", clear_on_submit=False):
            entered = st.text_input(
                "비밀번호",
                type="password",
                placeholder="접속 비밀번호를 입력하세요",
            )
            submitted = st.form_submit_button("로그인", use_container_width=True, type="primary")
            if submitted:
                if hmac.compare_digest(entered, expected_password):
                    st.session_state["authenticated"] = True
                    st.rerun()
                else:
                    st.error("비밀번호가 올바르지 않습니다.")

        st.caption("🛡️ 비밀번호는 Streamlit Secrets(`APP_PASSWORD`)에서 안전하게 검증됩니다.")


def _empty_form_values() -> dict[str, Any]:
    """모든 텍스트는 '', 숫자는 0으로 완전히 비워진 초기 폼 사전."""
    today = date.today()
    balance_dt = today + timedelta(days=45)
    lease_end_dt = date(balance_dt.year + 2, balance_dt.month, balance_dt.day)

    return {
        "address": "",
        "land_category": "",
        "land_share_ratio": "",
        "land_area": "",
        "land_zoning": "",
        "land_status": "",
        "extra_parcels": "",
        "building_structure": "",
        "building_use": "",
        "building_area": "",
        "lease_part": "",
        "lease_area": "",
        "business_type": "",
        "facility_name": "",
        "facility_capacity": "",
        "facility_reg_no": "",
        "store_name": "",
        "new_lease_summary": "",
        "deposit": 0,
        "down_payment": 0,
        "interim_payment": 0,
        "balance": 0,
        "loan_assumption": 0,
        "lease_deposit_assumption": 0,
        "monthly_rent": 0,
        "monthly_rent_day": "",
        "rent_pay_type": "선불",
        "vat_type": "부가가치세 별도",
        "management_fee": 0,
        "management_fee_note": "",
        "escrow_amount": 0,
        "escrow_period": "",
        "escrow_condition": "",
        "auto_balance": True,
        "down_receipt_person": "",
        "use_interim_date": False,
        "interim_date": today + timedelta(days=20),
        "balance_date": balance_dt,
        "handover_date": balance_dt,
        "lease_end_date": lease_end_dt,
        "contract_date": today,
        "attachment_note": "",
        "deposit_account": "",
        "lessor_address": "",
        "lessor_rrn": "",
        "lessor_phone1": "",
        "lessor_phone2": "",
        "lessor_name": "",
        "use_co_lessor": False,
        "lessor2_address": "",
        "lessor2_rrn": "",
        "lessor2_phone1": "",
        "lessor2_phone2": "",
        "lessor2_name": "",
        "lessee_address": "",
        "lessee_rrn": "",
        "lessee_phone1": "",
        "lessee_phone2": "",
        "lessee_name": "",
        "use_co_lessee": False,
        "lessee2_address": "",
        "lessee2_rrn": "",
        "lessee2_phone1": "",
        "lessee2_phone2": "",
        "lessee2_name": "",
        "broker1_office": "",
        "broker1_address": "",
        "broker1_rep": "",
        "broker1_reg_no": "",
        "broker1_phone": "",
        "broker1_associate": "",
        "use_co_broker": False,
        "broker2_office": "",
        "broker2_address": "",
        "broker2_rep": "",
        "broker2_reg_no": "",
        "broker2_phone": "",
        "broker2_associate": "",
    }


def _sample_form_values(contract_type: str) -> dict[str, Any]:
    """계약 유형별 비식별 실무 예시 데이터."""
    data = _empty_form_values()
    today = date.today()
    balance_dt = today + timedelta(days=45)
    lease_end_dt = date(balance_dt.year + 2, balance_dt.month, balance_dt.day)

    data.update(
        {
            "down_receipt_person": "홍길동",
            "balance_date": balance_dt,
            "handover_date": balance_dt,
            "lease_end_date": lease_end_dt,
            "contract_date": today,
            "attachment_note": "확인설명서 및 공제증서",
            "deposit_account": "기업 010-0000-0000 홍길동 (예시)",
            "lessor_address": "인천광역시 서구 가좌로 123, 201동 604호 (예시)",
            "lessor_rrn": "750101-1******",
            "lessor_phone1": "010-0000-1111",
            "lessor_phone2": "",
            "lessor_name": "홍길동",
            "lessee_address": "경기도 남양주시 오남읍 진건오남로 781-17, 103동 603호 (예시)",
            "lessee_rrn": "830723-1******",
            "lessee_phone1": "010-0000-2222",
            "lessee_phone2": "",
            "lessee_name": "김철수",
            "broker1_office": "한빛공인중개사사무소",
            "broker1_address": "경기도 남양주시 오남읍 진건오남로 756길 상가 102호",
            "broker1_rep": "박중개",
            "broker1_reg_no": "가3622-08-0000",
            "broker1_phone": "031-575-0000",
            "broker1_associate": "",
            "use_co_broker": False,
            "broker2_office": "",
            "broker2_address": "",
            "broker2_rep": "",
            "broker2_reg_no": "",
            "broker2_phone": "",
            "broker2_associate": "",
        }
    )

    if contract_type == "real_estate_sale":
        data.update(
            {
                "address": "경기도 남양주시 다산동 1234 다산자이아파트 205동 1203호",
                "land_category": "대",
                "land_share_ratio": "45120/52.4100",
                "land_area": "52.41",
                "building_structure": "철근콘크리트",
                "building_use": "공동주택(아파트)",
                "building_area": "84.9700",
                "lease_part": "205동 1203호 전부",
                "lease_area": "84.9700",
                "deposit": 750_000_000,
                "down_payment": 75_000_000,
                "loan_assumption": 200_000_000,
                "lease_deposit_assumption": 0,
                "interim_payment": 100_000_000,
                "use_interim_date": True,
                "balance": 375_000_000,
            }
        )
    elif contract_type == "housing_wolse":
        data.update(
            {
                "address": "서울특별시 중랑구 면목동 567-8 현대빌라 302호",
                "land_category": "대",
                "land_share_ratio": "280/24.5",
                "land_area": "24.50",
                "building_structure": "철근콘크리트",
                "building_use": "다세대주택",
                "building_area": "49.80",
                "lease_part": "302호 전부",
                "lease_area": "49.80",
                "deposit": 30_000_000,
                "down_payment": 3_000_000,
                "interim_payment": 0,
                "balance": 27_000_000,
                "monthly_rent": 850_000,
                "monthly_rent_day": "25",
                "rent_pay_type": "선불",
                "management_fee": 70_000,
                "management_fee_note": "공용전기·청소·인터넷 포함, 수도·가스 별도",
            }
        )
    elif contract_type == "commercial_lease":
        data.update(
            {
                "address": "경기도 구리시 인창동 670-1 센트럴프라자 1층 104호",
                "building_structure": "철근콘크리트",
                "building_use": "제1종근린생활시설",
                "building_area": "1250.40",
                "lease_part": "1층 104호 전부",
                "lease_area": "56.20",
                "business_type": "커피전문점(휴게음식점)",
                "deposit": 50_000_000,
                "down_payment": 5_000_000,
                "interim_payment": 0,
                "balance": 45_000_000,
                "monthly_rent": 2_800_000,
                "monthly_rent_day": "10",
                "rent_pay_type": "선불",
                "vat_type": "부가가치세 별도",
                "management_fee": 350_000,
                "management_fee_note": "관리규약 실비 정산, 부가세 별도",
            }
        )
    elif contract_type == "nursing_home_transfer":
        data.update(
            {
                "facility_name": "행복한실버노인요양원 (예시)",
                "facility_reg_no": "2-41360-00000",
                "address": "경기도 남양주시 진접읍 경복대로 123, 3~4층",
                "facility_capacity": "인가정원 29인 / 현원 27인",
                "building_structure": "철근콘크리트",
                "building_use": "노유자시설(노인의료복지시설)",
                "building_area": "680.50",
                "lease_part": "시설·비품·장기요양기관 지정 지위 및 운영권 일체",
                "lease_area": "680.50",
                "deposit": 350_000_000,
                "down_payment": 35_000_000,
                "interim_payment": 100_000_000,
                "use_interim_date": True,
                "escrow_amount": 50_000_000,
                "escrow_period": "6개월",
                "escrow_condition": "현지조사·부당청구 환수·행정처분 대비 정산 후 지급",
                "balance": 165_000_000,
            }
        )
    elif contract_type == "premium_rights":
        data.update(
            {
                "store_name": "오남수제버거 (예시)",
                "business_type": "일반음식점",
                "address": "경기도 남양주시 오남읍 진건오남로 756, 1층 105호",
                "lease_part": "1층 105호 점포 전부",
                "lease_area": "62.80",
                "new_lease_summary": "보증금 4,000만원 / 월세 220만원(VAT별도) / 관리비 실비 / 24개월",
                "deposit": 60_000_000,
                "down_payment": 6_000_000,
                "interim_payment": 0,
                "balance": 54_000_000,
            }
        )
    elif contract_type == "apartment_sale":
        data.update(
            {
                "address": "경기도 남양주시 다산동 6123 다산자이아파트 203동 1402호",
                "land_category": "대",
                "land_share_ratio": "45210/48.2510",
                "land_area": "48.25",
                "building_structure": "철근콘크리트",
                "building_use": "공동주택(아파트)",
                "building_area": "84.9720",
                "lease_part": "203동 1402호 전부",
                "lease_area": "84.9720",
                "deposit": 680_000_000,
                "down_payment": 68_000_000,
                "loan_assumption": 200_000_000,
                "lease_deposit_assumption": 0,
                "interim_payment": 100_000_000,
                "use_interim_date": True,
                "balance": 312_000_000,
            }
        )
    elif contract_type == "commercial_sale":
        data.update(
            {
                "address": "경기도 구리시 인창동 670-1 센트럴프라자 1층 104호",
                "land_category": "대",
                "land_share_ratio": "1850/31.20",
                "land_area": "31.20",
                "building_structure": "철근콘크리트",
                "building_use": "제1종근린생활시설",
                "building_area": "56.20",
                "lease_part": "1층 104호 구분상가 전부",
                "lease_area": "56.20",
                "vat_type": "사업포괄양수도(부가세 없음)",
                "deposit": 750_000_000,
                "down_payment": 75_000_000,
                "loan_assumption": 300_000_000,
                "lease_deposit_assumption": 50_000_000,
                "interim_payment": 0,
                "balance": 325_000_000,
            }
        )
    elif contract_type == "farmland_sale":
        data.update(
            {
                "address": "경기도 양평군 용문면 다문리 456-2",
                "land_category": "답",
                "land_area": "1320.0",
                "land_zoning": "농림지역 (농업진흥구역)",
                "land_status": "논 (경작 중)",
                "lease_part": "농지 전부",
                "extra_parcels": "",
                "deposit": 420_000_000,
                "down_payment": 42_000_000,
                "loan_assumption": 0,
                "interim_payment": 0,
                "balance": 378_000_000,
            }
        )
    elif contract_type in ("apartment_jeonse", "apartment_wolse"):
        data.update(
            {
                "address": "경기도 남양주시 다산동 6123 다산자이아파트 203동 1402호",
                "land_category": "대",
                "land_share_ratio": "45210/48.2510",
                "land_area": "48.25",
                "building_structure": "철근콘크리트",
                "building_use": "공동주택(아파트)",
                "building_area": "84.9720",
                "lease_part": "203동 1402호 전부",
                "lease_area": "84.9720",
                "deposit": 420_000_000 if contract_type == "apartment_jeonse" else 50_000_000,
                "down_payment": 42_000_000 if contract_type == "apartment_jeonse" else 5_000_000,
                "interim_payment": 0,
                "balance": 378_000_000 if contract_type == "apartment_jeonse" else 45_000_000,
                "monthly_rent": 0 if contract_type == "apartment_jeonse" else 1_400_000,
                "monthly_rent_day": "" if contract_type == "apartment_jeonse" else "25",
                "management_fee": 0 if contract_type == "apartment_jeonse" else 220_000,
                "management_fee_note": "" if contract_type == "apartment_jeonse" else "아파트 관리규약 실비 정산",
            }
        )
    elif contract_type in ("multi_family_sale", "multi_family_jeonse", "multi_family_wolse"):
        data.update(
            {
                "address": "경기도 남양주시 평내동 574-2",
                "land_category": "대",
                "land_share_ratio": "",
                "land_area": "215.40",
                "building_structure": "철근콘크리트",
                "building_use": "단독주택(다가구주택)",
                "building_area": "396.80",
                "lease_part": "다가구주택 건물 전부" if contract_type == "multi_family_sale" else "2층 202호 전부",
                "lease_area": "396.80" if contract_type == "multi_family_sale" else "49.50",
                "deposit": 1_250_000_000 if contract_type == "multi_family_sale" else (150_000_000 if contract_type == "multi_family_jeonse" else 20_000_000),
                "down_payment": 125_000_000 if contract_type == "multi_family_sale" else (15_000_000 if contract_type == "multi_family_jeonse" else 2_000_000),
                "loan_assumption": 350_000_000 if contract_type == "multi_family_sale" else 0,
                "lease_deposit_assumption": 400_000_000 if contract_type == "multi_family_sale" else 0,
                "interim_payment": 0,
                "balance": 375_000_000 if contract_type == "multi_family_sale" else (135_000_000 if contract_type == "multi_family_jeonse" else 18_000_000),
                "monthly_rent": 650_000 if contract_type == "multi_family_wolse" else 0,
                "monthly_rent_day": "25" if contract_type == "multi_family_wolse" else "",
                "management_fee": 70_000 if contract_type == "multi_family_wolse" else 0,
                "management_fee_note": "공용전기·수도·청소 포함, 가스 별도" if contract_type == "multi_family_wolse" else "",
            }
        )
    elif contract_type in ("officetel_sale", "officetel_jeonse", "officetel_wolse"):
        data.update(
            {
                "address": "경기도 남양주시 다산중앙로 123 다산리버뷰오피스텔 805호",
                "land_category": "대",
                "land_share_ratio": "12450/18.60",
                "land_area": "18.60",
                "building_structure": "철근콘크리트",
                "building_use": "업무시설(주거용 오피스텔)",
                "building_area": "58.40",
                "lease_part": "8층 805호 전부",
                "lease_area": "29.85",
                "deposit": 240_000_000 if contract_type == "officetel_sale" else (170_000_000 if contract_type == "officetel_jeonse" else 10_000_000),
                "down_payment": 24_000_000 if contract_type == "officetel_sale" else (17_000_000 if contract_type == "officetel_jeonse" else 1_000_000),
                "loan_assumption": 80_000_000 if contract_type == "officetel_sale" else 0,
                "interim_payment": 0,
                "balance": 136_000_000 if contract_type == "officetel_sale" else (153_000_000 if contract_type == "officetel_jeonse" else 9_000_000),
                "monthly_rent": 750_000 if contract_type == "officetel_wolse" else 0,
                "monthly_rent_day": "25" if contract_type == "officetel_wolse" else "",
                "management_fee": 90_000 if contract_type == "officetel_wolse" else 0,
                "management_fee_note": "관리규약 실비 정산" if contract_type == "officetel_wolse" else "",
            }
        )
    elif contract_type == "land_sale":
        data.update(
            {
                "address": "경기도 양평군 양서면 목왕리 123-4",
                "land_category": "전",
                "land_area": "1000.0",
                "land_zoning": "계획관리지역",
                "land_status": "밭 (경작 중)",
                "lease_part": "토지 전부",
                "extra_parcels": "",
                "deposit": 500_000_000,
                "down_payment": 50_000_000,
                "loan_assumption": 100_000_000,
                "interim_payment": 0,
                "balance": 350_000_000,
            }
        )
    else:
        data.update(
            {
                "address": "경기도 남양주시 오남읍 오남리 801 오남아이파크아파트 108동 401호",
                "land_category": "대",
                "land_share_ratio": "33101/55.3748",
                "land_area": "32.01",
                "building_structure": "철근콘크리트",
                "building_use": "공동주택",
                "building_area": "84.9580",
                "lease_part": "108동 401호 전부",
                "lease_area": "84.9580",
                "deposit": 160_000_000,
                "down_payment": 16_000_000,
                "interim_payment": 0,
                "balance": 144_000_000,
            }
        )
    return data


def _purge_old_widget_keys() -> None:
    prefixes = (
        "f_",
        "d_",
        "chk_",
        "txt_",
        "var_",
        "_prev_bind_",
        "new_custom_clause_",
        "custom_edit_",
        "_addr_srch_items_",
        "_addr_srch_fb_",
        "sb_ev_",
        "dfull_",
        "_dfull_last_form_",
    )
    for k in list(st.session_state.keys()):
        if k.startswith(prefixes):
            del st.session_state[k]


def ensure_state_initialized() -> None:
    if "_form_nonce" not in st.session_state:
        st.session_state["_form_nonce"] = 0
    if "_form_data" not in st.session_state:
        st.session_state["_form_data"] = _empty_form_values()
    if "current_contract_id" not in st.session_state:
        st.session_state["current_contract_id"] = generate_contract_id()
    if "current_contract_status" not in st.session_state:
        st.session_state["current_contract_status"] = "unsaved"
    if "contract_type" not in st.session_state:
        st.session_state["contract_type"] = "nursing_home_transfer"
    if "_disclosure_data" not in st.session_state:
        c_type = st.session_state["contract_type"]
        st.session_state["_disclosure_data"] = get_empty_disclosure_data(
            get_default_disclosure_type(c_type), c_type
        )
    if "_disc_synced_contract_type" not in st.session_state:
        st.session_state["_disc_synced_contract_type"] = st.session_state["contract_type"]
    if "preview_doc_mode" not in st.session_state:
        st.session_state["preview_doc_mode"] = "contract"
    if "rf_main_menu" not in st.session_state:
        st.session_state["rf_main_menu"] = "editor"
    if "sb_prop_picker_open" not in st.session_state:
        st.session_state["sb_prop_picker_open"] = False
    if "sb_ev_picker_open" not in st.session_state:
        st.session_state["sb_ev_picker_open"] = False
    if "rf_disclosure_full_mode" not in st.session_state:
        st.session_state["rf_disclosure_full_mode"] = False
    if "rf_view_mode" not in st.session_state:
        st.session_state["rf_view_mode"] = "split"
    if "_last_rendered_clauses" not in st.session_state:
        st.session_state["_last_rendered_clauses"] = []
    if "_expand_disclosure_section" not in st.session_state:
        st.session_state["_expand_disclosure_section"] = False
    if "color_mode" not in st.session_state:
        st.session_state["color_mode"] = "color"
    if "ui_font_scale" not in st.session_state:
        st.session_state["ui_font_scale"] = "보통"
    if "mobile_active_tab" not in st.session_state:
        st.session_state["mobile_active_tab"] = "input"
    if "blank_form_mode" not in st.session_state:
        st.session_state["blank_form_mode"] = True
    if "_pending_blank_form_mode" in st.session_state:
        st.session_state["blank_form_mode"] = bool(st.session_state.pop("_pending_blank_form_mode"))
    if "draft_mode" not in st.session_state:
        st.session_state["draft_mode"] = False
    if "custom_clauses_by_type" not in st.session_state:
        st.session_state["custom_clauses_by_type"] = {}
    if "custom_clause_meta_by_type" not in st.session_state:
        st.session_state["custom_clause_meta_by_type"] = {}
    if "clause_order_by_type" not in st.session_state:
        st.session_state["clause_order_by_type"] = {}
    if "_clause_overrides" not in st.session_state:
        st.session_state["_clause_overrides"] = {}
    if "_ai_clause_feedback" not in st.session_state:
        st.session_state["_ai_clause_feedback"] = None
    if "_expand_att_section" not in st.session_state:
        st.session_state["_expand_att_section"] = False
    if "_expand_party_section" not in st.session_state:
        st.session_state["_expand_party_section"] = False
    if "ai_last_result" not in st.session_state:
        st.session_state["ai_last_result"] = None
    if "cam_step" not in st.session_state:
        st.session_state["cam_step"] = 0
    if "captured_photos" not in st.session_state:
        st.session_state["captured_photos"] = []
    if "contract_data" not in st.session_state:
        st.session_state["contract_data"] = {
            "contract_id": st.session_state["current_contract_id"],
            "status": st.session_state["current_contract_status"],
            "contract_type": st.session_state["contract_type"],
            "form_data": dict(st.session_state["_form_data"]),
            "disclosure_data": dict(st.session_state["_disclosure_data"]),
            "rendered_clauses": list(st.session_state["_last_rendered_clauses"]),
        }
    if "camera_mode_open" not in st.session_state:
        st.session_state["camera_mode_open"] = True
    if "_cam_just_saved_msg" not in st.session_state:
        st.session_state["_cam_just_saved_msg"] = ""


def _consume_pending_autofill() -> None:
    """위젯 렌더링 전 최상단에서 대기 버퍼(pending_autofill)를 소비해 st.session_state에 강제 동기화한다.

    6대 계약 유형 전체의 실제 위젯 키(`_wkey(field)`)와 충돌 없이 즉시 반영된다.
    """
    pending = st.session_state.pop("pending_autofill", None)
    if not isinstance(pending, dict):
        return

    extracted: dict[str, Any] = pending.get("mapped_fields", {})
    contract_type: str = str(pending.get("contract_type") or st.session_state.get("contract_type", "housing_jeonse"))

    form = dict(st.session_state.get("_form_data", _empty_form_values()))
    direct_fields = (
        "address",
        "land_category",
        "land_share_ratio",
        "land_area",
        "land_zoning",
        "building_structure",
        "building_use",
        "building_area",
        "lease_part",
        "lease_area",
        "facility_name",
        "store_name",
        "lessor_name",
        "lessor_rrn",
        "lessor_address",
        "lessee_name",
        "lessee_rrn",
        "lessee_address",
    )

    filled_keys: list[str] = []
    party_filled = False
    for field in direct_fields:
        val = str(extracted.get(field, "")).strip()
        if val:
            form[field] = val
            filled_keys.append(field)
            if field.startswith(("lessor_", "lessee_")):
                party_filled = True

    max_bond = str(extracted.get("max_bond_amount", "")).strip()
    overrides = dict(st.session_state.get("_clause_overrides", {}))
    if max_bond:
        form["max_bond_amount"] = max_bond
        filled_keys.append("max_bond_amount")
        bond_clause_map = {
            "land_sale": "land_req_04",
            "farmland_sale": "farm_req_04",
            "apartment_sale": "apt_req_02",
            "commercial_sale": "comm_sale_req_02",
            "real_estate_sale": "sale_req_02",
        }
        target_cid = bond_clause_map.get(contract_type, "jeonse_req_02")
        entry = dict(overrides.get(target_cid, {}))
        entry_vars = dict(entry.get("variables", {}))
        entry_vars["채권최고액"] = max_bond
        entry["variables"] = entry_vars
        overrides[target_cid] = entry

    # 확인·설명서 공적장부 확장 항목(`disc_*`) 자동 반영
    disc_data = dict(
        st.session_state.get(
            "_disclosure_data",
            get_empty_disclosure_data(get_default_disclosure_type(contract_type), contract_type),
        )
    )
    disc_fields = (
        "completion_year",
        "seismic_design",
        "seismic_capacity",
        "violation_status",
        "violation_detail",
        "land_use_district",
        "land_use_zone",
        "building_coverage_limit",
        "floor_area_ratio_limit",
        "other_use_restrictions",
        "trust_status",
        "joint_mortgage_status",
        "official_land_price",
        "official_building_price",
    )
    disc_filled = False
    for df in disc_fields:
        val = str(extracted.get(f"disc_{df}", "")).strip()
        if val:
            disc_data[df] = val
            filled_keys.append(f"disc_{df}")
            disc_filled = True

    _purge_old_widget_keys()
    new_nonce = int(st.session_state.get("_form_nonce", 0)) + 1
    st.session_state["_form_nonce"] = new_nonce
    st.session_state["_form_data"] = form
    st.session_state["_disclosure_data"] = disc_data
    st.session_state["_clause_overrides"] = overrides
    st.session_state["_expand_att_section"] = True
    if filled_keys:
        st.session_state["blank_form_mode"] = False
    if party_filled:
        st.session_state["_expand_party_section"] = True
    if disc_filled:
        st.session_state["_expand_disclosure_section"] = True

    # 새 nonce 위젯 키에도 즉시 선반영하여 첫 렌더링부터 100% 동기화 보장
    for field, val in form.items():
        st.session_state[f"f_{new_nonce}_{field}"] = val
    for field, val in disc_data.items():
        st.session_state[f"d_{new_nonce}_{field}"] = val

    if isinstance(st.session_state.get("ai_last_result"), dict):
        st.session_state["ai_last_result"]["applied_keys"] = filled_keys


def start_new_contract(keep_type: bool = True) -> None:
    """새 계약서 작성 시작 (새 ID 발급 + 폼/특약 완전 초기화 + 빈 양식 모드 활성화)."""
    _purge_old_widget_keys()
    st.session_state["_form_nonce"] = int(st.session_state.get("_form_nonce", 0)) + 1
    st.session_state["_form_data"] = _empty_form_values()
    cur_t = st.session_state.get("contract_type", "nursing_home_transfer") if keep_type else "nursing_home_transfer"
    st.session_state["_disclosure_data"] = get_empty_disclosure_data(get_default_disclosure_type(cur_t), cur_t)
    st.session_state["_disc_synced_contract_type"] = cur_t
    st.session_state["current_contract_id"] = generate_contract_id()
    st.session_state["current_contract_status"] = "unsaved"
    st.session_state["_pending_blank_form_mode"] = True
    st.session_state["custom_clauses_by_type"] = {}
    st.session_state["custom_clause_meta_by_type"] = {}
    st.session_state["clause_order_by_type"] = {}
    st.session_state["_clause_overrides"] = {}
    st.session_state["_ai_clause_feedback"] = None
    st.session_state["ai_last_result"] = None
    st.session_state["_expand_party_section"] = False
    st.session_state["captured_photos"] = []
    st.session_state["cam_step"] = int(st.session_state.get("cam_step", 0)) + 1
    st.session_state["camera_mode_open"] = True
    st.session_state["_cam_just_saved_msg"] = ""
    if not keep_type:
        st.session_state["contract_type"] = "nursing_home_transfer"


def reset_form_to_empty() -> None:
    """[입력 초기화]: 현재 문서 ID는 유지하고 입력값만 전부 '' / 0으로 초기화 + 빈 양식 모드 활성화."""
    _purge_old_widget_keys()
    st.session_state["_form_nonce"] = int(st.session_state.get("_form_nonce", 0)) + 1
    st.session_state["_form_data"] = _empty_form_values()
    cur_t = st.session_state.get("contract_type", "nursing_home_transfer")
    st.session_state["_disclosure_data"] = get_empty_disclosure_data(get_default_disclosure_type(cur_t), cur_t)
    st.session_state["_disc_synced_contract_type"] = cur_t
    st.session_state["_pending_blank_form_mode"] = True
    st.session_state["custom_clauses_by_type"] = {}
    st.session_state["custom_clause_meta_by_type"] = {}
    st.session_state["clause_order_by_type"] = {}
    st.session_state["_clause_overrides"] = {}
    st.session_state["_ai_clause_feedback"] = None
    st.session_state["ai_last_result"] = None
    st.session_state["_expand_party_section"] = False


def apply_sample_to_form(contract_type: str) -> None:
    _purge_old_widget_keys()
    st.session_state["_form_nonce"] = int(st.session_state.get("_form_nonce", 0)) + 1
    st.session_state["_form_data"] = _sample_form_values(contract_type)
    st.session_state["_disclosure_data"] = get_normal_preset_disclosure_data(
        get_default_disclosure_type(contract_type), contract_type
    )
    st.session_state["_disc_synced_contract_type"] = contract_type
    st.session_state["_pending_blank_form_mode"] = False
    st.session_state["custom_clauses_by_type"] = {}
    st.session_state["custom_clause_meta_by_type"] = {}
    st.session_state["clause_order_by_type"] = {}
    st.session_state["_clause_overrides"] = {}
    st.session_state["_ai_clause_feedback"] = None


def apply_loaded_payload(
    contract_id: str,
    contract_type: str,
    status: str,
    payload: dict[str, Any],
) -> None:
    """DB에서 불러온 계약서 데이터를 세션과 위젯에 정확히 복원한다."""
    _purge_old_widget_keys()
    st.session_state["_form_nonce"] = int(st.session_state.get("_form_nonce", 0)) + 1
    merged = _empty_form_values()
    loaded_form_data = payload.get("form_data", {}) or {}
    merged.update(loaded_form_data)
    if "use_co_lessor" not in loaded_form_data:
        merged["use_co_lessor"] = any(
            str(merged.get(k, "")).strip()
            for k in ("lessor2_address", "lessor2_rrn", "lessor2_phone1", "lessor2_phone2", "lessor2_name")
        )
    if "use_co_lessee" not in loaded_form_data:
        merged["use_co_lessee"] = any(
            str(merged.get(k, "")).strip()
            for k in ("lessee2_address", "lessee2_rrn", "lessee2_phone1", "lessee2_phone2", "lessee2_name")
        )
    has_broker2_data = any(
        str(merged.get(k, "")).strip()
        for k in (
            "broker2_office",
            "broker2_address",
            "broker2_rep",
            "broker2_reg_no",
            "broker2_phone",
            "broker2_associate",
        )
    )
    merged["use_co_broker"] = has_broker2_data
    st.session_state["_form_data"] = merged
    disc_merged = get_empty_disclosure_data(get_default_disclosure_type(contract_type), contract_type)
    if isinstance(payload.get("disclosure_data"), dict):
        disc_merged.update(payload["disclosure_data"])
    sub_loaded = get_default_subtypes(contract_type)
    if not str(disc_merged.get("housing_type") or "").strip():
        disc_merged["housing_type"] = sub_loaded["housing_type"]
    if not (disc_merged.get("nonres_uses") or []):
        disc_merged["nonres_uses"] = list(sub_loaded["nonres_uses"])
    if "evidence_other_checked" not in (payload.get("disclosure_data") or {}):
        disc_merged["evidence_other_checked"] = bool(str(disc_merged.get("evidence_other") or "").strip())
    st.session_state["_disclosure_data"] = disc_merged
    st.session_state["_disc_synced_contract_type"] = contract_type
    st.session_state["rf_disclosure_full_mode"] = False
    st.session_state["contract_data"] = {
        "contract_id": contract_id,
        "status": status,
        "contract_type": contract_type,
        "form_data": dict(merged),
        "disclosure_data": dict(disc_merged),
        "rendered_clauses": [],
    }
    st.session_state["current_contract_id"] = contract_id
    st.session_state["current_contract_status"] = status
    st.session_state["contract_type"] = contract_type
    st.session_state["color_mode"] = payload.get("color_mode", "color")
    st.session_state["draft_mode"] = bool(payload.get("draft_mode", False))
    st.session_state["_pending_blank_form_mode"] = False
    st.session_state["custom_clauses_by_type"] = payload.get("custom_clauses_by_type", {})
    st.session_state["custom_clause_meta_by_type"] = payload.get("custom_clause_meta_by_type", {})
    st.session_state["clause_order_by_type"] = {}
    st.session_state["_clause_overrides"] = payload.get("clause_state", {})
    st.session_state["_ai_clause_feedback"] = None
    st.session_state["captured_photos"] = []
    st.session_state["cam_step"] = int(st.session_state.get("cam_step", 0)) + 1
    st.session_state["camera_mode_open"] = True
    st.session_state["_cam_just_saved_msg"] = ""


def _wkey(field: str) -> str:
    nonce = st.session_state["_form_nonce"]
    key = f"f_{nonce}_{field}"
    if key not in st.session_state:
        st.session_state[key] = st.session_state["_form_data"][field]
    return key


def _dkey(field: str, default: Any = "") -> str:
    nonce = st.session_state["_form_nonce"]
    key = f"d_{nonce}_{field}"
    if key not in st.session_state:
        disc = st.session_state.get("_disclosure_data", {})
        st.session_state[key] = disc.get(field, default)
    return key


def _fmt_id_on_change(field: str, wkey: str) -> None:
    """주민(사업자)번호 입력 완료 시 자리수(13자리/10자리)에 맞게 하이픈을 자동 포맷팅한다."""
    formatted = party_helpers.format_korean_id_number(st.session_state.get(wkey, ""))
    st.session_state[wkey] = formatted
    if isinstance(st.session_state.get("_form_data"), dict):
        st.session_state["_form_data"][field] = formatted


def _fmt_phone_on_change(field: str, wkey: str) -> None:
    """전화번호 입력 완료 시 서울(02)·휴대폰·지역번호·대표번호(1588 등) 하이픈을 자동 포맷팅한다."""
    formatted = party_helpers.format_korean_phone(st.session_state.get(wkey, ""))
    st.session_state[wkey] = formatted
    if isinstance(st.session_state.get("_form_data"), dict):
        st.session_state["_form_data"][field] = formatted


def _get_secret_safe(key_name: str) -> str:
    try:
        return str(st.secrets.get(key_name, "") or "").strip()
    except Exception:
        return ""


def _trigger_road_address_search(field: str, wkey: str) -> None:
    """지번/도로명 키워드로 공식 도로명주소를 조회하고, 결과가 1건이면 즉시 입력란을 교체한다."""
    query = str(st.session_state.get(wkey, "") or "").strip()
    res = party_helpers.search_road_addresses(
        query=query,
        vworld_key=_get_secret_safe("VWORLD_API_KEY"),
        data_go_kr_key=_get_secret_safe("DATA_GO_KR_API_KEY"),
        juso_key=_get_secret_safe("JUSO_API_KEY"),
    )
    srch_key = f"_addr_srch_items_{field}"
    fb_key = f"_addr_srch_fb_{field}"
    if not res.get("ok"):
        st.session_state[srch_key] = []
        st.session_state[fb_key] = ("warning", res.get("error", "도로명주소를 찾지 못했습니다."))
        return

    items: list[dict[str, str]] = res.get("items") or []
    if len(items) == 1:
        chosen = items[0]
        new_val = chosen["full_value"]
        st.session_state[wkey] = new_val
        if isinstance(st.session_state.get("_form_data"), dict):
            st.session_state["_form_data"][field] = new_val
        st.session_state[srch_key] = []
        jibun_note = f" (지번: {chosen['jibun_addr']})" if chosen.get("jibun_addr") else ""
        st.session_state[fb_key] = (
            "success",
            f"✅ 도로명주소 자동 변환 완료{jibun_note} — 동·호수 등 상세주소를 뒤에 이어서 입력하세요.",
        )
    else:
        st.session_state[srch_key] = items
        st.session_state[fb_key] = ("info", f"총 {len(items)}건이 검색되었습니다. 아래 목록에서 도로명주소를 선택하세요.")


def _apply_selected_road_address(field: str, wkey: str, sel_key: str) -> None:
    """검색 결과 드롭다운에서 선택한 공식 도로명주소를 입력란에 반영한다."""
    items: list[dict[str, str]] = st.session_state.get(f"_addr_srch_items_{field}") or []
    chosen_idx = st.session_state.get(sel_key)
    if isinstance(chosen_idx, int) and 0 <= chosen_idx < len(items):
        chosen = items[chosen_idx]
        new_val = chosen["full_value"]
        st.session_state[wkey] = new_val
        if isinstance(st.session_state.get("_form_data"), dict):
            st.session_state["_form_data"][field] = new_val
        st.session_state[f"_addr_srch_items_{field}"] = []
        st.session_state[f"_addr_srch_fb_{field}"] = (
            "success",
            "✅ 선택한 도로명주소가 적용되었습니다 — 동·호수 등 상세주소를 뒤에 이어서 입력하세요.",
        )


def _render_address_with_road_search(
    label: str,
    field: str,
    live_form: dict[str, Any],
    placeholder: str = "지번(예: 남양주시 평내동 574-2) 또는 도로명 입력 후 검색",
) -> None:
    """주소 입력란 + [🔍 도로명주소 검색] 버튼 + 다건 선택 드롭다운을 렌더링한다."""
    wkey = _wkey(field)
    nonce = st.session_state["_form_nonce"]
    ac_in, ac_btn = st.columns([2.55, 1.35], gap="small", vertical_alignment="bottom")
    with ac_in:
        live_form[field] = st.text_input(label, key=wkey, placeholder=placeholder)
    with ac_btn:
        st.button(
            "🔍 도로명주소 검색",
            key=f"btn_road_{nonce}_{field}",
            on_click=_trigger_road_address_search,
            args=(field, wkey),
            use_container_width=True,
            help="지번주소나 도로명 키워드를 입력한 뒤 누르면 공식 도로명주소로 자동 변환합니다.",
        )

    srch_items: list[dict[str, str]] = st.session_state.get(f"_addr_srch_items_{field}") or []
    if srch_items:
        sel_key = f"sel_road_{nonce}_{field}"
        opts: list[int | None] = [None] + list(range(len(srch_items)))
        st.selectbox(
            f"{label} 검색 결과 선택",
            options=opts,
            format_func=lambda idx: "▼ 적용할 공식 도로명주소를 선택하세요" if idx is None else srch_items[idx]["label"],
            key=sel_key,
            on_change=_apply_selected_road_address,
            args=(field, wkey, sel_key),
            label_visibility="collapsed",
        )

    fb = st.session_state.get(f"_addr_srch_fb_{field}")
    if isinstance(fb, tuple) and len(fb) == 2 and fb[1]:
        if fb[0] == "success":
            st.caption(fb[1])
        elif fb[0] == "warning":
            st.warning(fb[1])
        else:
            st.caption(f"ℹ️ {fb[1]}")


def _capture_current_clause_state(contract_type: str, type_cfg: dict[str, Any]) -> dict[str, Any]:
    """현재 선택된 특약 체크 상태·수정 문구·변수 입력값을 저장용 사전으로 직렬화한다."""
    nonce = st.session_state["_form_nonce"]
    state: dict[str, Any] = {}
    for clause in type_cfg.get("clauses", []):
        cid = clause["id"]
        chk_key = f"chk_{nonce}_{contract_type}_{cid}"
        txt_key = f"txt_{nonce}_{contract_type}_{cid}"
        vars_dict: dict[str, str] = {}
        for var_name in clause.get("variables", {}):
            vkey = f"var_{nonce}_{contract_type}_{cid}_{var_name}"
            if vkey in st.session_state:
                vars_dict[var_name] = str(st.session_state[vkey])
        state[cid] = {
            "checked": bool(st.session_state.get(chk_key, clause.get("required", False))),
            "template": str(st.session_state.get(txt_key, clause["template"])),
            "variables": vars_dict,
        }
    return state


def _build_storage_payload(
    live_form: dict[str, Any],
    contract_type: str,
    type_cfg: dict[str, Any],
) -> dict[str, Any]:
    return {
        "form_data": dict(live_form),
        "disclosure_data": dict(st.session_state.get("_disclosure_data", {})),
        "clause_state": _capture_current_clause_state(contract_type, type_cfg),
        "custom_clauses_by_type": st.session_state.get("custom_clauses_by_type", {}),
        "custom_clause_meta_by_type": st.session_state.get("custom_clause_meta_by_type", {}),
        "color_mode": st.session_state.get("color_mode", "color"),
        "draft_mode": bool(st.session_state.get("draft_mode", False)),
    }


def _queue_pending_autofill(
    ai_result: dict[str, Any],
    contract_type: str,
) -> None:
    """AI 추출 결과를 대기 버퍼(pending_autofill)에 넣고 rerun으로 안전하게 반영한다."""
    st.session_state["ai_last_result"] = ai_result
    st.session_state["_expand_att_section"] = True
    if ai_result.get("ok") and ai_result.get("mapped_fields"):
        st.session_state["pending_autofill"] = {
            "mapped_fields": dict(ai_result["mapped_fields"]),
            "contract_type": contract_type,
        }


def _field_display_name(field: str, p1_role: str, p2_role: str) -> str:
    labels = {
        "address": "소재지",
        "land_category": "지목",
        "land_share_ratio": "대지권비율",
        "land_area": "토지면적",
        "land_zoning": "용도지역·지구",
        "building_structure": "건물 구조",
        "building_use": "건물 용도",
        "building_area": "건물 면적",
        "lease_part": "대상 부분",
        "lease_area": "전용/계약 면적",
        "facility_name": "요양시설 명칭",
        "store_name": "상호(점포명)",
        "max_bond_amount": "채권최고액(특약 연동)",
        "lessor_name": f"{p1_role} 성명",
        "lessor_rrn": f"{p1_role} 주민(사업자)번호",
        "lessor_address": f"{p1_role} 주소",
        "lessee_name": f"{p2_role} 성명",
        "lessee_rrn": f"{p2_role} 주민(사업자)번호",
        "lessee_address": f"{p2_role} 주소",
        "disc_completion_year": "[확인설명서] 준공년도",
        "disc_seismic_design": "[확인설명서] 내진설계",
        "disc_seismic_capacity": "[확인설명서] 내진능력",
        "disc_violation_status": "[확인설명서] 위반건축물 여부",
        "disc_violation_detail": "[확인설명서] 위반내용",
        "disc_land_use_district": "[확인설명서] 용도지구",
        "disc_land_use_zone": "[확인설명서] 용도구역",
        "disc_building_coverage_limit": "[확인설명서] 건폐율 상한",
        "disc_floor_area_ratio_limit": "[확인설명서] 용적률 상한",
        "disc_other_use_restrictions": "[확인설명서] 기타 거래규제",
        "disc_trust_status": "[확인설명서] 신탁등기 여부",
        "disc_joint_mortgage_status": "[확인설명서] 공동담보 여부",
        "disc_official_land_price": "[확인설명서] 개별공시지가",
        "disc_official_building_price": "[확인설명서] 건물/주택 공시가격",
    }
    return labels.get(field, field)


@st.dialog("📱 스마트폰·PC 앱 설치 (QR코드)", width="medium")
def _open_qr_install_dialog() -> None:
    """현재 REALTY FLOW 웹앱 주소의 QR코드를 생성해 스마트폰·PC 바로가기 설치를 안내한다."""
    detected_url = app_branding.DEFAULT_DEPLOYED_APP_URL
    try:
        hdrs = getattr(st, "context", None)
        if hdrs is not None and hasattr(hdrs, "headers"):
            host = str(hdrs.headers.get("Host") or hdrs.headers.get("host") or "").strip()
            if host and "localhost" not in host and "127.0.0.1" not in host:
                proto = str(hdrs.headers.get("X-Forwarded-Proto") or "https").strip()
                detected_url = f"{proto}://{host}/"
    except Exception:
        pass

    app_url = st.text_input(
        "접속 웹앱 주소 (URL)",
        value=detected_url,
        key="qr_install_url_input",
        help="스마트폰 카메라로 스캔할 웹앱 주소입니다. 필요 시 다른 주소로 바꿀 수 있습니다.",
    ).strip() or app_branding.DEFAULT_DEPLOYED_APP_URL

    qr_png = app_branding.generate_qr_code_png(app_url)
    c_img, c_guide = st.columns([1.0, 1.25], gap="medium")
    with c_img:
        st.image(qr_png, caption="스마트폰 카메라로 스캔하세요", use_container_width=True)
        st.link_button("🌐 새 탭에서 열기", app_url, use_container_width=True)
    with c_guide:
        st.markdown(
            """
            **📲 스마트폰 홈 화면에 앱처럼 설치하기**
            1. 스마트폰 **기본 카메라**로 좌측 QR코드를 비춰 접속합니다.
            2. **아이폰 (Safari)**: 하단 공유 버튼(`□↑`) → **`홈 화면에 추가`**
            3. **안드로이드 (Chrome)**: 우측 상단 `⋮` → **`앱 설치`** 또는 **`홈 화면에 추가`**

            **💻 PC 바탕화면 바로가기 설치**
            - Chrome / Edge 주소창 우측 설치 아이콘(`⊕`) 클릭 → **`REALTY FLOW 앱 설치`**
            """
        )
        st.caption(f"아이콘 파일: `realty_flow_icon.png` (1024×1024 고해상도 자동 적용)")


def render_sidebar_control_center(
    clauses_lib: dict[str, Any],
    configured_password: str,
) -> tuple[str, Any, str, str, bool, bool]:
    """좌측 사이드바 공통 컨트롤 센터 (① 메인 메뉴 + 대형 부동산 유형 선택 · ② 문서 다운로드 · ③ 인쇄·화면 설정)."""
    def _toggle_sb_prop_picker() -> None:
        st.session_state["sb_prop_picker_open"] = not bool(
            st.session_state.get("sb_prop_picker_open", False)
        )

    def _on_sb_prop_group_change() -> None:
        new_grp_key = st.session_state.get("sb_prop_grp_sel")
        cur_ct = st.session_state.get("contract_type", "nursing_home_transfer")
        cur_grp = _get_property_group(cur_ct)
        if not new_grp_key or cur_grp["key"] == new_grp_key:
            return
        cur_deal_label = next((lbl for lbl, ct in cur_grp["deals"] if ct == cur_ct), "")
        target_grp = next((g for g in PROPERTY_TYPE_GROUPS if g["key"] == new_grp_key), PROPERTY_TYPE_GROUPS[0])
        matched_ct = next((ct for lbl, ct in target_grp["deals"] if lbl == cur_deal_label), target_grp["deals"][0][1])
        st.session_state["contract_type"] = matched_ct
        st.session_state[f"sb_deal_sel_{target_grp['key']}"] = matched_ct
        st.session_state["rf_main_menu"] = "editor"

    def _on_sb_deal_change(sel_widget_key: str) -> None:
        chosen = st.session_state.get(sel_widget_key)
        if chosen and chosen in CONTRACT_TYPE_META:
            st.session_state["contract_type"] = chosen
            st.session_state["rf_main_menu"] = "editor"

    sb_ev_docs_all = [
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
    sb_ev_quick_docs = ["등기사항증명서", "토지대장", "건축물대장", "토지이용계획확인서"]

    def _toggle_sb_ev_picker() -> None:
        st.session_state["sb_ev_picker_open"] = not bool(
            st.session_state.get("sb_ev_picker_open", False)
        )

    def _open_disclosure_full_mode() -> None:
        st.session_state["rf_main_menu"] = "editor"
        st.session_state["rf_disclosure_full_mode"] = True
        st.session_state["preview_doc_mode"] = "disclosure"
        st.session_state["_saved_preview_doc_mode"] = "disclosure"

    def _open_contract_editor_mode() -> None:
        st.session_state["rf_main_menu"] = "editor"
        st.session_state["rf_disclosure_full_mode"] = False

    def _sync_sb_ev_to_disclosure(nonce_val: int) -> None:
        cur_disc = dict(st.session_state.get("_disclosure_data") or {})
        selected_docs = [
            doc_name
            for idx, doc_name in enumerate(sb_ev_docs_all)
            if bool(st.session_state.get(f"sb_ev_chk_{nonce_val}_{idx}", False))
        ]
        other_checked = bool(st.session_state.get(f"sb_ev_other_chk_{nonce_val}", False))
        other_txt = str(st.session_state.get(f"sb_ev_other_txt_{nonce_val}", cur_disc.get("evidence_other", "")) or "")
        req_note = str(st.session_state.get(f"sb_ev_req_note_{nonce_val}", cur_disc.get("material_request_note", "")) or "")

        cur_disc["evidence_docs"] = selected_docs
        cur_disc["evidence_other_checked"] = other_checked
        cur_disc["evidence_other"] = other_txt if other_checked else ""
        cur_disc["material_request_note"] = req_note
        st.session_state["_disclosure_data"] = cur_disc
        st.session_state[f"d_{nonce_val}_evidence_docs"] = list(selected_docs)
        st.session_state[f"d_{nonce_val}_evidence_other"] = cur_disc["evidence_other"]
        st.session_state[f"d_{nonce_val}_material_request_note"] = req_note

    def _toggle_sb_ev_quick(nonce_val: int) -> None:
        cur_disc = dict(st.session_state.get("_disclosure_data") or {})
        cur_set = set(cur_disc.get("evidence_docs") or [])
        all_quick_checked = all(d in cur_set for d in sb_ev_quick_docs)
        if all_quick_checked:
            new_docs = [d for d in sb_ev_docs_all if d in cur_set and d not in sb_ev_quick_docs]
        else:
            new_docs = [d for d in sb_ev_docs_all if (d in cur_set) or (d in sb_ev_quick_docs)]
        cur_disc["evidence_docs"] = new_docs
        st.session_state["_disclosure_data"] = cur_disc
        st.session_state[f"d_{nonce_val}_evidence_docs"] = list(new_docs)
        for idx, doc_name in enumerate(sb_ev_docs_all):
            st.session_state[f"sb_ev_chk_{nonce_val}_{idx}"] = doc_name in new_docs

    with st.sidebar:
        st.markdown("### ◆ REALTY FLOW")

        # ① 메인 메뉴 + 대형 럭셔리 '부동산 유형 선택' 버튼 (접힘 기본, 클릭 시 2단계 드롭다운 펼침)
        cur_menu = st.session_state.get("rf_main_menu", "editor")
        is_disc_full_mode = bool(st.session_state.get("rf_disclosure_full_mode", False))
        st.button(
            "📝 계약서 작성",
            key="sb_nav_editor",
            type="primary" if (cur_menu == "editor" and not is_disc_full_mode) else "secondary",
            use_container_width=True,
            on_click=_open_contract_editor_mode,
        )

        cur_ct = st.session_state.get("contract_type", "nursing_home_transfer")
        if cur_ct not in CONTRACT_TYPE_META:
            cur_ct = "nursing_home_transfer"
            st.session_state["contract_type"] = cur_ct
        cur_grp = _get_property_group(cur_ct)
        cur_deal_label = next((lbl for lbl, ct in cur_grp["deals"] if ct == cur_ct), cur_grp["deals"][0][0])
        is_picker_open = bool(st.session_state.get("sb_prop_picker_open", False))

        with st.container(key="sb_prop_hero_wrap"):
            st.button(
                f"🏢 부동산 유형 선택  {'▴' if is_picker_open else '▾'}",
                key="sb_btn_prop_hero",
                use_container_width=True,
                on_click=_toggle_sb_prop_picker,
                help="클릭하여 1단계 부동산 유형과 2단계 거래 유형을 선택하세요.",
            )
            st.markdown(
                f'<div class="sb-prop-current-pill">'
                f'<span class="sb-prop-pill-k">현재</span>'
                f'<span class="sb-prop-pill-v">{html.escape(cur_grp["label"])} · {html.escape(cur_deal_label)}</span>'
                f'</div>',
                unsafe_allow_html=True,
            )

        if is_picker_open:
            group_options = [g["key"] for g in PROPERTY_TYPE_GROUPS]
            group_label_map = {g["key"]: g["label"] for g in PROPERTY_TYPE_GROUPS}
            # 저장된 계약서 불러오기 등 외부 변경 시 1단계·2단계 드롭다운 자동 동기화
            if st.session_state.get("sb_prop_grp_sel") != cur_grp["key"]:
                st.session_state["sb_prop_grp_sel"] = cur_grp["key"]

            deal_pairs = cur_grp["deals"]
            deal_options = [ct for _, ct in deal_pairs]
            deal_only_map = {ct: lbl for lbl, ct in deal_pairs}
            sb_deal_key = f"sb_deal_sel_{cur_grp['key']}"
            if st.session_state.get(sb_deal_key) != cur_ct:
                st.session_state[sb_deal_key] = cur_ct if cur_ct in deal_options else deal_options[0]

            with st.container(key="sb_prop_panel"):
                st.selectbox(
                    "1단계 · 부동산 유형",
                    options=group_options,
                    format_func=lambda gk: group_label_map.get(gk, gk),
                    key="sb_prop_grp_sel",
                    on_change=_on_sb_prop_group_change,
                )
                st.selectbox(
                    "2단계 · 거래 유형",
                    options=deal_options,
                    format_func=lambda ct: deal_only_map.get(ct, ct),
                    key=sb_deal_key,
                    on_change=_on_sb_deal_change,
                    args=(sb_deal_key,),
                )

        # 확인·설명 근거자료 체크 하위메뉴 (기본 접힘 · 클릭 시 13종 체크박스 + 자료요구 사항 펼침)
        nonce_sb = int(st.session_state.get("_form_nonce", 0))
        disc_sb = st.session_state.get("_disclosure_data") or {}
        cur_ev_docs = list(disc_sb.get("evidence_docs") or [])
        cur_ev_other_txt = str(disc_sb.get("evidence_other") or "")
        cur_ev_other_chk = bool(disc_sb.get("evidence_other_checked")) if "evidence_other_checked" in disc_sb else bool(cur_ev_other_txt.strip())
        cur_req_note = str(disc_sb.get("material_request_note") or "")
        ev_checked_cnt = len(set(cur_ev_docs) & set(sb_ev_docs_all)) + (1 if cur_ev_other_chk else 0)
        is_ev_open = bool(st.session_state.get("sb_ev_picker_open", False))

        with st.container(key="sb_ev_toggle_wrap"):
            cnt_suffix = f" ({ev_checked_cnt})" if ev_checked_cnt > 0 else ""
            st.button(
                f"📋 확인·설명 근거자료 체크{cnt_suffix}  {'▴' if is_ev_open else '▾'}",
                key="sb_btn_ev_toggle",
                use_container_width=True,
                on_click=_toggle_sb_ev_picker,
                help="클릭하여 확인·설명서 상단 '확인·설명 근거자료(13종)'와 자료요구 사항을 체크·입력하세요.",
            )

        if is_ev_open:
            # 외부(Section ⑥·프리셋·불러오기) 변경분 자동 동기화
            for idx, doc_name in enumerate(sb_ev_docs_all):
                ck_k = f"sb_ev_chk_{nonce_sb}_{idx}"
                want_v = doc_name in cur_ev_docs
                if st.session_state.get(ck_k) != want_v:
                    st.session_state[ck_k] = want_v
            oth_chk_k = f"sb_ev_other_chk_{nonce_sb}"
            if st.session_state.get(oth_chk_k) != cur_ev_other_chk:
                st.session_state[oth_chk_k] = cur_ev_other_chk
            oth_txt_k = f"sb_ev_other_txt_{nonce_sb}"
            if st.session_state.get(oth_txt_k) != cur_ev_other_txt:
                st.session_state[oth_txt_k] = cur_ev_other_txt
            req_note_k = f"sb_ev_req_note_{nonce_sb}"
            if st.session_state.get(req_note_k) != cur_req_note:
                st.session_state[req_note_k] = cur_req_note

            all_quick_on = all(d in cur_ev_docs for d in sb_ev_quick_docs)
            with st.container(key="sb_ev_panel"):
                st.button(
                    "⬜ 빠른 선택 해제 (필수 4종)" if all_quick_on else "⚡ 빠른 선택 (필수 4종)",
                    key=f"sb_ev_quick_btn_{nonce_sb}",
                    type="secondary" if all_quick_on else "primary",
                    use_container_width=True,
                    on_click=_toggle_sb_ev_quick,
                    args=(nonce_sb,),
                    help="등기사항증명서·토지대장·건축물대장·토지이용계획확인서 4종을 한 번에 체크/해제합니다.",
                )
                ev_col1, ev_col2 = st.columns(2, gap="small")
                for idx, doc_name in enumerate(sb_ev_docs_all):
                    target_col = ev_col1 if idx % 2 == 0 else ev_col2
                    with target_col:
                        st.checkbox(
                            doc_name,
                            key=f"sb_ev_chk_{nonce_sb}_{idx}",
                            on_change=_sync_sb_ev_to_disclosure,
                            args=(nonce_sb,),
                        )
                st.checkbox(
                    "그 밖의 자료",
                    key=oth_chk_k,
                    on_change=_sync_sb_ev_to_disclosure,
                    args=(nonce_sb,),
                )
                if st.session_state.get(oth_chk_k, False):
                    st.text_input(
                        "그 밖의 자료 내용",
                        key=oth_txt_k,
                        placeholder="예: 장기요양기관 지정서, 임대차계약서 사본",
                        on_change=_sync_sb_ev_to_disclosure,
                        args=(nonce_sb,),
                        label_visibility="collapsed",
                    )
                st.text_input(
                    "대상물건의 상태에 관한 자료요구 사항",
                    key=req_note_k,
                    placeholder="예: 매도인(임대인)에게 시설물 상태 및 하자 여부 자료 요구함",
                    on_change=_sync_sb_ev_to_disclosure,
                    args=(nonce_sb,),
                )

        # 확인·설명서 전체 항목 체크 전용 버튼 (클릭 시 전체 편집 화면 + 우측 확인·설명서 미리보기 연동)
        with st.container(key="sb_disc_full_wrap"):
            st.button(
                "📝 확인·설명서 전체 항목 체크",
                key="sb_btn_disc_full_mode",
                use_container_width=True,
                on_click=_open_disclosure_full_mode,
                help="중개대상물 확인·설명서의 모든 항목을 섹션별로 체크·입력하고 우측 미리보기로 즉시 확인합니다.",
            )

        for m_key, m_label in (
            ("archive", "📂 저장된 계약서함"),
            ("law", "⚖️ 법령·판례 조회"),
        ):
            if st.button(
                m_label,
                key=f"sb_nav_{m_key}",
                type="primary" if cur_menu == m_key else "secondary",
                use_container_width=True,
            ):
                if cur_menu != m_key:
                    st.session_state["rf_main_menu"] = m_key
                    st.rerun()

        st.markdown("---")

        # ② 문서 다운로드 슬롯 (계약서 작성 화면에서 실시간 PDF/Word 버튼이 채워짐)
        st.markdown("#### 🖨️ 문서 다운로드")
        sidebar_dl_slot = st.container()

        st.markdown("---")

        # 스마트폰·PC 앱 설치(QR) 전용 버튼
        if st.button(
            "📱 스마트폰·PC 앱 설치 (QR)",
            key="sb_btn_qr_install",
            use_container_width=True,
            help="스마트폰 카메라로 스캔해 홈 화면 앱처럼 설치할 수 있는 QR코드를 띄웁니다.",
        ):
            _open_qr_install_dialog()

        st.markdown("---")

        # ③ 인쇄·화면 설정 (기본 접힘)
        with st.expander("⚙️ 인쇄·화면 설정", expanded=False):
            ui_font_scale = st.radio(
                "🔤 글자 크기",
                options=["보통", "크게", "아주 크게"],
                horizontal=True,
                key="ui_font_scale",
            )
            color_mode = st.radio(
                "출력 색상",
                options=["color", "bw"],
                format_func=lambda m: "🎨 컬러" if m == "color" else "🖨️ 흑백",
                horizontal=True,
                key="color_mode",
            )
            blank_form_mode = st.toggle(
                "📄 빈 양식 모드 (날짜·특약 비우기)",
                key="blank_form_mode",
                help="켜면 날짜를 '20  년  월  일' 빈칸으로 두고 기본 특약도 비워 수기용 빈 양식으로 출력합니다.",
            )
            draft_mode = st.toggle(
                "초안 워터마크",
                key="draft_mode",
                help="미리보기 및 출력물 배경에 '사전 검토용 초안 (계약 효력 없음)' 표시",
            )
            st.button(
                "🔒 문서 잠금",
                key="sb_btn_lock_app",
                use_container_width=True,
                disabled=not bool(configured_password),
                on_click=lambda: st.session_state.__setitem__("authenticated", False),
                help=(
                    "화면을 즉시 잠그고 비밀번호 입력 화면으로 돌아갑니다."
                    if configured_password
                    else "APP_PASSWORD가 설정되지 않은 로컬 환경에서는 비활성화됩니다."
                ),
            )

            st.markdown("---")
            # 사용자 한글(.hwpx) 템플릿 업로드
            sel_type_for_hwpx = st.session_state.get("contract_type", "nursing_home_transfer")
            type_cfg_hwpx = clauses_lib.get(sel_type_for_hwpx) or {}
            hwpx_label = type_cfg_hwpx.get("label", sel_type_for_hwpx)
            has_user_hwpx = has_custom_hwpx_template(sel_type_for_hwpx)
            st.markdown(f"**📘 사용자 한글(.hwpx) 템플릿** {'(등록됨)' if has_user_hwpx else '(선택)'}")
            uploaded_hwpx = st.file_uploader(
                f"{hwpx_label} 전용 .hwpx",
                type=["hwpx"],
                key=f"hwpx_uploader_{sel_type_for_hwpx}",
                label_visibility="collapsed",
            )
            hc1, hc2 = st.columns(2)
            with hc1:
                if st.button(
                    "📤 등록",
                    disabled=uploaded_hwpx is None,
                    use_container_width=True,
                    key=f"hwpx_save_btn_{sel_type_for_hwpx}",
                ):
                    if uploaded_hwpx is not None:
                        ok_up, up_msg, _ = save_custom_hwpx_template(
                            sel_type_for_hwpx, uploaded_hwpx.getvalue()
                        )
                        if ok_up:
                            st.success(up_msg)
                            st.rerun()
                        else:
                            st.error(up_msg)
            with hc2:
                if st.button(
                    "🗑️ 해제",
                    disabled=not has_user_hwpx,
                    use_container_width=True,
                    key=f"hwpx_reset_btn_{sel_type_for_hwpx}",
                ):
                    reset_custom_hwpx_template(sel_type_for_hwpx)
                    st.success("사용자 .hwpx 템플릿이 해제되었습니다.")
                    st.rerun()
            if st.checkbox("지원 치환 태그 보기", key=f"show_tags_{sel_type_for_hwpx}"):
                st.markdown("\n".join(f"- `{tag}`: {desc}" for tag, desc in HWPX_PLACEHOLDER_GUIDE))

            st.markdown("---")
            # Gemini API 키 설정 (기존 기능 보존)
            current_key = get_gemini_api_key(st.secrets)
            key_badge = f"활성 ({mask_api_key(current_key)})" if current_key else "미설정"
            st.markdown(f"**🔑 Gemini API 키** ({key_badge})")
            key_input = st.text_input(
                "Gemini API 키",
                type="password",
                placeholder="AIza...",
                key="sb_gemini_api_key_input",
                label_visibility="collapsed",
            )
            k1, k2 = st.columns(2)
            with k1:
                if st.button("💾 키 저장", key="sb_save_gemini_key_btn", type="primary", use_container_width=True):
                    ok_save, save_msg = save_gemini_api_key_to_secrets(key_input)
                    if ok_save:
                        last_ai = st.session_state.get("ai_last_result")
                        if isinstance(last_ai, dict) and last_ai.get("error_type") == "NO_API_KEY":
                            st.session_state["ai_last_result"] = None
                        st.session_state["sb_gemini_key_feedback"] = ("success", save_msg)
                        st.rerun()
                    else:
                        st.session_state["sb_gemini_key_feedback"] = ("error", save_msg)
                        st.rerun()
            with k2:
                if st.button(
                    "🗑️ 키 삭제",
                    key="sb_del_gemini_key_btn",
                    disabled=not current_key,
                    use_container_width=True,
                ):
                    delete_gemini_api_key_from_secrets()
                    st.session_state["sb_gemini_key_feedback"] = ("info", "저장된 Gemini API 키가 삭제되었습니다.")
                    st.rerun()
            fb = st.session_state.pop("sb_gemini_key_feedback", None)
            if fb:
                lvl, fb_msg = fb
                if lvl == "success":
                    st.success(fb_msg)
                elif lvl == "error":
                    st.error(fb_msg)
                else:
                    st.info(fb_msg)

    return cur_menu, sidebar_dl_slot, ui_font_scale, color_mode, blank_form_mode, draft_mode


def render_attachments_and_ai_panel(
    contract_id: str,
    contract_type: str,
    type_cfg: dict[str, Any],
    live_form: dict[str, Any],
    p1_role: str,
    p2_role: str,
) -> None:
    """입력 폼 최상단: 증빙서류 카메라 촬영·갤러리 업로드 보관 및 AI 자동 채우기."""
    existing_atts = list_attachments(contract_id)
    panel_title = (
        f"📎 증빙서류 보관 및 AI 자동 채우기 (보관 중: {len(existing_atts)}건)"
        if existing_atts
        else "📎 증빙서류 보관 및 AI 자동 채우기 (신분증·건축물대장·등기부등본)"
    )

    with st.expander(panel_title, expanded=bool(st.session_state.get("_expand_att_section", False))):
        c1, c2 = st.columns([0.9, 1.6])
        with c1:
            att_cat = st.selectbox(
                "증빙서류 분류",
                options=ATTACHMENT_CATEGORIES,
                key="att_category_select",
            )
        with c2:
            id_role = st.radio(
                "신분증 적용 대상",
                options=["party1", "party2"],
                format_func=lambda r: (
                    f"매도인·임대인·양도인 ({p1_role})"
                    if r == "party1"
                    else f"매수인·임차인·양수인 ({p2_role})"
                ),
                horizontal=True,
                key="ai_id_role",
            )

        tab_upload, tab_cam = st.tabs(["🖼️ 갤러리 / 파일 업로드 (JPG·PNG·PDF)", "📷 카메라 직접 촬영"])

        with tab_upload:
            uploaded_files = st.file_uploader(
                "증빙서류 파일 선택 (다중 선택 가능)",
                type=["jpg", "jpeg", "png", "pdf"],
                accept_multiple_files=True,
                key=f"att_uploader_{contract_id}_{len(existing_atts)}",
            )
            if st.button(
                "📥 선택 파일 보관함에 저장",
                disabled=not uploaded_files,
                use_container_width=True,
                key="save_uploaded_atts_btn",
            ):
                payload = _build_storage_payload(live_form, contract_type, type_cfg)
                ensure_contract_record_exists(contract_id, contract_type, type_cfg["label"], payload)
                if st.session_state.get("current_contract_status") == "unsaved":
                    st.session_state["current_contract_status"] = "draft"
                for uf in uploaded_files or []:
                    mime = uf.type or (
                        "application/pdf" if uf.name.lower().endswith(".pdf") else "image/jpeg"
                    )
                    save_attachment(contract_id, att_cat, uf.name, uf.getvalue(), mime)
                st.session_state["_expand_att_section"] = True
                st.success(f"{len(uploaded_files or [])}건의 증빙서류가 `data/attachments/{contract_id}/`에 보관되었습니다.")
                st.rerun()

        with tab_cam:
            captured_photos: list[dict[str, Any]] = st.session_state.setdefault("captured_photos", [])
            cam_step: int = int(st.session_state.get("cam_step", 0))
            camera_open: bool = bool(st.session_state.get("camera_mode_open", True))
            cam_photo = None

            just_saved_msg = st.session_state.get("_cam_just_saved_msg", "")
            if just_saved_msg and not camera_open:
                st.success(just_saved_msg)

            if not camera_open:
                if st.button(
                    "📷 카메라 촬영 화면 다시 열기",
                    use_container_width=True,
                    type="primary",
                    key="reopen_cam_studio_btn",
                ):
                    st.session_state["camera_mode_open"] = True
                    st.session_state["_cam_just_saved_msg"] = ""
                    st.session_state["_expand_att_section"] = True
                    st.rerun()
            else:
                with st.container(key="camera_studio"):
                    # 상단 큼직한 촬영 장수 배지
                    st.markdown(
                        f'<div class="cam-count-badge">📷 현재 촬영된 서류: '
                        f'<span class="cam-count-pill">{len(captured_photos)}장</span></div>',
                        unsafe_allow_html=True,
                    )

                    # 촬영된 사진 썸네일 + 삭제(X) 버튼 (최대 4장씩 가로 정렬)
                    if captured_photos:
                        with st.container(key="cam_thumb_strip"):
                            per_row = 4
                            for row_start in range(0, len(captured_photos), per_row):
                                row_items = captured_photos[row_start : row_start + per_row]
                                t_cols = st.columns(per_row, gap="small")
                                for offset, item in enumerate(row_items):
                                    abs_idx = row_start + offset
                                    with t_cols[offset]:
                                        st.image(item["bytes"], use_container_width=True)
                                        if st.button(
                                            f"✕ #{abs_idx + 1}",
                                            key=f"del_cap_photo_{item['id']}",
                                            use_container_width=True,
                                        ):
                                            st.session_state["captured_photos"] = [
                                                p for p in captured_photos if p["id"] != item["id"]
                                            ]
                                            st.session_state["_expand_att_section"] = True
                                            st.rerun()

                    # 세로로 크고 군더더기 없는 카메라 뷰파인더
                    cam_photo = st.camera_input(
                        "서류 촬영",
                        key=f"cam_{cam_step}",
                        label_visibility="collapsed",
                    )

                    total_ready_photos = len(captured_photos) + (1 if cam_photo is not None else 0)

                    # 하단 단순·큼직한 버튼 2개
                    with st.container(key="cam_add_btn_wrap"):
                        if st.button(
                            "➕ 사진 추가 / 연속 촬영",
                            disabled=cam_photo is None,
                            use_container_width=True,
                            key="cam_add_next_btn",
                        ):
                            if cam_photo is not None:
                                next_num = len(captured_photos) + 1
                                captured_photos.append(
                                    {
                                        "id": f"cap_{cam_step}_{next_num}",
                                        "bytes": cam_photo.getvalue(),
                                        "mime": cam_photo.type or "image/jpeg",
                                        "category": att_cat,
                                        "filename": f"camera_{att_cat}_{next_num}.jpg",
                                    }
                                )
                                st.session_state["captured_photos"] = captured_photos
                                st.session_state["cam_step"] = cam_step + 1
                                st.session_state["_cam_just_saved_msg"] = ""
                                st.session_state["_expand_att_section"] = True
                                st.rerun()

                    with st.container(key="cam_finish_btn_wrap"):
                        if st.button(
                            f"✅ 촬영 마무리 및 저장 (총 {total_ready_photos}장)",
                            disabled=total_ready_photos == 0,
                            use_container_width=True,
                            key="cam_finish_save_btn",
                        ):
                            photos_to_save = list(captured_photos)
                            if cam_photo is not None:
                                next_num = len(photos_to_save) + 1
                                photos_to_save.append(
                                    {
                                        "id": f"cap_{cam_step}_{next_num}",
                                        "bytes": cam_photo.getvalue(),
                                        "mime": cam_photo.type or "image/jpeg",
                                        "category": att_cat,
                                        "filename": f"camera_{att_cat}_{next_num}.jpg",
                                    }
                                )
                            if photos_to_save:
                                payload = _build_storage_payload(live_form, contract_type, type_cfg)
                                ensure_contract_record_exists(contract_id, contract_type, type_cfg["label"], payload)
                                if st.session_state.get("current_contract_status") == "unsaved":
                                    st.session_state["current_contract_status"] = "draft"
                                for p_item in photos_to_save:
                                    save_attachment(
                                        contract_id,
                                        p_item["category"],
                                        p_item["filename"],
                                        p_item["bytes"],
                                        p_item["mime"],
                                    )
                                st.session_state["captured_photos"] = []
                                st.session_state["cam_step"] = cam_step + 1
                                st.session_state["camera_mode_open"] = False
                                st.session_state["_cam_just_saved_msg"] = (
                                    f"✅ 촬영한 증빙서류 총 {len(photos_to_save)}장이 보관함에 저장되었습니다. "
                                    "아래 [✨ AI로 서류 읽어 자동 채우기]를 눌러 바로 반영하세요."
                                )
                                st.session_state["_expand_att_section"] = True
                                st.rerun()

        # 보관된 증빙서류 열람 및 다운로드
        if existing_atts:
            st.markdown("---")
            st.markdown(f"**🗂️ 보관된 증빙서류 ({len(existing_atts)}건)**")
            for att in existing_atts:
                att_id = att["id"]
                raw_bytes = read_attachment_bytes(att["stored_path"])
                row_c1, row_c2, row_c3 = st.columns([2.4, 1.0, 0.7])
                with row_c1:
                    kb = max(1, int(att["file_size"]) // 1024)
                    st.markdown(f"`[{att['category']}]` **{att['original_filename']}** ({kb:,} KB)")
                    if raw_bytes and att["mime_type"].startswith("image/"):
                        with st.expander("미리보기", expanded=False):
                            st.image(raw_bytes, use_container_width=True)
                with row_c2:
                    if raw_bytes:
                        st.download_button(
                            "⬇️ 열기/저장",
                            data=raw_bytes,
                            file_name=att["original_filename"],
                            mime=att["mime_type"],
                            key=f"att_dl_{att_id}",
                            use_container_width=True,
                        )
                with row_c3:
                    if st.button("삭제", key=f"att_del_{att_id}", use_container_width=True):
                        delete_attachment(att_id)
                        st.session_state["_expand_att_section"] = True
                        st.rerun()

        # AI 자동 채우기 (Gemini API 연동 — 미저장 업로드/촬영 파일도 1클릭 자동 포함·보관)
        st.markdown("---")
        pending_captured = list(st.session_state.get("captured_photos", []))
        pending_upload_cnt = len(uploaded_files or []) + len(pending_captured) + (1 if cam_photo is not None else 0)
        total_available = len(existing_atts) + pending_upload_cnt
        api_key = get_gemini_api_key(st.secrets)

        if not api_key:
            st.warning(
                "🔑 **GEMINI_API_KEY 미설정**: 좌측 사이드바 하단의 **`🔑 Gemini API 키 설정`**에 "
                "API 키를 붙여넣고 **[💾 저장]**을 누르시면 즉시 AI 자동 채우기가 활성화됩니다."
            )

        if st.button(
            f"✨ AI로 서류 읽어 자동 채우기 (대상: {p1_role if id_role == 'party1' else p2_role} / 서류 {total_available}건)",
            disabled=total_available == 0,
            type="primary",
            use_container_width=True,
            key="ai_autofill_btn",
        ):
            # 아직 보관함에 저장하지 않은 업로드/연속촬영 파일이 있으면 먼저 자동 보관
            if pending_upload_cnt > 0:
                payload = _build_storage_payload(live_form, contract_type, type_cfg)
                ensure_contract_record_exists(contract_id, contract_type, type_cfg["label"], payload)
                if st.session_state.get("current_contract_status") == "unsaved":
                    st.session_state["current_contract_status"] = "draft"
                for uf in uploaded_files or []:
                    mime = uf.type or (
                        "application/pdf" if uf.name.lower().endswith(".pdf") else "image/jpeg"
                    )
                    save_attachment(contract_id, att_cat, uf.name, uf.getvalue(), mime)
                for p_item in pending_captured:
                    save_attachment(
                        contract_id,
                        p_item["category"],
                        p_item["filename"],
                        p_item["bytes"],
                        p_item["mime"],
                    )
                if cam_photo is not None:
                    save_attachment(
                        contract_id,
                        att_cat,
                        f"camera_{att_cat}_{len(pending_captured) + 1}.jpg",
                        cam_photo.getvalue(),
                        cam_photo.type or "image/jpeg",
                    )
                if pending_captured or cam_photo is not None:
                    st.session_state["captured_photos"] = []
                    st.session_state["cam_step"] = int(st.session_state.get("cam_step", 0)) + 1
                    st.session_state["camera_mode_open"] = False
                existing_atts = list_attachments(contract_id)

            docs_for_ai = []
            for att in existing_atts:
                b = read_attachment_bytes(att["stored_path"])
                if b:
                    docs_for_ai.append(
                        {
                            "category": att["category"],
                            "filename": att["original_filename"],
                            "mime_type": att["mime_type"],
                            "data": b,
                        }
                    )

            with st.status("🤖 AI 증빙서류 자동 채우기 실행 중...", expanded=True) as status_box:
                def _on_ai_step(msg: str) -> None:
                    status_box.write(msg)
                    status_box.update(label=msg)

                ai_res = extract_contract_fields_from_documents(
                    documents=docs_for_ai,
                    api_key=api_key,
                    id_target_role=id_role,
                    timeout_seconds=60,
                    on_progress=_on_ai_step,
                )
                if ai_res.get("ok"):
                    status_box.update(label="✅ 1) 이미지 보정 → 2) API 전송 → 3) 응답 파싱 완료!", state="complete")
                else:
                    status_box.update(
                        label=f"🚨 중단됨 [{ai_res.get('error_type', 'ERROR')}]",
                        state="error",
                    )
            _queue_pending_autofill(ai_res, contract_type)
            st.rerun()

        # 최근 AI 자동 채우기 진단 결과 투명 표시 (단계 로그·성공/실패·원본 응답 모두 유지)
        last_ai = st.session_state.get("ai_last_result")
        if isinstance(last_ai, dict):
            if last_ai.get("ok"):
                applied_keys = last_ai.get("applied_keys") or list(last_ai.get("mapped_fields", {}).keys())
                pretty_names = ", ".join(
                    _field_display_name(k, p1_role, p2_role) for k in applied_keys
                )
                st.success(f"✅ {last_ai.get('message', '')}\n\n**반영 항목**: {pretty_names}")
                with st.expander("🔍 AI 판독 단계 로그 · 원본 JSON · 이미지 보정 내역 보기", expanded=False):
                    if last_ai.get("step_log"):
                        st.markdown("\n".join(f"- {s}" for s in last_ai["step_log"]))
                    if last_ai.get("preprocess_notes"):
                        st.caption("이미지 전처리: " + " | ".join(last_ai["preprocess_notes"]))
                    st.json(last_ai.get("mapped_fields", {}))
                    st.code(last_ai.get("raw_response_text", ""), language="json")
            else:
                err_code = last_ai.get("error_type", "ERROR")
                st.error(f"🚨 AI 자동 채우기 실패 [{err_code}]: {last_ai.get('message', '알 수 없는 오류')}")
                if last_ai.get("step_log"):
                    st.markdown("**진행 단계 로그:**\n" + "\n".join(f"- {s}" for s in last_ai["step_log"]))
                if last_ai.get("preprocess_notes"):
                    st.caption("이미지 전처리 내역: " + " | ".join(last_ai["preprocess_notes"]))
                raw_txt = last_ai.get("raw_response_text", "")
                if raw_txt:
                    st.markdown("**🔍 AI 원본 응답 / 오류 상세:**")
                    st.code(raw_txt, language="json")


CLAUSE_FILTER_GROUPS = ["전체", "필수 기본", "대출·융자", "하자·시설", "세금·비용", "행정·승계"]


def _classify_clause_group(clause: dict[str, Any]) -> str:
    """특약 메타데이터(category/title/required)를 상황별 표준 5대 카테고리로 분류한다."""
    raw = f"{clause.get('category', '')} {clause.get('title', '')}"
    if any(k in raw for k in ("근저당", "융자", "대출", "보증보험", "에스크로", "유보", "권리변동", "권리말소")):
        return "대출·융자"
    if any(k in raw for k in ("하자", "시설", "수선", "지상물", "분묘", "매설", "경작", "농작물", "비품", "생활", "원상복구", "위반건축물")):
        return "하자·시설"
    if any(k in raw for k in ("세금", "부가세", "포괄양수도", "관리비", "정산", "체납", "보수", "비용", "직불금", "인건비")):
        return "세금·비용"
    if any(k in raw for k in ("농취증", "인허가", "허가", "승계", "명도", "임대차", "지정", "행정", "도로", "맹지", "경계", "측량", "대항력", "전입", "영업", "경업")):
        return "행정·승계"
    if clause.get("required") or any(k in raw for k in ("기본", "현황", "법령")):
        return "필수 기본"
    return "행정·승계"


def render_clause_selector(
    contract_type: str,
    type_cfg: dict[str, Any],
    live_form: dict[str, Any],
) -> list[str]:
    """③ 전문가용 정밀 특약사항 시스템 (상황별 카테고리 필터, 스마트 변수 자동 치환, AI 법률 특약 생성, 순서 이동 ▲/▼ 및 개별 삭제)."""
    nonce = st.session_state["_form_nonce"]
    overrides: dict[str, Any] = st.session_state.get("_clause_overrides", {})
    clauses_def: list[dict[str, Any]] = type_cfg.get("clauses", [])
    meta_info = get_type_meta(contract_type)
    p1_role = meta_info["party1"]
    p2_role = meta_info["party2"]

    # 직전 실행에서 예약된 위젯 초기화 / 체크 해제 안전 처리 (위젯 생성 전 실행)
    for k_clear in st.session_state.pop("_pending_clear_keys", []):
        st.session_state[k_clear] = ""
    for k_uncheck in st.session_state.pop("_pending_uncheck_keys", []):
        st.session_state[k_uncheck] = False

    st.caption(
        "💡 스마트 변수 자동 치환 지원: `{잔금일}`, `{계약일}`, `{인도일}`, `{매매대금}`, `{보증금}`, `{계약금}`, `{잔금}` 등이 본문 입력값과 실시간 연동됩니다."
    )

    # 1) 모든 프리셋 특약의 세션 키 초기화 및 카테고리 분류
    preset_by_id: dict[str, dict[str, Any]] = {}
    available_groups: list[str] = ["전체"]
    for clause in clauses_def:
        cid = clause["id"]
        preset_by_id[cid] = clause
        grp = _classify_clause_group(clause)
        if grp not in available_groups:
            available_groups.append(grp)
        saved_c = overrides.get(cid, {})
        chk_key = f"chk_{nonce}_{contract_type}_{cid}"
        txt_key = f"txt_{nonce}_{contract_type}_{cid}"
        if chk_key not in st.session_state:
            st.session_state[chk_key] = bool(saved_c.get("checked", clause.get("required", False)))
        if txt_key not in st.session_state:
            st.session_state[txt_key] = str(saved_c.get("template", clause["template"]))

    # 카테고리 정렬 순서 유지
    ordered_groups = [g for g in CLAUSE_FILTER_GROUPS if g in available_groups]
    filter_key = f"clause_cat_filter_{contract_type}"
    if st.session_state.get(filter_key) not in ordered_groups:
        st.session_state[filter_key] = "전체"

    selected_group = st.radio(
        "📂 상황별 특약 카테고리 필터",
        options=ordered_groups,
        horizontal=True,
        key=filter_key,
    )

    # 기본 특약 전체 적용 / 전체 해제 원클릭 바
    def _apply_all_standard_presets(c_type: str, n_cur: int, c_ids: list[str], f_key: str) -> None:
        for _cid in c_ids:
            st.session_state[f"chk_{n_cur}_{c_type}_{_cid}"] = True
        st.session_state[f_key] = "전체"

    def _uncheck_all_standard_presets(c_type: str, n_cur: int, c_ids: list[str]) -> None:
        for _cid in c_ids:
            st.session_state[f"chk_{n_cur}_{c_type}_{_cid}"] = False

    preset_ids = [c["id"] for c in clauses_def]
    if preset_ids:
        pa_col1, pa_col2 = st.columns([1.45, 1.0], gap="small")
        with pa_col1:
            st.button(
                f"✅ 기본 특약 전체 적용 ({len(preset_ids)}개 항)",
                key=f"btn_apply_all_std_{nonce}_{contract_type}",
                type="primary",
                use_container_width=True,
                on_click=_apply_all_standard_presets,
                args=(contract_type, nonce, preset_ids, filter_key),
                help="현재 물건·거래 유형의 표준 추천 특약을 한 번에 모두 체크해 계약서에 반영합니다.",
            )
        with pa_col2:
            st.button(
                "⬜ 추천 특약 전체 해제",
                key=f"btn_clear_all_std_{nonce}_{contract_type}",
                use_container_width=True,
                on_click=_uncheck_all_standard_presets,
                args=(contract_type, nonce, preset_ids),
                help="체크된 추천 특약을 모두 해제하고 원하는 항목만 선택합니다.",
            )

    # 2) 필터링된 체크박스 라이브러리 렌더링 + 전체 체크 항목 텍스트 실시간 해석
    resolved_presets: dict[str, str] = {}
    for clause in clauses_def:
        cid = clause["id"]
        saved_c = overrides.get(cid, {})
        chk_key = f"chk_{nonce}_{contract_type}_{cid}"
        txt_key = f"txt_{nonce}_{contract_type}_{cid}"
        grp = _classify_clause_group(clause)
        show_here = selected_group == "전체" or grp == selected_group

        if show_here:
            badge = "🔴 필수" if clause.get("required") else "🔵 선택"
            label = f"{badge} [{grp}] {clause['title']}"
            checked = st.checkbox(label, key=chk_key)
        else:
            checked = bool(st.session_state.get(chk_key, False))

        if checked:
            var_meta: dict[str, dict[str, Any]] = clause.get("variables", {})
            saved_vars: dict[str, Any] = saved_c.get("variables", {})
            var_values: dict[str, Any] = {}

            if var_meta:
                if show_here:
                    var_cols = st.columns(min(len(var_meta), 2))
                for idx, (var_name, vmeta) in enumerate(var_meta.items()):
                    vkey = f"var_{nonce}_{contract_type}_{cid}_{var_name}"
                    bind_field = vmeta.get("bind_field")
                    default_val = saved_vars.get(var_name, vmeta.get("default", ""))

                    if bind_field and bind_field in live_form and var_name not in saved_vars:
                        bound_val = live_form[bind_field]
                        if vmeta.get("type") == "date":
                            default_val = format_date_kr(bound_val, zero_pad=True)
                        else:
                            default_val = str(bound_val) if bound_val else ""

                    if vkey not in st.session_state:
                        st.session_state[vkey] = default_val
                    elif bind_field and vmeta.get("type") == "date":
                        bound_str = format_date_kr(live_form.get(bind_field), zero_pad=True)
                        prev_bind_key = f"_prev_bind_{vkey}"
                        if st.session_state.get(prev_bind_key) != bound_str:
                            st.session_state[vkey] = bound_str
                            st.session_state[prev_bind_key] = bound_str

                    if show_here:
                        with var_cols[idx % len(var_cols)]:
                            var_values[var_name] = st.text_input(
                                vmeta.get("label", var_name),
                                key=vkey,
                                placeholder=f"{{{var_name}}}",
                            )
                    else:
                        var_values[var_name] = st.session_state.get(vkey, default_val)

            if show_here:
                with st.expander("✏️ 특약 문구 직접 수정", expanded=False):
                    edited_template = st.text_area(
                        "특약 원문 ({변수명} 유지 가능)",
                        key=txt_key,
                        height=78,
                        label_visibility="collapsed",
                    )
            else:
                edited_template = str(st.session_state.get(txt_key, clause["template"]))

            resolved = substitute_clause_variables(edited_template, var_values, var_meta)
            resolved = resolve_smart_clause_placeholders(resolved, live_form)
            resolved_presets[cid] = resolved

    # 3) ⚖️ 전문 법률 특약 작성 스튜디오 (기존 AI API 호출 로직 유지 + 전문가 스타일 리디자인)
    st.markdown("---")
    custom_map: dict[str, list[str]] = st.session_state["custom_clauses_by_type"]
    custom_list: list[str] = custom_map.setdefault(contract_type, [])
    meta_map: dict[str, list[dict[str, str]]] = st.session_state.setdefault("custom_clause_meta_by_type", {})
    meta_list: list[dict[str, str]] = meta_map.setdefault(contract_type, [])
    clause_uploader.sync_clause_meta_list(custom_list, meta_list)
    order_map: dict[str, list[str]] = st.session_state.setdefault("clause_order_by_type", {})

    with st.container(key="legal_clause_studio"):
        st.markdown(
            """
            <div class="legal-studio-title">⚖️ 전문 법률 특약 작성 스튜디오</div>
            <div class="legal-studio-sub">협의 내용을 입력하면 법적 효력을 갖춘 표준 특약 조항으로 정교하게 작성합니다.</div>
            """,
            unsafe_allow_html=True,
        )
        ai_note_key = f"ai_clause_note_{nonce}_{contract_type}"
        ai_note_text = st.text_area(
            "현장 협의 내용 입력",
            key=ai_note_key,
            height=120,
            placeholder=(
                "예) 잔금일 전까지 매도인이 도배·장판을 완료하고, 입주 후 6개월 내 누수 발생 시 "
                "매도인이 수리비를 부담한다. / 요양원 종사자 유인 금지 및 위반 시 위약금 1억 원"
            ),
            label_visibility="collapsed",
        )
        if st.button(
            "⚖️ 전문 법률 특약으로 작성 · 추가",
            key=f"ai_clause_gen_btn_{nonce}_{contract_type}",
            type="primary",
            use_container_width=True,
        ):
            api_key = get_gemini_api_key(st.secrets)
            with st.spinner("⚖️ 협의 내용을 표준 법률 특약 조항으로 작성하는 중입니다..."):
                gen_res = generate_legal_clauses_from_text(
                    user_note=ai_note_text,
                    contract_type_label=type_cfg["label"],
                    api_key=api_key,
                    party1_label=p1_role,
                    party2_label=p2_role,
                    timeout_seconds=60,
                )
            if gen_res.get("ok"):
                added_clauses = [str(c).strip() for c in gen_res.get("clauses", []) if str(c).strip()]
                for new_c in added_clauses:
                    custom_list.append(new_c)
                    meta_list.append({"source": "ai", "upload_batch_id": "", "source_filename": ""})
                st.session_state["_pending_clear_keys"] = [ai_note_key]
                st.session_state["_ai_clause_feedback"] = (
                    "success",
                    f"✅ 전문 법률 특약 {len(added_clauses)}개 항이 계약서에 추가되었습니다.",
                )
                st.rerun()
            else:
                st.session_state["_ai_clause_feedback"] = ("error", gen_res.get("message", "특약 작성에 실패했습니다."))
                st.rerun()

        ai_fb = st.session_state.get("_ai_clause_feedback")
        if isinstance(ai_fb, tuple) and len(ai_fb) == 2:
            if ai_fb[0] == "success":
                st.success(ai_fb[1])
            else:
                st.error(ai_fb[1])

    # 3-2) 📎 별도 특약 문서 업로드 · 바로 첨부 (.docx / .hwpx / .pdf / .txt)
    up_fb_key = f"_clause_upload_fb_{contract_type}"
    with st.expander("📎 별도 특약 문서 업로드 · 바로 첨부 (.docx / .hwpx / .pdf / .txt)", expanded=False):
        st.caption(
            "별도로 작성해 둔 특약 문서(.docx, .hwpx, .pdf, .txt)를 올리면 조항별로 자동 분리해 계약서에 바로 추가하거나 전체 교체할 수 있습니다."
        )
        up_file = st.file_uploader(
            "특약 문서 파일 선택",
            type=list(clause_uploader.SUPPORTED_CLAUSE_EXTENSIONS),
            key=f"clause_doc_uploader_{nonce}_{contract_type}",
            label_visibility="collapsed",
        )
        if up_file is not None:
            raw_bytes = up_file.getvalue()
            file_sig = hashlib.sha256(f"{up_file.name}:".encode("utf-8") + raw_bytes).hexdigest()[:16]
            cache_key = f"_clause_upload_parsed_{contract_type}"
            cached = st.session_state.get(cache_key)
            if not isinstance(cached, dict) or cached.get("sig") != file_sig:
                parsed_res = clause_uploader.parse_clause_file(up_file.name, raw_bytes)
                parsed_res["sig"] = file_sig
                parsed_res["filename"] = up_file.name
                st.session_state[cache_key] = parsed_res
            else:
                parsed_res = cached

            if not parsed_res.get("ok"):
                st.warning(f"⚠️ {parsed_res.get('error', '문서에서 특약 조항을 추출하지 못했습니다.')}")
            else:
                extracted_items: list[str] = parsed_res.get("clauses") or []
                st.markdown(
                    f"**📄 `{up_file.name}`에서 총 {len(extracted_items)}개 특약 조항 추출됨** "
                    "(반영할 조항을 선택하세요)"
                )
                selected_upload_clauses: list[str] = []
                for idx_u, cl_text in enumerate(extracted_items):
                    chk_u_key = f"up_cl_chk_{nonce}_{contract_type}_{file_sig}_{idx_u}"
                    if chk_u_key not in st.session_state:
                        st.session_state[chk_u_key] = True
                    preview_lbl = f"{idx_u + 1}. {cl_text}"
                    if st.checkbox(preview_lbl, key=chk_u_key):
                        selected_upload_clauses.append(cl_text)

                # 대량 오첨부 방지 안내 (20개 이상 조항 추출 시 경고)
                if len(extracted_items) >= 20:
                    st.warning(
                        f"⚠️ 총 {len(extracted_items)}개 항이 추출되었습니다. "
                        "계약서 특약 문서가 맞는지 확인 후 추가하세요."
                    )

                st.caption(
                    f"선택된 조항: **{len(selected_upload_clauses)} / {len(extracted_items)}항** · "
                    "⚠️ '전체 교체'를 누르면 현재 체크된 표준 특약과 기존 맞춤 특약이 모두 비워지고 업로드 조항으로 대체됩니다."
                )
                ub1, ub2 = st.columns(2, gap="small")
                with ub1:
                    if st.button(
                        "➕ 기존 특약 뒤에 바로 추가",
                        key=f"up_cl_append_btn_{nonce}_{contract_type}",
                        type="primary",
                        disabled=len(selected_upload_clauses) == 0,
                        use_container_width=True,
                    ):
                        batch_id = clause_uploader.create_upload_batch_id()
                        for item_txt in selected_upload_clauses:
                            custom_list.append(item_txt)
                            meta_list.append(
                                {
                                    "source": "upload",
                                    "upload_batch_id": batch_id,
                                    "source_filename": up_file.name,
                                }
                            )
                        st.session_state[up_fb_key] = (
                            "success",
                            f"✅ `{up_file.name}`의 특약 {len(selected_upload_clauses)}개 항을 기존 특약 뒤에 추가했습니다.",
                        )
                        st.rerun()
                with ub2:
                    if st.button(
                        "🔄 업로드 문서로 특약 전체 교체",
                        key=f"up_cl_replace_btn_{nonce}_{contract_type}",
                        disabled=len(selected_upload_clauses) == 0,
                        use_container_width=True,
                    ):
                        # 현재 유형의 모든 표준 프리셋 체크 해제 예약 + 기존 맞춤 특약/메타/순서 완전 교체
                        pending_unchecks = list(st.session_state.get("_pending_uncheck_keys", []))
                        for clause_def in clauses_def:
                            p_chk_key = f"chk_{nonce}_{contract_type}_{clause_def['id']}"
                            if p_chk_key not in pending_unchecks:
                                pending_unchecks.append(p_chk_key)
                        st.session_state["_pending_uncheck_keys"] = pending_unchecks
                        batch_id = clause_uploader.create_upload_batch_id()
                        custom_list[:] = list(selected_upload_clauses)
                        meta_list[:] = [
                            {
                                "source": "upload",
                                "upload_batch_id": batch_id,
                                "source_filename": up_file.name,
                            }
                            for _ in selected_upload_clauses
                        ]
                        order_map[contract_type] = [f"c:{i}" for i in range(len(selected_upload_clauses))]
                        st.session_state[up_fb_key] = (
                            "success",
                            f"🔄 기존 특약을 비우고 `{up_file.name}`의 특약 {len(selected_upload_clauses)}개 항으로 전체 교체했습니다.",
                        )
                        st.rerun()

        up_fb = st.session_state.get(up_fb_key)
        if isinstance(up_fb, tuple) and len(up_fb) == 2:
            if up_fb[0] == "success":
                st.success(up_fb[1])
            else:
                st.error(up_fb[1])

    # 3-3) 📂 현재 계약서에 첨부된 특약 문서 목록 및 파일별 일괄 삭제
    attached_batches = clause_uploader.summarize_attached_batches(custom_list, meta_list)
    if attached_batches:
        st.markdown("**📂 현재 계약서에 첨부된 특약 문서**")
        for b_idx, batch in enumerate(attached_batches):
            bid = batch["upload_batch_id"]
            b_name = batch["source_filename"]
            b_cnt = batch["count"]
            bc_info, bc_del = st.columns([2.7, 1.3], gap="small")
            with bc_info:
                st.markdown(
                    f'<div class="clause-order-card">📄 <strong>{html.escape(b_name)}</strong> ({b_cnt}개 항)</div>',
                    unsafe_allow_html=True,
                )
            with bc_del:
                if st.button(
                    "🗑️ 이 문서만 일괄 삭제",
                    key=f"cl_batch_del_{nonce}_{contract_type}_{bid}_{b_idx}",
                    use_container_width=True,
                ):
                    cur_ord = list(order_map.get(contract_type, []))
                    new_ord, removed_n = clause_uploader.remove_clauses_by_batch_id(
                        custom_list, meta_list, cur_ord, bid
                    )
                    order_map[contract_type] = new_ord
                    st.session_state[up_fb_key] = (
                        "success",
                        f"🗑️ `{b_name}`에서 추가된 특약 {removed_n}개 항만 일괄 삭제했습니다.",
                    )
                    st.rerun()

    # 4) 수동 사용자 정의 특약 직접 추가
    st.markdown("**➕ 사용자 정의 특약 직접 추가**")
    c_in, c_btn = st.columns([4, 1])
    new_clause_key = f"new_custom_clause_{nonce}_{contract_type}"
    with c_in:
        new_clause_text = st.text_input(
            "새 특약 내용 입력",
            key=new_clause_key,
            placeholder="예: 잔금일({잔금일}) 전까지 도배 및 장판을 신규 시공한다.",
            label_visibility="collapsed",
        )
    with c_btn:
        if st.button("추가", key=f"add_btn_{nonce}_{contract_type}", use_container_width=True):
            if new_clause_text.strip():
                custom_list.append(new_clause_text.strip())
                meta_list.append({"source": "manual", "upload_batch_id": "", "source_filename": ""})
                st.session_state["_pending_clear_keys"] = [new_clause_key]
                st.rerun()

    # 5) 적용된 특약 통합 순서 관리 (일괄 정리 3종 + ▲ 위로 / ▼ 아래로 / 🗑️ 개별 삭제)
    clause_uploader.sync_clause_meta_list(custom_list, meta_list)
    order_tokens: list[str] = list(order_map.get(contract_type, []))

    valid_tokens: list[str] = [f"p:{cid}" for cid in resolved_presets] + [
        f"c:{i}" for i, txt in enumerate(custom_list) if str(txt).strip()
    ]
    valid_set = set(valid_tokens)
    # 기존 순서를 최대한 보존하되, 제거된 항목은 빼고 새로 추가된 항목은 뒤에 추가
    order_tokens = [tok for tok in order_tokens if tok in valid_set]
    for tok in valid_tokens:
        if tok not in order_tokens:
            order_tokens.append(tok)
    order_map[contract_type] = order_tokens

    rendered_list: list[str] = []
    multi_del_key = f"cl_multi_del_mode_{nonce}_{contract_type}"
    clear_confirm_key = f"cl_clear_all_confirm_{nonce}_{contract_type}"
    if not order_tokens:
        st.session_state[clear_confirm_key] = False
        st.session_state[multi_del_key] = False
    if order_tokens:
        st.markdown("---")
        annex_hint = (
            f" · 📄 **{len(order_tokens)}항 (5항 초과 → 2페이지 [별지] 자동 분리)**"
            if len(order_tokens) > MAX_INLINE_CLAUSE_COUNT
            else " · A4 1페이지 내 표시 (5항 초과 시 별지 자동 분리)"
        )
        st.markdown(f"**📋 적용된 특약 순서 관리 (총 {len(order_tokens)}항)**")
        st.caption(annex_hint.lstrip(" · "))

        # 상단 컴팩트 일괄 정리 관리 바 3종: ① 다중 선택 삭제 토글 / ② 표준 특약만 남기기 / ③ 전체 삭제
        has_custom_items = any(tok.startswith("c:") for tok in order_tokens)

        mb1, mb2, mb3 = st.columns([1.35, 1.45, 0.95], gap="small")
        with mb1:
            multi_del_mode = st.toggle("☑️ 다중 선택 삭제", key=multi_del_key)
        with mb2:
            if st.button(
                "🧹 표준 특약만 남기기",
                key=f"cl_keep_std_btn_{nonce}_{contract_type}",
                disabled=not has_custom_items,
                use_container_width=True,
                help="기본 [표준] 특약만 남기고 업로드·AI·직접 추가한 나머지 특약을 한 번에 정리합니다.",
            ):
                custom_list.clear()
                meta_list.clear()
                order_map[contract_type] = [tok for tok in order_tokens if tok.startswith("p:")]
                st.session_state[clear_confirm_key] = False
                st.toast("🧹 [표준] 특약만 남기고 나머지 특약을 모두 정리했습니다.")
                st.rerun()
        with mb3:
            if st.button(
                "🗑️ 전체 삭제",
                key=f"cl_clear_all_btn_{nonce}_{contract_type}",
                use_container_width=True,
                help="현재 적용된 모든 특약(표준·맞춤 전체)을 비웁니다.",
            ):
                st.session_state[clear_confirm_key] = True
                st.rerun()

        # ③ 전체 삭제 2단계 확인 박스
        if st.session_state.get(clear_confirm_key):
            st.warning("⚠️ 적용된 모든 특약(표준·맞춤·업로드 전체)을 삭제할까요?")
            cc1, cc2 = st.columns(2, gap="small")
            with cc1:
                if st.button(
                    "✅ 전체 삭제 확정",
                    key=f"cl_clear_all_yes_{nonce}_{contract_type}",
                    type="primary",
                    use_container_width=True,
                ):
                    pending_unchecks = list(st.session_state.get("_pending_uncheck_keys", []))
                    for clause_def in clauses_def:
                        p_chk_key = f"chk_{nonce}_{contract_type}_{clause_def['id']}"
                        if p_chk_key not in pending_unchecks:
                            pending_unchecks.append(p_chk_key)
                    st.session_state["_pending_uncheck_keys"] = pending_unchecks
                    custom_list.clear()
                    meta_list.clear()
                    order_map[contract_type] = []
                    st.session_state[clear_confirm_key] = False
                    st.toast("🗑️ 적용된 모든 특약을 삭제했습니다.")
                    st.rerun()
            with cc2:
                if st.button(
                    "취소",
                    key=f"cl_clear_all_no_{nonce}_{contract_type}",
                    use_container_width=True,
                ):
                    st.session_state[clear_confirm_key] = False
                    st.rerun()

        # ① 다중 선택 삭제 토글 ON 시 상단 [전체 선택] [선택 항목 일괄 삭제] 바
        if multi_del_mode:
            msel_keys = {tok: f"cl_msel_{nonce}_{contract_type}_{tok}" for tok in order_tokens}
            selected_tokens = [tok for tok in order_tokens if st.session_state.get(msel_keys[tok], False)]
            all_selected = len(selected_tokens) == len(order_tokens) and len(order_tokens) > 0

            def _toggle_select_all_clauses(target_val: bool, keys_to_set: list[str]) -> None:
                for k_item in keys_to_set:
                    st.session_state[k_item] = target_val

            ms1, ms2 = st.columns([1.0, 1.6], gap="small")
            with ms1:
                st.button(
                    "⬜ 전체 해제" if all_selected else "✅ 전체 선택",
                    key=f"cl_msel_all_btn_{nonce}_{contract_type}",
                    on_click=_toggle_select_all_clauses,
                    args=(not all_selected, list(msel_keys.values())),
                    use_container_width=True,
                )
            with ms2:
                if st.button(
                    f"🗑️ 선택 항목 일괄 삭제 ({len(selected_tokens)}건)",
                    key=f"cl_msel_del_btn_{nonce}_{contract_type}",
                    type="primary",
                    disabled=len(selected_tokens) == 0,
                    use_container_width=True,
                ):
                    pending_unchecks = list(st.session_state.get("_pending_uncheck_keys", []))
                    c_indices_to_del: set[int] = set()
                    surviving_tokens: list[str] = []
                    for tok in order_tokens:
                        if tok in selected_tokens:
                            tk, tid = tok.split(":", 1)
                            if tk == "p":
                                p_chk_key = f"chk_{nonce}_{contract_type}_{tid}"
                                if p_chk_key not in pending_unchecks:
                                    pending_unchecks.append(p_chk_key)
                            else:
                                c_indices_to_del.add(int(tid))
                        else:
                            surviving_tokens.append(tok)
                    st.session_state["_pending_uncheck_keys"] = pending_unchecks
                    new_order = clause_uploader.remove_clauses_by_indices(
                        custom_list, meta_list, surviving_tokens, c_indices_to_del
                    )
                    order_map[contract_type] = new_order
                    for k_item in msel_keys.values():
                        st.session_state.pop(k_item, None)
                    st.toast(f"🗑️ 선택한 특약 {len(selected_tokens)}개 항을 일괄 삭제했습니다.")
                    st.rerun()

        with st.container(key="clause_order_list"):
            for pos, tok in enumerate(order_tokens):
                kind, raw_id = tok.split(":", 1)
                if kind == "p":
                    raw_text = resolved_presets.get(raw_id, "")
                    tag_badge = "표준"
                else:
                    c_idx = int(raw_id)
                    raw_text = resolve_smart_clause_placeholders(str(custom_list[c_idx]), live_form)
                    c_meta = meta_list[c_idx] if c_idx < len(meta_list) and isinstance(meta_list[c_idx], dict) else {}
                    src_fn = str(c_meta.get("source_filename") or "").strip()
                    tag_badge = f"첨부:{src_fn}" if src_fn else "맞춤/AI"

                rendered_list.append(raw_text)
                if multi_del_mode:
                    oc_chk, oc_txt, oc_up, oc_dn, oc_del = st.columns([0.55, 5.25, 0.75, 0.75, 0.85], gap="small")
                    with oc_chk:
                        st.checkbox(
                            f"{pos + 1}항 선택",
                            key=f"cl_msel_{nonce}_{contract_type}_{tok}",
                            label_visibility="collapsed",
                        )
                else:
                    oc_txt, oc_up, oc_dn, oc_del = st.columns([5.8, 0.75, 0.75, 0.85], gap="small")

                with oc_txt:
                    st.markdown(
                        f'<div class="clause-order-card"><strong>{pos + 1}항 [{html.escape(tag_badge)}]</strong> {html.escape(raw_text)}</div>',
                        unsafe_allow_html=True,
                    )
                with oc_up:
                    if st.button(
                        "▲",
                        key=f"cl_up_{nonce}_{contract_type}_{pos}_{tok}",
                        disabled=(pos == 0),
                        use_container_width=True,
                        help="위로 이동",
                    ):
                        order_tokens[pos - 1], order_tokens[pos] = order_tokens[pos], order_tokens[pos - 1]
                        order_map[contract_type] = order_tokens
                        st.rerun()
                with oc_dn:
                    if st.button(
                        "▼",
                        key=f"cl_dn_{nonce}_{contract_type}_{pos}_{tok}",
                        disabled=(pos == len(order_tokens) - 1),
                        use_container_width=True,
                        help="아래로 이동",
                    ):
                        order_tokens[pos + 1], order_tokens[pos] = order_tokens[pos], order_tokens[pos + 1]
                        order_map[contract_type] = order_tokens
                        st.rerun()
                with oc_del:
                    if st.button(
                        "🗑️",
                        key=f"cl_del_{nonce}_{contract_type}_{pos}_{tok}",
                        use_container_width=True,
                        help="이 특약 삭제",
                    ):
                        if kind == "p":
                            chk_key = f"chk_{nonce}_{contract_type}_{raw_id}"
                            st.session_state.setdefault("_pending_uncheck_keys", []).append(chk_key)
                            order_tokens.pop(pos)
                            order_map[contract_type] = order_tokens
                        else:
                            del_idx = int(raw_id)
                            order_map[contract_type] = clause_uploader.remove_clauses_by_indices(
                                custom_list, meta_list, order_tokens, {del_idx}
                            )
                        st.rerun()

    st.markdown("---")
    a1, a2 = st.columns(2)
    with a1:
        live_form["attachment_note"] = st.text_input(
            "첨부 서류 표기",
            key=_wkey("attachment_note"),
            placeholder="예: 확인설명서 및 공제증서",
        )
    with a2:
        live_form["deposit_account"] = st.text_input(
            "입금계좌",
            key=_wkey("deposit_account"),
            placeholder="예: 기업 010-0000-0000 홍길동",
        )

    return rendered_list


def render_disclosure_editor(
    selected_type: str,
    live_form: dict[str, Any],
    blank_form_mode: bool,
) -> dict[str, Any]:
    """⑥ 중개대상물 확인·설명서(주거용[Ⅰ]·비주거용[Ⅱ]·토지[Ⅲ]) 연동 입력 패널."""
    auto_disc_type = get_default_disclosure_type(selected_type)
    disc_state = dict(
        st.session_state.get("_disclosure_data")
        or get_empty_disclosure_data(auto_disc_type, selected_type)
    )

    # 부동산·거래 유형 변경 시 확인·설명서 상단 유형 체크박스(주택 유형·비주거 용도·기본 요율) 즉시 자동 동기화
    if st.session_state.get("_disc_synced_contract_type") != selected_type:
        sub_auto = get_default_subtypes(selected_type)
        nonce_cur = st.session_state.get("_form_nonce", 0)
        disc_state["housing_type"] = sub_auto["housing_type"]
        disc_state["nonres_uses"] = list(sub_auto["nonres_uses"])
        st.session_state[f"d_{nonce_cur}_housing_type"] = sub_auto["housing_type"]
        st.session_state[f"d_{nonce_cur}_nonres_uses"] = list(sub_auto["nonres_uses"])
        default_rate = 0.4 if auto_disc_type == "residential" else 0.9
        if float(disc_state.get("fee_rate_pct") or 0.0) in (0.0, 0.4, 0.9):
            disc_state["fee_rate_pct"] = default_rate
            st.session_state[f"d_{nonce_cur}_fee_rate_pct"] = default_rate
        st.session_state["_disclosure_data"] = dict(disc_state)
        st.session_state["_disc_synced_contract_type"] = selected_type

    override_opt = str(disc_state.get("disclosure_type_override") or "auto")
    active_disc_type = override_opt if override_opt in DISCLOSURE_TYPE_META else auto_disc_type
    active_meta = DISCLOSURE_TYPE_META[active_disc_type]
    deal_mode_override = str(disc_state.get("deal_mode_override") or "auto")
    active_deal_mode = deal_mode_override if deal_mode_override in ("sale", "lease") else get_deal_mode(selected_type)

    exp_label = (
        f"⑥ 중개대상물 확인·설명서 연동 — {active_meta['short_label']} "
        f"({active_meta['form_no']} · {active_meta['revised_date']})"
    )
    with st.container(key="sec_disclosure"), st.expander(
        exp_label,
        expanded=bool(st.session_state.get("_expand_disclosure_section", False)),
    ):
        st.caption(
            "🔗 계약서의 **소재지·면적·지목·구조·금액·당사자·중개사 정보**는 확인·설명서에 실시간 100% 자동 반영됩니다. "
            "여기서는 확인·설명서 전용 항목만 간편하게 체크하세요."
        )

        # 상단 제어바: 서식 유형 선택 + 원클릭 정상 일괄 체크 + 비우기
        top_c1, top_c2, top_c3 = st.columns([1.4, 1.3, 0.9])
        with top_c1:
            type_opts = ["auto", "residential", "non_residential", "land"]
            type_labels = {
                "auto": f"🔄 자동 연동 ({DISCLOSURE_TYPE_META[auto_disc_type]['short_label']})",
                "residential": "🏠 주거용 건축물 [Ⅰ] (2026.8.11 개정)",
                "non_residential": "🏪 비주거용 건축물 [Ⅱ]",
                "land": "🌾 토지 [Ⅲ]",
            }
            cur_ov = disc_state.get("disclosure_type_override", "auto")
            if cur_ov not in type_opts:
                cur_ov = "auto"
            chosen_ov = st.selectbox(
                "확인·설명서 법정서식 선택",
                options=type_opts,
                index=type_opts.index(cur_ov),
                format_func=lambda k: type_labels[k],
                key=_dkey("disclosure_type_override", "auto"),
            )
            disc_state["disclosure_type_override"] = chosen_ov
            active_disc_type = chosen_ov if chosen_ov in DISCLOSURE_TYPE_META else auto_disc_type
            active_meta = DISCLOSURE_TYPE_META[active_disc_type]

        with top_c2:
            st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
            if st.button(
                "⚡ 실무 정상·양호 일괄 체크",
                key=f"btn_disc_preset_{st.session_state['_form_nonce']}",
                use_container_width=True,
                type="primary",
                help="등기부/대장 근거자료·적법 건축물·시설 정상·비선호시설 없음 등 실무 기본값을 한 번에 체크합니다.",
            ):
                preset = get_normal_preset_disclosure_data(active_disc_type, selected_type, current=disc_state)
                preset["disclosure_type_override"] = chosen_ov
                st.session_state["_disclosure_data"] = preset
                st.session_state["_pending_blank_form_mode"] = False
                st.session_state["_expand_disclosure_section"] = True
                # d_ 위젯 키만 새로고침
                for k in list(st.session_state.keys()):
                    if k.startswith("d_"):
                        del st.session_state[k]
                st.toast("⚡ 확인·설명서 실무 정상·양호 기본값이 일괄 반영되었습니다!")
                st.rerun()

        with top_c3:
            st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
            if st.button(
                "🧹 비우기",
                key=f"btn_disc_clear_{st.session_state['_form_nonce']}",
                use_container_width=True,
                help="확인·설명서 입력 항목만 모두 비웁니다.",
            ):
                empty_d = get_empty_disclosure_data(active_disc_type, selected_type)
                empty_d["disclosure_type_override"] = chosen_ov
                st.session_state["_disclosure_data"] = empty_d
                st.session_state["_expand_disclosure_section"] = True
                for k in list(st.session_state.keys()):
                    if k.startswith("d_"):
                        del st.session_state[k]
                st.rerun()

        opt_c1, opt_c2 = st.columns([1.2, 1.0])
        with opt_c1:
            disc_state["include_guide_pages"] = st.checkbox(
                "📎 뒤쪽 '작성방법' 안내 페이지까지 함께 출력",
                key=_dkey("include_guide_pages", False),
                help="실무에서는 보통 본문(주거용 4쪽/비주거용 3쪽/토지 2쪽)만 출력합니다.",
            )
        with opt_c2:
            deal_opts = ["auto", "sale", "lease"]
            deal_labels = {
                "auto": f"거래형태 자동 ({'임대' if get_deal_mode(selected_type) == 'lease' else '매매·교환'})",
                "sale": "매매·교환",
                "lease": "임대",
            }
            cur_dm = disc_state.get("deal_mode_override", "auto")
            if cur_dm not in deal_opts:
                cur_dm = "auto"
            disc_state["deal_mode_override"] = st.selectbox(
                "거래형태 표시",
                options=deal_opts,
                index=deal_opts.index(cur_dm),
                format_func=lambda k: deal_labels[k],
                key=_dkey("deal_mode_override", "auto"),
                label_visibility="collapsed",
            )
            active_deal_mode = (
                disc_state["deal_mode_override"]
                if disc_state["deal_mode_override"] in ("sale", "lease")
                else get_deal_mode(selected_type)
            )

        # 2026 개정 법정 필수항목 컴플라이언스 실시간 경고
        comp_warnings = validate_disclosure_compliance(
            active_disc_type, active_deal_mode, disc_state, blank_mode=blank_form_mode
        )
        if comp_warnings:
            with st.expander(f"⚠️ 법정 필수 확인 누락 점검 ({len(comp_warnings)}건)", expanded=False):
                for w in comp_warnings:
                    st.warning(w)

        tab_basic, tab_site, tab_fee = st.tabs(
            ["① 기본·권리·공법", "② 입지·관리·시설·현장안내", "③ 공시가격·세율·중개보수"]
        )

        # ---------------- TAB 1: 기본·권리·공법 ----------------
        with tab_basic:
            if active_disc_type == "residential":
                ht_opts = ["", "단독주택", "공동주택", "주거용 오피스텔"]
                ht_key = _dkey("housing_type", "")
                if st.session_state.get(ht_key) not in ht_opts:
                    st.session_state[ht_key] = ""
                disc_state["housing_type"] = st.selectbox(
                    "주택 유형",
                    options=ht_opts,
                    format_func=lambda x: x or "(선택 안 함)",
                    key=ht_key,
                )
            elif active_disc_type == "non_residential":
                disc_state["nonres_uses"] = st.multiselect(
                    "비주거용 건축물 용도 체크",
                    options=["업무용", "상업용", "공업용", "그 밖의 경우"],
                    key=_dkey("nonres_uses", []),
                )

            ev_options = [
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
            disc_state["evidence_docs"] = st.multiselect(
                "확인·설명 근거자료 등",
                options=ev_options,
                key=_dkey("evidence_docs", []),
            )
            ev1, ev2 = st.columns(2)
            with ev1:
                prev_ev_other = str(disc_state.get("evidence_other") or "")
                new_ev_other = st.text_input(
                    "그 밖의 근거자료", key=_dkey("evidence_other", ""), placeholder="예: 장기요양기관 지정서"
                )
                disc_state["evidence_other"] = new_ev_other
                if new_ev_other != prev_ev_other:
                    disc_state["evidence_other_checked"] = bool(new_ev_other.strip())
            with ev2:
                disc_state["material_request_note"] = st.text_input(
                    "대상물건 상태 자료요구 사항",
                    key=_dkey("material_request_note", ""),
                    placeholder="예: 매도(임대)인에게 상태 자료 요구·확인",
                )

            st.markdown("**① 대상물건 추가 표시 (소재지·면적·지목·구조는 계약서에서 자동 연동)**")
            b1, b2 = st.columns(2)
            with b1:
                disc_state["actual_land_status"] = st.text_input(
                    "토지 실제 이용 상태", key=_dkey("actual_land_status", ""), placeholder="예: 대지(건축물 부지), 현황 전"
                )
            if active_disc_type != "land":
                with b2:
                    disc_state["completion_year"] = st.text_input(
                        "준공년도 (증개축년도)", key=_dkey("completion_year", ""), placeholder="예: 2018년"
                    )
                b3, b4 = st.columns(2)
                with b3:
                    disc_state["actual_building_use"] = st.text_input(
                        "건축물 실제 용도", key=_dkey("actual_building_use", ""), placeholder="예: 아파트 / 노인요양시설"
                    )
                    disc_state["direction"] = st.text_input(
                        "방향", key=_dkey("direction", ""), placeholder="예: 남향 / 남동향"
                    )
                    disc_state["seismic_design"] = st.text_input(
                        "내진설계 적용여부", key=_dkey("seismic_design", ""), placeholder="예: 적용 / 확인불가"
                    )
                with b4:
                    disc_state["direction_basis"] = st.text_input(
                        "방향 기준", key=_dkey("direction_basis", ""), placeholder="예: 거실 창 / 주출입구"
                    )
                    disc_state["seismic_capacity"] = st.text_input(
                        "내진능력", key=_dkey("seismic_capacity", ""), placeholder="예: VII-0.22g / 확인불가"
                    )
                    viol_opts = ["", "적법", "위반"]
                    cur_v = disc_state.get("violation_status", "")
                    if cur_v not in viol_opts:
                        cur_v = ""
                    disc_state["violation_status"] = st.selectbox(
                        "건축물대장상 위반건축물 여부",
                        options=viol_opts,
                        index=viol_opts.index(cur_v),
                        format_func=lambda x: x or "(선택 안 함)",
                        key=_dkey("violation_status", ""),
                    )
                if disc_state["violation_status"] == "위반":
                    disc_state["violation_detail"] = st.text_input(
                        "위반건축물 위반내용", key=_dkey("violation_detail", ""), placeholder="예: 옥상 무단증축 12㎡"
                    )

            st.markdown("**② 권리관계 (등기부 기재사항 보완)**")
            r1, r2 = st.columns(2)
            with r1:
                disc_state["land_ownership_note"] = st.text_input(
                    "토지 소유권 사항 (비우면 매도/임대인 자동)", key=_dkey("land_ownership_note", "")
                )
                disc_state["land_other_rights_note"] = st.text_input(
                    "토지 소유권 외 권리사항", key=_dkey("land_other_rights_note", ""), placeholder="예: 근저당권, 지상권 등"
                )
            with r2:
                if active_disc_type != "land":
                    disc_state["building_ownership_note"] = st.text_input(
                        "건축물 소유권 사항 (비우면 자동)", key=_dkey("building_ownership_note", "")
                    )
                    disc_state["building_other_rights_note"] = st.text_input(
                        "건축물 소유권 외 권리사항 (비우면 채권최고액 자동)", key=_dkey("building_other_rights_note", "")
                    )

            if active_disc_type == "residential":
                rr1, rr2, rr3 = st.columns(3)
                with rr1:
                    t_opts = ["", "해당 없음", "확인"]
                    cur_t = disc_state.get("trust_status", "")
                    disc_state["trust_status"] = st.selectbox(
                        "신탁등기 여부", t_opts, index=t_opts.index(cur_t) if cur_t in t_opts else 0,
                        format_func=lambda x: x or "(미선택)", key=_dkey("trust_status", "")
                    )
                    if disc_state["trust_status"] == "확인":
                        disc_state["trust_explained"] = st.checkbox("신탁원부 주요내용 설명", key=_dkey("trust_explained", False))
                with rr2:
                    jm_opts = ["", "해당 없음", "확인"]
                    cur_jm = disc_state.get("joint_mortgage_status", "")
                    disc_state["joint_mortgage_status"] = st.selectbox(
                        "공동담보 여부", jm_opts, index=jm_opts.index(cur_jm) if cur_jm in jm_opts else 0,
                        format_func=lambda x: x or "(미선택)", key=_dkey("joint_mortgage_status", "")
                    )
                    if disc_state["joint_mortgage_status"] == "확인":
                        disc_state["joint_mortgage_explained"] = st.checkbox("공동담보 선순위 설명", key=_dkey("joint_mortgage_explained", False))
                with rr3:
                    rn_opts = ["", "해당 없음", "서류 확인(첨부)", "서류 미확인"]
                    cur_rn = disc_state.get("renewal_right_status", "")
                    disc_state["renewal_right_status"] = st.selectbox(
                        "계약갱신요구권 행사여부", rn_opts, index=rn_opts.index(cur_rn) if cur_rn in rn_opts else 0,
                        format_func=lambda x: x or "(미선택)", key=_dkey("renewal_right_status", "")
                    )

            if active_disc_type in {"residential", "non_residential"}:
                pr1, pr2 = st.columns(2)
                with pr1:
                    pr_opts = ["", "미등록", "등록"]
                    cur_pr = disc_state.get("private_rental_status", "")
                    disc_state["private_rental_status"] = st.selectbox(
                        "민간임대 등록여부", pr_opts, index=pr_opts.index(cur_pr) if cur_pr in pr_opts else 0,
                        format_func=lambda x: x or "(미선택)", key=_dkey("private_rental_status", "")
                    )
                with pr2:
                    if active_disc_type == "non_residential":
                        rn_opts = ["", "해당 없음", "서류 확인(첨부)", "서류 미확인"]
                        cur_rn = disc_state.get("renewal_right_status", "")
                        disc_state["renewal_right_status"] = st.selectbox(
                            "상가/주택 계약갱신요구권 행사여부", rn_opts,
                            index=rn_opts.index(cur_rn) if cur_rn in rn_opts else 0,
                            format_func=lambda x: x or "(미선택)", key=_dkey("renewal_right_status", "")
                        )
                if disc_state["private_rental_status"] == "등록":
                    disc_state["private_rental_types"] = st.multiselect(
                        "민간임대 유형", ["장기일반민간임대주택", "공공지원민간임대주택"], key=_dkey("private_rental_types", [])
                    )
                    pp1, pp2 = st.columns(2)
                    with pp1:
                        disc_state["private_rental_period"] = st.text_input("임대의무기간", key=_dkey("private_rental_period", ""))
                    with pp2:
                        disc_state["private_rental_start_date"] = st.text_input("임대개시일", key=_dkey("private_rental_start_date", ""))
                    if active_disc_type == "residential":
                        disc_state["private_rental_guarantee_explained"] = st.checkbox(
                            "임대보증금 보증 설명 완료", key=_dkey("private_rental_guarantee_explained", False)
                        )

            if active_disc_type == "residential":
                st.markdown("**④ 주거용 임대차 확인사항 (2026.8.11. 개정 필수 · 임대차 시)**")
                l1, l2 = st.columns(2)
                with l1:
                    disc_state["fixed_date_info"] = st.multiselect(
                        "확정일자 부여현황 정보",
                        ["임대인 자료 제출", "열람 동의", "임차인 권리 설명"],
                        key=_dkey("fixed_date_info", []),
                    )
                    disc_state["small_tenant_limit"] = st.text_input(
                        "소액임차인 범위 (만원 이하)", key=_dkey("small_tenant_limit", ""), placeholder="예: 16,500"
                    )
                with l2:
                    disc_state["tax_arrears_info"] = st.multiselect(
                        "국세 및 지방세 체납정보",
                        ["임대인 자료 제출", "열람 동의", "임차인 권리 설명"],
                        key=_dkey("tax_arrears_info", []),
                    )
                    disc_state["priority_repay_amount"] = st.text_input(
                        "최우선변제금액 (만원 이하)", key=_dkey("priority_repay_amount", ""), placeholder="예: 5,500"
                    )
                rs_opts = ["", "확인(확인서류 첨부)", "미확인(열람·교부 신청방법 설명)", "해당 없음"]
                cur_rs = disc_state.get("resident_record_status", "")
                disc_state["resident_record_status"] = st.selectbox(
                    "전입세대 확인서", rs_opts, index=rs_opts.index(cur_rs) if cur_rs in rs_opts else 0,
                    format_func=lambda x: x or "(미선택)", key=_dkey("resident_record_status", "")
                )

            st.markdown("**③ 토지이용계획·공법상 이용제한 (용도지역은 계약서에서 자동 연동)**")
            z1, z2, z3, z4 = st.columns(4)
            with z1:
                disc_state["land_use_district"] = st.text_input("용도지구", key=_dkey("land_use_district", ""))
            with z2:
                disc_state["land_use_zone"] = st.text_input("용도구역", key=_dkey("land_use_zone", ""))
            with z3:
                disc_state["building_coverage_limit"] = st.text_input("건폐율 상한(%)", key=_dkey("building_coverage_limit", ""), placeholder="예: 60")
            with z4:
                disc_state["floor_area_ratio_limit"] = st.text_input("용적률 상한(%)", key=_dkey("floor_area_ratio_limit", ""), placeholder="예: 200")
            z5, z6 = st.columns(2)
            with z5:
                disc_state["city_plan_facility"] = st.text_input("도시·군계획시설", key=_dkey("city_plan_facility", ""))
                disc_state["district_unit_plan"] = st.text_input("지구단위계획 등", key=_dkey("district_unit_plan", ""))
            with z6:
                disc_state["land_trade_permit_zone"] = st.checkbox("토지거래허가구역 해당", key=_dkey("land_trade_permit_zone", False))
                disc_state["speculative_zones"] = st.multiselect(
                    "투기지역 여부", ["토지투기지역", "주택투기지역", "투기과열지구"], key=_dkey("speculative_zones", [])
                )
            disc_state["other_use_restrictions"] = st.text_input(
                "그 밖의 이용제한 및 거래규제사항", key=_dkey("other_use_restrictions", ""), placeholder="예: 과밀억제권역, 가축사육제한구역 등"
            )

        # ---------------- TAB 2: 입지·관리·시설·현장안내 ----------------
        with tab_site:
            st.markdown("**입지조건 및 비선호시설**")
            s1, s2, s3, s4 = st.columns(4)
            with s1:
                disc_state["road_width_1"] = st.text_input("접도폭 1(m)", key=_dkey("road_width_1", ""), placeholder="예: 8")
            with s2:
                disc_state["road_width_2"] = st.text_input("접도폭 2(m)", key=_dkey("road_width_2", ""), placeholder="예: 6")
            with s3:
                rp_opts = ["", "포장", "비포장"]
                cur_rp = disc_state.get("road_paved", "")
                disc_state["road_paved"] = st.selectbox("도로포장", rp_opts, index=rp_opts.index(cur_rp) if cur_rp in rp_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("road_paved", ""))
            with s4:
                ra_opts = ["", "용이함", "불편함"]
                cur_ra = disc_state.get("road_access", "")
                disc_state["road_access"] = st.selectbox("접근성", ra_opts, index=ra_opts.index(cur_ra) if cur_ra in ra_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("road_access", ""))

            tr1, tr2, tr3 = st.columns([1.4, 0.9, 0.7])
            with tr1:
                disc_state["bus_stop"] = st.text_input("버스 정류장", key=_dkey("bus_stop", ""), placeholder="예: 시청앞")
                disc_state["subway_station"] = st.text_input("지하철 역", key=_dkey("subway_station", ""), placeholder="예: 강남")
            with tr2:
                tm_opts = ["", "도보", "차량"]
                cur_bm = disc_state.get("bus_mode", "")
                cur_sm = disc_state.get("subway_mode", "")
                disc_state["bus_mode"] = st.selectbox("버스 이동", tm_opts, index=tm_opts.index(cur_bm) if cur_bm in tm_opts else 0, format_func=lambda x: x or "-", key=_dkey("bus_mode", ""))
                disc_state["subway_mode"] = st.selectbox("지하철 이동", tm_opts, index=tm_opts.index(cur_sm) if cur_sm in tm_opts else 0, format_func=lambda x: x or "-", key=_dkey("subway_mode", ""))
            with tr3:
                disc_state["bus_min"] = st.text_input("버스(분)", key=_dkey("bus_min", ""), placeholder="5")
                disc_state["subway_min"] = st.text_input("지하철(분)", key=_dkey("subway_min", ""), placeholder="10")

            if active_disc_type != "land":
                pk1, pk2 = st.columns(2)
                with pk1:
                    pk_opts = ["", "없음", "전용주차시설", "공동주차시설", "그 밖의 주차시설"]
                    cur_pk = disc_state.get("parking_type", "")
                    disc_state["parking_type"] = st.selectbox("주차장", pk_opts, index=pk_opts.index(cur_pk) if cur_pk in pk_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("parking_type", ""))
                with pk2:
                    disc_state["parking_other"] = st.text_input("기타 주차시설 내용", key=_dkey("parking_other", ""))

                mg1, mg2 = st.columns(2)
                with mg1:
                    sc_opts = ["", "있음", "없음"]
                    cur_sc = disc_state.get("security_office", "")
                    disc_state["security_office"] = st.selectbox("경비실", sc_opts, index=sc_opts.index(cur_sc) if cur_sc in sc_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("security_office", ""))
                with mg2:
                    me_opts = ["", "위탁관리", "자체관리", "그 밖의 유형"]
                    cur_me = disc_state.get("mgmt_entity", "")
                    disc_state["mgmt_entity"] = st.selectbox("관리주체", me_opts, index=me_opts.index(cur_me) if cur_me in me_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("mgmt_entity", ""))

            if active_disc_type == "residential":
                ed1, ed2, ed3 = st.columns(3)
                with ed1:
                    disc_state["elem_school"] = st.text_input("초등학교", key=_dkey("elem_school", ""))
                    disc_state["elem_min"] = st.text_input("초등 소요(분)", key=_dkey("elem_min", ""))
                with ed2:
                    disc_state["mid_school"] = st.text_input("중학교", key=_dkey("mid_school", ""))
                    disc_state["mid_min"] = st.text_input("중학 소요(분)", key=_dkey("mid_min", ""))
                with ed3:
                    disc_state["high_school"] = st.text_input("고등학교", key=_dkey("high_school", ""))
                    disc_state["high_min"] = st.text_input("고등 소요(분)", key=_dkey("high_min", ""))

                st.markdown("**⑥ 관리비 세부 비목 (2026 주거용 서식)**")
                mf1, mf2 = st.columns(2)
                with mf1:
                    disc_state["mgmt_fee_total"] = st.text_input("월평균 관리비 총액(원)", key=_dkey("mgmt_fee_total", ""), placeholder="예: 150000")
                with mf2:
                    disc_state["mgmt_fee_common"] = st.text_input("공동관리비 총액(원)", key=_dkey("mgmt_fee_common", ""), placeholder="예: 80000")
                fee_items = ["전기료", "수도료", "가스사용료", "난방비", "인터넷 사용료", "TV 수신료"]
                disc_state["mgmt_fee_included"] = st.multiselect("관리비 포함 비목", fee_items, key=_dkey("mgmt_fee_included", []))
                disc_state["mgmt_fee_verifiable"] = st.multiselect("사용량/비용 확인가능 비목", fee_items, key=_dkey("mgmt_fee_verifiable", []))
                mm_opts = ["", "임대인이 직접 부과", "관리규약에 따라 부과", "그 밖의 부과 방식"]
                cur_mm = disc_state.get("mgmt_fee_method", "")
                disc_state["mgmt_fee_method"] = st.selectbox("관리비 부과방식", mm_opts, index=mm_opts.index(cur_mm) if cur_mm in mm_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("mgmt_fee_method", ""))

            un1, un2 = st.columns([0.9, 1.6])
            with un1:
                un_opts = ["", "없음", "있음"]
                cur_un = disc_state.get("undesirable_status", "")
                disc_state["undesirable_status"] = st.selectbox("비선호시설(1km 이내)", un_opts, index=un_opts.index(cur_un) if cur_un in un_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("undesirable_status", ""))
            with un2:
                disc_state["undesirable_detail"] = st.text_input("비선호시설 종류 및 위치", key=_dkey("undesirable_detail", ""))

            st.markdown("**Ⅱ. 실제 권리관계 (미공시 권리사항)**")
            disc_state["unrecorded_rights_note"] = st.text_area(
                "실제 권리관계 또는 공시되지 않은 물건의 권리 사항",
                key=_dkey("unrecorded_rights_note", ""),
                height=72,
                placeholder="예: 법정지상권·유치권 없음 / 기존 임차인 현황, 경작물, 분묘, 진입로 등 특이사항 기재",
            )

            if active_disc_type != "land":
                st.markdown("**내부·외부 시설물 및 벽면·바닥 상태**")
                f1, f2, f3 = st.columns(3)
                with f1:
                    disc_state["water_damage"] = st.selectbox("수도 파손", ["", "없음", "있음"], index=["", "없음", "있음"].index(disc_state.get("water_damage", "")) if disc_state.get("water_damage", "") in ["", "없음", "있음"] else 0, format_func=lambda x: x or "-", key=_dkey("water_damage", ""))
                    disc_state["water_pressure"] = st.selectbox("수도 용수량", ["", "정상", "부족함"], index=["", "정상", "부족함"].index(disc_state.get("water_pressure", "")) if disc_state.get("water_pressure", "") in ["", "정상", "부족함"] else 0, format_func=lambda x: x or "-", key=_dkey("water_pressure", ""))
                    disc_state["electric_status"] = st.selectbox("전기 공급", ["", "정상", "교체 필요"], index=["", "정상", "교체 필요"].index(disc_state.get("electric_status", "")) if disc_state.get("electric_status", "") in ["", "정상", "교체 필요"] else 0, format_func=lambda x: x or "-", key=_dkey("electric_status", ""))
                with f2:
                    disc_state["gas_type"] = st.selectbox("가스(취사용)", ["", "도시가스", "그 밖의 방식"], index=["", "도시가스", "그 밖의 방식"].index(disc_state.get("gas_type", "")) if disc_state.get("gas_type", "") in ["", "도시가스", "그 밖의 방식"] else 0, format_func=lambda x: x or "-", key=_dkey("gas_type", ""))
                    hs_opts = ["", "중앙공급", "개별공급", "지역난방"] if active_disc_type == "residential" else ["", "중앙공급", "개별공급"]
                    cur_hs = disc_state.get("heating_supply", "")
                    disc_state["heating_supply"] = st.selectbox("난방 공급", hs_opts, index=hs_opts.index(cur_hs) if cur_hs in hs_opts else 0, format_func=lambda x: x or "-", key=_dkey("heating_supply", ""))
                    disc_state["heating_operation"] = st.selectbox("난방 작동", ["", "정상", "수선 필요"], index=["", "정상", "수선 필요"].index(disc_state.get("heating_operation", "")) if disc_state.get("heating_operation", "") in ["", "정상", "수선 필요"] else 0, format_func=lambda x: x or "-", key=_dkey("heating_operation", ""))
                with f3:
                    hf_opts = ["", "도시가스", "기름", "프로판가스", "연탄", "그 밖의 종류"]
                    cur_hf = disc_state.get("heating_fuel", "")
                    disc_state["heating_fuel"] = st.selectbox("난방 연료", hf_opts, index=hf_opts.index(cur_hf) if cur_hf in hf_opts else 0, format_func=lambda x: x or "-", key=_dkey("heating_fuel", ""))
                    disc_state["elevator_status"] = st.selectbox("승강기", ["", "있음", "없음"], index=["", "있음", "없음"].index(disc_state.get("elevator_status", "")) if disc_state.get("elevator_status", "") in ["", "있음", "없음"] else 0, format_func=lambda x: x or "-", key=_dkey("elevator_status", ""))
                    disc_state["drainage_status"] = st.selectbox("배수", ["", "정상", "수선 필요"], index=["", "정상", "수선 필요"].index(disc_state.get("drainage_status", "")) if disc_state.get("drainage_status", "") in ["", "정상", "수선 필요"] else 0, format_func=lambda x: x or "-", key=_dkey("drainage_status", ""))

                w1, w2, w3 = st.columns(3)
                with w1:
                    disc_state["wall_crack"] = st.selectbox("벽면 균열", ["", "없음", "있음"], index=["", "없음", "있음"].index(disc_state.get("wall_crack", "")) if disc_state.get("wall_crack", "") in ["", "없음", "있음"] else 0, format_func=lambda x: x or "-", key=_dkey("wall_crack", ""))
                    disc_state["wall_leak"] = st.selectbox("벽면 누수", ["", "없음", "있음"], index=["", "없음", "있음"].index(disc_state.get("wall_leak", "")) if disc_state.get("wall_leak", "") in ["", "없음", "있음"] else 0, format_func=lambda x: x or "-", key=_dkey("wall_leak", ""))
                with w2:
                    fl_opts = ["", "깨끗함", "보통임", "수리 필요"]
                    cur_fl = disc_state.get("floor_status", "")
                    disc_state["floor_status"] = st.selectbox("바닥면", fl_opts, index=fl_opts.index(cur_fl) if cur_fl in fl_opts else 0, format_func=lambda x: x or "-", key=_dkey("floor_status", ""))
                    if active_disc_type == "residential":
                        wp_opts = ["", "깨끗함", "보통임", "도배 필요"]
                        cur_wp = disc_state.get("wallpaper_status", "")
                        disc_state["wallpaper_status"] = st.selectbox("도배", wp_opts, index=wp_opts.index(cur_wp) if cur_wp in wp_opts else 0, format_func=lambda x: x or "-", key=_dkey("wallpaper_status", ""))
                with w3:
                    if active_disc_type == "residential":
                        disc_state["smoke_detector"] = st.selectbox("단독경보형 감지기", ["", "없음", "있음"], index=["", "없음", "있음"].index(disc_state.get("smoke_detector", "")) if disc_state.get("smoke_detector", "") in ["", "없음", "있음"] else 0, format_func=lambda x: x or "-", key=_dkey("smoke_detector", ""))
                        if disc_state["smoke_detector"] == "있음":
                            disc_state["smoke_detector_qty"] = st.text_input("감지기 수량(개)", key=_dkey("smoke_detector_qty", ""))
                    else:
                        disc_state["fire_hydrant"] = st.selectbox("소방 소화전", ["", "없음", "있음"], index=["", "없음", "있음"].index(disc_state.get("fire_hydrant", "")) if disc_state.get("fire_hydrant", "") in ["", "없음", "있음"] else 0, format_func=lambda x: x or "-", key=_dkey("fire_hydrant", ""))
                        disc_state["fire_alarm"] = st.selectbox("소방 비상벨", ["", "없음", "있음"], index=["", "없음", "있음"].index(disc_state.get("fire_alarm", "")) if disc_state.get("fire_alarm", "") in ["", "없음", "있음"] else 0, format_func=lambda x: x or "-", key=_dkey("fire_alarm", ""))

                disc_state["other_facilities_note"] = st.text_input(
                    "그 밖의 시설물 (상업용 오수정화/공업용 전기·용수/홈오토메이션)",
                    key=_dkey("other_facilities_note", ""),
                )

            if active_disc_type == "residential":
                st.markdown("**⑬ 환경조건 및 ⑭ 현장안내 (2026 필수)**")
                e1, e2, e3 = st.columns(3)
                with e1:
                    sun_opts = ["", "풍부함", "보통임", "불충분"]
                    disc_state["sunlight_status"] = st.selectbox("일조량", sun_opts, index=sun_opts.index(disc_state.get("sunlight_status", "")) if disc_state.get("sunlight_status", "") in sun_opts else 0, format_func=lambda x: x or "-", key=_dkey("sunlight_status", ""))
                with e2:
                    ns_opts = ["", "아주 작음", "보통임", "심한 편임"]
                    disc_state["noise_status"] = st.selectbox("소음", ns_opts, index=ns_opts.index(disc_state.get("noise_status", "")) if disc_state.get("noise_status", "") in ns_opts else 0, format_func=lambda x: x or "-", key=_dkey("noise_status", ""))
                with e3:
                    vb_opts = ["", "아주 작음", "보통임", "심한 편임"]
                    disc_state["vibration_status"] = st.selectbox("진동", vb_opts, index=vb_opts.index(disc_state.get("vibration_status", "")) if disc_state.get("vibration_status", "") in vb_opts else 0, format_func=lambda x: x or "-", key=_dkey("vibration_status", ""))

                g1, g2 = st.columns(2)
                with g1:
                    sg_opts = ["", "개업공인중개사", "소속공인중개사", "중개보조원", "해당 없음"]
                    cur_sg = disc_state.get("showing_guide", "")
                    disc_state["showing_guide"] = st.selectbox("⑭ 현장안내자", sg_opts, index=sg_opts.index(cur_sg) if cur_sg in sg_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("showing_guide", ""))
                with g2:
                    if disc_state["showing_guide"] == "중개보조원":
                        an_opts = ["", "예", "아니오"]
                        cur_an = disc_state.get("assistant_notified", "")
                        disc_state["assistant_notified"] = st.selectbox("중개보조원 신분고지 여부 (필수)", an_opts, index=an_opts.index(cur_an) if cur_an in an_opts else 0, format_func=lambda x: x or "(미선택)", key=_dkey("assistant_notified", ""))

        # ---------------- TAB 3: 공시가격·세율·중개보수 ----------------
        with tab_fee:
            p1, p2 = st.columns(2)
            with p1:
                disc_state["official_land_price"] = st.text_input(
                    "개별공시지가 (㎡당 원)", key=_dkey("official_land_price", ""), placeholder="예: 1250000"
                )
            with p2:
                disc_state["official_building_price"] = st.text_input(
                    "건물(주택) 공시가격 (원)", key=_dkey("official_building_price", ""), placeholder="예: 350000000"
                )

            if active_deal_mode == "sale":
                st.markdown("**취득 시 부담할 조세 세율 (%)**")
                tx1, tx2, tx3, tx4 = st.columns([1, 1, 1, 1.1])
                with tx1:
                    disc_state["acq_tax_rate"] = st.text_input("취득세(%)", key=_dkey("acq_tax_rate", ""), placeholder="4.0")
                with tx2:
                    disc_state["rural_tax_rate"] = st.text_input("농어촌특별세(%)", key=_dkey("rural_tax_rate", ""), placeholder="0.2")
                with tx3:
                    disc_state["edu_tax_rate"] = st.text_input("지방교육세(%)", key=_dkey("edu_tax_rate", ""), placeholder="0.4")
                with tx4:
                    st.markdown("<div style='height:1.65rem;'></div>", unsafe_allow_html=True)
                    if st.button("표준세율 채우기", key=f"btn_disc_tax_{st.session_state['_form_nonce']}", use_container_width=True):
                        std = get_default_tax_rates(selected_type, active_deal_mode)
                        disc_state.update(std)
                        st.session_state["_disclosure_data"] = disc_state
                        for tk in ("acq_tax_rate", "rural_tax_rate", "edu_tax_rate"):
                            st.session_state.pop(f"d_{st.session_state['_form_nonce']}_{tk}", None)
                        st.rerun()
            else:
                st.caption("ℹ️ 임대차 계약은 법령상 취득세율 기재 대상에서 자동 제외됩니다.")

            st.markdown("**Ⅲ. 중개보수 및 실비 자동 산출**")
            dep_val = int(live_form.get("deposit", 0) or 0)
            rent_val = int(live_form.get("monthly_rent", 0) or 0)
            fc1, fc2, fc3 = st.columns(3)
            with fc1:
                disc_state["fee_rate_pct"] = st.number_input(
                    "협의 중개보수 요율 (%)",
                    min_value=0.0,
                    max_value=5.0,
                    step=0.05,
                    format="%.2f",
                    key=_dkey("fee_rate_pct", 0.4 if active_disc_type == "residential" else 0.9),
                )
            with fc2:
                disc_state["fee_manual_amount"] = st.number_input(
                    "정액 협의 시 직접입력 (원 · 0=자동)",
                    min_value=0,
                    step=100_000,
                    key=_dkey("fee_manual_amount", 0),
                )
            with fc3:
                disc_state["actual_expenses"] = st.number_input(
                    "실비 (원)",
                    min_value=0,
                    step=10_000,
                    key=_dkey("actual_expenses", 0),
                )

            fe1, fe2 = st.columns(2)
            with fe1:
                disc_state["fee_payment_timing"] = st.text_input(
                    "중개보수 지급시기", key=_dkey("fee_payment_timing", ""), placeholder="예: 잔금 지급일"
                )
            with fe2:
                disc_state["actual_expenses_note"] = st.text_input(
                    "실비 산출내역", key=_dkey("actual_expenses_note", ""), placeholder="예: 등기부·대장 발급비 등"
                )

            fee_preview = calculate_brokerage_fee(
                disc_type=active_disc_type,
                deal_mode=active_deal_mode,
                deposit_or_price=dep_val,
                monthly_rent=rent_val,
                rate_pct=float(disc_state.get("fee_rate_pct") or 0.0),
                actual_expenses=int(disc_state.get("actual_expenses") or 0),
                manual_fee=int(disc_state.get("fee_manual_amount") or 0),
            )
            st.info(
                f"💡 **{fee_preview['cap_desc']}**  \n"
                f"🧮 산출 결과: **{fee_preview['fee_amount']:,}원** "
                f"(실비 포함 합계 **{fee_preview['total_amount']:,}원**, 부가세 별도)"
                + (f"  \n`{fee_preview['formula']}`" if fee_preview["formula"] else "")
            )

    st.session_state["_disclosure_data"] = disc_state
    return disc_state


def main() -> None:
    inject_mobile_pinch_zoom_meta()
    configured_password = get_configured_password()
    if configured_password and not st.session_state.get("authenticated", False):
        render_password_lock_screen(configured_password)
        st.stop()
        return

    init_db()
    ensure_templates()
    ensure_state_initialized()
    _consume_pending_autofill()
    clauses_lib = load_clauses_library()

    # 좌측 사이드바 공통 컨트롤 센터 (① 메인 메뉴 3개 · ② 문서 다운로드 슬롯 · ③ 인쇄·화면 설정)
    (
        active_menu,
        sidebar_dl_slot,
        ui_font_scale,
        color_mode,
        blank_form_mode,
        draft_mode,
    ) = render_sidebar_control_center(clauses_lib, configured_password)
    inject_font_scale_css(ui_font_scale)

    # 앱 아이콘·PWA 메타 태그(<head>) 삽입
    app_branding.inject_pwa_head_meta(APP_ICON_PATH)

    # 초슬림 네이비 타이틀 배너 (세로 공간 극대화)
    st.markdown(
        """
        <div class="app-header-bar">
          <h1 class="app-header-title">REALTY FLOW</h1>
          <div class="app-header-divider"></div>
          <p class="app-header-sub">요양시설 · 아파트 · 주택 · 상가 · 농지 · 토지 전문 계약 플랫폼</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 메뉴 라우팅: 📂 저장된 계약서함 / ⚖️ 법령·판례 조회
    if active_menu == "archive":
        with sidebar_dl_slot:
            st.caption("📝 계약서 작성 화면에서 PDF·Word 다운로드가 활성화됩니다.")
        contract_archive.render_contract_archive(
            clauses_lib=clauses_lib,
            on_load_contract=apply_loaded_payload,
            on_new_contract=lambda: start_new_contract(keep_type=True),
        )
        return

    if active_menu == "law":
        with sidebar_dl_slot:
            st.caption("📝 계약서 작성 화면에서 PDF·Word 다운로드가 활성화됩니다.")
        law_api.render_law_lookup_view()
        return

    # ==================== 메인 뷰: 📝 계약서 작성 ====================
    active_type_key = st.session_state.get("contract_type", "nursing_home_transfer")
    if active_type_key not in CONTRACT_TYPE_THEMES:
        active_type_key = "nursing_home_transfer"
        st.session_state["contract_type"] = active_type_key
    selected_type = active_type_key
    theme = CONTRACT_TYPE_THEMES[active_type_key]
    active_prop_group = _get_property_group(active_type_key)
    active_deal_label = next(
        (lbl for lbl, ct in active_prop_group["deals"] if ct == active_type_key),
        active_prop_group["deals"][0][0],
    )

    # ==================== 상단 초슬림 1줄 컨트롤 바 ====================
    def _set_view_mode(target_mode: str) -> None:
        st.session_state["rf_view_mode"] = target_mode

    active_view_mode = st.session_state.get("rf_view_mode", "split")
    if active_view_mode not in ("split", "input", "preview"):
        active_view_mode = "split"

    with st.container(key="top_slim_bar"):
        c_badge, c_new, c_sample, c_reset, c_v_split, c_v_in, c_v_pre = st.columns(
            [2.15, 1.0, 0.72, 0.82, 1.02, 1.02, 1.22],
            gap="small",
            vertical_alignment="center",
        )
        with c_badge:
            st.markdown(
                f'<div class="main-active-type-badge" style="border-color:{theme["primary"]}55;'
                f'background:{theme["soft_bg"]};color:{theme["primary"]};">'
                f'<span class="main-active-type-prefix">현재 작성 중:</span>'
                f'<span class="main-active-type-value">{html.escape(active_prop_group["label"])} · {html.escape(active_deal_label)}</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
        with c_new:
            if st.button(
                "➕ 새 계약서",
                key="btn_top_new_contract",
                use_container_width=True,
                help="현재 화면을 비우고 새 문서 ID로 계약서를 시작합니다.",
            ):
                start_new_contract(keep_type=True)
                st.rerun()
        with c_sample:
            if st.button("📋 예시", key="btn_top_sample", use_container_width=True, help="선택한 계약 유형의 예시 데이터를 채웁니다."):
                apply_sample_to_form(selected_type)
                st.rerun()
        with c_reset:
            if st.button("🧹 초기화", key="btn_top_reset", use_container_width=True, help="모든 입력값을 초기화하고 빈 양식 모드로 전환합니다."):
                reset_form_to_empty()
                st.rerun()
        with c_v_split:
            st.button(
                "🖥️ 좌우 분할",
                key="btn_vm_split",
                type="primary" if active_view_mode == "split" else "secondary",
                use_container_width=True,
                on_click=_set_view_mode,
                args=("split",),
                help="PC 기본 보기: 좌측 입력 45% + 우측 A4 미리보기 55%",
            )
        with c_v_in:
            st.button(
                "✏️ 입력 집중",
                key="btn_vm_input",
                type="primary" if active_view_mode == "input" else "secondary",
                use_container_width=True,
                on_click=_set_view_mode,
                args=("input",),
                help="입력 폼만 100% 폭으로 넓게 보기 (모바일/빠른 입력 추천)",
            )
        with c_v_pre:
            st.button(
                "📄 문서 전체 보기",
                key="btn_vm_preview",
                type="primary" if active_view_mode == "preview" else "secondary",
                use_container_width=True,
                on_click=_set_view_mode,
                args=("preview",),
                help="A4 계약서·확인설명서만 100% 크게 보기 (고객 상담·모바일 확인 추천)",
            )

    inject_view_mode_css(active_view_mode)

    type_cfg = clauses_lib[selected_type]
    meta = get_type_meta(selected_type)
    p1_role = meta["party1"]
    p2_role = meta["party2"]
    amt_name = meta["amount_label"]
    current_cid = st.session_state["current_contract_id"]
    current_status = st.session_state.get("current_contract_status", "unsaved")

    live_form: dict[str, Any] = dict(st.session_state["_form_data"])
    is_disclosure_full_mode = bool(st.session_state.get("rf_disclosure_full_mode", False))

    # ==================== 좌측 입력 영역(45%) / 우측 문서 미리보기 전용(55%) ====================
    workspace_box = st.container(key="workspace_split")
    with workspace_box:
        col_form, col_preview = st.columns([4.5, 5.5], gap="medium")

    def _finalize_and_render_preview(
        final_live_form: dict[str, Any],
        final_live_disclosure: dict[str, Any],
        final_rendered_clauses: list[str],
        final_input_save_draft: bool,
        final_input_save_final: bool,
    ) -> None:
        # canonical 세션 동기화 (Single Source of Truth: st.session_state["contract_data"])
        st.session_state["_form_data"] = dict(final_live_form)
        st.session_state["_disclosure_data"] = dict(final_live_disclosure)
        st.session_state["_last_rendered_clauses"] = [] if blank_form_mode else list(final_rendered_clauses)
        st.session_state["contract_data"] = {
            "contract_id": current_cid,
            "status": current_status,
            "contract_type": selected_type,
            "form_data": dict(final_live_form),
            "disclosure_data": dict(final_live_disclosure),
            "rendered_clauses": [] if blank_form_mode else list(final_rendered_clauses),
        }

        # ==================== 공통 컨텍스트 빌드 ====================
        form_payload = dict(final_live_form)
        form_payload["doc_id"] = current_cid
        form_payload["contract_type"] = selected_type
        form_payload["contract_type_label"] = type_cfg["label"]
        form_payload["form_title"] = type_cfg["form_title"]
        form_payload["color_mode"] = color_mode
        form_payload["draft_mode"] = draft_mode
        form_payload["blank_form_mode"] = blank_form_mode
        form_payload["interim_date"] = final_live_form["interim_date"] if final_live_form.get("use_interim_date") else None
        form_payload["rendered_clauses"] = [] if blank_form_mode else final_rendered_clauses

        context = build_contract_context(form_payload)
        disc_context = build_disclosure_context(
            contract_type=selected_type,
            form_data=final_live_form,
            disc_data=final_live_disclosure,
            blank_mode=blank_form_mode,
            include_guide=bool(final_live_disclosure.get("include_guide_pages", False)),
            color_mode=color_mode,
        )
        disc_meta = disc_context["disc_meta"]

        date_tag = str(final_live_form.get("contract_date") or date.today()).replace("-", "")
        color_tag = "_컬러" if color_mode == "color" else "_흑백"
        draft_tag = "_초안" if draft_mode else ""
        clean_type_name = meta.get("short_label", type_cfg["label"]).replace(" ", "_")
        base_filename = f"{clean_type_name}_계약서_{date_tag}{color_tag}{draft_tag}"
        disc_filename = f"{clean_type_name}_확인설명서_{disc_meta['code']}_{date_tag}{color_tag}"
        bundle_filename = f"{clean_type_name}_계약서+확인설명서_합본_{date_tag}{color_tag}{draft_tag}"

        printable_contract_html = render_html(context, include_print_toolbar=True)
        printable_disc_html = render_disclosure_html(disc_context, include_print_toolbar=True)
        printable_bundle_html = render_bundle_html(context, disc_context, include_print_toolbar=True)
        has_user_hwpx = has_custom_hwpx_template(selected_type)

        # ==================== 좌측 사이드바 ② 문서 다운로드 섹션 채우기 ====================
        with sidebar_dl_slot:
            bundle_digest = hashlib.sha256(printable_bundle_html.encode("utf-8")).hexdigest()[:16]
            b_pdf_bytes, b_pdf_msg = _generate_bundle_pdf_cached(bundle_digest, context, disc_context)
            if b_pdf_bytes is not None:
                st.download_button(
                    "📦 합본 PDF (계약+확인서)",
                    data=b_pdf_bytes,
                    file_name=f"{bundle_filename}.pdf",
                    mime="application/pdf",
                    key="sb_dl_bundle_pdf",
                    use_container_width=True,
                    type="primary",
                    help=f"계약서 + {disc_meta['label']} 합본 A4 PDF ({b_pdf_msg})",
                )
            else:
                st.download_button(
                    "📦 합본 인쇄용 HTML",
                    data=printable_bundle_html.encode("utf-8"),
                    file_name=f"{bundle_filename}.html",
                    mime="text/html",
                    key="sb_dl_bundle_html",
                    use_container_width=True,
                    type="primary",
                    help=b_pdf_msg,
                )

            html_digest = hashlib.sha256(printable_contract_html.encode("utf-8")).hexdigest()[:16]
            pdf_bytes, pdf_msg = _generate_pdf_cached(html_digest, context)
            if pdf_bytes is not None:
                st.download_button(
                    "📄 계약서 PDF",
                    data=pdf_bytes,
                    file_name=f"{base_filename}.pdf",
                    mime="application/pdf",
                    key="sb_dl_contract_pdf",
                    use_container_width=True,
                    help=f"계약서만 A4 PDF 저장 ({pdf_msg})",
                )
            else:
                st.download_button(
                    "🖨️ 계약서 HTML",
                    data=printable_contract_html.encode("utf-8"),
                    file_name=f"{base_filename}_인쇄용.html",
                    mime="text/html",
                    key="sb_dl_contract_html",
                    use_container_width=True,
                    help=pdf_msg,
                )

            disc_digest = hashlib.sha256(printable_disc_html.encode("utf-8")).hexdigest()[:16]
            d_pdf_bytes, d_pdf_msg = _generate_disclosure_pdf_cached(disc_digest, disc_context)
            if d_pdf_bytes is not None:
                st.download_button(
                    "📋 확인·설명서 PDF",
                    data=d_pdf_bytes,
                    file_name=f"{disc_filename}.pdf",
                    mime="application/pdf",
                    key="sb_dl_disc_pdf",
                    use_container_width=True,
                    help=f"{disc_meta['label']} ({disc_context['total_pages']}쪽) A4 PDF ({d_pdf_msg})",
                )
            else:
                st.download_button(
                    "📋 확인·설명서 HTML",
                    data=printable_disc_html.encode("utf-8"),
                    file_name=f"{disc_filename}.html",
                    mime="text/html",
                    key="sb_dl_disc_html",
                    use_container_width=True,
                    help=d_pdf_msg,
                )

            docx_bytes = generate_docx(context, disc_context=disc_context)
            st.download_button(
                "📝 Word (.docx)",
                data=docx_bytes,
                file_name=f"{base_filename}.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                key="sb_dl_docx",
                use_container_width=True,
                help="MS Word 및 아래아한글에서 편집 가능한 계약서+확인·설명서 파일",
            )

            if has_user_hwpx:
                hwpx_bytes = generate_hwpx(context)
                st.download_button(
                    "📘 사용자 한글 (.hwpx)",
                    data=hwpx_bytes,
                    file_name=f"{base_filename}.hwpx",
                    mime="application/hwp+zip",
                    key="sb_dl_hwpx",
                    use_container_width=True,
                )

        # ==================== 우측 실시간 A4 미리보기 전용 패널 (초슬림 1줄 툴바 + 순수 문서 뷰) ====================
        save_draft_clicked = False
        save_final_clicked = False
        status_short_map = {"unsaved": "미저장", "draft": "임시저장", "completed": "저장완료"}
        status_short = status_short_map.get(current_status, "미저장")

        with col_preview, st.container(key="preview_pane"):
            with st.container(key="preview_top_toolbar"):
                pt_tabs, pt_meta, pt_draft, pt_final = st.columns([2.55, 1.05, 0.85, 0.9], gap="small")
                with pt_tabs:
                    doc_mode_opts = ["contract", "disclosure", "bundle"]
                    doc_mode_labels = {
                        "contract": "계약서",
                        "disclosure": "확인·설명서",
                        "bundle": "합본",
                    }
                    if "preview_doc_mode" not in st.session_state:
                        saved_doc_mode = st.session_state.get("_saved_preview_doc_mode", "contract")
                        st.session_state["preview_doc_mode"] = (
                            saved_doc_mode if saved_doc_mode in doc_mode_opts else "contract"
                        )

                    def _persist_preview_doc_mode() -> None:
                        cur_m = st.session_state.get("preview_doc_mode", "contract")
                        if cur_m in doc_mode_opts:
                            st.session_state["_saved_preview_doc_mode"] = cur_m

                    preview_doc_mode = st.radio(
                        "미리보기 문서 선택",
                        options=doc_mode_opts,
                        format_func=lambda k: doc_mode_labels[k],
                        horizontal=True,
                        key="preview_doc_mode",
                        on_change=_persist_preview_doc_mode,
                        label_visibility="collapsed",
                    )
                    st.session_state["_saved_preview_doc_mode"] = preview_doc_mode
                with pt_meta:
                    st.markdown(
                        f'<div class="preview-doc-id-mini">{current_cid} · {status_short}</div>',
                        unsafe_allow_html=True,
                    )
                with pt_draft:
                    save_draft_clicked = st.button("💾 임시저장", key="btn_preview_save_draft", use_container_width=True)
                with pt_final:
                    save_final_clicked = st.button(
                        "✅ 최종 저장", key="btn_preview_save_final", type="primary", use_container_width=True
                    )

                if preview_doc_mode == "disclosure":
                    active_pdf_bytes = d_pdf_bytes
                    active_pdf_name = f"{disc_filename}.pdf"
                    active_pdf_msg = d_pdf_msg
                    active_html_fallback = printable_disc_html
                    active_html_name = f"{disc_filename}.html"
                    active_doc_label = "확인·설명서"
                elif preview_doc_mode == "bundle":
                    active_pdf_bytes = b_pdf_bytes
                    active_pdf_name = f"{bundle_filename}.pdf"
                    active_pdf_msg = b_pdf_msg
                    active_html_fallback = printable_bundle_html
                    active_html_name = f"{bundle_filename}.html"
                    active_doc_label = "합본"
                else:
                    active_pdf_bytes = pdf_bytes
                    active_pdf_name = f"{base_filename}.pdf"
                    active_pdf_msg = pdf_msg
                    active_html_fallback = printable_contract_html
                    active_html_name = f"{base_filename}_인쇄용.html"
                    active_doc_label = "계약서"

                with st.container(key="preview_pdf_direct_btn"):
                    if active_pdf_bytes is not None:
                        st.download_button(
                            "📄 PDF 바로 저장",
                            data=active_pdf_bytes,
                            file_name=active_pdf_name,
                            mime="application/pdf",
                            key=f"btn_preview_direct_pdf_{preview_doc_mode}",
                            type="primary",
                            use_container_width=True,
                            help=f"현재 선택된 [{active_doc_label}] PDF를 스마트폰/PC에 즉시 저장합니다 ({active_pdf_msg})",
                        )
                    else:
                        st.download_button(
                            "📄 PDF 바로 저장 (HTML)",
                            data=active_html_fallback.encode("utf-8"),
                            file_name=active_html_name,
                            mime="text/html",
                            key=f"btn_preview_direct_html_{preview_doc_mode}",
                            type="primary",
                            use_container_width=True,
                            help=active_pdf_msg,
                        )

            if save_draft_clicked or save_final_clicked or final_input_save_draft or final_input_save_final:
                target_status = "completed" if (save_final_clicked or final_input_save_final) else "draft"
                storage_payload = _build_storage_payload(final_live_form, selected_type, type_cfg)
                save_contract(
                    contract_id=current_cid,
                    contract_type=selected_type,
                    contract_type_label=type_cfg["label"],
                    status=target_status,
                    payload=storage_payload,
                )
                st.session_state["current_contract_status"] = target_status
                msg = (
                    f"✅ 최종 저장 완료 ({current_cid})"
                    if target_status == "completed"
                    else f"💾 임시저장 완료 ({current_cid})"
                )
                st.toast(msg)
                st.rerun()

            with st.container(key="preview_iframe_box"):
                per_page_h = 1580 if active_view_mode == "preview" else 1220
                if preview_doc_mode == "disclosure":
                    active_printable_html = printable_disc_html
                    preview_height = max(1480, disc_context["total_pages"] * per_page_h + 120)
                elif preview_doc_mode == "bundle":
                    active_printable_html = printable_bundle_html
                    c_pages = 2 if context["is_annex"] else 1
                    preview_height = max(2500, (c_pages + disc_context["total_pages"]) * per_page_h + 160)
                else:
                    active_printable_html = printable_contract_html
                    c_pages = 2 if context["is_annex"] else 1
                    preview_height = max(1420, c_pages * per_page_h + 120)

                live_preview_html = _enhance_live_preview_html(
                    active_printable_html,
                    pdf_bytes=active_pdf_bytes,
                    pdf_filename=active_pdf_name,
                )
                if hasattr(st, "iframe"):
                    st.iframe(live_preview_html, height=preview_height)
                else:
                    components.html(live_preview_html, height=preview_height, scrolling=True)

    # ==================== [전용 모드] 확인·설명서 전체 항목 체크·입력 ====================
    if is_disclosure_full_mode:
        with col_form, st.container(key="form_pane"):
            live_disclosure = disclosure_full_editor.render_full_disclosure_workspace(
                selected_type=selected_type,
                live_form=live_form,
                blank_form_mode=blank_form_mode,
            )
            input_save_draft = False
            input_save_final = False
            if active_view_mode == "input":
                st.markdown("---")
                is1, is2 = st.columns(2, gap="small")
                with is1:
                    input_save_draft = st.button("💾 임시저장", key="btn_input_save_draft", use_container_width=True)
                with is2:
                    input_save_final = st.button(
                        "✅ 최종 저장", key="btn_input_save_final", type="primary", use_container_width=True
                    )
        rendered_clauses = list(st.session_state.get("_last_rendered_clauses", []))
        _finalize_and_render_preview(
            live_form, live_disclosure, rendered_clauses, input_save_draft, input_save_final
        )
        return

    with col_form, st.container(key="form_pane"):
        # 0. 최상단: 증빙서류 촬영·갤러리 업로드 보관 및 AI 자동 채우기
        with st.container(key="sec_ai_att"):
            render_attachments_and_ai_panel(
                contract_id=current_cid,
                contract_type=selected_type,
                type_cfg=type_cfg,
                live_form=live_form,
                p1_role=p1_role,
                p2_role=p2_role,
            )

        dashboard_tools.render_dashboard_tools()

        # ① 대상 부동산 / 토지 / 농지 / 아파트 / 다가구주택 / 오피스텔 / 상가 / 시설 / 점포의 표시
        sec1_label_map = {
            "nursing_home_transfer": "① 양도·양수 대상 요양시설의 표시",
            "apartment_sale": "① 아파트의 표시 (동·호수·대지권·면적)",
            "apartment_jeonse": "① 아파트의 표시 (동·호수·면적)",
            "apartment_wolse": "① 아파트의 표시 (동·호수·면적)",
            "multi_family_sale": "① 다가구주택의 표시 (소재지·층·면적)",
            "multi_family_jeonse": "① 다가구주택의 표시 (층·호수·임대면적)",
            "multi_family_wolse": "① 다가구주택의 표시 (층·호수·임대면적)",
            "officetel_sale": "① 오피스텔의 표시 (호실·공급/전용면적)",
            "officetel_jeonse": "① 오피스텔의 표시 (호실·공급/전용면적)",
            "officetel_wolse": "① 오피스텔의 표시 (호실·공급/전용면적)",
            "commercial_sale": "① 상가건물의 표시 (소재지·구조·호수·면적)",
            "commercial_lease": "① 상가건물의 표시",
            "premium_rights": "① 대상 점포 및 신규 임대차 조건",
            "farmland_sale": "① 농지의 표시 (지번·지목·면적·용도지역)",
            "land_sale": "① 토지의 표시 (지번·지목·면적·용도지역)",
        }
        sec1_label = sec1_label_map.get(selected_type, "① 부동산의 표시")
        with st.expander(sec1_label, expanded=True):
            if selected_type in ("land_sale", "farmland_sale"):
                is_farm = selected_type == "farmland_sale"
                live_form["address"] = st.text_input(
                    "농지 소재지 (지번)" if is_farm else "토지 소재지 (지번)",
                    key=_wkey("address"),
                    placeholder="예: 경기도 양평군 용문면 다문리 456-2" if is_farm else "예: 경기도 양평군 양서면 목왕리 123-4",
                )
                ld1, ld2 = st.columns(2)
                with ld1:
                    live_form["land_category"] = st.text_input(
                        "지목",
                        key=_wkey("land_category"),
                        placeholder="전, 답, 과수원 등" if is_farm else "전, 답, 대, 임야 등",
                    )
                with ld2:
                    live_form["land_area"] = st.text_input(
                        "공부상 면적 (㎡)", key=_wkey("land_area"), placeholder="예: 1000.0"
                    )
                    py_txt = format_pyeong(live_form["land_area"])
                    if py_txt:
                        st.markdown(
                            f'<div class="kr-amount-hint">약 {py_txt} (3.3058㎡ 기준 자동 환산)</div>',
                            unsafe_allow_html=True,
                        )

                ld3, ld4 = st.columns(2)
                with ld3:
                    live_form["lease_part"] = st.text_input(
                        "매매 대상 (전부 / 지분율)",
                        key=_wkey("lease_part"),
                        placeholder="예: 농지 전부 (또는 지분 1/2)" if is_farm else "예: 토지 전부 (또는 지분 1/2)",
                    )
                with ld4:
                    live_form["land_zoning"] = st.text_input(
                        "용도지역·지구",
                        key=_wkey("land_zoning"),
                        placeholder="예: 농림지역(농업진흥구역), 계획관리지역" if is_farm else "예: 계획관리지역, 농림지역",
                    )

                live_form["land_status"] = st.text_input(
                    "경작 현황" if is_farm else "토지 현황",
                    key=_wkey("land_status"),
                    placeholder="예: 논(경작 중), 밭, 비닐하우스 등" if is_farm else "예: 경작 중(전), 나대지, 임야 등",
                )

                live_form["extra_parcels"] = st.text_area(
                    "다필지(추가 필지) 목록 메모 (선택)",
                    key=_wkey("extra_parcels"),
                    height=68,
                    placeholder="메인 필지 외 추가 필지가 있으면 지번·지목·면적을 입력하세요. 입력 시 특약/별지에 자동 반영됩니다.",
                )

            elif selected_type == "nursing_home_transfer":
                n1, n2 = st.columns([1.4, 1.0])
                with n1:
                    live_form["facility_name"] = st.text_input(
                        "요양시설 명칭", key=_wkey("facility_name"), placeholder="예: 행복한실버노인요양원"
                    )
                with n2:
                    live_form["facility_reg_no"] = st.text_input(
                        "장기요양기관 기호", key=_wkey("facility_reg_no"), placeholder="예: 2-41360-00000"
                    )
                live_form["address"] = st.text_input(
                    "시설 소재지", key=_wkey("address"), placeholder="예: 경기도 남양주시 ..."
                )
                n3, n4 = st.columns([1.2, 1.2])
                with n3:
                    live_form["facility_capacity"] = st.text_input(
                        "인가 정원 / 현원", key=_wkey("facility_capacity"), placeholder="예: 인가정원 29인 / 현원 27인"
                    )
                with n4:
                    live_form["lease_area"] = st.text_input(
                        "시설 전용면적 (㎡)", key=_wkey("lease_area"), placeholder="예: 680.50"
                    )
                n5, n6 = st.columns(2)
                with n5:
                    live_form["building_structure"] = st.text_input(
                        "건물 구조", key=_wkey("building_structure"), placeholder="철근콘크리트"
                    )
                with n6:
                    live_form["building_use"] = st.text_input(
                        "건물 용도", key=_wkey("building_use"), placeholder="노유자시설(노인의료복지시설)"
                    )
                live_form["lease_part"] = st.text_input(
                    "양도 범위",
                    key=_wkey("lease_part"),
                    placeholder="예: 시설·비품·장기요양기관 지정 지위 및 운영권 일체",
                )

            elif selected_type == "premium_rights":
                pr1, pr2 = st.columns(2)
                with pr1:
                    live_form["store_name"] = st.text_input(
                        "상호 (점포명)", key=_wkey("store_name"), placeholder="예: 오남수제버거"
                    )
                with pr2:
                    live_form["business_type"] = st.text_input(
                        "영업 업종", key=_wkey("business_type"), placeholder="예: 일반음식점"
                    )
                live_form["address"] = st.text_input(
                    "점포 소재지", key=_wkey("address"), placeholder="예: 경기도 남양주시 ..."
                )
                pr3, pr4 = st.columns([1.6, 1.0])
                with pr3:
                    live_form["lease_part"] = st.text_input(
                        "점포 층·호수", key=_wkey("lease_part"), placeholder="예: 1층 105호 점포 전부"
                    )
                with pr4:
                    live_form["lease_area"] = st.text_input(
                        "점포 면적 (㎡)", key=_wkey("lease_area"), placeholder="예: 62.80"
                    )
                live_form["new_lease_summary"] = st.text_input(
                    "신규 임대차 조건 요약",
                    key=_wkey("new_lease_summary"),
                    placeholder="예: 보증금 4,000만원 / 월세 220만원(VAT별도) / 24개월",
                )

            elif selected_type == "commercial_lease":
                live_form["address"] = st.text_input(
                    "상가 소재지", key=_wkey("address"), placeholder="예: 경기도 구리시 ..."
                )
                c1, c2 = st.columns(2)
                with c1:
                    live_form["building_structure"] = st.text_input(
                        "건물 구조", key=_wkey("building_structure"), placeholder="철근콘크리트"
                    )
                with c2:
                    live_form["building_use"] = st.text_input(
                        "건축물 용도", key=_wkey("building_use"), placeholder="제1종근린생활시설"
                    )
                c3, c4 = st.columns(2)
                with c3:
                    live_form["building_area"] = st.text_input(
                        "건물 연면적 (㎡)", key=_wkey("building_area"), placeholder="예: 1250.40"
                    )
                with c4:
                    live_form["lease_area"] = st.text_input(
                        "계약 면적 (㎡)", key=_wkey("lease_area"), placeholder="예: 56.20"
                    )
                c5, c6 = st.columns(2)
                with c5:
                    live_form["lease_part"] = st.text_input(
                        "임대할 부분 (층·호수)", key=_wkey("lease_part"), placeholder="예: 1층 104호 전부"
                    )
                with c6:
                    live_form["business_type"] = st.text_input(
                        "임차인 영업 업종/용도", key=_wkey("business_type"), placeholder="예: 커피전문점(휴게음식점)"
                    )

            else:
                live_form["address"] = st.text_input(
                    "소재지 (도로명/지번 및 동·호수)",
                    key=_wkey("address"),
                    placeholder="예: 경기도 남양주시 오남읍 ...",
                )
                r1c1, r1c2 = st.columns(2)
                with r1c1:
                    live_form["land_category"] = st.text_input(
                        "지목", key=_wkey("land_category"), placeholder="예: 대"
                    )
                with r1c2:
                    live_form["land_share_ratio"] = st.text_input(
                        "대지권비율", key=_wkey("land_share_ratio"), placeholder="예: 33101/55.3748"
                    )

                is_officetel = selected_type in OFFICETEL_TYPES
                is_multi_family = selected_type in MULTI_FAMILY_TYPES
                is_apartment = selected_type in APARTMENT_TYPES
                is_sale_bldg = selected_type in SALE_BUILDING_TYPES

                r2c1, r2c2 = st.columns(2)
                with r2c1:
                    live_form["land_area"] = st.text_input(
                        "토지면적 (㎡)", key=_wkey("land_area"), placeholder="예: 32.01"
                    )
                with r2c2:
                    live_form["building_area"] = st.text_input(
                        "공급면적 (㎡)" if is_officetel else "건물 면적 (㎡)",
                        key=_wkey("building_area"),
                        placeholder="예: 58.40" if is_officetel else "예: 84.9580",
                    )

                r3c1, r3c2 = st.columns(2)
                with r3c1:
                    live_form["building_structure"] = st.text_input(
                        "건물 구조", key=_wkey("building_structure"), placeholder="예: 철근콘크리트"
                    )
                with r3c2:
                    use_ph = (
                        "예: 업무시설(주거용 오피스텔)"
                        if is_officetel
                        else ("예: 단독주택(다가구주택)" if is_multi_family else "예: 공동주택")
                    )
                    live_form["building_use"] = st.text_input(
                        "건물 용도", key=_wkey("building_use"), placeholder=use_ph
                    )

                if is_officetel:
                    part_lbl = "매매 호실 (동·호수)" if is_sale_bldg else "임대 호실 (동·호수)"
                    area_lbl = "전용면적 (㎡)"
                    part_ph = "예: 8층 805호 전부"
                elif is_multi_family:
                    part_lbl = "매매대상 부분" if is_sale_bldg else "임대할 부분 (층·호수)"
                    area_lbl = "매매 면적 (㎡)" if is_sale_bldg else "임대 면적 (㎡)"
                    part_ph = "예: 다가구주택 건물 전부" if is_sale_bldg else "예: 2층 202호 전부"
                elif is_apartment:
                    part_lbl = "매매대상 (동·호수)" if is_sale_bldg else "임대할 부분 (동·호수)"
                    area_lbl = "전용면적 (㎡)"
                    part_ph = "예: 108동 401호 전부"
                elif selected_type == "commercial_sale":
                    part_lbl = "매매대상 (층·호수)"
                    area_lbl = "매매 면적 (㎡)"
                    part_ph = "예: 1층 104호 전부"
                else:
                    part_lbl = "매매대상 부분" if is_sale_bldg else "임대할 부분"
                    area_lbl = "매매 면적 (㎡)" if is_sale_bldg else "임대 면적 (㎡)"
                    part_ph = "예: 108동 401호 전부"

                r4c1, r4c2 = st.columns([1.4, 1.0])
                with r4c1:
                    live_form["lease_part"] = st.text_input(
                        part_lbl, key=_wkey("lease_part"), placeholder=part_ph
                    )
                with r4c2:
                    live_form["lease_area"] = st.text_input(
                        area_lbl, key=_wkey("lease_area"), placeholder="예: 29.85" if is_officetel else "예: 84.9580"
                    )

        # ② 계약내용 및 금액
        with st.container(key="sec_pay"), st.expander(f"② 계약내용 및 {amt_name}", expanded=True):
            a1, a2 = st.columns(2)
            with a1:
                deposit_val = st.number_input(
                    f"{amt_name}(원)", min_value=0, step=1_000_000, key=_wkey("deposit")
                )
                live_form["deposit"] = deposit_val
                py_unit_hint = (
                    f" · 평당 {format_price_per_pyeong(deposit_val, live_form.get('land_area'))}"
                    if selected_type in ("land_sale", "farmland_sale")
                    and format_price_per_pyeong(deposit_val, live_form.get("land_area"))
                    else ""
                )
                if deposit_val > 0:
                    st.markdown(
                        f'<div class="kr-amount-hint">금 {number_to_korean(deposit_val)}원정 ({format_won(deposit_val)}{py_unit_hint})</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        '<div class="kr-amount-hint" style="color:#64748b;">미입력 (출력 시 수기용 빈칸)</div>',
                        unsafe_allow_html=True,
                    )
            with a2:
                down_val = st.number_input(
                    "계약금(원)", min_value=0, step=1_000_000, key=_wkey("down_payment")
                )
                live_form["down_payment"] = down_val
                if down_val > 0:
                    st.markdown(
                        f'<div class="kr-amount-hint">금 {number_to_korean(down_val)}원정</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        '<div class="kr-amount-hint" style="color:#64748b;">미입력 (출력 시 수기용 빈칸)</div>',
                        unsafe_allow_html=True,
                    )

            loan_val = 0
            lease_dep_val = 0
            escrow_val = 0

            if selected_type in ("land_sale", "farmland_sale"):
                loan_val = st.number_input(
                    "융자금 승계 — 근저당권(원)",
                    min_value=0,
                    step=1_000_000,
                    key=_wkey("loan_assumption"),
                )
                live_form["loan_assumption"] = loan_val
                if loan_val > 0:
                    st.markdown(
                        f'<div class="kr-amount-hint">금 {number_to_korean(loan_val)}원정</div>',
                        unsafe_allow_html=True,
                    )

            if selected_type in SALE_BUILDING_TYPES:
                s1, s2 = st.columns(2)
                with s1:
                    loan_val = st.number_input(
                        "융자금 승계(원)", min_value=0, step=1_000_000, key=_wkey("loan_assumption")
                    )
                    live_form["loan_assumption"] = loan_val
                    if loan_val > 0:
                        st.markdown(
                            f'<div class="kr-amount-hint">금 {number_to_korean(loan_val)}원정</div>',
                            unsafe_allow_html=True,
                        )
                with s2:
                    lease_dep_val = st.number_input(
                        "임대차보증금 승계(원)",
                        min_value=0,
                        step=1_000_000,
                        key=_wkey("lease_deposit_assumption"),
                    )
                    live_form["lease_deposit_assumption"] = lease_dep_val
                    if lease_dep_val > 0:
                        st.markdown(
                            f'<div class="kr-amount-hint">금 {number_to_korean(lease_dep_val)}원정</div>',
                            unsafe_allow_html=True,
                        )
                if selected_type == "commercial_sale":
                    vat_options = ["사업포괄양수도(부가세 없음)", "부가가치세 별도", "부가가치세 포함", "면세/해당없음"]
                    vat_key = _wkey("vat_type")
                    if st.session_state.get(vat_key) not in vat_options:
                        st.session_state[vat_key] = vat_options[0]
                    live_form["vat_type"] = st.selectbox(
                        "건물분 부가가치세 구분",
                        options=vat_options,
                        key=vat_key,
                    )

            if selected_type == "nursing_home_transfer":
                e1, e2 = st.columns([1.3, 1.0])
                with e1:
                    escrow_val = st.number_input(
                        "유보금(에스크로)(원)", min_value=0, step=1_000_000, key=_wkey("escrow_amount")
                    )
                    live_form["escrow_amount"] = escrow_val
                    if escrow_val > 0:
                        st.markdown(
                            f'<div class="kr-amount-hint">금 {number_to_korean(escrow_val)}원정</div>',
                            unsafe_allow_html=True,
                        )
                with e2:
                    live_form["escrow_period"] = st.text_input(
                        "유보기간", key=_wkey("escrow_period"), placeholder="예: 6개월"
                    )
                live_form["escrow_condition"] = st.text_input(
                    "유보 정산 조건",
                    key=_wkey("escrow_condition"),
                    placeholder="현지조사·부당청구 환수·행정처분 대비",
                )

            a3, a4 = st.columns(2)
            with a3:
                interim_val = st.number_input(
                    "중도금(원)", min_value=0, step=1_000_000, key=_wkey("interim_payment")
                )
                live_form["interim_payment"] = interim_val
                if interim_val > 0:
                    st.markdown(
                        f'<div class="kr-amount-hint">금 {number_to_korean(interim_val)}원정</div>',
                        unsafe_allow_html=True,
                    )
            with a4:
                auto_bal = st.checkbox("잔금 자동 계산", key=_wkey("auto_balance"))
                live_form["auto_balance"] = auto_bal
                if auto_bal:
                    computed_bal = calculate_balance(
                        deposit=deposit_val,
                        down_payment=down_val,
                        interim_payment=interim_val,
                        loan_assumption=loan_val,
                        lease_deposit_assumption=lease_dep_val,
                        escrow_amount=escrow_val,
                    )
                    st.number_input(
                        "잔금(원) [자동계산]",
                        value=computed_bal,
                        disabled=True,
                        key=f"auto_bal_view_{st.session_state['_form_nonce']}_{selected_type}",
                    )
                    balance_val = computed_bal
                else:
                    balance_val = st.number_input(
                        "잔금(원) [수동입력]", step=1_000_000, key=_wkey("balance")
                    )
                live_form["balance"] = balance_val
                if balance_val > 0:
                    st.markdown(
                        f'<div class="kr-amount-hint">금 {number_to_korean(balance_val)}원정</div>',
                        unsafe_allow_html=True,
                    )
                elif balance_val < 0:
                    st.markdown(
                        f'<div class="kr-amount-hint" style="color:#b91c1c;">잔금 음수 ({balance_val:,}원)</div>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        '<div class="kr-amount-hint" style="color:#64748b;">미입력 (출력 시 수기용 빈칸)</div>',
                        unsafe_allow_html=True,
                    )

            if selected_type in WOLSE_TYPES or selected_type == "commercial_lease":
                st.markdown("---")
                m1, m2 = st.columns(2)
                with m1:
                    rent_val = st.number_input(
                        "월 차임(원)", min_value=0, step=50_000, key=_wkey("monthly_rent")
                    )
                    live_form["monthly_rent"] = rent_val
                    if rent_val > 0:
                        st.markdown(
                            f'<div class="kr-amount-hint">월 금 {number_to_korean(rent_val)}원정</div>',
                            unsafe_allow_html=True,
                        )
                with m2:
                    live_form["monthly_rent_day"] = st.text_input(
                        "매월 지급일", key=_wkey("monthly_rent_day"), placeholder="예: 25"
                    )

                m3, m4 = st.columns(2)
                with m3:
                    live_form["rent_pay_type"] = st.selectbox(
                        "선불/후불", options=["선불", "후불"], key=_wkey("rent_pay_type")
                    )
                with m4:
                    live_form["management_fee"] = st.number_input(
                        "월 관리비(원)", min_value=0, step=10_000, key=_wkey("management_fee")
                    )

                if selected_type == "commercial_lease":
                    mf1, mf2 = st.columns(2)
                    with mf1:
                        live_form["vat_type"] = st.selectbox(
                            "부가가치세 구분",
                            options=["부가가치세 별도", "부가가치세 포함", "면세/해당없음"],
                            key=_wkey("vat_type"),
                        )
                    with mf2:
                        live_form["management_fee_note"] = st.text_input(
                            "관리비 포함/별도 내역",
                            key=_wkey("management_fee_note"),
                            placeholder="예: 공과금 실비 정산, 부가세 별도",
                        )
                else:
                    live_form["management_fee_note"] = st.text_input(
                        "관리비 포함/별도 내역",
                        key=_wkey("management_fee_note"),
                        placeholder="예: 공용전기·청소 포함, 수도·가스 별도",
                    )

            st.markdown("---")
            d1, d2 = st.columns(2)
            with d1:
                live_form["down_receipt_person"] = st.text_input(
                    "계약금 영수자", key=_wkey("down_receipt_person"), placeholder=f"{p1_role} 성명"
                )
            with d2:
                live_form["balance_date"] = st.date_input("잔금 지급일", key=_wkey("balance_date"))

            d3, d4 = st.columns(2)
            with d3:
                use_interim_dt = st.checkbox("중도금 지급일 기입", key=_wkey("use_interim_date"))
                live_form["use_interim_date"] = use_interim_dt
                if use_interim_dt:
                    live_form["interim_date"] = st.date_input("중도금 지급일", key=_wkey("interim_date"))
            with d4:
                live_form["contract_date"] = st.date_input("계약 작성일", key=_wkey("contract_date"))

            if selected_type in RESIDENTIAL_LEASE_TYPES or selected_type == "commercial_lease":
                p1, p2 = st.columns(2)
                with p1:
                    live_form["handover_date"] = st.date_input("인도일 (존속 시작)", key=_wkey("handover_date"))
                with p2:
                    live_form["lease_end_date"] = st.date_input("임대차 만료일", key=_wkey("lease_end_date"))
                dur_str = calculate_lease_duration(live_form["handover_date"], live_form["lease_end_date"])
                if dur_str:
                    st.caption(f"⏱️ 자동 계산된 존속기간: **{dur_str}**")
            else:
                handover_lbl = (
                    "양도기준일 (인수인계일)"
                    if selected_type == "nursing_home_transfer"
                    else "인도일 (명도·이전일)"
                )
                live_form["handover_date"] = st.date_input(handover_lbl, key=_wkey("handover_date"))

        # ③ 전문가용 정밀 특약사항 시스템
        with st.container(key="sec_clause"), st.expander("③ 정밀 특약사항 · 전문 법률 특약 스튜디오", expanded=not blank_form_mode):
            if blank_form_mode:
                st.info(
                    "📄 현재 **[빈 양식 모드]**가 켜져 있어 특약사항이 깨끗한 수기용 빈칸으로 출력됩니다."
                )
                bc1, bc2 = st.columns(2, gap="small")
                with bc1:
                    if st.button(
                        "✅ 기본 특약 전체 적용",
                        key=f"blank_apply_all_std_{selected_type}",
                        type="primary",
                        use_container_width=True,
                        help="빈 양식 모드를 끄고 현재 물건·거래 유형의 표준 특약을 즉시 전체 적용합니다.",
                    ):
                        nonce_now = st.session_state["_form_nonce"]
                        for _c in type_cfg.get("clauses", []):
                            st.session_state[f"chk_{nonce_now}_{selected_type}_{_c['id']}"] = True
                        st.session_state["_pending_blank_form_mode"] = False
                        st.rerun()
                with bc2:
                    if st.button(
                        "📝 특약 작성 시작 (빈 양식 끄기)",
                        key="disable_blank_for_clauses_btn",
                        use_container_width=True,
                    ):
                        st.session_state["_pending_blank_form_mode"] = False
                        st.rerun()
                rendered_clauses = []
            else:
                rendered_clauses = render_clause_selector(selected_type, type_cfg, live_form)

        # ④ 당사자 인적사항 (기본 단독 명의 / 각 당사자별 독립 [공동명의] 버튼으로 공동 당사자 추가·해제)
        def _toggle_co_party(flag_key: str, prefix: str, enable: bool) -> None:
            fd = dict(st.session_state.get("_form_data", _empty_form_values()))
            fd[flag_key] = enable
            nonce_cur = st.session_state.get("_form_nonce", 0)
            if not enable:
                for suf in ("address", "rrn", "phone1", "phone2", "name"):
                    f_name = f"{prefix}_{suf}"
                    fd[f_name] = ""
                    st.session_state[f"f_{nonce_cur}_{f_name}"] = ""
            st.session_state["_form_data"] = fd
            st.session_state["_expand_party_section"] = True

        use_co_lessor = bool(live_form.get("use_co_lessor", False))
        use_co_lessee = bool(live_form.get("use_co_lessee", False))
        party_nonce = st.session_state["_form_nonce"]

        with st.container(key="sec_party"), st.expander(
            f"④ 당사자 인적사항 ({p1_role} / {p2_role})",
            expanded=bool(st.session_state.get("_expand_party_section", False)),
        ):
            p1_h_l, p1_h_r = st.columns([2.2, 1.4], gap="small")
            with p1_h_l:
                st.markdown(f"**{p1_role}**")
            with p1_h_r:
                if not use_co_lessor:
                    st.button(
                        "➕ 공동명의",
                        key=f"btn_co_lessor_on_{party_nonce}",
                        on_click=_toggle_co_party,
                        args=("use_co_lessor", "lessor2", True),
                        use_container_width=True,
                        help=f"공동{p1_role} 입력란 및 계약서 행을 추가합니다.",
                    )
                else:
                    st.button(
                        "✕ 공동명의 해제",
                        key=f"btn_co_lessor_off_{party_nonce}",
                        on_click=_toggle_co_party,
                        args=("use_co_lessor", "lessor2", False),
                        use_container_width=True,
                        help=f"공동{p1_role} 입력란과 계약서 행을 숨기고 입력 내용을 초기화합니다.",
                    )

            _render_address_with_road_search(f"{p1_role} 주소", "lessor_address", live_form)
            l1, l2 = st.columns(2)
            with l1:
                live_form["lessor_name"] = st.text_input(f"{p1_role} 성명", key=_wkey("lessor_name"))
            with l2:
                k_l_rrn = _wkey("lessor_rrn")
                live_form["lessor_rrn"] = st.text_input(
                    f"{p1_role} 주민(사업자)번호",
                    key=k_l_rrn,
                    on_change=_fmt_id_on_change,
                    args=("lessor_rrn", k_l_rrn),
                    placeholder="숫자만 입력 (예: 000000-0000000 / 000-00-00000)",
                )
            l3, l4 = st.columns(2)
            with l3:
                k_l_p1 = _wkey("lessor_phone1")
                live_form["lessor_phone1"] = st.text_input(
                    f"{p1_role} 전화1",
                    key=k_l_p1,
                    on_change=_fmt_phone_on_change,
                    args=("lessor_phone1", k_l_p1),
                    placeholder="숫자만 입력 (예: 010-0000-0000)",
                )
            with l4:
                k_l_p2 = _wkey("lessor_phone2")
                live_form["lessor_phone2"] = st.text_input(
                    f"{p1_role} 전화2",
                    key=k_l_p2,
                    on_change=_fmt_phone_on_change,
                    args=("lessor_phone2", k_l_p2),
                    placeholder="예: 02-000-0000",
                )

            live_form["use_co_lessor"] = use_co_lessor
            if use_co_lessor:
                st.markdown(f"**공동{p1_role}**")
                _render_address_with_road_search(f"공동{p1_role} 주소", "lessor2_address", live_form)
                l2_1, l2_2 = st.columns(2)
                with l2_1:
                    live_form["lessor2_name"] = st.text_input(f"공동{p1_role} 성명", key=_wkey("lessor2_name"))
                with l2_2:
                    k_l2_rrn = _wkey("lessor2_rrn")
                    live_form["lessor2_rrn"] = st.text_input(
                        f"공동{p1_role} 주민(사업자)번호",
                        key=k_l2_rrn,
                        on_change=_fmt_id_on_change,
                        args=("lessor2_rrn", k_l2_rrn),
                        placeholder="숫자만 입력 (예: 000000-0000000 / 000-00-00000)",
                    )
                l2_3, l2_4 = st.columns(2)
                with l2_3:
                    k_l2_p1 = _wkey("lessor2_phone1")
                    live_form["lessor2_phone1"] = st.text_input(
                        f"공동{p1_role} 전화1",
                        key=k_l2_p1,
                        on_change=_fmt_phone_on_change,
                        args=("lessor2_phone1", k_l2_p1),
                        placeholder="숫자만 입력 (예: 010-0000-0000)",
                    )
                with l2_4:
                    k_l2_p2 = _wkey("lessor2_phone2")
                    live_form["lessor2_phone2"] = st.text_input(
                        f"공동{p1_role} 전화2",
                        key=k_l2_p2,
                        on_change=_fmt_phone_on_change,
                        args=("lessor2_phone2", k_l2_p2),
                        placeholder="예: 02-000-0000",
                    )
            else:
                for suf in ("address", "rrn", "phone1", "phone2", "name"):
                    live_form[f"lessor2_{suf}"] = ""

            st.markdown("---")
            p2_h_l, p2_h_r = st.columns([2.2, 1.4], gap="small")
            with p2_h_l:
                st.markdown(f"**{p2_role}**")
            with p2_h_r:
                if not use_co_lessee:
                    st.button(
                        "➕ 공동명의",
                        key=f"btn_co_lessee_on_{party_nonce}",
                        on_click=_toggle_co_party,
                        args=("use_co_lessee", "lessee2", True),
                        use_container_width=True,
                        help=f"공동{p2_role} 입력란 및 계약서 행을 추가합니다.",
                    )
                else:
                    st.button(
                        "✕ 공동명의 해제",
                        key=f"btn_co_lessee_off_{party_nonce}",
                        on_click=_toggle_co_party,
                        args=("use_co_lessee", "lessee2", False),
                        use_container_width=True,
                        help=f"공동{p2_role} 입력란과 계약서 행을 숨기고 입력 내용을 초기화합니다.",
                    )

            _render_address_with_road_search(f"{p2_role} 주소", "lessee_address", live_form)
            t1, t2 = st.columns(2)
            with t1:
                live_form["lessee_name"] = st.text_input(f"{p2_role} 성명", key=_wkey("lessee_name"))
            with t2:
                k_t_rrn = _wkey("lessee_rrn")
                live_form["lessee_rrn"] = st.text_input(
                    f"{p2_role} 주민(사업자)번호",
                    key=k_t_rrn,
                    on_change=_fmt_id_on_change,
                    args=("lessee_rrn", k_t_rrn),
                    placeholder="숫자만 입력 (예: 000000-0000000 / 000-00-00000)",
                )
            t3, t4 = st.columns(2)
            with t3:
                k_t_p1 = _wkey("lessee_phone1")
                live_form["lessee_phone1"] = st.text_input(
                    f"{p2_role} 전화1",
                    key=k_t_p1,
                    on_change=_fmt_phone_on_change,
                    args=("lessee_phone1", k_t_p1),
                    placeholder="숫자만 입력 (예: 010-0000-0000)",
                )
            with t4:
                k_t_p2 = _wkey("lessee_phone2")
                live_form["lessee_phone2"] = st.text_input(
                    f"{p2_role} 전화2",
                    key=k_t_p2,
                    on_change=_fmt_phone_on_change,
                    args=("lessee_phone2", k_t_p2),
                    placeholder="예: 02-000-0000",
                )

            live_form["use_co_lessee"] = use_co_lessee
            if use_co_lessee:
                st.markdown(f"**공동{p2_role}**")
                _render_address_with_road_search(f"공동{p2_role} 주소", "lessee2_address", live_form)
                t2_1, t2_2 = st.columns(2)
                with t2_1:
                    live_form["lessee2_name"] = st.text_input(f"공동{p2_role} 성명", key=_wkey("lessee2_name"))
                with t2_2:
                    k_t2_rrn = _wkey("lessee2_rrn")
                    live_form["lessee2_rrn"] = st.text_input(
                        f"공동{p2_role} 주민(사업자)번호",
                        key=k_t2_rrn,
                        on_change=_fmt_id_on_change,
                        args=("lessee2_rrn", k_t2_rrn),
                        placeholder="숫자만 입력 (예: 000000-0000000 / 000-00-00000)",
                    )
                t2_3, t2_4 = st.columns(2)
                with t2_3:
                    k_t2_p1 = _wkey("lessee2_phone1")
                    live_form["lessee2_phone1"] = st.text_input(
                        f"공동{p2_role} 전화1",
                        key=k_t2_p1,
                        on_change=_fmt_phone_on_change,
                        args=("lessee2_phone1", k_t2_p1),
                        placeholder="숫자만 입력 (예: 010-0000-0000)",
                    )
                with t2_4:
                    k_t2_p2 = _wkey("lessee2_phone2")
                    live_form["lessee2_phone2"] = st.text_input(
                        f"공동{p2_role} 전화2",
                        key=k_t2_p2,
                        on_change=_fmt_phone_on_change,
                        args=("lessee2_phone2", k_t2_p2),
                        placeholder="예: 02-000-0000",
                    )
            else:
                for suf in ("address", "rrn", "phone1", "phone2", "name"):
                    live_form[f"lessee2_{suf}"] = ""

        # ⑤ 개업공인중개사 정보 (기본 단독중개 / [+ 공동중개 추가] 버튼으로 2열 공동중개 전환)
        def _toggle_co_broker(enable: bool) -> None:
            fd = dict(st.session_state.get("_form_data", _empty_form_values()))
            fd["use_co_broker"] = enable
            nonce_cur = st.session_state.get("_form_nonce", 0)
            if not enable:
                for suf in ("office", "address", "rep", "reg_no", "phone", "associate"):
                    f_name = f"broker2_{suf}"
                    fd[f_name] = ""
                    st.session_state[f"f_{nonce_cur}_{f_name}"] = ""
            st.session_state["_form_data"] = fd
            st.session_state["_expand_broker_section"] = True

        use_co_broker = bool(live_form.get("use_co_broker", False))
        broker_nonce = st.session_state["_form_nonce"]

        with st.container(key="sec_broker"), st.expander(
            "⑤ 개업공인중개사 정보",
            expanded=bool(st.session_state.get("_expand_broker_section", False)),
        ):
            bh_l, bh_r = st.columns([2.2, 1.4], gap="small")
            with bh_l:
                st.markdown("**주 개업공인중개사 (좌측란)**" if use_co_broker else "**개업공인중개사 (단독중개)**")
            with bh_r:
                if not use_co_broker:
                    st.button(
                        "+ 공동중개 추가",
                        key=f"btn_co_broker_on_{broker_nonce}",
                        on_click=_toggle_co_broker,
                        args=(True,),
                        use_container_width=True,
                        help="2번째 중개사 입력란을 추가하고 계약서·확인설명서 하단 표를 좌우 2열 공동중개 폼으로 전환합니다.",
                    )
                else:
                    st.button(
                        "× 공동중개 해제",
                        key=f"btn_co_broker_off_{broker_nonce}",
                        on_click=_toggle_co_broker,
                        args=(False,),
                        use_container_width=True,
                        help="2번째 중개사 데이터를 초기화하고 단독중개 풀와이드 폼으로 복구합니다.",
                    )

            _render_address_with_road_search("사무소 소재지", "broker1_address", live_form)
            b1, b2 = st.columns(2)
            with b1:
                live_form["broker1_office"] = st.text_input("사무소 명칭", key=_wkey("broker1_office"))
                live_form["broker1_rep"] = st.text_input("대표 성명", key=_wkey("broker1_rep"))
                live_form["broker1_reg_no"] = st.text_input("등록번호", key=_wkey("broker1_reg_no"))
            with b2:
                k_b1_p = _wkey("broker1_phone")
                live_form["broker1_phone"] = st.text_input(
                    "전화번호",
                    key=k_b1_p,
                    on_change=_fmt_phone_on_change,
                    args=("broker1_phone", k_b1_p),
                    placeholder="숫자만 입력 (예: 031-000-0000 / 1588-0000)",
                )
                live_form["broker1_associate"] = st.text_input(
                    "소속공인중개사 (선택)", key=_wkey("broker1_associate")
                )

            live_form["use_co_broker"] = use_co_broker
            if use_co_broker:
                st.markdown("---")
                st.markdown("**공동 개업공인중개사 (우측란)**")
                _render_address_with_road_search("공동중개 사무소 소재지", "broker2_address", live_form)
                cb1, cb2 = st.columns(2)
                with cb1:
                    live_form["broker2_office"] = st.text_input("공동중개 사무소 명칭", key=_wkey("broker2_office"))
                    live_form["broker2_rep"] = st.text_input("공동중개 대표 성명", key=_wkey("broker2_rep"))
                    live_form["broker2_reg_no"] = st.text_input("공동중개 등록번호", key=_wkey("broker2_reg_no"))
                with cb2:
                    k_b2_p = _wkey("broker2_phone")
                    live_form["broker2_phone"] = st.text_input(
                        "공동중개 전화번호",
                        key=k_b2_p,
                        on_change=_fmt_phone_on_change,
                        args=("broker2_phone", k_b2_p),
                        placeholder="숫자만 입력 (예: 010-0000-0000)",
                    )
                    live_form["broker2_associate"] = st.text_input(
                        "공동중개 소속공인중개사", key=_wkey("broker2_associate")
                    )
            else:
                for suf in ("office", "address", "rep", "reg_no", "phone", "associate"):
                    live_form[f"broker2_{suf}"] = ""

        # ⑥ 중개대상물 확인·설명서 (주거용[Ⅰ] / 비주거용[Ⅱ] / 토지[Ⅲ] 자동 연동)
        live_disclosure = render_disclosure_editor(selected_type, live_form, blank_form_mode)

        # 입력 집중 모드('input')에서는 우측 툴바가 숨겨지므로 하단에 콤팩트 저장 바 표시
        input_save_draft = False
        input_save_final = False
        if active_view_mode == "input":
            st.markdown("---")
            is1, is2 = st.columns(2, gap="small")
            with is1:
                input_save_draft = st.button("💾 임시저장", key="btn_input_save_draft", use_container_width=True)
            with is2:
                input_save_final = st.button(
                    "✅ 최종 저장", key="btn_input_save_final", type="primary", use_container_width=True
                )

    _finalize_and_render_preview(
        live_form, live_disclosure, rendered_clauses, input_save_draft, input_save_final
    )


if __name__ == "__main__":
    main()
