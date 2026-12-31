"""당사자 인적사항 입력 편의 유틸리티.

1. 주민등록번호(13자리 -> 6-7) · 사업자등록번호(10자리 -> 3-2-5) 자동 서식 포맷팅
2. 전화번호(02 서울 / 010·지역번호 / 1588 대표번호) 자동 하이픈 포맷팅
3. 지번·도로명 키워드 -> 공식 도로명주소 검색 및 자동 변환
   - 1순위: 행안부 도로명주소 API (JUSO_API_KEY 설정 시)
   - 2순위: 브이월드 주소 검색 API (VWORLD_API_KEY, 도로명 + 지번 통합 조회)
   - 3순위: 오프라인 법정동코드 PNU + 공공데이터 건축물대장(DATA_GO_KR_API_KEY) newPlatPlc 조회
            (Streamlit Cloud 해외 IP에서 브이월드 연결이 차단될 때도 지번 -> 도로명주소 변환 보장)
"""

from __future__ import annotations

import re
from typing import Any

import requests

from modules import public_ledger_api

# 상세주소(동·호수·층 등) 꼬리말 분리용 정규식
_DETAIL_TAIL_RE = re.compile(
    r"(?:,|\s)+((?:\d+\s*동(?:\s*\d+\s*호)?|\d+\s*호|지하\s*\d+\s*층|\d+\s*층|[A-Za-z가-힣]?\d+호).*)$"
)


def format_korean_id_number(value: str) -> str:
    """주민등록번호(13자리: 000000-0000000) 및 사업자등록번호(10자리: 000-00-00000) 자동 서식."""
    raw = str(value or "").strip()
    if not raw:
        return ""

    # 마스킹된 주민번호(예: 7501011****** 또는 750101-1******) 보존 및 하이픈 보정
    if "*" in raw:
        compact = re.sub(r"[\s\-]", "", raw)
        m_mask = re.fullmatch(r"(\d{6})([0-9\*]{7})", compact)
        if m_mask:
            return f"{m_mask.group(1)}-{m_mask.group(2)}"
        return raw

    # 한글 등 일반 메모 문자가 섞여 있으면 원본 보존
    if re.search(r"[^\d\s\-\.]", raw):
        return raw

    digits = re.sub(r"\D", "", raw)
    if len(digits) == 13:
        return f"{digits[:6]}-{digits[6:]}"
    if len(digits) == 10:
        return f"{digits[:3]}-{digits[3:5]}-{digits[5:]}"
    return raw


def format_korean_phone(value: str) -> str:
    """한국 전화번호(서울 02 / 휴대폰·지역번호 / 8자리 대표번호) 자동 하이픈 서식."""
    raw = str(value or "").strip()
    if not raw:
        return ""

    # 한글/영문 등 메모 텍스트가 포함된 경우(예: "010-1234-5678 (담당자)") 원본 보존
    if re.search(r"[^\d\s\-\.\(\)]", raw):
        return raw

    digits = re.sub(r"\D", "", raw)
    if not digits:
        return raw

    # 서울 지역번호 (02): 9자리(02-000-0000), 10자리(02-0000-0000)
    if digits.startswith("02"):
        if len(digits) == 9:
            return f"{digits[:2]}-{digits[2:5]}-{digits[5:]}"
        if len(digits) == 10:
            return f"{digits[:2]}-{digits[2:6]}-{digits[6:]}"
        return raw

    # 8자리 대표번호 (1588, 1544, 1644, 1800 등)
    if len(digits) == 8 and digits[0] == "1":
        return f"{digits[:4]}-{digits[4:]}"

    # 휴대폰 및 일반 지역번호 (010, 031, 032, 051, 070 등): 10자리(3-3-4), 11자리(3-4-4)
    if len(digits) == 10:
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    if len(digits) == 11:
        return f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"

    # 12자리 안심번호 (0507 등): 4-4-4
    if len(digits) == 12 and digits.startswith("050"):
        return f"{digits[:4]}-{digits[4:8]}-{digits[8:]}"

    return raw


def _split_query_and_detail(query: str) -> tuple[str, str]:
    """검색어 뒤에 붙은 동·호수/층 등 상세주소를 분리한다."""
    q = " ".join(str(query or "").split()).strip()
    if not q:
        return "", ""
    m = _DETAIL_TAIL_RE.search(q)
    if m:
        base = q[: m.start()].strip(" ,")
        detail = m.group(1).strip()
        if len(base) >= 4:
            return base, detail
    return q, ""


