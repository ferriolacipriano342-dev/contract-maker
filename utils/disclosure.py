"""중개대상물 확인·설명서 법정서식 3종([Ⅰ] 주거용 2026.8.11. 개정, [Ⅱ] 비주거용, [Ⅲ] 토지) 데이터 연동·계산 엔진.

- 계약서 10종 -> 법정 확인·설명서 3종 자동 매핑
- 계약서 입력값(소재지·면적·지목·구조·용도·금액·당사자·개업공인중개사) 실시간 100% 연동
- 실무 정상·양호 원클릭 프리셋 + 법정 중개보수/취득세 자동 산출 + 2026.8.11. 개정 필수항목 컴플라이언스 점검
- 빈 양식 모드(blank_form_mode=True) 100% 호환 (수기 작성용 깔끔한 공백·체크박스 출력)
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from utils.formatter import format_date_kr, format_korean_id_number, format_korean_phone, number_to_korean

DISCLOSURE_TYPE_META: dict[str, dict[str, Any]] = {
    "residential": {
        "code": "Ⅰ",
        "label": "확인·설명서[Ⅰ] 주거용 건축물",
        "short_label": "주거용 [Ⅰ]",
        "form_no": "별지 제20호서식",
        "revised_date": "개정 2026. 8. 11.",
        "body_pages": 4,
        "guide_pages": 1,
        "template": "disclosure_residential.html",
    },
    "non_residential": {
        "code": "Ⅱ",
        "label": "확인·설명서[Ⅱ] 비주거용 건축물",
        "short_label": "비주거용 [Ⅱ]",
        "form_no": "별지 제20호의2서식",
        "revised_date": "개정 2021. 12. 31.",
        "body_pages": 3,
        "guide_pages": 1,
        "template": "disclosure_non_residential.html",
    },
    "land": {
        "code": "Ⅲ",
        "label": "확인·설명서[Ⅲ] 토지",
        "short_label": "토지 [Ⅲ]",
        "form_no": "별지 제20호의3서식",
        "revised_date": "개정 2020. 10. 27.",
        "body_pages": 2,
        "guide_pages": 1,
        "template": "disclosure_land.html",
    },
}

CONTRACT_TO_DISCLOSURE_TYPE: dict[str, str] = {
    "apartment_sale": "residential",
    "apartment_jeonse": "residential",
    "apartment_wolse": "residential",
    "real_estate_sale": "residential",
    "housing_jeonse": "residential",
    "housing_wolse": "residential",
    "multi_family_sale": "residential",
    "multi_family_jeonse": "residential",
    "multi_family_wolse": "residential",
    "officetel_sale": "residential",
    "officetel_jeonse": "residential",
    "officetel_wolse": "residential",
    "nursing_home_transfer": "non_residential",
    "commercial_sale": "non_residential",
    "commercial_lease": "non_residential",
    "premium_rights": "non_residential",
    "farmland_sale": "land",
    "land_sale": "land",
    "land_lease": "land",
}

LEASE_CONTRACT_TYPES = {
    "housing_jeonse",
    "housing_wolse",
    "apartment_jeonse",
    "apartment_wolse",
    "multi_family_jeonse",
    "multi_family_wolse",
    "officetel_jeonse",
    "officetel_wolse",
    "commercial_lease",
    "land_lease",
}


def get_default_disclosure_type(contract_type: str) -> str:
    """계약서 유형에 매칭되는 기본 중개대상물 확인·설명서 유형을 반환한다."""
    return CONTRACT_TO_DISCLOSURE_TYPE.get(contract_type, "non_residential")


def get_deal_mode(contract_type: str) -> str:
    """계약서 유형이 매매·교환('sale')인지 임대차('lease')인지 반환한다."""
    return "lease" if contract_type in LEASE_CONTRACT_TYPES else "sale"


def get_default_subtypes(contract_type: str) -> dict[str, Any]:
    """계약서 유형별 확인·설명서 상단 자동 체크 기본값을 반환한다."""
    deal_mode = get_deal_mode(contract_type)
    housing_type = ""
    if contract_type in {"apartment_sale", "apartment_jeonse", "apartment_wolse"}:
        housing_type = "공동주택"
    elif contract_type in {"officetel_sale", "officetel_jeonse", "officetel_wolse"}:
        housing_type = "주거용 오피스텔"
    elif contract_type in {
        "real_estate_sale",
        "housing_jeonse",
        "housing_wolse",
        "multi_family_sale",
        "multi_family_jeonse",
        "multi_family_wolse",
    }:
        housing_type = "단독주택"

    nonres_uses: list[str] = []
    if contract_type in {"commercial_sale", "commercial_lease", "premium_rights"}:
        nonres_uses = ["상업용"]
    elif contract_type == "nursing_home_transfer":
        nonres_uses = ["그 밖의 경우"]

    return {
        "deal_mode": deal_mode,
        "housing_type": housing_type,
        "nonres_uses": nonres_uses,
    }


def extract_birth_from_rrn(rrn: str) -> str:
    """주민등록번호(예: 800101-1234567) 또는 생년월일에서 법정 확인·설명서용 생년월일(1980.01.01 또는 앞 6자리)을 안전 추출한다."""
    raw = str(rrn or "").strip()
    if not raw:
        return ""
    # 이미 YYYY-MM-DD 또는 YYYY.MM.DD 형식이면 그대로 정리
    iso_m = re.match(r"^(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})$", raw)
    if iso_m:
        return f"{iso_m.group(1)}.{int(iso_m.group(2)):02d}.{int(iso_m.group(3)):02d}"
    # 사업자등록번호(10자리)는 표준 하이픈 서식(000-00-00000)으로 반환
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return format_korean_id_number(raw)
    # 주민등록번호 13자리 또는 6자리
    if len(digits) >= 6:
        yy = int(digits[:2])
        mm = int(digits[2:4])
        dd = int(digits[4:6])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            century = 1900
            if len(digits) >= 7:
                g = digits[6]
                if g in ("3", "4", "7", "8"):
                    century = 2000
                elif g in ("9", "0"):
                    century = 1800
            else:
                century = 2000 if yy <= 26 else 1900
            return f"{century + yy}.{mm:02d}.{dd:02d}"
    return raw


def get_default_tax_rates(contract_type: str, deal_mode: str) -> dict[str, str]:
    """매매 거래 시 취득세·농어촌특별세·지방교육세 기본 참고 세율을 반환한다 (임대차는 법령상 제외)."""
    if deal_mode == "lease":
        return {"acq_tax_rate": "", "rural_tax_rate": "", "edu_tax_rate": ""}
    if contract_type in {"apartment_sale", "real_estate_sale", "multi_family_sale"}:
        # 6억 이하 1주택 기본 기준 참고치 (사용자가 현장에서 수정 가능)
        return {"acq_tax_rate": "1.0", "rural_tax_rate": "0.0", "edu_tax_rate": "0.1"}
    if contract_type == "farmland_sale":
        return {"acq_tax_rate": "3.0", "rural_tax_rate": "0.2", "edu_tax_rate": "0.2"}
    # 비주거용 건축물(요양원·상가) 및 일반 토지
    return {"acq_tax_rate": "4.0", "rural_tax_rate": "0.2", "edu_tax_rate": "0.4"}


def get_statutory_fee_cap_info(disc_type: str, deal_mode: str, base_amount: int) -> tuple[float, str]:
    """법정 중개보수 상한요율(%)과 안내 문구를 반환한다."""
    if disc_type != "residential":
        return 0.9, "비주거용·토지 법정 상한: 0.9% 이내 협의 (부가세 별도)"
    if deal_mode == "sale":
        if base_amount < 50_000_000:
            return 0.6, "주택 매매 5천만원 미만: 상한 0.6% (한도 25만원)"
        if base_amount < 200_000_000:
            return 0.5, "주택 매매 5천만~2억 미만: 상한 0.5% (한도 80만원)"
        if base_amount < 900_000_000:
            return 0.4, "주택 매매 2억~9억 미만: 상한 0.4%"
        if base_amount < 1_200_000_000:
            return 0.5, "주택 매매 9억~12억 미만: 상한 0.5%"
        if base_amount < 1_500_000_000:
            return 0.6, "주택 매매 12억~15억 미만: 상한 0.6%"
        return 0.7, "주택 매매 15억 이상: 상한 0.7%"
    # 주택 임대차
    if base_amount < 50_000_000:
        return 0.5, "주택 임대차 5천만원 미만: 상한 0.5% (한도 20만원)"
    if base_amount < 100_000_000:
        return 0.4, "주택 임대차 5천만~1억 미만: 상한 0.4% (한도 30만원)"
    if base_amount < 600_000_000:
        return 0.3, "주택 임대차 1억~6억 미만: 상한 0.3%"
    if base_amount < 1_200_000_000:
        return 0.4, "주택 임대차 6억~12억 미만: 상한 0.4%"
    if base_amount < 1_500_000_000:
        return 0.5, "주택 임대차 12억~15억 미만: 상한 0.5%"
    return 0.6, "주택 임대차 15억 이상: 상한 0.6%"


def calculate_brokerage_fee(
    disc_type: str,
    deal_mode: str,
    deposit_or_price: int,
    monthly_rent: int,
    rate_pct: float,
    actual_expenses: int = 0,
    manual_fee: int = 0,
) -> dict[str, Any]:
    """공인중개사법 시행규칙 작성방법 기준에 따라 거래예정금액, 중개보수, 산출내역을 계산한다."""
    price = max(0, int(deposit_or_price or 0))
    rent = max(0, int(monthly_rent or 0))
    expenses = max(0, int(actual_expenses or 0))

    # 법정 거래금액 산정 (임대차: 보증금 + 월세×100, 단 5천만원 미만 시 보증금 + 월세×70)
    if deal_mode == "lease":
        conv_100 = price + rent * 100
        if rent > 0 and conv_100 < 50_000_000:
            calc_base = price + rent * 70
            base_formula = f"({price:,}원 + {rent:,}원×70) = {calc_base:,}원"
        elif rent > 0:
            calc_base = conv_100
            base_formula = f"({price:,}원 + {rent:,}원×100) = {calc_base:,}원"
        else:
            calc_base = price
            base_formula = f"{calc_base:,}원"
    else:
        calc_base = price
        base_formula = f"{calc_base:,}원"

    cap_rate, cap_desc = get_statutory_fee_cap_info(disc_type, deal_mode, calc_base)
    effective_rate = max(0.0, float(rate_pct or 0.0))

    if manual_fee > 0:
        fee_amount = int(manual_fee)
        formula = f"협의 정액 {fee_amount:,}원 (기준금액 {base_formula}, 부가세 별도)"
    elif calc_base > 0 and effective_rate > 0:
        fee_amount = int(round(calc_base * (effective_rate / 100.0)))
        formula = f"{base_formula} × {effective_rate:g}% = {fee_amount:,}원 (부가세 별도)"
    else:
        fee_amount = 0
        formula = ""

    total = fee_amount + expenses
    return {
        "calc_base": calc_base,
        "cap_rate": cap_rate,
        "cap_desc": cap_desc,
        "fee_amount": fee_amount,
        "actual_expenses": expenses,
        "total_amount": total,
        "formula": formula,
    }


def get_empty_disclosure_data(disc_type: str = "residential", contract_type: str = "apartment_sale") -> dict[str, Any]:
    """모든 항목이 비어 있는 확인·설명서 초기 딕셔너리를 반환한다 (빈 양식 및 초기화용)."""
    sub = get_default_subtypes(contract_type)
    return {
        "disclosure_type_override": "auto",
        "include_guide_pages": False,
        "housing_type": sub["housing_type"],
        "nonres_uses": list(sub["nonres_uses"]),
        "deal_mode_override": "auto",
        # 확인·설명 자료
        "evidence_docs": [],
        "evidence_other_checked": False,
        "evidence_other": "",
        "material_request_note": "",
        # ① 대상물건의 표시 (계약서 연동 외 추가 항목)
        "actual_land_status": "",
        "completion_year": "",
        "actual_building_use": "",
        "direction": "",
        "direction_basis": "",
        "seismic_design": "",
        "seismic_capacity": "",
        "violation_status": "",  # "적법" | "위반" | ""
        "violation_detail": "",
        # ② 권리관계
        "land_ownership_note": "",
        "land_other_rights_note": "",
        "building_ownership_note": "",
        "building_other_rights_note": "",
        "trust_status": "",  # "해당 없음" | "확인" | ""
        "trust_explained": False,
        "joint_mortgage_status": "",  # "해당 없음" | "확인" | ""
        "joint_mortgage_explained": False,
        "renewal_right_status": "",  # "서류 확인(첨부)" | "서류 미확인" | "해당 없음" | ""
        # 비주거용/주거용 민간임대 등록여부
        "private_rental_status": "",  # "미등록" | "등록" | ""
        "private_rental_types": [],
        "private_rental_other": "",
        "private_rental_guarantee_explained": False,
        "private_rental_period": "",
        "private_rental_start_date": "",
        # ③ 토지이용계획·공법상 규제
        "land_use_district": "",
        "land_use_zone": "",
        "building_coverage_limit": "",
        "floor_area_ratio_limit": "",
        "city_plan_facility": "",
        "land_trade_permit_zone": False,
        "speculative_zones": [],
        "district_unit_plan": "",
        "other_use_restrictions": "",
        # ④ 주거용 임대차 확인사항 (2026.8.11. 개정)
        "fixed_date_info": [],
        "tax_arrears_info": [],
        "resident_record_status": "",  # "확인(확인서류 첨부)" | "미확인(열람·교부 신청방법 설명)" | "해당 없음"
        "small_tenant_limit": "",
        "priority_repay_amount": "",
        # 입지조건 (④/⑤)
        "road_width_1": "",
        "road_width_2": "",
        "road_paved": "",  # "포장" | "비포장" | ""
        "road_access": "",  # "용이함" | "불편함" | ""
        "bus_stop": "",
        "bus_mode": "",  # "도보" | "차량" | ""
        "bus_min": "",
        "subway_station": "",
        "subway_mode": "",
        "subway_min": "",
        "parking_type": "",  # "없음" | "전용주차시설" | "공동주차시설" | "그 밖의 주차시설" | ""
        "parking_other": "",
        "elem_school": "",
        "elem_mode": "",
        "elem_min": "",
        "mid_school": "",
        "mid_mode": "",
        "mid_min": "",
        "high_school": "",
        "high_mode": "",
        "high_min": "",
        # 관리에 관한 사항 (⑤/⑥)
        "security_office": "",  # "있음" | "없음" | ""
        "mgmt_entity": "",  # "위탁관리" | "자체관리" | "그 밖의 유형" | ""
        "mgmt_fee_total": "",
        "mgmt_fee_common": "",
        "mgmt_fee_included": [],
        "mgmt_fee_included_other": "",
        "mgmt_fee_verifiable": [],
        "mgmt_fee_verifiable_other": "",
        "mgmt_fee_method": "",  # "임대인이 직접 부과" | "관리규약에 따라 부과" | "그 밖의 부과 방식" | ""
        "mgmt_fee_method_other": "",
        # 비선호시설 (⑤/⑦)
        "undesirable_status": "",  # "없음" | "있음" | ""
        "undesirable_detail": "",
        # 거래예정금액·공시가격·조세 (⑥/⑦/⑧/⑨)
        "official_land_price": "",
        "official_building_price": "",
        "acq_tax_rate": "",
        "rural_tax_rate": "",
        "edu_tax_rate": "",
        # Ⅱ. 세부 확인사항 (⑧/⑩ 실제 권리관계, ⑨/⑪ 시설물, ⑩/⑫ 벽면·바닥·도배, ⑬ 환경, ⑭ 현장안내)
        "unrecorded_rights_note": "",
        "water_damage": "",  # "없음" | "있음" | ""
        "water_damage_loc": "",
        "water_pressure": "",  # "정상" | "부족함" | ""
        "water_pressure_loc": "",
        "electric_status": "",  # "정상" | "교체 필요" | ""
        "electric_detail": "",
        "gas_type": "",  # "도시가스" | "그 밖의 방식" | ""
        "gas_other": "",
        "fire_hydrant": "",  # 비주거용 소화전: "없음" | "있음"
        "fire_hydrant_loc": "",
        "fire_alarm": "",  # 비주거용 비상벨: "없음" | "있음"
        "fire_alarm_loc": "",
        "smoke_detector": "",  # 주거용 단독경보형 감지기: "없음" | "있음"
        "smoke_detector_qty": "",
        "heating_supply": "",  # "중앙공급" | "개별공급" | "지역난방"
        "heating_operation": "",  # "정상" | "수선 필요"
        "heating_repair_note": "",
        "heating_years": "",
        "heating_years_unknown": False,
        "heating_fuel": "",  # "도시가스" | "기름" | "프로판가스" | "연탄" | "그 밖의 종류"
        "heating_fuel_other": "",
        "elevator_status": "",  # "있음" | "없음"
        "elevator_cond": "",  # "양호" | "불량"
        "drainage_status": "",  # "정상" | "수선 필요"
        "drainage_note": "",
        "other_facilities_note": "",
        "wall_crack": "",  # "없음" | "있음"
        "wall_crack_loc": "",
        "wall_leak": "",  # "없음" | "있음"
        "wall_leak_loc": "",
        "floor_status": "",  # "깨끗함" | "보통임" | "수리 필요"
        "floor_loc": "",
        "wallpaper_status": "",  # "깨끗함" | "보통임" | "도배 필요"
        "sunlight_status": "",  # "풍부함" | "보통임" | "불충분"
        "sunlight_reason": "",
        "noise_status": "",  # "아주 작음" | "보통임" | "심한 편임"
        "vibration_status": "",  # "아주 작음" | "보통임" | "심한 편임"
        "showing_guide": "",  # "개업공인중개사" | "소속공인중개사" | "중개보조원" | "해당 없음"
        "assistant_notified": "",  # "예" | "아니오" | ""
        # Ⅲ. 중개보수 (⑨/⑪/⑮)
        "fee_rate_pct": 0.4 if disc_type == "residential" else 0.9,
        "fee_manual_amount": 0,
        "actual_expenses": 0,
        "actual_expenses_note": "",
        "fee_payment_timing": "",
    }


def get_normal_preset_disclosure_data(
    disc_type: str,
    contract_type: str,
    current: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """실무에서 가장 많이 쓰는 '정상·양호·적법·없음' 기본 프리셋을 한 번에 채운다 (기존 입력 텍스트는 보존)."""
    base = get_empty_disclosure_data(disc_type, contract_type)
    if current:
        base.update(current)

    deal_mode = get_deal_mode(contract_type)
    sub = get_default_subtypes(contract_type)
    taxes = get_default_tax_rates(contract_type, deal_mode)

    if not base.get("housing_type") and sub["housing_type"]:
        base["housing_type"] = sub["housing_type"]
    if not base.get("nonres_uses") and sub["nonres_uses"]:
        base["nonres_uses"] = list(sub["nonres_uses"])

    if disc_type == "land":
        base["evidence_docs"] = ["등기사항증명서", "토지대장", "지적도", "토지이용계획확인서"]
    elif disc_type == "residential":
        docs = ["등기사항증명서", "토지대장", "건축물대장", "토지이용계획확인서"]
        if deal_mode == "lease":
            docs.extend(["확정일자 부여현황", "전입세대확인서", "국세납세증명서", "지방세납세증명서"])
        base["evidence_docs"] = docs
    else:
        base["evidence_docs"] = ["등기사항증명서", "토지대장", "건축물대장", "토지이용계획확인서"]

    if not base.get("material_request_note"):
        base["material_request_note"] = "매도(임대)의뢰인에게 물건 상태 및 권리관계 자료를 요구하여 확인함"

    base["violation_status"] = base.get("violation_status") or "적법"
    base["trust_status"] = base.get("trust_status") or "해당 없음"
    base["joint_mortgage_status"] = base.get("joint_mortgage_status") or "해당 없음"
    base["renewal_right_status"] = base.get("renewal_right_status") or "해당 없음"
    base["private_rental_status"] = base.get("private_rental_status") or "미등록"

    if disc_type == "residential" and deal_mode == "lease":
        base["fixed_date_info"] = base.get("fixed_date_info") or ["임대인 자료 제출", "임차인 권리 설명"]
        base["tax_arrears_info"] = base.get("tax_arrears_info") or ["임대인 자료 제출", "임차인 권리 설명"]
        base["resident_record_status"] = base.get("resident_record_status") or "확인(확인서류 첨부)"

    base["road_paved"] = base.get("road_paved") or "포장"
    base["road_access"] = base.get("road_access") or "용이함"
    base["parking_type"] = base.get("parking_type") or ("공동주차시설" if contract_type == "apartment_sale" else "전용주차시설")
    base["security_office"] = base.get("security_office") or ("있음" if contract_type == "apartment_sale" else "없음")
    base["mgmt_entity"] = base.get("mgmt_entity") or ("위탁관리" if contract_type == "apartment_sale" else "자체관리")
    base["undesirable_status"] = base.get("undesirable_status") or "없음"

    if not base.get("acq_tax_rate") and taxes["acq_tax_rate"]:
        base["acq_tax_rate"] = taxes["acq_tax_rate"]
        base["rural_tax_rate"] = taxes["rural_tax_rate"]
        base["edu_tax_rate"] = taxes["edu_tax_rate"]

    base["water_damage"] = base.get("water_damage") or "없음"
    base["water_pressure"] = base.get("water_pressure") or "정상"
    base["electric_status"] = base.get("electric_status") or "정상"
    base["gas_type"] = base.get("gas_type") or "도시가스"
    base["fire_hydrant"] = base.get("fire_hydrant") or "있음"
    base["fire_alarm"] = base.get("fire_alarm") or "있음"
    base["smoke_detector"] = base.get("smoke_detector") or ("해당 없음" if contract_type == "apartment_sale" else "있음")
    base["heating_supply"] = base.get("heating_supply") or "개별공급"
    base["heating_operation"] = base.get("heating_operation") or "정상"
    base["heating_fuel"] = base.get("heating_fuel") or "도시가스"
    base["elevator_status"] = base.get("elevator_status") or ("있음" if contract_type in {"apartment_sale", "nursing_home_transfer"} else "없음")
    if base["elevator_status"] == "있음":
        base["elevator_cond"] = base.get("elevator_cond") or "양호"
    base["drainage_status"] = base.get("drainage_status") or "정상"
    base["wall_crack"] = base.get("wall_crack") or "없음"
    base["wall_leak"] = base.get("wall_leak") or "없음"
    base["floor_status"] = base.get("floor_status") or "보통임"
    base["wallpaper_status"] = base.get("wallpaper_status") or "보통임"
    base["sunlight_status"] = base.get("sunlight_status") or "보통임"
    base["noise_status"] = base.get("noise_status") or "보통임"
    base["vibration_status"] = base.get("vibration_status") or "보통임"
    base["showing_guide"] = base.get("showing_guide") or "개업공인중개사"

    if not base.get("fee_payment_timing"):
        base["fee_payment_timing"] = "잔금 지급일"
    if not base.get("fee_rate_pct"):
        base["fee_rate_pct"] = 0.4 if disc_type == "residential" else 0.9

    return base


def validate_disclosure_compliance(
    disc_type: str,
    deal_mode: str,
    disc_data: dict[str, Any],
    blank_mode: bool = False,
) -> list[str]:
    """2026.8.11. 개정 공인중개사법 시행규칙 기준 필수 확인·설명 누락 경고 목록을 반환한다."""
    if blank_mode:
        return []
    warnings: list[str] = []
    if not disc_data.get("evidence_docs"):
        warnings.append("확인·설명 근거자료(등기사항증명서·건축물대장 등)가 하나도 체크되지 않았습니다.")
    if disc_type == "residential":
        if not disc_data.get("showing_guide"):
            warnings.append("[주거용 필수] ⑭ 현장안내자(개업공인중개사/소속공인중개사/중개보조원) 체크가 비어 있습니다.")
        elif disc_data.get("showing_guide") == "중개보조원" and not disc_data.get("assistant_notified"):
            warnings.append("[주거용 필수] 중개보조원 현장안내 시 '신분고지 여부(예/아니오)'를 반드시 체크해야 합니다.")
        if deal_mode == "lease":
            if not disc_data.get("fixed_date_info") or not disc_data.get("tax_arrears_info"):
                warnings.append("[2026 개정 임대차 필수] ④ 임대차 확인사항(확정일자 부여현황·국세/지방세 체납정보) 체크 후 별도 서명란 날인이 필요합니다.")
            if not disc_data.get("small_tenant_limit") or not disc_data.get("priority_repay_amount"):
                warnings.append("[임대차 필수] ④ 최우선변제금(소액임차인 범위·최우선변제금액)을 입력해 주세요.")
        if not disc_data.get("trust_status") or not disc_data.get("joint_mortgage_status"):
            warnings.append("[주거용 필수] ② 신탁등기 여부 및 공동담보 여부를 체크해 주세요.")
    if disc_type in {"residential", "non_residential"} and not disc_data.get("violation_status"):
        warnings.append("① 건축물대장상 위반건축물 여부(위반/적법)를 체크해 주세요.")
    return warnings


def _chk(cond: bool, blank_mode: bool = False) -> str:
    """법정 서식 체크박스 기호: 선택 시 [√], 미선택·빈 양식 모드 시 [  ]."""
    if blank_mode:
        return "[  ]"
    return "[√]" if cond else "[  ]"


def _fmt_money_cell(val: int | str, blank_mode: bool = False) -> str:
    if blank_mode:
        return ""
    if isinstance(val, int):
        return f"{val:,}원" if val > 0 else ""
    s = str(val or "").strip()
    if not s:
        return ""
    digits = re.sub(r"[^\d]", "", s)
    if digits and digits == s.replace(",", ""):
        num = int(digits)
        return f"{num:,}원" if num > 0 else ""
    return s


def _fmt_date_parts(c_date: Any, blank_mode: bool = False) -> tuple[str, str, str]:
    if blank_mode or not c_date:
        return "20    ", "    ", "    "
    if isinstance(c_date, (date, datetime)):
        return str(c_date.year), f"{c_date.month:02d}", f"{c_date.day:02d}"
    s = str(c_date).strip()
    m = re.match(r"^(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", s)
    if m:
        return m.group(1), f"{int(m.group(2)):02d}", f"{int(m.group(3)):02d}"
    return "20    ", "    ", "    "


def build_disclosure_context(
    contract_type: str,
    form_data: dict[str, Any],
    disc_data: dict[str, Any],
    blank_mode: bool = False,
    include_guide: bool = False,
    color_mode: str = "color",
) -> dict[str, Any]:
    """계약서 form_data와 확인·설명서 disc_data를 결합해 법정 HTML/PDF 템플릿 렌더링 컨텍스트를 생성한다."""
    override_type = str(disc_data.get("disclosure_type_override") or "auto")
    disc_type = (
        override_type
        if override_type in DISCLOSURE_TYPE_META
        else get_default_disclosure_type(contract_type)
    )
    meta = DISCLOSURE_TYPE_META[disc_type]

    override_deal = str(disc_data.get("deal_mode_override") or "auto")
    deal_mode = override_deal if override_deal in ("sale", "lease") else get_deal_mode(contract_type)

    sub_defaults = get_default_subtypes(contract_type)
    d = get_empty_disclosure_data(disc_type, contract_type)
    if isinstance(disc_data, dict):
        d.update(disc_data)

    # 주택 유형·비주거 용도가 비어 있으면 현재 선택된 계약 유형 기준으로 자동 보완
    effective_housing_type = str(d.get("housing_type") or "").strip() or sub_defaults["housing_type"]
    effective_nonres_uses = list(d.get("nonres_uses") or []) or list(sub_defaults["nonres_uses"])

    # 1) 계약서에서 실시간 자동 연동되는 핵심 값들 (빈 양식 모드에서도 사용자가 입력한 값은 항상 반영)
    def _f(key: str) -> str:
        return str(form_data.get(key, "") or "").strip()

    def _join_phones(p_a: str, p_b: str) -> str:
        fa = format_korean_phone(p_a) if p_a else ""
        fb = format_korean_phone(p_b) if p_b else ""
        if fa and fb and fa != fb:
            return f"{fa} / {fb}"
        return fa or fb

    deposit_num = int(form_data.get("deposit", 0) or 0)
    monthly_rent_num = int(form_data.get("monthly_rent", 0) or 0)
    management_fee_num = int(form_data.get("management_fee", 0) or 0)
    max_bond_raw = _f("max_bond_amount")

    # 등기부 권리관계 자동 보완 (사용자가 직접 입력한 메모가 우선)
    lessor_name = _f("lessor_name")
    default_owner_txt = f"소유자: {lessor_name}" if lessor_name else ""
    default_other_rights = ""
    if max_bond_raw:
        digits_mb = re.sub(r"[^\d]", "", max_bond_raw)
        if digits_mb:
            default_other_rights = f"근저당권 채권최고액 금 {int(digits_mb):,}원"
        else:
            default_other_rights = max_bond_raw

    land_ownership = d["land_ownership_note"] or default_owner_txt
    building_ownership = d["building_ownership_note"] or default_owner_txt
    land_other_rights = d["land_other_rights_note"] or (default_other_rights if disc_type == "land" else "")
    building_other_rights = d["building_other_rights_note"] or default_other_rights

    # 거래예정금액 표시 (매매대금 / 보증금·월차임·관리비 실시간 연동)
    if deal_mode == "lease":
        lease_parts: list[str] = []
        if deposit_num > 0:
            lease_parts.append(f"보증금 {deposit_num:,}원")
        if monthly_rent_num > 0:
            lease_parts.append(f"월세 {monthly_rent_num:,}원")
        if management_fee_num > 0:
            lease_parts.append(f"관리비 {management_fee_num:,}원")
        expected_amount_str = " / ".join(lease_parts)
    else:
        expected_amount_str = f"금 {deposit_num:,}원 ({number_to_korean(deposit_num)})" if deposit_num > 0 else ""

    # 중개보수 자동 산출 (금액 입력 시 즉시 산출)
    default_rate = 0.4 if disc_type == "residential" else 0.9
    raw_rate = d.get("fee_rate_pct")
    eff_rate = float(raw_rate) if raw_rate is not None and str(raw_rate).strip() != "" else default_rate
    fee_info = calculate_brokerage_fee(
        disc_type=disc_type,
        deal_mode=deal_mode,
        deposit_or_price=deposit_num,
        monthly_rent=monthly_rent_num,
        rate_pct=eff_rate,
        actual_expenses=int(d.get("actual_expenses") or 0),
        manual_fee=int(d.get("fee_manual_amount") or 0),
    )

    # 날짜 분리 (빈 양식 모드일 때만 수기용 빈 날짜 유지)
    sign_y, sign_m, sign_d = _fmt_date_parts(form_data.get("contract_date"), blank_mode=blank_mode)

    # 체크박스 헬퍼 맵
    ev_docs = set(d.get("evidence_docs") or [])
    ev_other_text = str(d.get("evidence_other") or "").strip()
    if isinstance(disc_data, dict) and "evidence_other_checked" in disc_data:
        ev_other_checked = bool(disc_data.get("evidence_other_checked"))
    else:
        ev_other_checked = bool(ev_other_text)
    spec_zones = set(d.get("speculative_zones") or [])
    nonres_uses = set(effective_nonres_uses)
    pr_types = set(d.get("private_rental_types") or [])
    fixed_info = set(d.get("fixed_date_info") or [])
    tax_info = set(d.get("tax_arrears_info") or [])
    mgmt_inc = set(d.get("mgmt_fee_included") or [])
    mgmt_ver = set(d.get("mgmt_fee_verifiable") or [])

    # ① 소재지(도로명/지번 + 동·호수/임대할 부분) 및 건축물 면적(전용 + 공급/연면적) 실시간 연동
    addr_base = _f("address")
    lease_part = _f("lease_part")
    if addr_base and lease_part and lease_part not in addr_base:
        full_address = f"{addr_base} ({lease_part})"
    else:
        full_address = addr_base or lease_part

    lease_area_s = _f("lease_area")
    bldg_area_s = _f("building_area")
    if lease_area_s and bldg_area_s and lease_area_s != bldg_area_s:
        bldg_area_lbl = (
            "공급"
            if contract_type in {"officetel_sale", "officetel_jeonse", "officetel_wolse"}
            else "공급/연면적"
        )
        net_area = f"{lease_area_s} ({bldg_area_lbl} {bldg_area_s})"
    else:
        net_area = lease_area_s or bldg_area_s
    land_area = _f("land_area")
    land_share = _f("land_share_ratio")

    # 생년월일/사업자번호 자동 추출 및 공동명의 ON/OFF 판정
    p1_rrn_fmt = format_korean_id_number(_f("lessor_rrn"))
    p1_2_rrn_fmt = format_korean_id_number(_f("lessor2_rrn"))
    p2_rrn_fmt = format_korean_id_number(_f("lessee_rrn"))
    p2_2_rrn_fmt = format_korean_id_number(_f("lessee2_rrn"))

    p1_birth = extract_birth_from_rrn(p1_rrn_fmt)
    p1_2_birth = extract_birth_from_rrn(p1_2_rrn_fmt)
    p2_birth = extract_birth_from_rrn(p2_rrn_fmt)
    p2_2_birth = extract_birth_from_rrn(p2_2_rrn_fmt)

    has_co_lessor = (
        bool(form_data.get("use_co_lessor"))
        if "use_co_lessor" in form_data
        else bool(_f("lessor2_name") or _f("lessor2_address") or _f("lessor2_rrn") or _f("lessor2_phone1") or _f("lessor2_phone2"))
    )
    has_co_lessee = (
        bool(form_data.get("use_co_lessee"))
        if "use_co_lessee" in form_data
        else bool(_f("lessee2_name") or _f("lessee2_address") or _f("lessee2_rrn") or _f("lessee2_phone1") or _f("lessee2_phone2"))
    )
    has_co_broker = (
        bool(form_data.get("use_co_broker"))
        if "use_co_broker" in form_data
        else bool(
            _f("broker2_office")
            or _f("broker2_address")
            or _f("broker2_rep")
            or _f("broker2_reg_no")
            or _f("broker2_phone")
            or _f("broker2_associate")
        )
    )
    co_party_count = int(has_co_lessor) + int(has_co_lessee)

    # 공시가격 포맷
    official_land_str = _fmt_money_cell(d.get("official_land_price", ""), blank_mode=False)
    official_bldg_str = _fmt_money_cell(d.get("official_building_price", ""), blank_mode=False)

    # 관리비 포맷 (확인·설명서 직접 입력 우선, 미입력 시 계약서 ② 월 관리비 자동 연동)
    mgmt_total_raw = d.get("mgmt_fee_total", "")
    if not str(mgmt_total_raw or "").strip() and management_fee_num > 0:
        mgmt_total_raw = management_fee_num
    mgmt_total_str = _fmt_money_cell(mgmt_total_raw, blank_mode=False)
    mgmt_common_str = _fmt_money_cell(d.get("mgmt_fee_common", ""), blank_mode=False)
    mgmt_included_other = str(d.get("mgmt_fee_included_other", "") or "").strip() or _f("management_fee_note")

    # 전체 컨텍스트 조립 (실제 선택·입력된 값은 빈 양식 모드 여부와 무관하게 즉시 반영)
    ctx: dict[str, Any] = {
        "contract_type": contract_type,
        "disc_type": disc_type,
        "disc_meta": meta,
        "deal_mode": deal_mode,
        "blank_mode": blank_mode,
        "include_guide": bool(include_guide),
        "color_mode": "bw" if color_mode == "bw" else "color",
        "total_pages": meta["body_pages"] + (meta["guide_pages"] if include_guide else 0),
        "body_pages": meta["body_pages"],
        # 상단 유형/거래형태 체크박스 (항상 현재 선택된 부동산·거래 유형 자동 체크)
        "chk_deal_sale": _chk(deal_mode == "sale", False),
        "chk_deal_lease": _chk(deal_mode == "lease", False),
        "chk_house_single": _chk(effective_housing_type == "단독주택", False),
        "chk_house_multi": _chk(effective_housing_type == "공동주택", False),
        "chk_house_officetel": _chk(effective_housing_type == "주거용 오피스텔", False),
        "chk_nonres_office": _chk("업무용" in nonres_uses, False),
        "chk_nonres_comm": _chk("상업용" in nonres_uses, False),
        "chk_nonres_ind": _chk("공업용" in nonres_uses, False),
        "chk_nonres_other": _chk("그 밖의 경우" in nonres_uses, False),
        # 확인·설명 근거자료 체크박스
        "chk_ev_reg_cert": _chk("등기권리증" in ev_docs, False),
        "chk_ev_registry": _chk("등기사항증명서" in ev_docs, False),
        "chk_ev_trust": _chk("신탁원부" in ev_docs, False),
        "chk_ev_land": _chk("토지대장" in ev_docs, False),
        "chk_ev_bldg": _chk("건축물대장" in ev_docs, False),
        "chk_ev_cadastral": _chk("지적도" in ev_docs, False),
        "chk_ev_forest": _chk("임야도" in ev_docs, False),
        "chk_ev_useplan": _chk("토지이용계획확인서" in ev_docs, False),
        "chk_ev_fixeddate": _chk("확정일자 부여현황" in ev_docs, False),
        "chk_ev_resident": _chk("전입세대확인서" in ev_docs, False),
        "chk_ev_nat_tax": _chk("국세납세증명서" in ev_docs, False),
        "chk_ev_loc_tax": _chk("지방세납세증명서" in ev_docs, False),
        "chk_ev_other": _chk(ev_other_checked, False),
        "evidence_other": ev_other_text if ev_other_checked else "",
        "material_request_note": d.get("material_request_note", ""),
        # ① 대상물건의 표시
        "address": full_address,
        "lease_part": lease_part,
        "land_area": land_area,
        "land_category": _f("land_category"),
        "actual_land_status": d.get("actual_land_status") or _f("land_status"),
        "net_area": net_area,
        "building_area": bldg_area_s,
        "land_share": land_share,
        "completion_year": d.get("completion_year", ""),
        "building_use": _f("building_use"),
        "actual_building_use": d.get("actual_building_use") or _f("business_type") or _f("facility_name") or _f("building_use"),
        "building_structure": _f("building_structure"),
        "direction": d.get("direction", ""),
        "direction_basis": d.get("direction_basis", ""),
        "seismic_design": d.get("seismic_design", ""),
        "seismic_capacity": d.get("seismic_capacity", ""),
        "chk_viol_bad": _chk(d.get("violation_status") == "위반", False),
        "chk_viol_ok": _chk(d.get("violation_status") == "적법", False),
        "violation_detail": d.get("violation_detail", ""),
        # ② 권리관계
        "land_ownership": land_ownership,
        "land_other_rights": land_other_rights,
        "building_ownership": building_ownership,
        "building_other_rights": building_other_rights,
        "chk_trust_yes": _chk(d.get("trust_status") == "확인", False),
        "chk_trust_exp": _chk(bool(d.get("trust_explained")), False),
        "chk_trust_none": _chk(d.get("trust_status") == "해당 없음", False),
        "chk_jm_yes": _chk(d.get("joint_mortgage_status") == "확인", False),
        "chk_jm_exp": _chk(bool(d.get("joint_mortgage_explained")), False),
        "chk_jm_none": _chk(d.get("joint_mortgage_status") == "해당 없음", False),
        "chk_renew_yes": _chk(d.get("renewal_right_status") == "서류 확인(첨부)", False),
        "chk_renew_no": _chk(d.get("renewal_right_status") == "서류 미확인", False),
        "chk_renew_na": _chk(d.get("renewal_right_status") == "해당 없음", False),
        "chk_pr_long": _chk("장기일반민간임대주택" in pr_types, False),
        "chk_pr_pub": _chk("공공지원민간임대주택" in pr_types, False),
        "chk_pr_other": _chk(bool(d.get("private_rental_other")), False),
        "private_rental_other": d.get("private_rental_other", ""),
        "chk_pr_guar": _chk(bool(d.get("private_rental_guarantee_explained")), False),
        "private_rental_period": d.get("private_rental_period", ""),
        "private_rental_start_date": d.get("private_rental_start_date", ""),
        "chk_pr_none": _chk(d.get("private_rental_status") == "미등록", False),
        # ③ 토지이용계획·공법상 규제
        "land_zoning": _f("land_zoning"),
        "land_use_district": d.get("land_use_district", ""),
        "land_use_zone": d.get("land_use_zone", ""),
        "building_coverage_limit": d.get("building_coverage_limit", ""),
        "floor_area_ratio_limit": d.get("floor_area_ratio_limit", ""),
        "city_plan_facility": d.get("city_plan_facility", ""),
        "chk_permit_zone": _chk(bool(d.get("land_trade_permit_zone")), False),
        "chk_spec_land": _chk("토지투기지역" in spec_zones, False),
        "chk_spec_house": _chk("주택투기지역" in spec_zones, False),
        "chk_spec_over": _chk("투기과열지구" in spec_zones, False),
        "district_unit_plan": d.get("district_unit_plan", ""),
        "other_use_restrictions": d.get("other_use_restrictions", ""),
        # ④ 주거용 임대차 확인사항 (2026.8.11. 개정)
        "chk_fd_sub": _chk("임대인 자료 제출" in fixed_info, False),
        "chk_fd_agree": _chk("열람 동의" in fixed_info, False),
        "chk_fd_exp": _chk("임차인 권리 설명" in fixed_info, False),
        "chk_tx_sub": _chk("임대인 자료 제출" in tax_info, False),
        "chk_tx_agree": _chk("열람 동의" in tax_info, False),
        "chk_tx_exp": _chk("임차인 권리 설명" in tax_info, False),
        "chk_res_yes": _chk(d.get("resident_record_status") == "확인(확인서류 첨부)", False),
        "chk_res_no": _chk(d.get("resident_record_status") == "미확인(열람·교부 신청방법 설명)", False),
        "chk_res_na": _chk(d.get("resident_record_status") == "해당 없음", False),
        "small_tenant_limit": d.get("small_tenant_limit", ""),
        "priority_repay_amount": d.get("priority_repay_amount", ""),
        # 입지조건
        "road_width_1": d.get("road_width_1", ""),
        "road_width_2": d.get("road_width_2", ""),
        "chk_road_paved": _chk(d.get("road_paved") == "포장", False),
        "chk_road_unpaved": _chk(d.get("road_paved") == "비포장", False),
        "chk_access_easy": _chk(d.get("road_access") == "용이함", False),
        "chk_access_hard": _chk(d.get("road_access") == "불편함", False),
        "bus_stop": d.get("bus_stop", ""),
        "chk_bus_walk": _chk(d.get("bus_mode") == "도보", False),
        "chk_bus_car": _chk(d.get("bus_mode") == "차량", False),
        "bus_min": d.get("bus_min", ""),
        "subway_station": d.get("subway_station", ""),
        "chk_sub_walk": _chk(d.get("subway_mode") == "도보", False),
        "chk_sub_car": _chk(d.get("subway_mode") == "차량", False),
        "subway_min": d.get("subway_min", ""),
        "chk_park_none": _chk(d.get("parking_type") == "없음", False),
        "chk_park_priv": _chk(d.get("parking_type") == "전용주차시설", False),
        "chk_park_pub": _chk(d.get("parking_type") == "공동주차시설", False),
        "chk_park_other": _chk(d.get("parking_type") == "그 밖의 주차시설", False),
        "parking_other": d.get("parking_other", ""),
        "elem_school": d.get("elem_school", ""),
        "chk_elem_walk": _chk(d.get("elem_mode") == "도보", False),
        "chk_elem_car": _chk(d.get("elem_mode") == "차량", False),
        "elem_min": d.get("elem_min", ""),
        "mid_school": d.get("mid_school", ""),
        "chk_mid_walk": _chk(d.get("mid_mode") == "도보", False),
        "chk_mid_car": _chk(d.get("mid_mode") == "차량", False),
        "mid_min": d.get("mid_min", ""),
        "high_school": d.get("high_school", ""),
        "chk_high_walk": _chk(d.get("high_mode") == "도보", False),
        "chk_high_car": _chk(d.get("high_mode") == "차량", False),
        "high_min": d.get("high_min", ""),
        # 관리
        "chk_sec_yes": _chk(d.get("security_office") == "있음", False),
        "chk_sec_no": _chk(d.get("security_office") == "없음", False),
        "chk_mgmt_out": _chk(d.get("mgmt_entity") == "위탁관리", False),
        "chk_mgmt_self": _chk(d.get("mgmt_entity") == "자체관리", False),
        "chk_mgmt_other": _chk(d.get("mgmt_entity") == "그 밖의 유형", False),
        "mgmt_fee_total": mgmt_total_str,
        "mgmt_fee_common": mgmt_common_str,
        "chk_mi_elec": _chk("전기료" in mgmt_inc, False),
        "chk_mi_water": _chk("수도료" in mgmt_inc, False),
        "chk_mi_gas": _chk("가스사용료" in mgmt_inc, False),
        "chk_mi_heat": _chk("난방비" in mgmt_inc, False),
        "chk_mi_net": _chk("인터넷 사용료" in mgmt_inc, False),
        "chk_mi_tv": _chk("TV 수신료" in mgmt_inc, False),
        "chk_mi_other": _chk(bool(mgmt_included_other), False),
        "mgmt_fee_included_other": mgmt_included_other,
        "chk_mv_elec": _chk("전기료" in mgmt_ver, False),
        "chk_mv_water": _chk("수도료" in mgmt_ver, False),
        "chk_mv_gas": _chk("가스사용료" in mgmt_ver, False),
        "chk_mv_heat": _chk("난방비" in mgmt_ver, False),
        "chk_mv_net": _chk("인터넷 사용료" in mgmt_ver, False),
        "chk_mv_tv": _chk("TV 수신료" in mgmt_ver, False),
        "chk_mv_other": _chk(bool(d.get("mgmt_fee_verifiable_other")), False),
        "mgmt_fee_verifiable_other": d.get("mgmt_fee_verifiable_other", ""),
        "chk_mm_lessor": _chk(d.get("mgmt_fee_method") == "임대인이 직접 부과", False),
        "chk_mm_rule": _chk(d.get("mgmt_fee_method") == "관리규약에 따라 부과", False),
        "chk_mm_other": _chk(d.get("mgmt_fee_method") == "그 밖의 부과 방식", False),
        "mgmt_fee_method_other": d.get("mgmt_fee_method_other", ""),
        # 비선호시설
        "chk_undes_no": _chk(d.get("undesirable_status") == "없음", False),
        "chk_undes_yes": _chk(d.get("undesirable_status") == "있음", False),
        "undesirable_detail": d.get("undesirable_detail", ""),
        # 거래예정금액·공시가격·세율
        "expected_amount_str": expected_amount_str,
        "official_land_price": official_land_str,
        "official_building_price": official_bldg_str,
        "acq_tax_rate": "" if deal_mode == "lease" else d.get("acq_tax_rate", ""),
        "rural_tax_rate": "" if deal_mode == "lease" else d.get("rural_tax_rate", ""),
        "edu_tax_rate": "" if deal_mode == "lease" else d.get("edu_tax_rate", ""),
        # Ⅱ. 세부 확인사항
        "unrecorded_rights_note": d.get("unrecorded_rights_note", ""),
        "chk_wd_no": _chk(d.get("water_damage") == "없음", False),
        "chk_wd_yes": _chk(d.get("water_damage") == "있음", False),
        "water_damage_loc": d.get("water_damage_loc", ""),
        "chk_wp_ok": _chk(d.get("water_pressure") == "정상", False),
        "chk_wp_low": _chk(d.get("water_pressure") == "부족함", False),
        "water_pressure_loc": d.get("water_pressure_loc", ""),
        "chk_el_ok": _chk(d.get("electric_status") == "정상", False),
        "chk_el_rep": _chk(d.get("electric_status") == "교체 필요", False),
        "electric_detail": d.get("electric_detail", ""),
        "chk_gas_city": _chk(d.get("gas_type") == "도시가스", False),
        "chk_gas_other": _chk(d.get("gas_type") == "그 밖의 방식", False),
        "gas_other": d.get("gas_other", ""),
        "chk_fh_no": _chk(d.get("fire_hydrant") == "없음", False),
        "chk_fh_yes": _chk(d.get("fire_hydrant") == "있음", False),
        "fire_hydrant_loc": d.get("fire_hydrant_loc", ""),
        "chk_fa_no": _chk(d.get("fire_alarm") == "없음", False),
        "chk_fa_yes": _chk(d.get("fire_alarm") == "있음", False),
        "fire_alarm_loc": d.get("fire_alarm_loc", ""),
        "chk_sd_no": _chk(d.get("smoke_detector") == "없음", False),
        "chk_sd_yes": _chk(d.get("smoke_detector") == "있음", False),
        "smoke_detector_qty": d.get("smoke_detector_qty", ""),
        "chk_hs_cent": _chk(d.get("heating_supply") == "중앙공급", False),
        "chk_hs_ind": _chk(d.get("heating_supply") == "개별공급", False),
        "chk_hs_dist": _chk(d.get("heating_supply") == "지역난방", False),
        "chk_ho_ok": _chk(d.get("heating_operation") == "정상", False),
        "chk_ho_rep": _chk(d.get("heating_operation") == "수선 필요", False),
        "heating_repair_note": d.get("heating_repair_note", ""),
        "heating_years": d.get("heating_years", ""),
        "chk_hy_unk": _chk(bool(d.get("heating_years_unknown")), False),
        "chk_hf_gas": _chk(d.get("heating_fuel") == "도시가스", False),
        "chk_hf_oil": _chk(d.get("heating_fuel") == "기름", False),
        "chk_hf_lpg": _chk(d.get("heating_fuel") == "프로판가스", False),
        "chk_hf_coal": _chk(d.get("heating_fuel") == "연탄", False),
        "chk_hf_other": _chk(d.get("heating_fuel") == "그 밖의 종류", False),
        "heating_fuel_other": d.get("heating_fuel_other", ""),
        "chk_ev_yes": _chk(d.get("elevator_status") == "있음", False),
        "chk_ev_good": _chk(d.get("elevator_status") == "있음" and d.get("elevator_cond") == "양호", False),
        "chk_ev_bad": _chk(d.get("elevator_status") == "있음" and d.get("elevator_cond") == "불량", False),
        "chk_ev_no": _chk(d.get("elevator_status") == "없음", False),
        "chk_dr_ok": _chk(d.get("drainage_status") == "정상", False),
        "chk_dr_rep": _chk(d.get("drainage_status") == "수선 필요", False),
        "drainage_note": d.get("drainage_note", ""),
        "other_facilities_note": d.get("other_facilities_note", ""),
        "chk_wc_no": _chk(d.get("wall_crack") == "없음", False),
        "chk_wc_yes": _chk(d.get("wall_crack") == "있음", False),
        "wall_crack_loc": d.get("wall_crack_loc", ""),
        "chk_wl_no": _chk(d.get("wall_leak") == "없음", False),
        "chk_wl_yes": _chk(d.get("wall_leak") == "있음", False),
        "wall_leak_loc": d.get("wall_leak_loc", ""),
        "chk_fl_clean": _chk(d.get("floor_status") == "깨끗함", False),
        "chk_fl_norm": _chk(d.get("floor_status") == "보통임", False),
        "chk_fl_rep": _chk(d.get("floor_status") == "수리 필요", False),
        "floor_loc": d.get("floor_loc", ""),
        "chk_wp_clean": _chk(d.get("wallpaper_status") == "깨끗함", False),
        "chk_wp_norm": _chk(d.get("wallpaper_status") == "보통임", False),
        "chk_wp_need": _chk(d.get("wallpaper_status") == "도배 필요", False),
        "chk_sun_rich": _chk(d.get("sunlight_status") == "풍부함", False),
        "chk_sun_norm": _chk(d.get("sunlight_status") == "보통임", False),
        "chk_sun_poor": _chk(d.get("sunlight_status") == "불충분", False),
        "sunlight_reason": d.get("sunlight_reason", ""),
        "chk_ns_low": _chk(d.get("noise_status") == "아주 작음", False),
        "chk_ns_norm": _chk(d.get("noise_status") == "보통임", False),
        "chk_ns_high": _chk(d.get("noise_status") == "심한 편임", False),
        "chk_vb_low": _chk(d.get("vibration_status") == "아주 작음", False),
        "chk_vb_norm": _chk(d.get("vibration_status") == "보통임", False),
        "chk_vb_high": _chk(d.get("vibration_status") == "심한 편임", False),
        "chk_sg_open": _chk(d.get("showing_guide") == "개업공인중개사", False),
        "chk_sg_assoc": _chk(d.get("showing_guide") == "소속공인중개사", False),
        "chk_sg_assist": _chk(d.get("showing_guide") == "중개보조원", False),
        "chk_sg_na": _chk(d.get("showing_guide") == "해당 없음", False),
        "chk_as_yes": _chk(d.get("showing_guide") == "중개보조원" and d.get("assistant_notified") == "예", False),
        "chk_as_no": _chk(d.get("showing_guide") == "중개보조원" and d.get("assistant_notified") == "아니오", False),
        # Ⅲ. 중개보수 (금액이 입력되면 즉시 산출·반영)
        "fee_amount_str": _fmt_money_cell(fee_info["fee_amount"], False),
        "actual_expenses_str": _fmt_money_cell(fee_info["actual_expenses"], False),
        "fee_total_str": _fmt_money_cell(fee_info["total_amount"], False),
        "fee_formula": fee_info["formula"],
        "actual_expenses_note": d.get("actual_expenses_note", ""),
        "fee_payment_timing": d.get("fee_payment_timing", ""),
        # 하단 서명란 (단독 명의 기본 / 공동명의 ON 시 공동매도인·공동매수인 행 동적 표시)
        "sign_year": sign_y,
        "sign_month": sign_m,
        "sign_day": sign_d,
        "has_co_lessor": has_co_lessor,
        "has_co_lessee": has_co_lessee,
        "co_party_count": co_party_count,
        "p1_address": _f("lessor_address"),
        "p1_name": lessor_name,
        "p1_birth": p1_birth,
        "p1_rrn": p1_rrn_fmt,
        "p1_phone": _join_phones(_f("lessor_phone1"), _f("lessor_phone2")),
        "p1_2_address": _f("lessor2_address") if has_co_lessor else "",
        "p1_2_name": _f("lessor2_name") if has_co_lessor else "",
        "p1_2_birth": p1_2_birth if has_co_lessor else "",
        "p1_2_rrn": p1_2_rrn_fmt if has_co_lessor else "",
        "p1_2_phone": _join_phones(_f("lessor2_phone1"), _f("lessor2_phone2")) if has_co_lessor else "",
        "p2_address": _f("lessee_address"),
        "p2_name": _f("lessee_name"),
        "p2_birth": p2_birth,
        "p2_rrn": p2_rrn_fmt,
        "p2_phone": _join_phones(_f("lessee_phone1"), _f("lessee_phone2")),
        "p2_2_address": _f("lessee2_address") if has_co_lessee else "",
        "p2_2_name": _f("lessee2_name") if has_co_lessee else "",
        "p2_2_birth": p2_2_birth if has_co_lessee else "",
        "p2_2_rrn": p2_2_rrn_fmt if has_co_lessee else "",
        "p2_2_phone": _join_phones(_f("lessee2_phone1"), _f("lessee2_phone2")) if has_co_lessee else "",
        "broker1_reg_no": _f("broker1_reg_no"),
        "broker1_rep": _f("broker1_rep"),
        "broker1_office": _f("broker1_office"),
        "broker1_associate": _f("broker1_associate"),
        "broker1_address": _f("broker1_address"),
        "broker1_phone": format_korean_phone(_f("broker1_phone")),
        "use_co_broker": has_co_broker,
        "has_co_broker": has_co_broker,
        "broker2_reg_no": _f("broker2_reg_no") if has_co_broker else "",
        "broker2_rep": _f("broker2_rep") if has_co_broker else "",
        "broker2_office": _f("broker2_office") if has_co_broker else "",
        "broker2_associate": _f("broker2_associate") if has_co_broker else "",
        "broker2_address": _f("broker2_address") if has_co_broker else "",
        "broker2_phone": format_korean_phone(_f("broker2_phone")) if has_co_broker else "",
    }
    return ctx
