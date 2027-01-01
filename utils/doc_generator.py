"""통합 문서 생성 엔진 (6대 계약 유형 정식 HTML/PDF, 6대 유형 컬러/흑백 DOCX, 사용자 업로드 HWPX).

- HTML/PDF: 6대 계약 유형별 정식 A4 1장 + 2페이지 별지 (컬러/흑백 모드 + 주요사항 큰 글씨 강조).
- DOCX: 6대 계약 유형별 컬러/흑백 Word(.docx) 서식 (MS Word 및 아래아한글 공용, 주요사항 큰 글씨 강조).
- HWPX: 사용자가 아래아한글에서 직접 제작해 업로드한 `.hwpx` 템플릿이 등록된 경우에만 활성화.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from utils.formatter import (
    CONTRACT_TYPE_META,
    OFFICETEL_TYPES,
    SALE_BUILDING_TYPES,
    WOLSE_TYPES,
    get_type_meta,
)
from utils.hwpx_helper import (
    extract_hwpx_placeholders,
    render_hwpx,
    validate_hwpx_bytes,
)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
HTML_TEMPLATE_DIR = TEMPLATES_DIR / "html"
DOCX_TEMPLATE_DIR = TEMPLATES_DIR / "docx"
HWPX_TEMPLATE_DIR = TEMPLATES_DIR / "hwpx"

HWPX_PLACEHOLDER_GUIDE: list[tuple[str, str]] = [
    ("{{소재지}} / {{address}}", "부동산/시설/점포 소재지"),
    ("{{시설명}} / {{facility_name}}", "요양원 시설 명칭"),
    ("{{정원}} / {{facility_capacity}}", "요양원 인가정원/현원"),
    ("{{기관기호}} / {{facility_reg_no}}", "장기요양기관 기호"),
    ("{{상호}} / {{store_name}}", "권리금 대상 상호(점포명)"),
    ("{{업종}} / {{business_type}}", "상가/권리금 영업 업종"),
    ("{{신규임대차조건}} / {{new_lease_summary}}", "권리금 신규 임대차 조건 요약"),
    ("{{보증금_한글}} / {{보증금_숫자}}", "보증금/매매대금/양도대금/권리금 한글·원화"),
    ("{{계약금_한글}} / {{영수자}}", "계약금 한글 및 영수자"),
    ("{{융자승계_한글}} / {{임대보증금승계_한글}}", "매매 융자승계·임대보증금승계 한글"),
    ("{{중도금_한글}} / {{잔금_한글}}", "중도금·잔금 한글"),
    ("{{월차임_한글}} / {{관리비_한글}} / {{부가세구분}}", "월세·상가 월차임·관리비·부가세"),
    ("{{유보금_한글}} / {{유보기간}}", "요양원 에스크로 유보금·유보기간"),
    ("{{인도일}} / {{만료일}} / {{존속기간}} / {{계약일}}", "주요 날짜 및 존속기간"),
    ("{{특약사항}} / {{특약사항_전문}}", "본문 특약사항 / 별지 전체 특약 전문"),
    ("{{임대인_주소}} / {{임대인_주민번호}} / {{임대인_전화1}} / {{임대인_성명}}", "임대인(매도인/양도인) 정보"),
    ("{{임차인_주소}} / {{임차인_주민번호}} / {{임차인_전화1}} / {{임차인_성명}}", "임차인(매수인/양수인) 정보"),
    ("{{중개사1_상호}} / {{중개사1_대표}} / {{중개사1_등록번호}} / {{중개사1_전화}}", "주 개업공인중개사 정보"),
    ("{{중개사2_상호}} / {{중개사2_대표}} / {{중개사2_등록번호}} / {{중개사2_전화}}", "공동중개사 정보"),
]

_jinja_env = Environment(
    loader=FileSystemLoader(str(HTML_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def _palette(color_mode: str) -> dict[str, Any]:
    """컬러 / 흑백 출력 모드별 Word(.docx) 색상 팔레트."""
    if color_mode == "bw":
        return {
            "outer_border": "000000",
            "inner_border": "475569",
            "header_fill": "F2F2F2",
            "title_rgb": (0, 0, 0),
            "label_rgb": (0, 0, 0),
            "money_rgb": (0, 0, 0),
            "date_rgb": (0, 0, 0),
            "addr_rgb": (0, 0, 0),
            "body_rgb": (0, 0, 0),
        }
    return {
        "outer_border": "1E3A5F",
        "inner_border": "CBD5E1",
        "header_fill": "F1F5F9",
        "title_rgb": (30, 58, 95),
        "label_rgb": (30, 41, 59),
        "money_rgb": (30, 58, 95),
        "date_rgb": (185, 28, 28),
        "addr_rgb": (15, 23, 42),
        "body_rgb": (15, 23, 42),
    }


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_table_borders(table: Any, outer_hex: str = "1E3A5F", inner_hex: str = "CBD5E1") -> None:
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="12" w:space="0" w:color="{outer_hex}"/>'
        f'<w:left w:val="single" w:sz="12" w:space="0" w:color="{outer_hex}"/>'
        f'<w:bottom w:val="single" w:sz="12" w:space="0" w:color="{outer_hex}"/>'
        f'<w:right w:val="single" w:sz="12" w:space="0" w:color="{outer_hex}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{inner_hex}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{inner_hex}"/>'
        "</w:tblBorders>"
    )
    table._tbl.tblPr.append(borders)


def _apply_korean_font(run: Any, font_name: str = "맑은 고딕") -> None:
    """Windows(맑은 고딕)·Linux/Mac·아래아한글 모두에서 한글 폰트가 깨지지 않도록 eastAsia 폰트를 지정한다."""
    from docx.oxml.ns import qn

    run.font.name = font_name
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.rFonts
    if r_fonts is None:
        from docx.oxml import OxmlElement

        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), font_name)
    r_fonts.set(qn("w:hAnsi"), font_name)
    r_fonts.set(qn("w:eastAsia"), font_name)
    r_fonts.set(qn("w:cs"), font_name)


def _style_cell_text(
    cell: Any,
    text: str,
    bold: bool = False,
    size_pt: float = 9.5,
    align: str = "left",
    shade: str | None = None,
    rgb: tuple[int, int, int] = (15, 23, 42),
) -> None:
    from docx.enum.table import WD_ALIGN_VERTICAL
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    align_map = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
    }
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    p = cell.paragraphs[0]
    p.alignment = align_map.get(align, WD_ALIGN_PARAGRAPH.LEFT)
    p.paragraph_format.space_before = Pt(0.4)
    p.paragraph_format.space_after = Pt(0.4)
    run = p.add_run(text)
    run.bold = bold
    _apply_korean_font(run, "맑은 고딕")
    run.font.size = Pt(size_pt)
    run.font.color.rgb = RGBColor(*rgb)
    if shade:
        _set_cell_shading(cell, shade)


def _docx_intro_and_articles(contract_type: str) -> tuple[str, str, list[str]]:
    if contract_type in ("land_sale", "farmland_sale"):
        obj_name = "농지" if contract_type == "farmland_sale" else "토지"
        return (
            f"아래 {obj_name}에 대하여 매도인과 매수인은 상호 합의하에 다음과 같이 {obj_name} 매매계약을 체결한다.",
            "2. 거래금액 및 지급시기  제1조 [매매대금 및 지급방법] 매수인은 매매대금을 아래와 같이 지불하기로 한다.",
            [
                "위 제1조의 매매대금은 개업공인중개사의 입회하에 지불하기로 한다.",
                f"제2조 [소유권 이전 및 {obj_name} 인도] 매도인은 잔금 수령과 동시에 소유권이전등기 서류를 교부하고 등기절차에 협력하며, {obj_name} 인도일은 {{{{ handover_date_kr }}}}로 한다.",
                "제3조 [제한물권 등의 소멸] 매도인은 승계 합의된 융자금 외 저당권·지상권·지역권·압류 및 미납 제세공과금을 잔금일까지 제거하여 완전한 소유권을 이전한다.",
                f"제4조 [제세공과금 및 수익의 귀속] {obj_name} 수익 귀속과 공과금·부담금 정산은 인도일을 기준으로 하며, 지방세 납부의무는 지방세법 규정에 따른다.",
                "제5조 [계약의 해제] 중도금(없을 때는 잔금) 지급 전까지 매도인은 계약금 배액 상환, 매수인은 계약금 포기로 계약을 해제할 수 있다.",
                "제6조 [채무불이행·손해배상·중개보수] 불이행 시 서면 최고 후 해제 및 계약금 기준 손해배상하며, 중개보수는 쌍방이 각각 지급하고 확인·설명서 및 공제증서 사본을 교부한다.",
            ],
        )

    if contract_type in SALE_BUILDING_TYPES:
        target_name = get_type_meta(contract_type).get("object_name", "부동산")
        return (
            f"아래 {target_name}에 대하여 매도인과 매수인은 합의하에 다음과 같이 매매계약을 체결한다.",
            "2. 계약내용  제1조 [매매대금 및 지급시기] 매수인은 매매대금을 아래와 같이 지불하기로 한다.",
            [
                "위 제1조의 매매대금은 개업공인중개사의 입회하에 지불하기로 한다.",
                f"제2조 [소유권 이전 등] 매도인은 잔금 수령과 동시에 소유권이전등기 서류를 교부하며, {target_name} 인도일은 {{{{ handover_date_kr }}}}로 한다.",
                "제3조 [제한물권 등의 소멸] 매도인은 승계 합의된 권리 외 저당권·지상권·임차권 및 제세공과금 미납을 잔금일까지 제거하여 완전한 소유권을 이전한다.",
                "제4조 [지방세 등] 부동산 수익 귀속과 제세공과금 부담은 인도일을 기준으로 하며, 지방세 납부의무는 지방세법 규정에 의한다.",
                "제5조 [계약의 해제] 중도금(없을 때는 잔금) 지급 전까지 매도인은 계약금 배액 상환, 매수인은 계약금 포기로 계약을 해제할 수 있다.",
                "제6조 [채무불이행·손해배상·중개보수] 불이행 시 서면 최고 후 해제 및 계약금 기준 손해배상하며, 중개보수는 쌍방이 각각 지급하고 확인·설명서 및 공제증서 사본을 교부한다.",
            ],
        )

    if contract_type in WOLSE_TYPES:
        target_name = get_type_meta(contract_type).get("object_name", "주택")
        return (
            f"아래 {target_name}에 대하여 임대인과 임차인은 합의하에 다음과 같이 {target_name} 임대차(월세) 계약을 체결한다.",
            "2. 계약내용  제1조 [보증금·차임 및 관리비] 위 부동산의 보증금, 월 차임 및 관리비를 아래와 같이 약정한다.",
            [
                "위 제1조의 보증금은 개업공인중개사의 입회하에 지불하기로 한다.",
                "제2조 [존속기간] 임대인은 {{ handover_date_kr }} 까지 인도하며, 임대차기간은 인도일로부터 {{ lease_end_date_kr }} 까지로 한다.({{ lease_duration }})",
                "제3조 [용도변경 및 전대 등] 임차인은 임대인의 동의 없이 용도·구조를 변경하거나 전대·임차권 양도·담보제공을 하지 못한다.",
                "제4조 [계약의 종료] 종료 시 임차인은 원상회복하여 반환하고, 임대인은 연체차임·미납관리비·손해배상금을 공제한 잔여 보증금을 반환한다.",
                "제5조 [계약의 해제 및 2기 차임연체 해지] 중도금(없을 때는 잔금) 전 계약금 포기/배액 상환 해제 가능하며, 2기 차임 연체 시 임대인은 계약을 해지할 수 있다.",
                "제6조 [채무불이행·중개보수·확인설명서] 불이행 시 계약금 기준 손해배상하며, 중개보수는 쌍방이 각각 지급하고 확인·설명서 및 공제증서 사본을 교부한다.",
            ],
        )

    if contract_type == "commercial_lease":
        return (
            "아래 상가건물에 대하여 임대인과 임차인은 합의하에 다음과 같이 상가건물 임대차계약을 체결한다.",
            "2. 계약내용  제1조 [보증금·차임(부가세)·관리비] 보증금, 월 차임 및 관리비를 아래와 같이 약정한다.",
            [
                "위 제1조의 보증금은 개업공인중개사의 입회하에 지불하며, 세금계산서는 법령에 따라 발행한다.",
                "제2조 [존속기간] 임대인은 {{ handover_date_kr }} 까지 인도하며, 임대차기간은 인도일로부터 {{ lease_end_date_kr }} 까지로 한다.({{ lease_duration }})",
                "제3조 [용도·업종 제한 및 인허가] 임차인은 동의 없이 용도·구조를 변경하거나 전대·양도할 수 없으며, 영업 인허가 및 소방·위생 기준 충족은 임차인 책임으로 한다.",
                "제4조 [원상회복 및 계약의 종료] 종료 시 원상회복하여 명도하고, 임대인은 연체차임·관리비·공과금을 공제한 보증금 잔액을 반환한다.",
                "제5조 [계약의 해제 및 3기 차임연체 해지] 상가건물 임대차보호법에 따라 3기의 차임액 연체 시 임대인은 계약을 해지할 수 있다.",
                "제6조 [계약갱신요구권·권리금·중개보수] 계약갱신요구권 및 권리금 회수기회 보호는 상가임대차보호법에 따르며, 중개보수는 쌍방 각각 지급하고 확인·설명서 및 공제증서 사본을 교부한다.",
            ],
        )

    if contract_type == "nursing_home_transfer":
        return (
            "아래 노인요양시설(장기요양기관)에 대하여 양도인과 양수인은 합의하에 다음과 같이 양도·양수 계약을 체결한다.",
            "2. 양도대금 및 유보금(에스크로)  제1조 [총 양도대금 및 지급방법] 아래와 같이 약정한다.",
            [
                "총 양도대금 = 계약금 + 중도금 + 잔금 + 유보금(에스크로)이며, 모든 지급은 개업공인중개사 입회하에 진행한다.",
                "제2조 [지위승계 및 인허가 변경 협조] 양도인은 양도기준일({{ handover_date_kr }})까지 노인의료복지시설 설치신고 변경 및 장기요양기관 지정승계에 적극 협조한다.",
                "제3조 [행정처분·부당청구 면책 및 유보금 정산] 양도기준일 이전 운영기간의 현지조사·부당청구 환수·과징금·업무정지 책임은 전액 양도인에게 귀속되며, 양수인은 유보금에서 우선 공제·정산할 수 있다.",
                "제4조 [종사자 노무·퇴직금 및 4대보험 정산] 양도기준일 이전 전체 종사자의 급여·퇴직충당금·연차수당·4대보험료는 양도인이 전액 정산 완료한다.",
                "제5조 [수급자 승계·시설비품 인계·채무면책] 양도기준일 이전 본인부담금·공단급여는 양도인 귀속이며, 시설·비품 일체를 현 상태로 인계하고 이전 거래처·리스·공과금·조세 채무는 양도인이 변제한다.",
                "제6조 [해제·손해배상·중개보수] 중도금 전 계약금 포기/배액 상환 해제 가능하며, 불이행 시 계약금 기준 배상하고 중개보수는 쌍방 각각 지급한다.",
            ],
        )

    if contract_type == "premium_rights":
        return (
            "아래 상가 점포의 시설·집기비품 및 영업권(권리금)에 대하여 양도인과 양수인은 합의하에 다음과 같이 권리금 계약을 체결한다.",
            "2. 권리금 총액 및 지급시기  제1조 [권리금 총액 및 지급방법] 아래와 같이 약정한다.",
            [
                "본 권리금의 지급 및 시설·영업권 인계는 개업공인중개사의 입회하에 진행한다.",
                "제2조 [시설·비품 인도 및 영업권 양도] 잔금 수령과 동시에 시설·인테리어·집기비품 일체 및 영업권을 현 상태로 인도({{ handover_date_kr }})하며, 인허가 지위승계에 적극 협조한다.",
                "제3조 [신규 임대차계약 체결 조건부 효력] 건물 임대인과 신규 임대차계약이 양수인 귀책 없이 성립되지 않을 경우 본 계약은 자동 해제되고 수령 금원 전액을 즉시 반환한다.",
                "제4조 [기존 채무·공과금 및 제세 정산] 잔금일 이전 차임·관리비·공과금·세금·거래처 외상 및 종업원 임금은 양도인이 전액 정산한다.",
                "제5조 [경업금지 의무] 양도인은 상법 제41조 및 특약에 따라 인근 동일 상권 내 동종·유사 업종을 영위하지 않기로 한다.",
                "제6조 [해제·손해배상·용역보수] 중도금 전 계약금 포기/배액 상환 해제 가능하며, 불이행 시 계약금을 기준으로 배상하고 알선 보수는 별도 약정에 따른다.",
            ],
        )

    target_name = get_type_meta(contract_type).get("object_name", "주택")
    return (
        f"아래 {target_name}에 대하여 임대인과 임차인은 합의하에 다음과 같이 {target_name} 전세 계약을 체결한다.",
        "2. 계약내용  제1조 [보증금 및 지불시기] 위 부동산의 임대차에 관하여 보증금과 지불시기를 다음과 같이 약정한다.",
        [
            "위 제1항의 보증금은 개업공인중개사의 입회하에 지불하기로 한다.",
            "제2조 [존속기간] 임대인은 {{ handover_date_kr }} 까지 임차인에게 인도하며, 임대차기간은 인도일로부터 {{ lease_end_date_kr }} 까지로 한다.({{ lease_duration }})",
            "제3조 [용도변경 및 전대 등] 임차인은 임대인의 동의 없이는 위 부동산의 용도나 구조 등을 변경하거나 전대·임차권 양도 또는 담보제공을 하지 못하며 임대차 목적 이외의 용도에 사용할 수 없다.",
            "제4조 [계약의 종료] 임대차 계약이 종료된 경우 임차인은 원상으로 회복하여 반환하고, 임대인은 연체임대료·손해배상 금액을 제하고 보증금 잔액을 반환한다.",
            "제5조 [계약의 해제] 임차인이 중도금(중도금이 없을 때는 잔금)을 지불하기 전까지 임대인은 계약금의 배액을 상환하고 임차인은 계약금을 포기하고 이 계약을 해제할 수 있다.",
            "제6조 [채무불이행과 손해배상] 당사자 일방이 불이행 시 서면 최고 후 계약을 해제할 수 있으며, 별도 약정이 없는 한 계약금을 손해배상의 기준으로 본다.",
            "제7조 [중개보수 및 확인설명서] 중개보수는 계약 당사자 쌍방이 각각 지급하며, 개업공인중개사는 중개대상물 확인·설명서 및 업무보증관계증서(공제증서 등) 사본을 교부한다.",
        ],
    )


def get_docx_template_path(
    contract_type: str,
    color_mode: str = "color",
    has_co_lessor: bool = False,
    has_co_lessee: bool = False,
    has_co_broker: bool = False,
) -> Path:
    safe_type = contract_type if contract_type in CONTRACT_TYPE_META else "housing_jeonse"
    safe_mode = "bw" if color_mode == "bw" else "color"
    if has_co_lessor or has_co_lessee or has_co_broker:
        return (
            DOCX_TEMPLATE_DIR
            / f"{safe_type}_{safe_mode}_co{int(has_co_lessor)}{int(has_co_lessee)}_cb{int(has_co_broker)}.docx"
        )
    return DOCX_TEMPLATE_DIR / f"{safe_type}_{safe_mode}.docx"


def create_docx_template(
    contract_type: str,
    color_mode: str = "color",
    output_path: Path | None = None,
    has_co_lessor: bool = False,
    has_co_lessee: bool = False,
    has_co_broker: bool = False,
) -> Path:
    """계약 유형별 컬러/흑백 정식 A4 1장 + 별지 Word(.docx) 템플릿 생성 (공동명의·단독/공동중개 동적 반영)."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt, RGBColor

    meta = get_type_meta(contract_type)
    pal = _palette(color_mode)
    target = output_path or get_docx_template_path(
        contract_type, color_mode, has_co_lessor, has_co_lessee, has_co_broker
    )
    target.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = Mm(8)
    section.bottom_margin = Mm(8)
    section.left_margin = Mm(9)
    section.right_margin = Mm(9)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "맑은 고딕"
    normal_style.font.size = Pt(9.5)
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    ns_rpr = normal_style._element.get_or_add_rPr()
    ns_rfonts = ns_rpr.rFonts
    if ns_rfonts is None:
        ns_rfonts = OxmlElement("w:rFonts")
        ns_rpr.insert(0, ns_rfonts)
    ns_rfonts.set(qn("w:eastAsia"), "맑은 고딕")

    # 초안 배너
    p_draft = doc.add_paragraph()
    p_draft.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_draft.paragraph_format.space_after = Pt(1)
    r_draft = p_draft.add_run("{{ draft_banner }}")
    r_draft.bold = True
    r_draft.font.size = Pt(8.5)
    r_draft.font.color.rgb = RGBColor(*pal["date_rgb"])

    # 제목 (큰 글씨 강조: 19pt Bold)
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_after = Pt(1.5)
    r_title = p_title.add_run("{{ form_title }}")
    r_title.bold = True
    r_title.font.size = Pt(19.0)
    r_title.font.color.rgb = RGBColor(*pal["title_rgb"])

    intro_text, pay_heading, articles = _docx_intro_and_articles(contract_type)
    p_intro = doc.add_paragraph(intro_text)
    p_intro.paragraph_format.space_after = Pt(1.5)
    p_intro.runs[0].font.size = Pt(8.8)
    p_intro.runs[0].font.color.rgb = RGBColor(*pal["body_rgb"])

    # ① 대상 표시 표 (소재지·시설명·상호 10.8pt Bold 강조)
    p_s1 = doc.add_paragraph()
    p_s1.paragraph_format.space_after = Pt(1)
    sec1_title = (
        "1. 양도·양수 대상 요양시설의 표시"
        if contract_type == "nursing_home_transfer"
        else (
            "1. 대상 점포 및 신규 임대차 조건 요약"
            if contract_type == "premium_rights"
            else (
                "1. 농지의 표시"
                if contract_type == "farmland_sale"
                else (
                    "1. 토지의 표시"
                    if contract_type == "land_sale"
                    else (
                        "1. 상가건물의 표시"
                        if contract_type in ("commercial_lease", "commercial_sale")
                        else "1. 부동산의 표시"
                    )
                )
            )
        )
    )
    r_s1 = p_s1.add_run(sec1_title)
    r_s1.bold = True
    r_s1.font.size = Pt(11.0)
    r_s1.font.color.rgb = RGBColor(*pal["title_rgb"])

    h_fill = pal["header_fill"]
    l_rgb = pal["label_rgb"]
    a_rgb = pal["addr_rgb"]
    b_rgb = pal["body_rgb"]

    if contract_type in ("land_sale", "farmland_sale"):
        t1 = doc.add_table(rows=4, cols=4)
        _set_table_borders(t1, pal["outer_border"], pal["inner_border"])
        t1.cell(0, 1).merge(t1.cell(0, 3))
        _style_cell_text(t1.cell(0, 0), "소재지 (지번)", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 1), "{{ address }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(1, 0), "지  목", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 1), "{{ land_category }}", bold=True, rgb=b_rgb)
        _style_cell_text(t1.cell(1, 2), "공부상 면적", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 3), "{{ land_area }} ㎡{% if land_area_pyeong %} (약 {{ land_area_pyeong }}){% endif %}", bold=True, align="right", rgb=b_rgb)
        _style_cell_text(t1.cell(2, 0), "용도지역·지구", bold=True, size_pt=7.3, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 1), "{{ land_zoning }}", rgb=b_rgb)
        _style_cell_text(t1.cell(2, 2), "토지 현황", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 3), "{{ land_status }}", rgb=b_rgb)
        _style_cell_text(t1.cell(3, 0), "매 매 대 상", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 1), "{{ lease_part if lease_part else ('' if blank_form_mode else '토지 전부') }}", bold=True, rgb=b_rgb)
        _style_cell_text(t1.cell(3, 2), "평당 참고단가", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 3), "{{ price_per_pyeong }}", align="right", rgb=b_rgb)
    elif contract_type == "nursing_home_transfer":
        t1 = doc.add_table(rows=4, cols=4)
        _set_table_borders(t1, pal["outer_border"], pal["inner_border"])
        t1.cell(1, 1).merge(t1.cell(1, 3))
        t1.cell(3, 1).merge(t1.cell(3, 3))
        _style_cell_text(t1.cell(0, 0), "시 설 명 칭", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 1), "{{ facility_name }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(0, 2), "장기요양기관기호", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 3), "{{ facility_reg_no }}", rgb=b_rgb)
        _style_cell_text(t1.cell(1, 0), "소 재 지", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 1), "{{ address }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(2, 0), "인가정원/현원", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 1), "{{ facility_capacity }}", bold=True, rgb=b_rgb)
        _style_cell_text(t1.cell(2, 2), "구조·용도/면적", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 3), "{{ building_structure }} ({{ building_use }}) / {{ lease_area }} ㎡", rgb=b_rgb)
        _style_cell_text(t1.cell(3, 0), "양 도 범 위", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 1), "{{ lease_part }}", rgb=b_rgb)
    elif contract_type == "premium_rights":
        t1 = doc.add_table(rows=4, cols=4)
        _set_table_borders(t1, pal["outer_border"], pal["inner_border"])
        t1.cell(1, 1).merge(t1.cell(1, 3))
        t1.cell(3, 1).merge(t1.cell(3, 3))
        _style_cell_text(t1.cell(0, 0), "상호(점포명)", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 1), "{{ store_name }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(0, 2), "영업 업종", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 3), "{{ business_type }}", rgb=b_rgb)
        _style_cell_text(t1.cell(1, 0), "소 재 지", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 1), "{{ address }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(2, 0), "점포 층·호수", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 1), "{{ lease_part }}", rgb=b_rgb)
        _style_cell_text(t1.cell(2, 2), "점포 면적", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 3), "{{ lease_area }} ㎡", align="right", rgb=b_rgb)
        _style_cell_text(t1.cell(3, 0), "신규 임대차 조건", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 1), "{{ new_lease_summary }}", bold=True, rgb=b_rgb)
    elif contract_type == "commercial_lease":
        t1 = doc.add_table(rows=4, cols=7)
        _set_table_borders(t1, pal["outer_border"], pal["inner_border"])
        t1.cell(0, 1).merge(t1.cell(0, 6))
        t1.cell(2, 1).merge(t1.cell(2, 4))
        t1.cell(3, 1).merge(t1.cell(3, 6))
        _style_cell_text(t1.cell(0, 0), "소 재 지", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 1), "{{ address }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(1, 0), "건 물", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 1), "구조", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 2), "{{ building_structure }}", rgb=b_rgb)
        _style_cell_text(t1.cell(1, 3), "용도", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 4), "{{ building_use }}", rgb=b_rgb)
        _style_cell_text(t1.cell(1, 5), "면적", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 6), "{{ building_area }} ㎡", align="right", rgb=b_rgb)
        _style_cell_text(t1.cell(2, 0), "임대할부분", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 1), "{{ lease_part }}", bold=True, rgb=b_rgb)
        _style_cell_text(t1.cell(2, 5), "계약면적", bold=True, size_pt=7.1, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 6), "{{ lease_area }} ㎡", align="right", rgb=b_rgb)
        _style_cell_text(t1.cell(3, 0), "영업 업종", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 1), "{{ business_type }}", rgb=b_rgb)
    else:
        t1 = doc.add_table(rows=4, cols=7)
        _set_table_borders(t1, pal["outer_border"], pal["inner_border"])
        t1.cell(0, 1).merge(t1.cell(0, 6))
        t1.cell(3, 1).merge(t1.cell(3, 4))
        _style_cell_text(t1.cell(0, 0), "소 재 지", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(0, 1), "{{ address }}", bold=True, size_pt=9.5, rgb=a_rgb)
        _style_cell_text(t1.cell(1, 0), "토 지", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 1), "지목", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 2), "{{ land_category }}", rgb=b_rgb)
        _style_cell_text(t1.cell(1, 3), "대지권비율", bold=True, size_pt=7.0, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 4), "{{ land_share_ratio }}", rgb=b_rgb)
        _style_cell_text(t1.cell(1, 5), "면적", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(1, 6), "{{ land_area }} ㎡", align="right", rgb=b_rgb)
        _style_cell_text(t1.cell(2, 0), "건 물", bold=True, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 1), "구조", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 2), "{{ building_structure }}", rgb=b_rgb)
        _style_cell_text(t1.cell(2, 3), "용도", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 4), "{{ building_use }}", rgb=b_rgb)
        is_officetel = contract_type in OFFICETEL_TYPES
        _style_cell_text(t1.cell(2, 5), "공급면적" if is_officetel else "면적", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(2, 6), "{{ building_area }} ㎡", align="right", rgb=b_rgb)
        if contract_type in SALE_BUILDING_TYPES:
            part_lbl = "매매호실" if is_officetel else "매매대상"
        else:
            part_lbl = "임대호실" if is_officetel else "임대할부분"
        _style_cell_text(t1.cell(3, 0), part_lbl, bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 1), "{{ lease_part }}", bold=True, rgb=b_rgb)
        _style_cell_text(t1.cell(3, 5), "전용면적" if is_officetel else "면적", bold=True, size_pt=7.2, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t1.cell(3, 6), "{{ lease_area }} ㎡", align="right", rgb=b_rgb)

    # ② 대금 및 지급시기 표 (핵심 금액 10.8pt Bold, 잔금일 10.5pt Bold 강조)
    p_s2 = doc.add_paragraph()
    p_s2.paragraph_format.space_before = Pt(1.5)
    p_s2.paragraph_format.space_after = Pt(1)
    r_s2 = p_s2.add_run(pay_heading)
    r_s2.bold = True
    r_s2.font.size = Pt(11.0)
    r_s2.font.color.rgb = RGBColor(*pal["title_rgb"])

    # (라벨, 한글금액표현, 우측설명표현, 영수자표현, 핵심금액강조여부, 날짜강조여부)
    pay_rows: list[tuple[str, str, str, str | None, bool, bool]] = [
        (meta["amount_label"], "ㅡ금 {{ deposit_kr }}", "원정 ({{ deposit_won }})", None, True, False),
        ("계 약 금", "ㅡ금 {{ down_payment_kr }}", "원정은 계약시에 지불하고 영수함.", "{{ down_receipt_person }} (인)", True, False),
    ]
    if contract_type in SALE_BUILDING_TYPES:
        pay_rows.append(("융자승계", "ㅡ금 {{ loan_assumption_kr }}", "원정은 매수인이 금융기관 대출 채무를 승계함.", None, False, False))
        pay_rows.append(("보증금승계", "ㅡ금 {{ lease_deposit_assumption_kr }}", "원정은 현 임차인의 임대차보증금을 승계함.", None, False, False))
    elif contract_type in ("land_sale", "farmland_sale"):
        pay_rows.append(("융자승계", "ㅡ금 {{ loan_assumption_kr }}", "원정은 매수인이 금융기관 근저당 채무를 승계함.", None, False, False))

    pay_rows.append(("중 도 금", "ㅡ금 {{ interim_payment_kr }}", "원정은 {{ interim_year }} 년 {{ interim_month }} 월 {{ interim_day }} 일에 지불하며,", None, False, False))
    pay_rows.append(("잔  금", "ㅡ금 {{ balance_kr }}", "원정은 {{ balance_year }}년 {{ balance_month }}월 {{ balance_day }}일에 지불한다.", None, True, True))

    if contract_type in WOLSE_TYPES:
        pay_rows.append(("월 차 임", "ㅡ금 {{ monthly_rent_kr }}", "원정은 매월 {{ monthly_rent_day }}일 ({{ rent_pay_type }}) 지급한다.", None, True, True))
        pay_rows.append(("관 리 비", "ㅡ금 {{ management_fee_kr }}", "원정 ({{ management_fee_note }})", None, False, False))
    elif contract_type == "commercial_lease":
        pay_rows.append(("월 차 임", "ㅡ금 {{ monthly_rent_kr }}", "원정 ({{ vat_type }}), 매월 {{ monthly_rent_day }}일 ({{ rent_pay_type }}) 지급", None, True, True))
        pay_rows.append(("관 리 비", "ㅡ금 {{ management_fee_kr }}", "원정 ({{ management_fee_note }})", None, False, False))
    elif contract_type == "nursing_home_transfer":
        pay_rows.append(("유 보 금", "ㅡ금 {{ escrow_amount_kr }}", "원정은 잔금일로부터 {{ escrow_period }}간 에스크로 유보 ({{ escrow_condition }})", None, True, True))

    t2 = doc.add_table(rows=len(pay_rows), cols=5)
    _set_table_borders(t2, pal["outer_border"], pal["inner_border"])
    for r_idx, (lbl, kr_expr, desc_expr, receipt_expr, emph_money, emph_date) in enumerate(pay_rows):
        _style_cell_text(t2.cell(r_idx, 0), lbl, bold=True, size_pt=9.5, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(
            t2.cell(r_idx, 1),
            kr_expr,
            bold=True,
            size_pt=10.8 if emph_money else 9.8,
            rgb=pal["money_rgb"] if emph_money else b_rgb,
        )
        if receipt_expr is not None:
            _style_cell_text(t2.cell(r_idx, 2), desc_expr, size_pt=9.3, rgb=b_rgb)
            _style_cell_text(t2.cell(r_idx, 3), "영수자", bold=True, size_pt=9.2, align="center", shade=h_fill, rgb=l_rgb)
            _style_cell_text(t2.cell(r_idx, 4), receipt_expr, size_pt=9.5, align="right", rgb=pal["date_rgb"])
        else:
            t2.cell(r_idx, 2).merge(t2.cell(r_idx, 4))
            desc_size = 10.8 if r_idx == 0 else (10.5 if emph_date else 9.5)
            desc_rgb = pal["money_rgb"] if r_idx == 0 else (pal["date_rgb"] if emph_date else b_rgb)
            _style_cell_text(t2.cell(r_idx, 2), desc_expr, bold=(r_idx == 0 or emph_date), size_pt=desc_size, rgb=desc_rgb)

    # 표준 조항 (고정 조항 글씨 7.3pt로 축소해 선택특약·인적사항 공간 확보)
    for idx, art in enumerate(articles):
        pa = doc.add_paragraph(art)
        pa.paragraph_format.space_before = Pt(0.2)
        pa.paragraph_format.space_after = Pt(0.2)
        r_art = pa.runs[0]
        if idx == 1:  # 제2조 존속기간/인도일 강조
            r_art.bold = True
            r_art.font.size = Pt(7.8)
            r_art.font.color.rgb = RGBColor(*pal["date_rgb"])
        else:
            r_art.font.size = Pt(7.3)
            r_art.font.color.rgb = RGBColor(*b_rgb)

    # 특약사항 (선택특약 기입란 확대)
    p_sp_h = doc.add_paragraph()
    p_sp_h.paragraph_format.space_before = Pt(2.5)
    p_sp_h.paragraph_format.space_after = Pt(1.0)
    r_sp_h = p_sp_h.add_run("특약사항")
    r_sp_h.bold = True
    r_sp_h.font.size = Pt(11.0)
    r_sp_h.font.color.rgb = RGBColor(*pal["title_rgb"])

    p_sp_b = doc.add_paragraph("{{ body_clauses_text }}")
    p_sp_b.paragraph_format.space_after = Pt(6.0)
    p_sp_b.paragraph_format.line_spacing = 1.35
    p_sp_b.runs[0].font.size = Pt(9.8)
    p_sp_b.runs[0].font.color.rgb = RGBColor(*b_rgb)

    # 마감 문구 및 계약일
    p1_lbl = meta["party1"]
    p2_lbl = meta["party2"]
    p_close = doc.add_paragraph(
        f"본 계약에 대하여 {p1_lbl}과 {p2_lbl}은 이의 없음을 확인하고 각각 서명 또는 날인 후 {p1_lbl}, {p2_lbl}, 개업공인중개사가 각 1통씩 보관한다."
    )
    p_close.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_close.paragraph_format.space_after = Pt(1.0)
    p_close.runs[0].font.size = Pt(8.5)

    p_date = doc.add_paragraph()
    p_date.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_date.paragraph_format.space_after = Pt(1.5)
    r_date = p_date.add_run("{{ contract_date_kr }}")
    r_date.bold = True
    r_date.font.size = Pt(10.8)
    r_date.font.color.rgb = RGBColor(*pal["title_rgb"])

    # 당사자 + 개업공인중개사 (단독중개: 1열 풀와이드 3행 / 공동중개: 좌우 2열 5행)
    party_blocks: list[tuple[str, str]] = [(p1_lbl, "lessor")]
    if has_co_lessor:
        party_blocks.append((f"공동\n{p1_lbl}", "lessor2"))
    party_blocks.append((p2_lbl, "lessee"))
    if has_co_lessee:
        party_blocks.append((f"공동\n{p2_lbl}", "lessee2"))

    co_cnt = int(has_co_lessor) + int(has_co_lessee)
    broker_row_count = 5 if has_co_broker else 3
    total_party_rows = len(party_blocks) * 2 + broker_row_count
    t3 = doc.add_table(rows=total_party_rows, cols=6)
    _set_table_borders(t3, pal["outer_border"], pal["inner_border"])
    extra_lvl = co_cnt + (1 if has_co_broker else 0)
    row_h_mm = 8.0 if extra_lvl == 0 else (7.0 if extra_lvl == 1 else 6.2)
    cell_font_pt = 10.0 if extra_lvl == 0 else (9.6 if extra_lvl == 1 else 9.2)
    for row in t3.rows:
        row.height = Mm(row_h_mm)

    for b_idx, (p_label, prefix) in enumerate(party_blocks):
        r_start = b_idx * 2
        t3.cell(r_start, 0).merge(t3.cell(r_start + 1, 0))
        t3.cell(r_start, 2).merge(t3.cell(r_start, 5))
        _style_cell_text(t3.cell(r_start, 0), p_label, bold=True, size_pt=cell_font_pt - 0.5, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(r_start, 1), "주소", bold=True, size_pt=cell_font_pt - 0.5, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(r_start, 2), f"{{{{ {prefix}_address }}}}", size_pt=cell_font_pt, rgb=b_rgb)
        _style_cell_text(t3.cell(r_start + 1, 1), "주민(사업자)번호", bold=True, size_pt=cell_font_pt - 0.8, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(r_start + 1, 2), f"{{{{ {prefix}_rrn }}}}", size_pt=cell_font_pt, rgb=b_rgb)
        _style_cell_text(t3.cell(r_start + 1, 3), "전화", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(
            t3.cell(r_start + 1, 4),
            f"{{{{ {prefix}_phone1 }}}}{{% if {prefix}_phone2 %}} / {{{{ {prefix}_phone2 }}}}{{% endif %}}",
            size_pt=cell_font_pt - 0.3,
            rgb=b_rgb,
        )
        _style_cell_text(
            t3.cell(r_start + 1, 5),
            f"성명: {{{{ {prefix}_name }}}} (인)",
            bold=True,
            size_pt=cell_font_pt,
            align="right",
            rgb=pal["date_rgb"],
        )

    b_start = len(party_blocks) * 2
    if not has_co_broker:
        # 단독중개: 가로 전체 폭(1열 풀와이드 3행)
        t3.cell(b_start, 0).merge(t3.cell(b_start + 2, 0))
        _style_cell_text(t3.cell(b_start, 0), "개업\n공인\n중개사", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        # 1행: 사무소 소재지 (전체 폭)
        t3.cell(b_start, 2).merge(t3.cell(b_start, 5))
        _style_cell_text(t3.cell(b_start, 1), "사무소 소재지", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(b_start, 2), "{{ broker1_address }}", size_pt=cell_font_pt, rgb=b_rgb)
        # 2행: 사무소 명칭 | 대표 (인)
        t3.cell(b_start + 1, 2).merge(t3.cell(b_start + 1, 3))
        _style_cell_text(t3.cell(b_start + 1, 1), "사무소 명칭", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(b_start + 1, 2), "{{ broker1_office }}", bold=True, size_pt=cell_font_pt, rgb=b_rgb)
        _style_cell_text(t3.cell(b_start + 1, 4), "대 표", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(b_start + 1, 5), "{{ broker1_rep }} (인)", bold=True, size_pt=cell_font_pt, align="right", rgb=pal["date_rgb"])
        # 3행: 등록번호 | 전화번호 | 소속공인중개사 (인)
        _style_cell_text(t3.cell(b_start + 2, 1), "등록번호", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(b_start + 2, 2), "{{ broker1_reg_no }}", size_pt=cell_font_pt - 0.2, rgb=b_rgb)
        _style_cell_text(t3.cell(b_start + 2, 3), "전화번호", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)
        _style_cell_text(t3.cell(b_start + 2, 4), "{{ broker1_phone }}", size_pt=cell_font_pt - 0.2, rgb=b_rgb)
        _style_cell_text(t3.cell(b_start + 2, 5), "소속: {{ broker1_associate }} (인)", size_pt=cell_font_pt - 0.3, align="right", rgb=pal["date_rgb"])
    else:
        # 공동중개: 좌우 2열 5행
        t3.cell(b_start, 0).merge(t3.cell(b_start + 4, 0))
        _style_cell_text(t3.cell(b_start, 0), "개업\n공인\n중개사", bold=True, size_pt=cell_font_pt - 0.6, align="center", shade=h_fill, rgb=l_rgb)

        broker_rows_meta = [
            (b_start + 0, "사무소명칭", "{{ broker1_office }}", "{{ broker2_office }}", "left", b_rgb),
            (b_start + 1, "사무소소재지", "{{ broker1_address }}", "{{ broker2_address }}", "left", b_rgb),
            (b_start + 2, "대표", "{{ broker1_rep }} (인)", "{{ broker2_rep }} (인)", "right", pal["date_rgb"]),
            (b_start + 3, "등록번호/전화", "{{ broker1_reg_no }}{% if broker1_phone %} / {{ broker1_phone }}{% endif %}", "{{ broker2_reg_no }}{% if broker2_phone %} / {{ broker2_phone }}{% endif %}", "left", b_rgb),
            (b_start + 4, "소속공인중개사", "{{ broker1_associate }} (인)", "{{ broker2_associate }} (인)", "right", pal["date_rgb"]),
        ]
        for r_idx, lbl, v1, v2, align, v_rgb in broker_rows_meta:
            t3.cell(r_idx, 4).merge(t3.cell(r_idx, 5))
            _style_cell_text(t3.cell(r_idx, 1), lbl, bold=True, size_pt=cell_font_pt - 0.7, align="center", shade=h_fill, rgb=l_rgb)
            _style_cell_text(t3.cell(r_idx, 2), v1, size_pt=cell_font_pt - 0.4, align=align, rgb=v_rgb)
            _style_cell_text(t3.cell(r_idx, 3), lbl, bold=True, size_pt=cell_font_pt - 0.7, align="center", shade=h_fill, rgb=l_rgb)
            _style_cell_text(t3.cell(r_idx, 4), v2, size_pt=cell_font_pt - 0.4, align=align, rgb=v_rgb)

    # 조건부 2페이지 [별지] 특약사항
    doc.add_paragraph("{%p if is_annex %}")
    doc.add_page_break()

    p_ax_t = doc.add_paragraph()
    p_ax_t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_ax_t = p_ax_t.add_run("[별지] 특약사항")
    r_ax_t.bold = True
    r_ax_t.font.size = Pt(15)
    r_ax_t.font.color.rgb = RGBColor(*pal["title_rgb"])

    p_ax_meta = doc.add_paragraph("대상 소재지 : {{ address }}   |   계약일자 : {{ contract_date_kr }}")
    p_ax_meta.runs[0].bold = True
    p_ax_meta.runs[0].font.size = Pt(9.2)
    p_ax_meta.runs[0].font.color.rgb = RGBColor(*a_rgb)

    p_ax_body = doc.add_paragraph("{{ full_clauses_text }}")
    p_ax_body.runs[0].font.size = Pt(8.6)
    p_ax_body.runs[0].font.color.rgb = RGBColor(*b_rgb)

    p_ax_note = doc.add_paragraph(
        "위 특약사항은 본 계약서의 일부로서 효력을 가지며, 당사자는 이를 확인하고 간인 및 서명·날인한다."
    )
    p_ax_note.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_ax_note.runs[0].font.size = Pt(8.0)

    sign_parts = [f"{p1_lbl} : {{{{ lessor_name }}}} (인)"]
    if has_co_lessor:
        sign_parts.append(f"공동{p1_lbl} : {{{{ lessor2_name }}}} (인)")
    sign_parts.append(f"{p2_lbl} : {{{{ lessee_name }}}} (인)")
    if has_co_lessee:
        sign_parts.append(f"공동{p2_lbl} : {{{{ lessee2_name }}}} (인)")
    sign_parts.append("개업공인중개사 : {{ broker1_rep }} (인)")
    if has_co_broker:
        sign_parts.append("공동중개사 : {{ broker2_rep }} (인)")
    p_ax_sign = doc.add_paragraph("   /   ".join(sign_parts))
    p_ax_sign.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_ax_sign.runs[0].bold = True
    p_ax_sign.runs[0].font.size = Pt(9.5)
    p_ax_sign.runs[0].font.color.rgb = RGBColor(*pal["title_rgb"])

    doc.add_paragraph("{%p endif %}")

    doc.save(str(target))
    return target


DOCX_SCHEMA_VERSION = "v6_compact_articles_wide_party"


def ensure_templates(force_rebuild_docx: bool = False) -> None:
    """계약 유형별 컬러/흑백 정식 DOCX 템플릿을 보장하고, 스키마 변경 시 기존 캐시를 정리 후 자동 재생성한다."""
    DOCX_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    HWPX_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)

    ver_file = DOCX_TEMPLATE_DIR / ".docx_schema_version"
    cur_ver = ver_file.read_text(encoding="utf-8").strip() if ver_file.exists() else ""
    need_rebuild = force_rebuild_docx or (cur_ver != DOCX_SCHEMA_VERSION)

    if need_rebuild:
        for old_docx in DOCX_TEMPLATE_DIR.glob("*.docx"):
            try:
                old_docx.unlink()
            except OSError:
                pass

    for ctype in CONTRACT_TYPE_META:
        for mode in ("color", "bw"):
            tpl_path = get_docx_template_path(ctype, mode, False, False)
            if need_rebuild or not tpl_path.exists():
                create_docx_template(ctype, mode, tpl_path, False, False)

    if need_rebuild:
        ver_file.write_text(DOCX_SCHEMA_VERSION, encoding="utf-8")


# ---------------------------------------------------------------------------
# 사용자 업로드 커스텀 HWPX 템플릿 관리
# ---------------------------------------------------------------------------

def get_custom_hwpx_path(contract_type: str) -> Path:
    safe_type = "".join(ch for ch in contract_type if ch.isalnum() or ch == "_")
    return HWPX_TEMPLATE_DIR / f"custom_{safe_type}.hwpx"


def has_custom_hwpx_template(contract_type: str) -> bool:
    return get_custom_hwpx_path(contract_type).exists()


def save_custom_hwpx_template(contract_type: str, data: bytes) -> tuple[bool, str, list[str]]:
    HWPX_TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    ok, errors = validate_hwpx_bytes(data)
    if not ok:
        return False, "HWPX 규격 검증 실패: " + "; ".join(errors[:3]), []

    target = get_custom_hwpx_path(contract_type)
    target.write_bytes(data)
    placeholders = extract_hwpx_placeholders(data)
    return True, f"사용자 한글 템플릿이 등록되었습니다. ({target.name})", placeholders


def reset_custom_hwpx_template(contract_type: str) -> None:
    custom = get_custom_hwpx_path(contract_type)
    if custom.exists():
        custom.unlink()


def render_html(context: dict[str, Any], include_print_toolbar: bool = False) -> str:
    """6대 계약 유형별 정식 HTML/CSS A4 계약서를 컬러/흑백 모드로 렌더링한다."""
    contract_type = str(context.get("contract_type", "housing_jeonse"))
    meta = get_type_meta(contract_type)
    template = _jinja_env.get_template(meta["template_name"])
    render_ctx = dict(context)
    render_ctx["include_print_toolbar"] = include_print_toolbar
    return template.render(**render_ctx)


def _prepare_html_for_pdf_engine(html_str: str) -> str:
    """WeasyPrint 및 헤드리스 브라우저 PDF 변환용 오프라인·한글폰트 최적화 HTML을 생성한다."""
    # 외부 CDN 폰트 링크는 오프라인/클라우드 PDF 엔진 지연을 유발하므로 제거하고 로컬 설치 한글 폰트를 우선 사용
    cleaned = re.sub(
        r'<link[^>]+href=["\']https?://[^"\']+["\'][^>]*>',
        "",
        html_str,
        flags=re.IGNORECASE,
    )
    pdf_css = """
    <style>
      @page {
        size: A4 portrait;
        margin: 8mm 9mm;
      }
      html, body {
        background: #ffffff !important;
        font-family: 'NanumGothic', 'NanumBarunGothic', 'Noto Sans CJK KR', 'Malgun Gothic', '맑은 고딕', sans-serif !important;
        overflow: visible !important;
      }
      .toolbar, .no-print {
        display: none !important;
      }
      .preview-wrapper {
        display: block !important;
        padding: 0 !important;
        gap: 0 !important;
        width: 100% !important;
      }
      .page-scale-slot {
        display: block !important;
        width: 100% !important;
        height: auto !important;
        margin: 0 !important;
        page-break-after: always !important;
        break-after: page !important;
      }
      .page-scale-slot:last-child {
        page-break-after: auto !important;
        break-after: auto !important;
      }
      .a4-page {
        width: 100% !important;
        min-height: auto !important;
        padding: 0 !important;
        margin: 0 !important;
        box-shadow: none !important;
        transform: none !important;
        overflow: visible !important;
      }
      .disc-page {
        display: block !important;
        min-height: 0 !important;
        height: auto !important;
      }
      .outer-frame {
        width: 100% !important;
        min-height: 276mm !important;
      }
    </style>
    </head>"""
    if "</head>" in cleaned:
        cleaned = cleaned.replace("</head>", pdf_css, 1)
    return cleaned


def _find_headless_browser() -> str | None:
    """로컬 PC(Windows/macOS/Linux)에서 헤드리스 PDF 출력이 가능한 Chrome/Edge 실행 파일을 찾는다."""
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path_str in candidates:
        if os.path.exists(path_str):
            return path_str
    for cmd in ("google-chrome", "chromium", "chromium-browser", "msedge"):
        found = shutil.which(cmd)
        if found:
            return found
    return None


def _generate_pdf_via_headless_browser(pdf_html: str) -> tuple[bytes | None, str]:
    """WeasyPrint 미설치 환경(예: Windows 로컬 PC)에서 Chrome/Edge 헤드리스로 실제 PDF를 생성한다."""
    browser = _find_headless_browser()
    if not browser:
        return None, "헤드리스 브라우저(Chrome/Edge) 미설치"
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            html_path = Path(tmpdir) / "contract.html"
            pdf_path = Path(tmpdir) / "contract.pdf"
            profile_dir = Path(tmpdir) / "profile"
            html_path.write_text(pdf_html, encoding="utf-8")

            cmd = [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-sandbox",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-software-rasterizer",
                "--no-pdf-header-footer",
                f"--user-data-dir={profile_dir}",
                f"--print-to-pdf={pdf_path}",
                html_path.resolve().as_uri(),
            ]
            run_kwargs: dict[str, Any] = {
                "capture_output": True,
                "timeout": 20,
                "check": False,
            }
            if os.name == "nt":
                run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(cmd, **run_kwargs)

            if pdf_path.exists() and pdf_path.stat().st_size > 1000:
                pdf_bytes = pdf_path.read_bytes()
                if pdf_bytes.startswith(b"%PDF"):
                    return pdf_bytes, "브라우저 헤드리스 PDF 생성 완료"
            return None, "헤드리스 브라우저 PDF 파일 생성 실패"
    except Exception as exc:
        return None, f"헤드리스 PDF 오류({type(exc).__name__})"


def render_disclosure_html(disc_context: dict[str, Any], include_print_toolbar: bool = False) -> str:
    """중개대상물 확인·설명서 법정서식([Ⅰ] 주거용 / [Ⅱ] 비주거용 / [Ⅲ] 토지) A4 HTML을 렌더링한다."""
    disc_meta = disc_context.get("disc_meta") or {}
    tpl_name = str(disc_meta.get("template") or "disclosure_residential.html")
    template = _jinja_env.get_template(tpl_name)
    ctx = dict(disc_context)
    ctx["include_print_toolbar"] = include_print_toolbar
    html_out = template.render(**ctx)
    # 미리보기 zoom/scale 슬롯과 100% 호환되도록 각 .disc-page(...)를 .page-scale-slot + .a4-page로 보강
    html_out = re.sub(
        r'<div class="disc-page([^"]*)">',
        r'<div class="page-scale-slot"><div class="a4-page disc-page\1">',
        html_out,
    )
    # 각 disc-page 닫힘 보정: paper-footer 직후 </div>에 닫힘 </div> 추가
    html_out = re.sub(
        r'(<div class="paper-footer">[^<]*</div>\s*</div>)',
        r'\1</div>',
        html_out,
    )
    return html_out


def _extract_head_styles(html_str: str) -> str:
    return "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", html_str, flags=re.IGNORECASE | re.DOTALL))