def _compose_full_vworld_road(road: str, parcel: str) -> str:
    """VWorld parcel 응답의 축약 road('평내로29번안길 19')에 시도·시군구·법정동을 보완해 공식 도로명주소로 완성한다."""
    road_s = " ".join(str(road or "").split()).strip()
    parcel_s = " ".join(str(parcel or "").split()).strip()
    if not road_s:
        return ""

    # 이미 시도명(서울특별시, 경기도 등)으로 시작하면 그대로 사용
    if re.match(r"^(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|충청|전북|전남|전라|경북|경남|경상|제주)", road_s):
        return road_s

    if not parcel_s:
        return road_s

    tokens = parcel_s.split()
    # 지번 앞의 시도/시군구/구 접두어 추출 (예: ["경기도", "남양주시", "평내동", "574-2"])
    prefix_tokens: list[str] = []
    dong_token = ""
    for tok in tokens:
        if re.match(r"^(?:산)?\d+(?:-\d+)?$", tok):
            break
        if tok.endswith(("동", "가", "읍", "면", "리")):
            if tok.endswith(("읍", "면")):
                prefix_tokens.append(tok)
            else:
                dong_token = tok
                break
        else:
            prefix_tokens.append(tok)

    prefix = " ".join(prefix_tokens).strip()
    full_road = f"{prefix} {road_s}".strip() if prefix else road_s
    if dong_token and f"({dong_token})" not in full_road and dong_token.endswith(("동", "가")):
        full_road = f"{full_road} ({dong_token})"
    return full_road


def _search_via_juso_api(base_query: str, juso_key: str) -> list[dict[str, str]]:
    if not juso_key:
        return []
    resp = requests.get(
        "https://business.juso.go.kr/addrlink/addrLinkApi.do",
        params={
            "confmKey": juso_key,
            "currentPage": 1,
            "countPerPage": 10,
            "keyword": base_query,
            "resultType": "json",
        },
        timeout=7,
    )
    resp.raise_for_status()
    data = resp.json()
    juso_list = (data.get("results") or {}).get("juso") or []
    out: list[dict[str, str]] = []
    for it in juso_list:
        road = str(it.get("roadAddr") or "").strip()
        jibun = str(it.get("jibunAddr") or "").strip()
        if road:
            out.append(
                {
                    "road_addr": road,
                    "jibun_addr": jibun,
                    "zip_no": str(it.get("zipNo") or "").strip(),
                    "bld_nm": str(it.get("bdNm") or "").strip(),
                }
            )
    return out


def _search_via_vworld(base_query: str, vworld_key: str) -> list[dict[str, str]]:
    if not vworld_key:
        return []
    out: list[dict[str, str]] = []
    seen_roads: set[str] = set()

    # 도로명 우선 조회 후 지번(parcel) 조회 (지번 입력 시에도 공식 도로명주소 자동 추출)
    for category in ("road", "parcel"):
        try:
            resp = requests.get(
                "https://api.vworld.kr/req/search",
                params={
                    "service": "search",
                    "request": "search",
                    "version": "2.0",
                    "crs": "EPSG:4326",
                    "size": 10,
                    "page": 1,
                    "query": base_query,
                    "type": "address",
                    "category": category,
                    "format": "json",
                    "errorformat": "json",
                    "key": vworld_key,
                },
                timeout=7,
            )
            resp.raise_for_status()
            body = resp.json().get("response") or {}
            if body.get("status") != "OK":
                continue
            items = (body.get("result") or {}).get("items") or []
            for it in items:
                addr = it.get("address") or {}
                raw_road = str(addr.get("road") or "").strip()
                raw_parcel = str(addr.get("parcel") or "").strip()
                full_road = (
                    raw_road
                    if category == "road"
                    else _compose_full_vworld_road(raw_road, raw_parcel)
                )
                if not full_road:
                    continue
                norm_key = re.sub(r"\s+", "", full_road)
                if norm_key in seen_roads:
                    continue
                seen_roads.add(norm_key)
                out.append(
                    {
                        "road_addr": full_road,
                        "jibun_addr": raw_parcel,
                        "zip_no": str(addr.get("zipcode") or "").strip(),
                        "bld_nm": str(addr.get("bldnm") or "").strip(),
                    }
                )
        except Exception:
            continue
    return out