def _extract_preview_inner(html_str: str) -> str:
    m = re.search(r'<div class="preview-wrapper">(.*)</div>\s*</body>', html_str, flags=re.IGNORECASE | re.DOTALL)
    if m:
        return m.group(1)
    b = re.search(r"<body[^>]*>(.*?)</body>", html_str, flags=re.IGNORECASE | re.DOTALL)
    return b.group(1) if b else html_str


def render_bundle_html(
    contract_context: dict[str, Any],
    disc_context: dict[str, Any],
    include_print_toolbar: bool = False,
) -> str:
    """계약서 A4 서식과 중개대상물 확인·설명서 A4 서식을 한 파일(합본)로 결합해 렌더링한다."""
    contract_html = render_html(contract_context, include_print_toolbar=False)
    disc_html = render_disclosure_html(disc_context, include_print_toolbar=False)

    c_style = _extract_head_styles(contract_html)
    d_style = _extract_head_styles(disc_html)
    c_inner = _extract_preview_inner(contract_html)
    d_inner = _extract_preview_inner(disc_html)

    title = f"{contract_context.get('form_title', '계약서')} + {(disc_context.get('disc_meta') or {}).get('label', '확인·설명서')}"
    toolbar_html = (
        f'<div class="print-toolbar no-print">'
        f'<span class="tb-title">📦 합본: {title}</span>'
        f'<button onclick="window.print()">🖨️ 인쇄 / PDF로 저장</button>'
        f'</div>'
        if include_print_toolbar
        else ""
    )
    c_co = int(contract_context.get("co_party_count") or 0)
    d_co = int(disc_context.get("co_party_count") or 0)
    c_cb = " co-broker-on" if contract_context.get("has_co_broker") else ""
    c_mode = "bw" if contract_context.get("color_mode") == "bw" else "color"
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{title}</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css" />
  <style>
{c_style}
  </style>
  <style>
{d_style}
    .bundle-contract-wrap {{
      page-break-after: always;
      break-after: page;
    }}
    @media print {{
      .bundle-contract-wrap {{
        page-break-after: always !important;
        break-after: page !important;
      }}
    }}
  </style>