def _search_via_building_hub_offline_pnu(base_query: str, data_go_kr_key: str) -> list[dict[str, str]]:
    """오프라인 법정동코드 PNU + 공공데이터포털 건축물대장 표제부(newPlatPlc)로 지번 -> 도로명주소 변환."""
    if not data_go_kr_key:
        return []
    off = public_ledger_api.resolve_address_offline_pnu(base_query)
    if not off or not off.get("ok"):
        return []

    resp = requests.get(
        "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo",
        params={
            "serviceKey": data_go_kr_key,
            "sigunguCd": off["sigungu_cd"],
            "bjdongCd": off["bjdong_cd"],
            "platGbCd": off["plat_gb_cd"],
            "bun": off["bun"],
            "ji": off["ji"],
            "numOfRows": 10,
            "pageNo": 1,
            "_type": "json",
        },
        timeout=9,
    )
    resp.raise_for_status()
    items_node = (((resp.json().get("response") or {}).get("body") or {}).get("items") or {}).get("item")
    if not items_node:
        return []
    raw_items = items_node if isinstance(items_node, list) else [items_node]

    out: list[dict[str, str]] = []
    seen_roads: set[str] = set()
    for it in raw_items:
        road = " ".join(str(it.get("newPlatPlc") or "").split()).strip()
        jibun = " ".join(str(it.get("platPlc") or off.get("parcel_addr") or "").split()).strip()
        bld_nm = str(it.get("bldNm") or "").strip()
        if not road:
            continue
        norm_key = re.sub(r"\s+", "", road)
        if norm_key in seen_roads:
            continue
        seen_roads.add(norm_key)
        out.append(
            {
                "road_addr": road,
                "jibun_addr": jibun,
                "zip_no": "",
                "bld_nm": bld_nm,
            }
        )
    return out


def search_road_addresses(
    query: str,
    vworld_key: str = "",
    data_go_kr_key: str = "",
    juso_key: str = "",
) -> dict[str, Any]:
    """지번주소 또는 도로명 키워드로 공식 도로명주소 목록을 조회한다."""
    base_query, detail_suffix = _split_query_and_detail(query)
    if len(base_query) < 2:
        return {
            "ok": False,
            "items": [],
            "detail_suffix": detail_suffix,
            "error": "검색할 주소를 2글자 이상 입력해 주세요. (예: 남양주시 평내동 574-2)",
        }

    items: list[dict[str, str]] = []
    source = ""

    # 1순위: 행안부 도로명주소 API (별도 키가 등록된 경우)
    if juso_key:
        try:
            items = _search_via_juso_api(base_query, juso_key)
            if items:
                source = "juso"
        except Exception:
            items = []

    # 2순위: 브이월드 주소 검색 API (도로명 + 지번 통합, 앱에 이미 등록된 VWORLD_API_KEY 활용)
    if not items and vworld_key:
        try:
            items = _search_via_vworld(base_query, vworld_key)
            if items:
                source = "vworld"
        except Exception:
            items = []

    # 3순위: 오프라인 법정동코드 PNU + 공공데이터포털 건축물대장 표제부 (해외 IP 클라우드 환경 지번 -> 도로명 보장)
    if not items and data_go_kr_key:
        try:
            items = _search_via_building_hub_offline_pnu(base_query, data_go_kr_key)
            if items:
                source = "building_hub"
        except Exception:
            items = []

    if not items:
        return {
            "ok": False,
            "items": [],
            "detail_suffix": detail_suffix,
            "error": (
                f"'{base_query}'에 해당하는 도로명주소를 찾지 못했습니다. "
                "시/군/구 + 동/읍/면 + 지번(예: 남양주시 평내동 574-2) 또는 도로명 + 건물번호로 다시 검색해 보세요."
            ),
        }

    formatted_items: list[dict[str, str]] = []
    for it in items[:12]:
        road = it["road_addr"]
        full_value = f"{road} {detail_suffix}".strip() if detail_suffix else road
        jibun = it.get("jibun_addr", "")
        bld = it.get("bld_nm", "")
        extra_parts = [p for p in (bld, f"지번: {jibun}" if jibun else "") if p]
        label = f"{road}" + (f"  [{ ' · '.join(extra_parts) }]" if extra_parts else "")
        formatted_items.append(
            {
                "road_addr": road,
                "full_value": full_value,
                "jibun_addr": jibun,
                "zip_no": it.get("zip_no", ""),
                "bld_nm": bld,
                "label": label,
            }
        )

    return {
        "ok": True,
        "items": formatted_items,
        "source": source,
        "detail_suffix": detail_suffix,
        "error": "",
    }