</head>
<body class="mode-{c_mode} co-parties-{c_co}{c_cb} co-disc-{d_co}">
{toolbar_html}
<div class="preview-wrapper">
  <div class="bundle-contract-wrap">
{c_inner}
  </div>
  <div class="bundle-disclosure-wrap co-disc-{d_co}">
{d_inner}
  </div>
</div>
</body>
</html>"""


def generate_pdf_from_html(html_str: str) -> tuple[bytes | None, str]:
    """임의의 A4 서식 HTML을 실제 PDF(.pdf) 바이트로 변환한다 (1순위 WeasyPrint, 2순위 Chrome/Edge 헤드리스)."""
    pdf_html = _prepare_html_for_pdf_engine(html_str)

    weasy_err = ""
    try:
        from weasyprint import HTML  # type: ignore

        pdf_bytes = HTML(string=pdf_html, base_url=str(BASE_DIR)).write_pdf()
        if pdf_bytes and pdf_bytes.startswith(b"%PDF"):
            return pdf_bytes, "WeasyPrint PDF 생성 완료"
    except Exception as exc:
        weasy_err = f"{type(exc).__name__}: {exc}"

    browser_bytes, browser_msg = _generate_pdf_via_headless_browser(pdf_html)
    if browser_bytes is not None:
        return browser_bytes, browser_msg

    return (
        None,
        f"PDF 엔진 미구성(WeasyPrint={weasy_err or '미설치'} / {browser_msg}): "
        "PDF 인쇄용 HTML을 내려받아 브라우저 인쇄(Ctrl+P → PDF로 저장)를 이용해 주세요.",
    )


def generate_pdf(context: dict[str, Any]) -> tuple[bytes | None, str]:
    """계약서 A4 서식을 실제 PDF(.pdf) 바이트로 변환한다 (1순위 WeasyPrint, 2순위 Edge/Chrome 헤드리스)."""
    html_str = render_html(context, include_print_toolbar=False)
    return generate_pdf_from_html(html_str)


def generate_disclosure_pdf(disc_context: dict[str, Any]) -> tuple[bytes | None, str]:
    """중개대상물 확인·설명서 A4 서식을 실제 PDF(.pdf) 바이트로 변환한다."""
    html_str = render_disclosure_html(disc_context)
    return generate_pdf_from_html(html_str)


def generate_bundle_pdf(contract_context: dict[str, Any], disc_context: dict[str, Any]) -> tuple[bytes | None, str]:
    """계약서 + 중개대상물 확인·설명서 합본 A4 PDF(.pdf) 바이트를 생성한다."""
    html_str = render_bundle_html(contract_context, disc_context)
    return generate_pdf_from_html(html_str)


def _append_disclosure_section_to_docx(docx_bytes: bytes, disc_context: dict[str, Any]) -> bytes:
    """계약서 .docx 뒤에 실시간 연동된 '중개대상물 확인·설명서' 표준 표를 추가한다."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt, RGBColor

    doc = Document(io.BytesIO(docx_bytes))
    doc.add_page_break()

    pal = _palette(str(disc_context.get("color_mode", "color")))
    hdr_fill = pal["header_fill"]
    disc_meta = disc_context.get("disc_meta") or {}
    disc_type = str(disc_context.get("disc_type", "residential"))
    dc = lambda k: str(disc_context.get(k, "") or "")

    # 상단 법정 서식 메타 + 제목
    p_meta = doc.add_paragraph()
    p_meta.paragraph_format.space_before = Pt(0)
    p_meta.paragraph_format.space_after = Pt(2)
    r_m = p_meta.add_run(
        f"■ 공인중개사법 시행규칙 [{disc_meta.get('form_no', '별지 제20호서식')}] <{disc_meta.get('revised_date', '')}>"
    )
    r_m.font.size = Pt(7.5)
    r_m.font.color.rgb = RGBColor(71, 85, 105)
    _apply_korean_font(r_m)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(2)
    p_title.paragraph_format.space_after = Pt(3)
    r_t = p_title.add_run(f"중개대상물 {disc_meta.get('label', '확인·설명서')}")
    r_t.bold = True
    r_t.font.size = Pt(13)
    r_t.font.color.rgb = RGBColor(*pal["title_rgb"])
    _apply_korean_font(r_t)

    # 상단 유형·거래형태 체크박스 요약
    if disc_type == "residential":
        sub_line = (
            f"주택 유형: {dc('chk_house_single')} 단독주택   {dc('chk_house_multi')} 공동주택   "
            f"{dc('chk_house_officetel')} 주거용 오피스텔\n"
            f"거래 형태: {dc('chk_deal_sale')} 매매·교환   {dc('chk_deal_lease')} 임대"
        )
    elif disc_type == "non_residential":
        sub_line = (
            f"{dc('chk_nonres_office')} 업무용   {dc('chk_nonres_comm')} 상업용   "
            f"{dc('chk_nonres_ind')} 공업용   {dc('chk_nonres_other')} 그 밖의 경우   |   "
            f"{dc('chk_deal_sale')} 매매·교환   {dc('chk_deal_lease')} 임대"
        )
    else:
        sub_line = f"거래 형태: {dc('chk_deal_sale')} 매매·교환   {dc('chk_deal_lease')} 임대"

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(5)
    r_s = p_sub.add_run(sub_line)
    r_s.bold = True
    r_s.font.size = Pt(8.5)
    r_s.font.color.rgb = RGBColor(*pal["body_rgb"])
    _apply_korean_font(r_s)

    def _add_sec_heading(text: str) -> None:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(3.5)
        p.paragraph_format.space_after = Pt(1.5)
        r = p.add_run(text)
        r.bold = True
        r.font.size = Pt(10.8)
        r.font.color.rgb = RGBColor(*pal["title_rgb"])
        _apply_korean_font(r)

    def _kv_table(rows_data: list[tuple[str, str, str, str]]) -> None:
        tbl = doc.add_table(rows=len(rows_data), cols=4)
        _set_table_borders(tbl, pal["outer_border"], pal["inner_border"])
        col_w = [Mm(31), Mm(57), Mm(31), Mm(57)]
        for r_idx, (k1, v1, k2, v2) in enumerate(rows_data):
            row = tbl.rows[r_idx]
            for c_idx, w in enumerate(col_w):
                row.cells[c_idx].width = w
            if k2 == "__SPAN__":
                row.cells[1].merge(row.cells[3])
                _style_cell_text(row.cells[0], k1, bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
                _style_cell_text(row.cells[1], v1, bold=False, size_pt=9.4, align="left", rgb=pal["body_rgb"])
            else:
                _style_cell_text(row.cells[0], k1, bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
                _style_cell_text(row.cells[1], v1, bold=False, size_pt=9.4, align="left", rgb=pal["body_rgb"])
                _style_cell_text(row.cells[2], k2, bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
                _style_cell_text(row.cells[3], v2, bold=False, size_pt=9.4, align="left", rgb=pal["body_rgb"])

    # 확인·설명 근거자료 및 대상물건 상태 자료요구 사항
    _add_sec_heading("■ 확인·설명 근거자료 및 자료요구 사항")
    ev_other_val = dc("evidence_other") or "            "
    if disc_type == "residential":
        ev_line = (
            f"{dc('chk_ev_reg_cert')} 등기권리증  {dc('chk_ev_registry')} 등기사항증명서  "
            f"{dc('chk_ev_trust')} 신탁원부  {dc('chk_ev_land')} 토지대장  "
            f"{dc('chk_ev_bldg')} 건축물대장  {dc('chk_ev_cadastral')} 지적도  "
            f"{dc('chk_ev_forest')} 임야도  {dc('chk_ev_useplan')} 토지이용계획확인서\n"
            f"{dc('chk_ev_fixeddate')} 확정일자 부여현황  {dc('chk_ev_resident')} 전입세대확인서  "
            f"{dc('chk_ev_nat_tax')} 국세납세증명서  {dc('chk_ev_loc_tax')} 지방세납세증명서  "
            f"{dc('chk_ev_other')} 그 밖의 자료({ev_other_val})"
        )
    else:
        ev_line = (
            f"{dc('chk_ev_reg_cert')} 등기권리증  {dc('chk_ev_registry')} 등기사항증명서  "
            f"{dc('chk_ev_trust')} 신탁원부  {dc('chk_ev_land')} 토지대장  "
            f"{dc('chk_ev_bldg')} 건축물대장  {dc('chk_ev_cadastral')} 지적도  "
            f"{dc('chk_ev_forest')} 임야도  {dc('chk_ev_useplan')} 토지이용계획확인서\n"
            f"{dc('chk_ev_fixeddate')} 확정일자 부여현황  {dc('chk_ev_resident')} 전입세대확인서  "
            f"{dc('chk_ev_nat_tax')} 국세납세증명서  {dc('chk_ev_loc_tax')} 지방세납세증명서  "
            f"{dc('chk_ev_other')} 그 밖의 자료({ev_other_val})"
        )
    _kv_table([
        ("확인·설명 근거자료 등", ev_line, "__SPAN__", ""),
        ("상태 자료요구 사항", dc("material_request_note"), "__SPAN__", ""),
    ])

    # ① 대상물건의 표시
    _add_sec_heading("Ⅰ. 대상물건의 표시 · 권리관계 · 공법상 규제")
    prop_rows: list[tuple[str, str, str, str]] = [
        ("소재지 (동·호수)", dc("address"), "__SPAN__", ""),
        ("토지 면적(㎡)", dc("land_area"), "공부상 지목", dc("land_category")),
        ("실제 이용 상태", dc("actual_land_status"), "용도지역", dc("land_zoning")),
    ]
    if disc_type != "land":
        viol_txt = f"{dc('chk_viol_bad')} 위반  {dc('chk_viol_ok')} 적법"
        if dc("violation_detail"):
            viol_txt += f" ({dc('violation_detail')})"
        prop_rows.extend([
            ("전용면적(㎡)", dc("net_area"), "대지지분(㎡)", dc("land_share")),
            ("건축물 구조", dc("building_structure"), "대장상 용도", dc("building_use")),
            ("실제 용도", dc("actual_building_use"), "준공년도", dc("completion_year")),
            ("위반건축물 여부", viol_txt, "방향 / 기준", f"{dc('direction')} ({dc('direction_basis')})" if dc("direction_basis") else dc("direction")),
        ])
    prop_rows.extend([
        ("토지 소유권", dc("land_ownership"), "토지 소유권 외 권리", dc("land_other_rights")),
    ])
    if disc_type != "land":
        prop_rows.append(("건축물 소유권", dc("building_ownership"), "건축물 소유권 외 권리", dc("building_other_rights")))
    if disc_type == "residential":
        prop_rows.append((
            "신탁 · 공동담보",
            f"신탁: {dc('chk_trust_yes')} 확인 {dc('chk_trust_none')} 해당없음 / 공동담보: {dc('chk_jm_yes')} 확인 {dc('chk_jm_none')} 해당없음",
            "계약갱신요구권",
            f"{dc('chk_renew_yes')} 확인 {dc('chk_renew_no')} 미확인 {dc('chk_renew_na')} 해당없음",
        ))
    prop_rows.extend([
        ("용도지구 / 구역", f"{dc('land_use_district')} / {dc('land_use_zone')}".strip(" /"), "건폐율 / 용적률", f"{dc('building_coverage_limit')}% / {dc('floor_area_ratio_limit')}%"),
        (
            "허가·투기지역",
            f"{dc('chk_permit_zone')} 토지거래허가구역  {dc('chk_spec_land')} 토지투기  {dc('chk_spec_house')} 주택투기  {dc('chk_spec_over')} 투기과열지구",
            "기타 거래규제",
            dc("other_use_restrictions"),
        ),
    ])
    if disc_type == "residential":
        prop_rows.extend([
            (
                "임대차 확인사항",
                f"확정일자({dc('chk_fd_sub')}제출 {dc('chk_fd_agree')}열람 {dc('chk_fd_exp')}설명) / 세금체납({dc('chk_tx_sub')}제출 {dc('chk_tx_agree')}열람 {dc('chk_tx_exp')}설명)",
                "전입세대 확인서",
                f"{dc('chk_res_yes')} 확인 {dc('chk_res_no')} 미확인 {dc('chk_res_na')} 해당없음",
            ),
            (
                "최우선변제금",
                f"소액임차인 {dc('small_tenant_limit')}만원 이하 / 최우선변제 {dc('priority_repay_amount')}만원 이하",
                "민간임대 등록",
                f"{dc('chk_pr_none')} 미등록 / 기간: {dc('private_rental_period')} 개시: {dc('private_rental_start_date')}",
            ),
        ])
    road_txt = (
        f"({dc('road_width_1') or '-'}m×{dc('road_width_2') or '-'}m) {dc('chk_road_paved')} 포장 {dc('chk_road_unpaved')} 비포장 / "
        f"접근성 {dc('chk_access_easy')} 용이 {dc('chk_access_hard')} 불편"
    )
    trans_txt = (
        f"버스: {dc('bus_stop')}({dc('bus_min')}분) / 지하철: {dc('subway_station')}({dc('subway_min')}분)"
    )
    prop_rows.append(("도로 · 접근성", road_txt, "대중교통", trans_txt))
    if disc_type != "land":
        prop_rows.append((
            "주차장 · 경비·관리",
            f"주차({dc('chk_park_none')}없음 {dc('chk_park_priv')}전용 {dc('chk_park_pub')}공동 {dc('chk_park_other')}기타) / "
            f"경비실({dc('chk_sec_yes')}있음 {dc('chk_sec_no')}없음) / 관리({dc('chk_mgmt_out')}위탁 {dc('chk_mgmt_self')}자체)",
            "비선호시설(1km)",
            f"{dc('chk_undes_no')} 없음 {dc('chk_undes_yes')} 있음 {dc('undesirable_detail')}".strip(),
        ))
    else:
        prop_rows.append((
            "비선호시설(1km)",
            f"{dc('chk_undes_no')} 없음 {dc('chk_undes_yes')} 있음 {dc('undesirable_detail')}".strip(),
            "__SPAN__",
            "",
        ))
    _kv_table(prop_rows)

    # Ⅱ. 세부 확인사항 (실제 권리관계 · 시설물 · 벽면/바닥/도배 · 환경 · 현장안내)
    _add_sec_heading("Ⅱ. 개업공인중개사 세부 확인사항")
    detail_rows: list[tuple[str, str, str, str]] = [
        ("실제 권리관계", dc("unrecorded_rights_note"), "__SPAN__", ""),
    ]
    if disc_type != "land":
        detail_rows.extend([
            (
                "수도 · 전기 · 가스",
                f"파손({dc('chk_wd_no')}없음 {dc('chk_wd_yes')}있음) 용수({dc('chk_wp_ok')}정상 {dc('chk_wp_low')}부족) / "
                f"전기({dc('chk_el_ok')}정상 {dc('chk_el_rep')}교체) / 가스({dc('chk_gas_city')}도시가스 {dc('chk_gas_other')}기타)",
                "난방 · 승강기 · 배수",
                f"난방({dc('chk_hs_cent')}중앙 {dc('chk_hs_ind')}개별 {dc('chk_hs_dist')}지역 · {dc('chk_ho_ok')}정상 {dc('chk_ho_rep')}수선) / "
                f"승강기({dc('chk_ev_yes')}있음 {dc('chk_ev_no')}없음) / 배수({dc('chk_dr_ok')}정상 {dc('chk_dr_rep')}수선)",
            ),
            (
                "벽면 · 바닥 · 도배",
                f"균열({dc('chk_wc_no')}없음 {dc('chk_wc_yes')}있음) 누수({dc('chk_wl_no')}없음 {dc('chk_wl_yes')}있음) / "
                f"바닥({dc('chk_fl_clean')}깨끗 {dc('chk_fl_norm')}보통 {dc('chk_fl_rep')}수리) / "
                f"도배({dc('chk_wp_clean')}깨끗 {dc('chk_wp_norm')}보통 {dc('chk_wp_need')}필요)",
                "환경 · 현장안내",
                f"일조({dc('chk_sun_rich')}풍부 {dc('chk_sun_norm')}보통 {dc('chk_sun_poor')}불충분) 소음({dc('chk_ns_low')}작음 {dc('chk_ns_norm')}보통 {dc('chk_ns_high')}심함) "
                f"진동({dc('chk_vb_low')}작음 {dc('chk_vb_norm')}보통 {dc('chk_vb_high')}심함) / "
                f"안내({dc('chk_sg_open')}개업 {dc('chk_sg_assoc')}소속 {dc('chk_sg_assist')}보조원 {dc('chk_sg_na')}해당없음)",
            ),
        ])
    _kv_table(detail_rows)

    # Ⅲ. 거래예정금액 · 관리비 · 중개보수
    _add_sec_heading("Ⅲ. 거래예정금액 · 관리비 · 중개보수")
    money_rows: list[tuple[str, str, str, str]] = [
        ("거래예정금액", dc("expected_amount_str"), "__SPAN__", ""),
        ("개별공시지가(㎡당)", dc("official_land_price"), "건물(주택)공시가격", dc("official_building_price")),
    ]
    if disc_type != "land":
        mgmt_txt = f"총 {dc('mgmt_fee_total') or '-'} / 공동 {dc('mgmt_fee_common') or '-'}"
        if dc("mgmt_fee_included_other"):
            mgmt_txt += f" ({dc('mgmt_fee_included_other')})"
        money_rows.append(("관리비 사항", mgmt_txt, "__SPAN__", ""))
    if dc("acq_tax_rate") or dc("rural_tax_rate") or dc("edu_tax_rate"):
        money_rows.append((
            "취득 시 조세",
            f"취득세 {dc('acq_tax_rate')}% / 농어촌특별세 {dc('rural_tax_rate')}% / 지방교육세 {dc('edu_tax_rate')}%",
            "__SPAN__",
            "",
        ))
    money_rows.extend([
        ("중개보수", dc("fee_amount_str"), "실비 / 합계", f"{dc('actual_expenses_str') or '-'} / {dc('fee_total_str') or '-'}"),
        ("산출내역", dc("fee_formula"), "지급시기", dc("fee_payment_timing")),
    ])
    _kv_table(money_rows)

    # ③ 하단 서명·날인란 (당사자·공동명의·개업공인중개사 1·2)
    _add_sec_heading(
        f"Ⅲ. 확인·설명 서명 및 날인   ({dc('sign_year')}년 {dc('sign_month')}월 {dc('sign_day')}일)"
    )
    sig_entries: list[tuple[str, str, str, str, str]] = [
        ("매도인\n(임대인)", dc("p1_address"), dc("p1_name"), dc("p1_birth"), dc("p1_phone")),
    ]
    if disc_context.get("has_co_lessor"):
        sig_entries.append(
            ("공동매도인\n(공동임대인)", dc("p1_2_address"), dc("p1_2_name"), dc("p1_2_birth"), dc("p1_2_phone"))
        )
    sig_entries.append(
        ("매수인\n(임차인)", dc("p2_address"), dc("p2_name"), dc("p2_birth"), dc("p2_phone"))
    )
    if disc_context.get("has_co_lessee"):
        sig_entries.append(
            ("공동매수인\n(공동임차인)", dc("p2_2_address"), dc("p2_2_name"), dc("p2_2_birth"), dc("p2_2_phone"))
        )

    has_co_broker = bool(disc_context.get("has_co_broker", disc_context.get("use_co_broker", False)))
    broker_entries = [
        (
            "개업\n공인중개사",
            dc("broker1_reg_no"),
            dc("broker1_rep"),
            dc("broker1_office"),
            dc("broker1_associate"),
            dc("broker1_address"),
            dc("broker1_phone"),
        ),
    ]
    if has_co_broker:
        broker_entries.append(
            (
                "공동\n개업중개사",
                dc("broker2_reg_no"),
                dc("broker2_rep"),
                dc("broker2_office"),
                dc("broker2_associate"),
                dc("broker2_address"),
                dc("broker2_phone"),
            )
        )

    total_sig_rows = len(sig_entries) * 2 + len(broker_entries) * 3
    sig_tbl = doc.add_table(rows=total_sig_rows, cols=5)
    _set_table_borders(sig_tbl, pal["outer_border"], pal["inner_border"])
    s_widths = [Mm(24), Mm(24), Mm(52), Mm(24), Mm(52)]
    r_cursor = 0

    for role_lbl, addr, name, birth, phone in sig_entries:
        r0 = sig_tbl.rows[r_cursor]
        r1 = sig_tbl.rows[r_cursor + 1]
        for ci, w in enumerate(s_widths):
            r0.cells[ci].width = w
            r1.cells[ci].width = w
        r0.cells[0].merge(r1.cells[0])
        _style_cell_text(r0.cells[0], role_lbl, bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r0.cells[1], "주 소", bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r0.cells[2], addr, bold=False, size_pt=9.5, align="left", rgb=pal["body_rgb"])
        _style_cell_text(r0.cells[3], "성 명", bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r0.cells[4], f"{name}   (인)".strip(), bold=True, size_pt=9.5, align="right", rgb=pal["date_rgb"])
        _style_cell_text(r1.cells[1], "생년월일", bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r1.cells[2], birth, bold=False, size_pt=9.5, align="left", rgb=pal["body_rgb"])
        _style_cell_text(r1.cells[3], "전화번호", bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r1.cells[4], phone, bold=False, size_pt=9.5, align="left", rgb=pal["body_rgb"])
        r_cursor += 2

    for role_lbl, reg_no, rep, office, assoc, b_addr, b_phone in broker_entries:
        r0 = sig_tbl.rows[r_cursor]
        r1 = sig_tbl.rows[r_cursor + 1]
        r2 = sig_tbl.rows[r_cursor + 2]
        for ci, w in enumerate(s_widths):
            r0.cells[ci].width = w
            r1.cells[ci].width = w
            r2.cells[ci].width = w
        r0.cells[0].merge(r2.cells[0])
        r0.cells[2].merge(r0.cells[4])
        _style_cell_text(r0.cells[0], role_lbl, bold=True, size_pt=9.2, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r0.cells[1], "사무소 소재지", bold=True, size_pt=9.0, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r0.cells[2], b_addr, bold=False, size_pt=9.5, align="left", rgb=pal["body_rgb"])
        _style_cell_text(r1.cells[1], "사무소 명칭", bold=True, size_pt=9.0, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r1.cells[2], office, bold=True, size_pt=9.5, align="left", rgb=pal["body_rgb"])
        _style_cell_text(r1.cells[3], "대 표", bold=True, size_pt=9.0, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r1.cells[4], f"{rep}   (인)".strip(), bold=True, size_pt=9.5, align="right", rgb=pal["date_rgb"])
        _style_cell_text(r2.cells[1], "등록번호/전화", bold=True, size_pt=8.8, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r2.cells[2], f"{reg_no}{' / ' + b_phone if b_phone else ''}".strip(" /"), bold=False, size_pt=9.3, align="left", rgb=pal["body_rgb"])
        _style_cell_text(r2.cells[3], "소속공인중개사", bold=True, size_pt=8.8, align="center", shade=hdr_fill, rgb=pal["label_rgb"])
        _style_cell_text(r2.cells[4], f"{assoc}   (인)".strip(), bold=False, size_pt=9.3, align="right", rgb=pal["date_rgb"])
        r_cursor += 3

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def generate_docx(
    context: dict[str, Any],
    disc_context: dict[str, Any] | None = None,
) -> bytes:
    """선택된 계약 유형, 컬러/흑백, 공동명의 ON/OFF 상태에 맞는 정식 .docx(계약서 + 선택적 확인·설명서)를 생성한다."""
    from docxtpl import DocxTemplate

    ensure_templates()
    contract_type = str(context.get("contract_type", "housing_jeonse"))
    color_mode = "bw" if context.get("color_mode") == "bw" else "color"
    has_co_lessor = bool(context.get("has_co_lessor", False))
    has_co_lessee = bool(context.get("has_co_lessee", False))
    has_co_broker = bool(context.get("has_co_broker", context.get("use_co_broker", False)))
    tpl_path = get_docx_template_path(contract_type, color_mode, has_co_lessor, has_co_lessee, has_co_broker)
    if not tpl_path.exists():
        create_docx_template(contract_type, color_mode, tpl_path, has_co_lessor, has_co_lessee, has_co_broker)

    tpl = DocxTemplate(str(tpl_path))
    render_ctx = dict(context)
    render_ctx["draft_banner"] = (
        f"[ {context.get('watermark_text', '사전 검토용 초안')} ]"
        if context.get("draft_mode")
        else ""
    )

    tpl.render(render_ctx)
    buf = io.BytesIO()
    tpl.save(buf)
    result_bytes = buf.getvalue()
    if isinstance(disc_context, dict):
        result_bytes = _append_disclosure_section_to_docx(result_bytes, disc_context)
    return result_bytes


def _build_hwpx_mapping(context: dict[str, Any]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for key, val in context.items():
        if isinstance(val, (str, int, float)):
            mapping[key] = str(val)
        elif val is None:
            mapping[key] = ""

    mapping["draft_banner"] = (
        f"[{context.get('watermark_text', '사전 검토용 초안')}] "
        if context.get("draft_mode")
        else ""
    )

    kr_aliases = {
        "계약서제목": mapping.get("form_title", ""),
        "초안배너": mapping["draft_banner"],
        "소재지": mapping.get("address", ""),
        "지목": mapping.get("land_category", ""),
        "대지권비율": mapping.get("land_share_ratio", ""),
        "토지면적": mapping.get("land_area", ""),
        "토지평수": mapping.get("land_area_pyeong", ""),
        "평당단가": mapping.get("price_per_pyeong", ""),
        "용도지역": mapping.get("land_zoning", ""),
        "토지현황": mapping.get("land_status", ""),
        "추가필지": mapping.get("extra_parcels", ""),
        "건물구조": mapping.get("building_structure", ""),
        "건물용도": mapping.get("building_use", ""),
        "건물면적": mapping.get("building_area", ""),
        "임대할부분": mapping.get("lease_part", ""),
        "임대면적": mapping.get("lease_area", ""),
        "시설명": mapping.get("facility_name", ""),
        "정원": mapping.get("facility_capacity", ""),
        "기관기호": mapping.get("facility_reg_no", ""),
        "상호": mapping.get("store_name", ""),
        "업종": mapping.get("business_type", ""),
        "신규임대차조건": mapping.get("new_lease_summary", ""),
        "보증금_한글": mapping.get("deposit_kr", ""),
        "보증금_숫자": mapping.get("deposit_won", ""),
        "보증금_콤마": mapping.get("deposit_comma", ""),
        "계약금_한글": mapping.get("down_payment_kr", ""),
        "계약금_숫자": mapping.get("down_payment_comma", ""),
        "영수자": mapping.get("down_receipt_person", ""),
        "융자승계_한글": mapping.get("loan_assumption_kr", ""),
        "임대보증금승계_한글": mapping.get("lease_deposit_assumption_kr", ""),
        "중도금_한글": mapping.get("interim_payment_kr", ""),
        "잔금_한글": mapping.get("balance_kr", ""),
        "잔금일_년": mapping.get("balance_year", ""),
        "잔금일_월": mapping.get("balance_month", ""),
        "잔금일_일": mapping.get("balance_day", ""),
        "월차임_한글": mapping.get("monthly_rent_kr", ""),
        "관리비_한글": mapping.get("management_fee_kr", ""),
        "부가세구분": mapping.get("vat_type", ""),
        "유보금_한글": mapping.get("escrow_amount_kr", ""),
        "유보기간": mapping.get("escrow_period", ""),
        "인도일": mapping.get("handover_date_kr", ""),
        "만료일": mapping.get("lease_end_date_kr", ""),
        "존속기간": mapping.get("lease_duration", ""),
        "계약일": mapping.get("contract_date_kr", ""),
        "특약사항": mapping.get("body_clauses_text", ""),
        "특약사항_전문": mapping.get("full_clauses_text", ""),
        "임대인_주소": mapping.get("lessor_address", ""),
        "임대인_주민번호": mapping.get("lessor_rrn", ""),
        "임대인_전화1": mapping.get("lessor_phone1", ""),
        "임대인_전화2": mapping.get("lessor_phone2", ""),
        "임대인_성명": mapping.get("lessor_name", ""),
        "임대인2_주소": mapping.get("lessor2_address", ""),
        "임대인2_주민번호": mapping.get("lessor2_rrn", ""),
        "임대인2_전화1": mapping.get("lessor2_phone1", ""),
        "임대인2_전화2": mapping.get("lessor2_phone2", ""),
        "임대인2_성명": mapping.get("lessor2_name", ""),
        "임차인_주소": mapping.get("lessee_address", ""),
        "임차인_주민번호": mapping.get("lessee_rrn", ""),
        "임차인_전화1": mapping.get("lessee_phone1", ""),
        "임차인_전화2": mapping.get("lessee_phone2", ""),
        "임차인_성명": mapping.get("lessee_name", ""),
        "임차인2_주소": mapping.get("lessee2_address", ""),
        "임차인2_주민번호": mapping.get("lessee2_rrn", ""),
        "임차인2_전화1": mapping.get("lessee2_phone1", ""),
        "임차인2_전화2": mapping.get("lessee2_phone2", ""),
        "임차인2_성명": mapping.get("lessee2_name", ""),
        "중개사1_상호": mapping.get("broker1_office", ""),
        "중개사1_소재지": mapping.get("broker1_address", ""),
        "중개사1_대표": mapping.get("broker1_rep", ""),
        "중개사1_등록번호": mapping.get("broker1_reg_no", ""),
        "중개사1_전화": mapping.get("broker1_phone", ""),
        "중개사1_소속": mapping.get("broker1_associate", ""),
        "중개사2_상호": mapping.get("broker2_office", ""),
        "중개사2_소재지": mapping.get("broker2_address", ""),
        "중개사2_대표": mapping.get("broker2_rep", ""),
        "중개사2_등록번호": mapping.get("broker2_reg_no", ""),
        "중개사2_전화": mapping.get("broker2_phone", ""),
        "중개사2_소속": mapping.get("broker2_associate", ""),
    }
    mapping.update(kr_aliases)
    return mapping


def generate_hwpx(context: dict[str, Any]) -> bytes:
    """사용자가 업로드한 커스텀 .hwpx 템플릿이 있을 때만 치환본을 생성한다."""
    contract_type = str(context.get("contract_type", "housing_jeonse"))
    custom_path = get_custom_hwpx_path(contract_type)
    if not custom_path.exists():
        raise FileNotFoundError(
            f"'{contract_type}' 유형에 등록된 사용자 한글(.hwpx) 템플릿이 없습니다."
        )

    mapping = _build_hwpx_mapping(context)
    return render_hwpx(
        template_path=custom_path,
        mapping=mapping,
        annex_enabled=bool(context.get("is_annex", False)),
    )
