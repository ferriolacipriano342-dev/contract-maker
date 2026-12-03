"""브이월드·공공데이터포털 공적장부 조회 및 등기부등본 PDF 파싱 독립 모듈.

- 모든 API 키는 st.secrets (또는 로컬 .streamlit/secrets.toml / 환경변수)에서만 안전하게 읽는다.
- 키 미등록·네트워크 오류·XML 오류 응답 등 모든 예외를 내부 처리해 앱 중단을 방지한다.
"""

from __future__ import annotations

import gzip
import io
import os
import re
import time
import tomllib
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
BJDONG_TABLE_PATH = Path(__file__).resolve().parent / "bjdong_codes.tsv.gz"
SECRETS_TOML_PATH = BASE_DIR / ".streamlit" / "secrets.toml"
API_TIMEOUT_SECONDS = 12
RETRYABLE_HTTP_STATUS = {429, 500, 502, 503, 504}
DEFAULT_HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; RealtyFlow/1.0)",
    "Accept": "application/json, application/xml;q=0.9, */*;q=0.8",
}


def _sanitize_error_text(text: Any) -> str:
    """에러 메시지/URL에 포함된 serviceKey, key 등 인증키 문자열을 화면 노출 전에 마스킹한다."""
    s = str(text or "")
    s = re.sub(r"(?i)(serviceKey|api_?key|key)=([^&\s'\"<>]+)", r"\1=***", s)
    return s


def _http_get_with_retry(
    url: str,
    params: dict[str, Any],
    timeout: int = API_TIMEOUT_SECONDS,
    max_attempts: int = 3,
    retry_delay: float = 1.0,
) -> requests.Response:
    """일시적 502/503/504/429 또는 연결 지연 시 자동으로 최대 3회 재시도한다."""
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.get(
                url,
                params=params,
                headers=DEFAULT_HTTP_HEADERS,
                timeout=timeout,
            )
            if resp.status_code in RETRYABLE_HTTP_STATUS and attempt < max_attempts:
                time.sleep(retry_delay * attempt)
                continue
            return resp
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_exc = exc
            if attempt < max_attempts:
                time.sleep(retry_delay * attempt)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("API 요청 재시도 실패")


def _friendly_http_error(service_label: str, exc: Exception) -> str:
    """HTTP 503·해외 IP 차단(RemoteDisconnected) 등 공공기관 서버 장애를 키 노출 없이 한글 안내로 변환한다."""
    raw = _sanitize_error_text(exc)
    if _is_remote_blocked_error(exc):
        return (
            f"{service_label} 서버가 해외 클라우드 IP(Streamlit Cloud) 접속을 제한하여 연결이 종료되었습니다. "
            "데스크탑 PC에서 조회하시거나 아래 '토지이음·세움터 바로가기'를 이용해 주세요."
        )
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        code = exc.response.status_code
        if code in (502, 503, 504):
            return (
                f"{service_label} 서버가 일시적으로 혼잡하거나 점검 중입니다(HTTP {code}). "
                "잠시 후 다시 [조회하기]를 눌러 주세요."
            )
        if code in (401, 403):
            return f"{service_label} 인증키 권한 오류(HTTP {code})입니다. API 키 등록 상태를 확인해 주세요."
        if code == 429:
            return f"{service_label} 일시적 호출 한도 초과(HTTP 429)입니다. 잠시 후 다시 시도해 주세요."
        return f"{service_label} 응답 오류(HTTP {code}): {raw}"
    if isinstance(exc, requests.Timeout):
        return f"{service_label} 서버 응답 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요."
    return f"{service_label} 조회 중 오류 발생: {type(exc).__name__}: {raw}"


def _is_remote_blocked_error(exc: Exception) -> bool:
    """브이월드 등 국내 기관 방화벽이 해외 클라우드 IP 연결을 즉시 끊는 오류인지 판별한다."""
    txt = f"{type(exc).__name__}: {exc}".lower()
    return any(
        k in txt
        for k in (
            "remotedisconnected",
            "connection aborted",
            "connection reset",
            "closed connection without response",
            "connectionrefused",
        )
    )


_SIDO_ALIASES: dict[str, str] = {
    "서울": "서울특별시",
    "서울시": "서울특별시",
    "부산": "부산광역시",
    "부산시": "부산광역시",
    "대구": "대구광역시",
    "대구시": "대구광역시",
    "인천": "인천광역시",
    "인천시": "인천광역시",
    "대전": "대전광역시",
    "대전시": "대전광역시",
    "울산": "울산광역시",
    "울산시": "울산광역시",
    "세종": "세종특별자치시",
    "세종시": "세종특별자치시",
    "경기": "경기도",
    "강원": "강원도",
    "강원특별자치도": "강원도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전라북도",
    "전북특별자치도": "전라북도",
    "전남": "전라남도",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
    "제주도": "제주특별자치도",
}


@lru_cache(maxsize=1)
def _load_bjdong_index() -> tuple[dict[str, str], list[tuple[str, str]]]:
    """내장 대한민국 법정동코드표(modules/bjdong_codes.tsv.gz)를 메모리에 1회 로드한다."""
    exact_map: dict[str, str] = {}
    all_rows: list[tuple[str, str]] = []
    if not BJDONG_TABLE_PATH.exists():
        return exact_map, all_rows
    try:
        with gzip.open(BJDONG_TABLE_PATH, "rt", encoding="utf-8") as f:
            for ln in f:
                parts = ln.strip().split("\t")
                if len(parts) >= 2 and len(parts[0]) == 10:
                    code, name = parts[0], parts[1]
                    exact_map[name] = code
                    all_rows.append((name, code))
    except Exception:
        pass
    return exact_map, all_rows


def _normalize_korean_region_prefix(region_text: str) -> str:
    tokens = [t for t in re.split(r"\s+", region_text.strip()) if t]
    if not tokens:
        return ""
    first = tokens[0]
    if first in _SIDO_ALIASES:
        tokens[0] = _SIDO_ALIASES[first]
    elif first in ("광주", "광주시") and len(tokens) >= 2 and tokens[1].endswith("구"):
        tokens[0] = "광주광역시"
    return " ".join(tokens)


def resolve_address_offline_pnu(address: str) -> dict[str, Any]:
    """브이월드 해외 IP 차단 시 내장 대한민국 법정동코드표로 지번 주소를 19자리 PNU로 자체 변환한다."""
    query = re.sub(r"\s+", " ", str(address or "").strip())
    # 지번 앞의 '번지' 제거 및 뒤쪽 동/호수 제외
    m = re.match(r"^(.+?)\s+(산\s*\d+(?:\s*-\s*\d+)?|\d+(?:\s*-\s*\d+)?)(?:번지)?(?:\s+.*)?$", query)
    if not m:
        return {
            "ok": False,
            "error": (
                "자체 법정동코드 변환은 지번 주소(예: 경기도 양평군 양서면 목왕리 203-4) 형식이 필요합니다. "
                "도로명 주소 대신 동·리+번지로 입력해 주세요."
            ),
        }

    raw_region = m.group(1).strip()
    raw_jibun = m.group(2).strip()
    norm_region = _normalize_korean_region_prefix(raw_region)

    exact_map, all_rows = _load_bjdong_index()
    if not exact_map:
        return {"ok": False, "error": "내장 법정동코드표를 불러오지 못했습니다."}

    matched_name = ""
    matched_code = exact_map.get(norm_region, "")

    # 정확 일치 실패 시 끝부분 일치(시·도 생략 입력 예: '양평군 양서면 목왕리', '남양주시 다산동') 탐색
    if not matched_code:
        norm_tokens = norm_region.split()
        candidates: list[tuple[str, str]] = []
        for full_name, code in all_rows:
            if full_name.endswith(" " + norm_region) or full_name == norm_region:
                candidates.append((full_name, code))
            elif len(norm_tokens) >= 2 and all(tok in full_name for tok in norm_tokens):
                # 마지막 토큰(동/리/가)이 행정구역 끝과 일치하는 경우 우선
                if full_name.endswith(norm_tokens[-1]):
                    candidates.append((full_name, code))
        # 말단 법정동(00으로 끝나지 않거나 가장 구체적인 이름) 우선 선택
        if candidates:
            candidates.sort(key=lambda pair: (pair[1].endswith("00000"), len(pair[0])), reverse=False)
            matched_name, matched_code = candidates[0]
    else:
        matched_name = norm_region

    if not matched_code or len(matched_code) != 10:
        return {
            "ok": False,
            "error": (
                f"입력하신 주소('{raw_region}')의 법정동코드를 찾지 못했습니다. "
                "시·군·구와 동/리, 번지(예: 경기도 남양주시 다산동 6048)로 입력해 주세요."
            ),
        }

    land_gb, bun, ji = _extract_bun_ji(raw_jibun)
    pnu = f"{matched_code}{land_gb}{bun}{ji}"
    parts = _parse_pnu_components(pnu)
    if not parts:
        return {"ok": False, "error": "지번 숫자를 19자리 PNU로 변환하지 못했습니다."}

    clean_jibun = re.sub(r"\s+", " ", raw_jibun)
    return {
        "ok": True,
        "error": "",
        "source": "offline_bjdong",
        "vworld_blocked": True,
        "parcel_addr": f"{matched_name} {clean_jibun}",
        "road_addr": "",
        **parts,
    }


def get_secret_key(key_name: str, secrets_obj: Any = None) -> str:
    """st.secrets -> .streamlit/secrets.toml -> 환경변수 순으로 API 키를 안전하게 조회한다."""
    if secrets_obj is not None:
        try:
            val = secrets_obj.get(key_name, "")
            if val and str(val).strip():
                return str(val).strip()
        except Exception:
            pass
    if SECRETS_TOML_PATH.exists():
        try:
            with SECRETS_TOML_PATH.open("rb") as f:
                parsed = tomllib.load(f)
            val = parsed.get(key_name, "")
            if val and str(val).strip():
                return str(val).strip()
        except Exception:
            pass
    return os.environ.get(key_name, "").strip()


def _clean_num_str(val: Any) -> str:
    s = str(val or "").strip()
    if not s or s in ("0", "0.0", "0.00"):
        return ""
    try:
        f = float(s.replace(",", ""))
        if f <= 0:
            return ""
        if f.is_integer():
            return str(int(f))
        return f"{f:.2f}".rstrip("0").rstrip(".")
    except ValueError:
        return s


def _format_yyyymmdd(raw: Any) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    if len(digits) == 4:
        return f"{digits}년"
    return str(raw or "").strip()


def _parse_pnu_components(pnu: str) -> dict[str, str]:
    """19자리 필지고유번호(PNU)를 시군구/법정동/대지구분/본번/부번으로 분해한다.

    - PNU 11번째 자리(pnu[10]): '1'=일반대지, '2'=산
    - 건축물대장 platGbCd: '0'=대지, '1'=산
    """
    clean = re.sub(r"\D", "", str(pnu or ""))
    if len(clean) != 19:
        return {}
    sigungu_cd = clean[:5]
    bjdong_cd = clean[5:10]
    pnu_land_gb = clean[10]  # 1: 일반, 2: 산
    plat_gb_cd = "1" if pnu_land_gb == "2" else "0"
    bun = clean[11:15]
    ji = clean[15:19]
    return {
        "pnu": clean,
        "sigungu_cd": sigungu_cd,
        "bjdong_cd": bjdong_cd,
        "bjdong_full_cd": sigungu_cd + bjdong_cd,
        "pnu_land_gb": pnu_land_gb,
        "plat_gb_cd": plat_gb_cd,
        "bun": bun,
        "ji": ji,
    }


def _extract_bun_ji(jibun_text: str) -> tuple[str, str, str]:
    """지번 문자열(예: '산 123-4' 또는 '6048')에서 (pnu_land_gb, bun4, ji4)를 추출한다."""
    txt = str(jibun_text or "").strip()
    is_san = bool(re.search(r"(?:^|\s)산\s*\d+", txt))
    m = re.search(r"(\d+)(?:\s*-\s*(\d+))?", txt)
    if not m:
        return ("2" if is_san else "1"), "0000", "0000"
    bun = m.group(1).zfill(4)[:4]
    ji = (m.group(2) or "0").zfill(4)[:4]
    return ("2" if is_san else "1"), bun, ji


def _vworld_search_address(address: str, api_key: str, category: str) -> dict[str, Any] | None:
    """브이월드 검색 API(type=address, category=parcel|road)로 주소 메타와 19자리 PNU를 조회한다."""
    url = "https://api.vworld.kr/req/search"
    params = {
        "service": "search",
        "request": "search",
        "version": "2.0",
        "crs": "EPSG:4326",
        "size": "5",
        "page": "1",
        "query": address,
        "type": "address",
        "category": category,
        "format": "json",
        "errorformat": "json",
        "key": api_key,
    }
    resp = _http_get_with_retry(url, params=params, timeout=API_TIMEOUT_SECONDS, max_attempts=2)
    resp.raise_for_status()
    data = resp.json()
    res = data.get("response") or {}
    if str(res.get("status", "")).upper() != "OK":
        return None
    items = (res.get("result") or {}).get("items") or []
    if not items:
        return None
    return items[0]


def _vworld_geocode_coord(address: str, api_key: str, addr_type: str) -> tuple[str, str, str] | None:
    """브이월드 지오코더(getcoord)로 좌표(x, y)와 정제된 주소를 조회한다."""
    url = "https://api.vworld.kr/req/address"
    params = {
        "service": "address",
        "request": "getcoord",
        "version": "2.0",
        "crs": "epsg:4326",
        "address": address,
        "refine": "true",
        "simple": "false",
        "format": "json",
        "type": addr_type,
        "key": api_key,
    }
    resp = _http_get_with_retry(url, params=params, timeout=API_TIMEOUT_SECONDS, max_attempts=2)
    resp.raise_for_status()
    data = resp.json()
    res = data.get("response") or {}
    if str(res.get("status", "")).upper() != "OK":
        return None
    pt = (res.get("result") or {}).get("point") or {}
    x = str(pt.get("x", "")).strip()
    y = str(pt.get("y", "")).strip()
    refined = str((res.get("refined") or {}).get("text", "")).strip()
    if x and y:
        return x, y, refined
    return None


def _vworld_reverse_parcel(x: str, y: str, api_key: str) -> dict[str, Any] | None:
    """좌표(x, y)로부터 브이월드 지오코더(getAddress, type=parcel)로 법정동코드와 지번 구조를 조회한다."""
    url = "https://api.vworld.kr/req/address"
    params = {
        "service": "address",
        "request": "getAddress",
        "version": "2.0",
        "crs": "epsg:4326",
        "point": f"{x},{y}",
        "format": "json",
        "type": "both",
        "zipcode": "false",
        "simple": "false",
        "key": api_key,
    }
    resp = _http_get_with_retry(url, params=params, timeout=API_TIMEOUT_SECONDS, max_attempts=2)
    resp.raise_for_status()
    data = resp.json()
    res = data.get("response") or {}
    if str(res.get("status", "")).upper() != "OK":
        return None
    results = res.get("result") or []
    parcel_item = next((r for r in results if str(r.get("type", "")).lower() == "parcel"), None)
    road_item = next((r for r in results if str(r.get("type", "")).lower() == "road"), None)
    if not parcel_item:
        return None
    struct = parcel_item.get("structure") or {}
    bjdong_10 = re.sub(r"\D", "", str(struct.get("level4LC", "")))
    jibun_raw = str(struct.get("level5", "")).strip()
    land_gb, bun, ji = _extract_bun_ji(jibun_raw)
    pnu = f"{bjdong_10}{land_gb}{bun}{ji}" if len(bjdong_10) == 10 else ""
    return {
        "pnu": pnu,
        "parcel_addr": str(parcel_item.get("text", "")).strip(),
        "road_addr": str((road_item or {}).get("text", "")).strip(),
    }


def resolve_address_to_pnu(address: str, vworld_api_key: str) -> dict[str, Any]:
    """① 입력 주소를 브이월드 검색·지오코더 API로 법정동코드·지번·19자리 PNU로 변환한다."""
    query = str(address or "").strip()
    if not query:
        return {"ok": False, "error": "조회할 주소를 입력해 주세요."}
    if not vworld_api_key:
        offline = resolve_address_offline_pnu(query)
        if offline.get("ok"):
            return offline
        return {
            "ok": False,
            "error": "VWORLD_API_KEY가 등록되지 않았습니다. Streamlit Secrets에 브이월드 인증키를 등록하거나 지번 주소로 입력해 주세요.",
        }

    try:
        parcel_addr = ""
        road_addr = ""
        pnu = ""

        # 1차: 브이월드 검색 API (지번 우선 -> 도로명)
        for cat in ("parcel", "road"):
            item = _vworld_search_address(query, vworld_api_key, category=cat)
            if not item:
                continue
            addr_obj = item.get("address") or {}
            parcel_addr = str(addr_obj.get("parcel", "")).strip() or parcel_addr
            road_addr = str(addr_obj.get("road", "")).strip() or road_addr
            cand_id = re.sub(r"\D", "", str(item.get("id", "")))
            if len(cand_id) == 19:
                pnu = cand_id
                break
            pt = item.get("point") or {}
            if pt.get("x") and pt.get("y"):
                rev = _vworld_reverse_parcel(str(pt["x"]), str(pt["y"]), vworld_api_key)
                if rev and len(rev.get("pnu", "")) == 19:
                    pnu = rev["pnu"]
                    parcel_addr = rev.get("parcel_addr") or parcel_addr
                    road_addr = rev.get("road_addr") or road_addr
                    break

        # 2차: 검색 API에서 PNU 미확보 시 지오코더(getcoord -> getAddress) 보조 수행
        if len(pnu) != 19:
            for addr_type in ("parcel", "road"):
                coord = _vworld_geocode_coord(query, vworld_api_key, addr_type=addr_type)
                if not coord:
                    continue
                x, y, refined = coord
                rev = _vworld_reverse_parcel(x, y, vworld_api_key)
                if rev and len(rev.get("pnu", "")) == 19:
                    pnu = rev["pnu"]
                    parcel_addr = rev.get("parcel_addr") or parcel_addr or refined
                    road_addr = rev.get("road_addr") or road_addr
                    break

        parts = _parse_pnu_components(pnu)
        if not parts:
            offline = resolve_address_offline_pnu(query)
            if offline.get("ok"):
                offline["vworld_blocked"] = False
                return offline
            return {
                "ok": False,
                "error": (
                    f"입력하신 주소('{query}')에서 19자리 필지고유번호(PNU)를 찾지 못했습니다. "
                    "시·군·구와 동/리, 번지(또는 도로명 건물번호)까지 정확히 입력해 주세요."
                ),
            }

        return {
            "ok": True,
            "error": "",
            "source": "vworld",
            "vworld_blocked": False,
            "parcel_addr": parcel_addr or query,
            "road_addr": road_addr,
            **parts,
        }
    except Exception as exc:
        # 해외 클라우드 IP 차단(RemoteDisconnected) 또는 브이월드 장애 시 자체 법정동코드표로 즉시 우회
        offline = resolve_address_offline_pnu(query)
        if offline.get("ok"):
            offline["vworld_blocked"] = _is_remote_blocked_error(exc) or True
            return offline
        if _is_remote_blocked_error(exc):
            return {
                "ok": False,
                "vworld_blocked": True,
                "error": (
                    "브이월드 주소 검색 서버가 해외 클라우드 IP(Streamlit Cloud) 접속을 제한하고 있습니다. "
                    "스마트폰에서는 도로명 대신 지번 주소(예: 경기도 양평군 양서면 목왕리 203-4)로 입력하시면 "
                    "자체 법정동코드로 건축물대장을 바로 조회할 수 있습니다."
                ),
            }
        return {"ok": False, "error": _friendly_http_error("브이월드 주소/PNU 변환", exc)}


LAND_FIELD_LABELS: dict[str, str] = {
    "pnu": "필지고유번호(PNU)",
    "ldCodeNm": "법정동명",
    "mnnmSlno": "지번",
    "regstrSeCodeNm": "대장구분",
    "lndcgrCodeNm": "지목",
    "lndpclAr": "토지면적(㎡)",
    "posesnSeCodeNm": "소유구분",
    "cnrsPsnCo": "공유인수",
    "ownshipChgDe": "소유권변동일자",
    "ownshipChgCauseCodeNm": "소유권변동원인",
    "ladFrtlScNm": "축척구분",
    "lastUpdtDt": "최종기준일자",
    "stdrYear": "기준연도",
    "prposArea1Nm": "용도지역 1",
    "prposArea2Nm": "용도지역 2",
    "ladUseSittnNm": "토지이용상황",
    "tpgrphHgCodeNm": "지형높이",
    "tpgrphFrmCodeNm": "지형형상",
    "roadSideCodeNm": "도로접면",
    "pblntfPclnd": "개별공시지가(원/㎡)",
}

BUILDING_TITLE_FIELD_LABELS: dict[str, str] = {
    "regstrGbCdNm": "대장구분",
    "regstrKindCdNm": "대장종류",
    "bldNm": "건물명",
    "dongNm": "동명칭",
    "platPlc": "대지위치(지번)",
    "newPlatPlc": "도로명주소",
    "mainAtchGbCdNm": "주부속구분",
    "mainPurpsCdNm": "주용도",
    "etcPurps": "기타용도",
    "strctCdNm": "주구조",
    "etcStrct": "기타구조",
    "roofCdNm": "지붕",
    "etcRoof": "기타지붕",
    "platArea": "대지면적(㎡)",
    "archArea": "건축면적(㎡)",
    "bcRat": "건폐율(%)",
    "totArea": "연면적(㎡)",
    "vlRatEstmTotArea": "용적률산정연면적(㎡)",
    "vlRat": "용적률(%)",
    "grndFlrCnt": "지상층수",
    "ugrndFlrCnt": "지하층수",
    "heit": "높이(m)",
    "hhldCnt": "세대수",
    "fmlyCnt": "가구수",
    "hoCnt": "호수",
    "rideUseElvtCnt": "승용승강기수",
    "emgenUseElvtCnt": "비상용승강기수",
    "indrMechUtcnt": "옥내기계식주차",
    "indrAutoUtcnt": "옥내자주식주차",
    "oudrMechUtcnt": "옥외기계식주차",
    "oudrAutoUtcnt": "옥외자주식주차",
    "pmsDay": "허가일",
    "stcnsDay": "착공일",
    "useAprDay": "사용승인일",
    "rserthqkDsgnApplyYn": "내진설계적용여부",
    "rserthqkAblty": "내진능력",
    "vltnBldYn": "위반건축물여부",
    "crtnDay": "생성일자",
}


def _to_labeled_kv_rows(raw: dict[str, Any], label_map: dict[str, str]) -> list[dict[str, str]]:
    """원본 API dict에서 의미 있는 모든 필드를 (항목명, 값) 테이블 행으로 빠짐없이 변환한다."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    date_keys = {"pmsDay", "stcnsDay", "useAprDay", "crtnDay", "lastUpdtDt", "ownshipChgDe", "ladMvmnDe"}
    for key, label in label_map.items():
        if key not in raw:
            continue
        seen.add(key)
        val = str(raw.get(key, "") or "").strip()
        if not val:
            continue
        if key in date_keys:
            val = _format_yyyymmdd(val)
        elif key == "rserthqkDsgnApplyYn":
            val = "적용(Y)" if val.upper() in ("Y", "1") else ("미적용(N)" if val.upper() in ("N", "0") else val)
        elif key == "vltnBldYn":
            val = "위반건축물(Y)" if val.upper() in ("Y", "1") else ("적법(N)" if val.upper() in ("N", "0") else val)
        elif key == "pblntfPclnd" and val.isdigit():
            val = f"{int(val):,}원"
        rows.append({"항목": label, "내용": val})

    # 매핑표에 없는 추가 API 반환값도 누락 없이 포함 (코드성/빈값만 제외)
    skip_meta = {"rnum", "sigunguCd", "bjdongCd", "naRoadCd", "naBjdongCd", "naUgrndCd", "naMainBun", "naSubBun", "ldCode"}
    for key, raw_val in raw.items():
        if key in seen or key in skip_meta or key.endswith("Cd") or key.endswith("Code"):
            continue
        val = str(raw_val or "").strip()
        if not val or val in ("0", "0.0", "0.00"):
            continue
        rows.append({"항목": key, "내용": val})
    return rows


def fetch_vworld_land_ledger(pnu: str, vworld_api_key: str) -> dict[str, Any]:
    """② 브이월드 국가중점 API로 토지대장 전체(기본·토지특성·토지이동이력)를 조회한다."""
    if not pnu or len(pnu) != 19:
        return {"ok": False, "error": "유효한 19자리 PNU가 없어 토지대장을 조회할 수 없습니다.", "data": {}, "detail": {}}
    if not vworld_api_key:
        return {"ok": False, "error": "VWORLD_API_KEY가 설정되지 않았습니다.", "data": {}, "detail": {}}

    try:
        url = "https://api.vworld.kr/ned/data/ladfrlList"
        params = {
            "pnu": pnu,
            "format": "json",
            "numOfRows": "20",
            "pageNo": "1",
            "key": vworld_api_key,
        }
        resp = _http_get_with_retry(url, params=params, timeout=API_TIMEOUT_SECONDS, max_attempts=3)
        resp.raise_for_status()
        payload = resp.json()

        vo_wrap = payload.get("ladfrlVOList") or {}
        if isinstance(vo_wrap, dict) and vo_wrap.get("message") and not vo_wrap.get("ladfrlVOList"):
            return {"ok": False, "error": f"브이월드 토지대장 조회 응답: {vo_wrap.get('message')}", "data": {}, "detail": {}}

        rows = vo_wrap.get("ladfrlVOList") if isinstance(vo_wrap, dict) else []
        if isinstance(rows, dict):
            rows = [rows]
        if not rows:
            return {"ok": False, "error": "해당 PNU에 대한 토지대장 정보가 조회되지 않았습니다.", "data": {}, "detail": {}}

        row = rows[0]
        land_addr = " ".join(
            part for part in (str(row.get("ldCodeNm", "")).strip(), str(row.get("mnnmSlno", "")).strip()) if part
        )
        parsed = {
            "pnu": pnu,
            "소재지": land_addr,
            "지목": str(row.get("lndcgrCodeNm", "")).strip(),
            "토지면적": _clean_num_str(row.get("lndpclAr", "")),
            "대장구분": str(row.get("regstrSeCodeNm", "")).strip(),
            "기준일자": _format_yyyymmdd(row.get("lastUpdtDt", "")),
        }

        # 추가 세부 조회 1: 브이월드 토지특성정보 (용도지역·도로접면·지형·개별공시지가)
        char_latest: dict[str, Any] = {}
        try:
            c_resp = requests.get(
                "https://api.vworld.kr/ned/data/getLandCharacteristics",
                params={"pnu": pnu, "format": "json", "numOfRows": "20", "pageNo": "1", "key": vworld_api_key},
                timeout=API_TIMEOUT_SECONDS,
            )
            if c_resp.ok:
                c_fields = ((c_resp.json().get("landCharacteristicss") or {}).get("field")) or []
                if isinstance(c_fields, dict):
                    c_fields = [c_fields]
                if c_fields:
                    c_fields.sort(key=lambda x: str(x.get("stdrYear", "")), reverse=True)
                    char_latest = c_fields[0]
                    if char_latest.get("prposArea1Nm"):
                        parsed["용도지역"] = str(char_latest.get("prposArea1Nm", "")).strip()
                    if char_latest.get("pblntfPclnd"):
                        parsed["개별공시지가"] = _clean_num_str(char_latest.get("pblntfPclnd", ""))
        except Exception:
            pass

        # 추가 세부 조회 2: 브이월드 토지이동이력 (이동일자·이동사유·면적·지목 이력 전체)
        move_rows: list[dict[str, str]] = []
        try:
            m_resp = requests.get(
                "https://api.vworld.kr/ned/data/getLandMoveAttr",
                params={"pnu": pnu, "format": "json", "numOfRows": "50", "pageNo": "1", "key": vworld_api_key},
                timeout=API_TIMEOUT_SECONDS,
            )
            if m_resp.ok:
                m_fields = ((m_resp.json().get("landMoves") or {}).get("field")) or []
                if isinstance(m_fields, dict):
                    m_fields = [m_fields]
                m_fields.sort(key=lambda x: str(x.get("ladMvmnDe", "")), reverse=True)
                for mf in m_fields:
                    move_rows.append(
                        {
                            "이동일자": _format_yyyymmdd(mf.get("ladMvmnDe", "")),
                            "이동사유": str(mf.get("ladMvmnPrvonshCodeNm", "") or mf.get("ladMvmnPrvonshCode", "")).strip() or "-",
                            "지목": str(mf.get("lndcgrCodeNm", "")).strip() or "-",
                            "면적(㎡)": _clean_num_str(mf.get("lndpclAr", "")) or "-",
                            "지번": str(mf.get("mnnmSlno", "")).strip() or "-",
                        }
                    )
        except Exception:
            pass

        detail = {
            "ledger_kv_rows": _to_labeled_kv_rows({"pnu": pnu, **row}, LAND_FIELD_LABELS),
            "characteristics_kv_rows": _to_labeled_kv_rows(char_latest, LAND_FIELD_LABELS) if char_latest else [],
            "move_history_rows": move_rows,
            "raw_rows": rows,
        }
        return {"ok": True, "error": "", "data": parsed, "detail": detail}
    except requests.Timeout:
        return {"ok": False, "error": "브이월드 토지대장 API 응답 시간이 초과되었습니다.", "data": {}, "detail": {}}
    except Exception as exc:
        return {"ok": False, "error": _friendly_http_error("브이월드 토지대장", exc), "data": {}, "detail": {}}


def _parse_data_go_kr_items(resp: requests.Response) -> tuple[list[dict[str, Any]], str]:
    """공공데이터포털 JSON 또는 XML 응답에서 item 목록과 에러 메시지를 안전하게 추출한다."""
    text = (resp.text or "").strip()
    if not text:
        return [], "공공데이터포털 API가 빈 응답을 반환했습니다."

    # JSON 응답 우선 시도
    if text.startswith("{"):
        try:
            j = resp.json()
            res = j.get("response") or {}
            header = res.get("header") or {}
            code = str(header.get("resultCode", ""))
            msg = str(header.get("resultMsg", ""))
            if code and code not in ("00", "000", "INFO-000"):
                return [], f"공공데이터포털 오류({code}): {msg}"
            body = res.get("body") or {}
            items_wrap = body.get("items") or {}
            if not items_wrap or items_wrap == "":
                return [], ""
            items = items_wrap.get("item") if isinstance(items_wrap, dict) else items_wrap
            if isinstance(items, dict):
                return [items], ""
            if isinstance(items, list):
                return items, ""
            return [], ""
        except Exception:
            pass

    # XML 응답 파싱 (인증키 오류나 일부 API는 _type=json이어도 XML로 반환)
    try:
        root = ET.fromstring(text)
        err_msg = root.findtext(".//returnAuthMsg") or root.findtext(".//errMsg")
        err_code = root.findtext(".//returnReasonCode")
        if err_msg:
            return [], f"공공데이터포털 인증/요청 오류({err_code or '-'}): {err_msg}"
        res_code = root.findtext(".//header/resultCode") or ""
        res_msg = root.findtext(".//header/resultMsg") or ""
        if res_code and res_code not in ("00", "000"):
            return [], f"공공데이터포털 오류({res_code}): {res_msg}"
        items_out: list[dict[str, Any]] = []
        for item_el in root.findall(".//items/item"):
            row = {child.tag: (child.text or "").strip() for child in item_el}
            items_out.append(row)
        return items_out, ""
    except Exception as exc:
        return [], f"공공데이터포털 응답 해석 실패: {type(exc).__name__}"


def _norm_unit_token(val: str) -> str:
    """동/호수 비교를 위해 '동', '호', '층', 공백, 앞자리 0을 정규화한다."""
    s = re.sub(r"[\s동호층\-]", "", str(val or "").strip()).upper()
    s = re.sub(r"^0+(?=\d)", "", s)
    return s


def _match_unit(candidate: str, query: str) -> bool:
    q = _norm_unit_token(query)
    if not q:
        return True
    c = _norm_unit_token(candidate)
    if not c:
        return False
    return c == q or q in c or c in q


def fetch_building_hub_ledger(
    sigungu_cd: str,
    bjdong_cd: str,
    plat_gb_cd: str,
    bun: str,
    ji: str,
    data_go_kr_api_key: str,
    dong: str = "",
    ho: str = "",
) -> dict[str, Any]:
    """③ 공공데이터포털 국토교통부 건축HUB 건축물대장정보 서비스(표제부·전유부)를 조회한다."""
    if not data_go_kr_api_key:
        return {
            "ok": False,
            "error": "DATA_GO_KR_API_KEY가 등록되지 않았습니다. Streamlit Secrets에 공공데이터포털 Decoding 키를 등록해 주세요.",
            "title_info": {},
            "unit_info": {},
        }

    base_params = {
        "serviceKey": data_go_kr_api_key,
        "sigunguCd": sigungu_cd,
        "bjdongCd": bjdong_cd,
        "platGbCd": plat_gb_cd,
        "bun": bun,
        "ji": ji,
        "numOfRows": "100",
        "pageNo": "1",
        "_type": "json",
    }

    try:
        # 1) 표제부 조회 (502/503/504 일시 장애 시 자동 3회 재시도)
        title_url = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
        t_resp = _http_get_with_retry(title_url, params=base_params, timeout=API_TIMEOUT_SECONDS, max_attempts=3)
        t_resp.raise_for_status()
        title_items, t_err = _parse_data_go_kr_items(t_resp)
        if t_err:
            return {"ok": False, "error": t_err, "title_info": {}, "unit_info": {}}

        if not title_items:
            return {
                "ok": False,
                "error": "해당 지번의 건축물대장 표제부 정보가 없습니다(나대지·농지이거나 지번이 다를 수 있습니다).",
                "title_info": {},
                "unit_info": {},
            }

        # 동 입력 시 해당 동 우선 매칭
        chosen_title = title_items[0]
        if dong.strip():
            for row in title_items:
                if _match_unit(str(row.get("dongNm", "")), dong):
                    chosen_title = row
                    break

        grnd = str(chosen_title.get("grndFlrCnt", "")).strip()
        ugrnd = str(chosen_title.get("ugrndFlrCnt", "")).strip()
        floors_parts = []
        if ugrnd and ugrnd != "0":
            floors_parts.append(f"지하 {ugrnd}층")
        if grnd and grnd != "0":
            floors_parts.append(f"지상 {grnd}층")
        floors_str = " / ".join(floors_parts)

        title_info = {
            "건물명": str(chosen_title.get("bldNm", "")).strip(),
            "동명칭": str(chosen_title.get("dongNm", "")).strip(),
            "소재지": str(chosen_title.get("newPlatPlc") or chosen_title.get("platPlc") or "").strip(),
            "지번주소": str(chosen_title.get("platPlc", "")).strip(),
            "주용도": str(chosen_title.get("mainPurpsCdNm") or chosen_title.get("etcPurps") or "").strip(),
            "주구조": str(chosen_title.get("strctCdNm") or chosen_title.get("etcStrct") or "").strip(),
            "연면적": _clean_num_str(chosen_title.get("totArea", "")),
            "대지면적": _clean_num_str(chosen_title.get("platArea", "")),
            "건축면적": _clean_num_str(chosen_title.get("archArea", "")),
            "층수": floors_str,
            "사용승인일": _format_yyyymmdd(chosen_title.get("useAprDay", "")),
            "건폐율": _clean_num_str(chosen_title.get("bcRat", "")),
            "용적률": _clean_num_str(chosen_title.get("vlRat", "")),
            "표제부건수": str(len(title_items)),
        }

        # 2) 기본개요 조회 (위반건축물 여부 · 용도지역/지구/구역 포함)
        basis_items: list[dict[str, Any]] = []
        violation_flag = ""
        try:
            b_resp = _http_get_with_retry(
                "https://apis.data.go.kr/1613000/BldRgstHubService/getBrBasisOulnInfo",
                params=base_params,
                timeout=API_TIMEOUT_SECONDS,
                max_attempts=2,
            )
            if b_resp.ok:
                basis_items, _ = _parse_data_go_kr_items(b_resp)
                for bi in basis_items:
                    v_yn = str(bi.get("vltnBldYn", "")).strip().upper()
                    if v_yn in ("Y", "1"):
                        violation_flag = "위반건축물"
                        break
                    if v_yn in ("N", "0") and not violation_flag:
                        violation_flag = "적법(위반사항 없음)"
        except Exception:
            pass
        if not violation_flag:
            v_t = str(chosen_title.get("vltnBldYn", "")).strip().upper()
            if v_t in ("Y", "1"):
                violation_flag = "위반건축물"
            elif v_t in ("N", "0"):
                violation_flag = "적법(위반사항 없음)"
            else:
                violation_flag = "표기 없음 (세움터 원본 확인 권장)"
        title_info["위반건축물여부"] = violation_flag

        # 3) 층별개요 전체 조회 (getBrFlrOulnInfo)
        floor_rows: list[dict[str, str]] = []
        try:
            f_params = dict(base_params)
            f_params["numOfRows"] = "200"
            f_resp = _http_get_with_retry(
                "https://apis.data.go.kr/1613000/BldRgstHubService/getBrFlrOulnInfo",
                params=f_params,
                timeout=API_TIMEOUT_SECONDS,
                max_attempts=2,
            )
            if f_resp.ok:
                f_items, _ = _parse_data_go_kr_items(f_resp)
                for fi in f_items:
                    if dong.strip() and fi.get("dongNm") and not _match_unit(str(fi.get("dongNm", "")), dong):
                        continue
                    floor_rows.append(
                        {
                            "동": str(fi.get("dongNm", "")).strip() or "-",
                            "층구분": str(fi.get("flrGbCdNm", "")).strip() or "-",
                            "층명": str(fi.get("flrNoNm", "")).strip() or "-",
                            "주구조": str(fi.get("strctCdNm") or fi.get("etcStrct") or "-").strip(),
                            "주용도": str(fi.get("mainPurpsCdNm") or fi.get("etcPurps") or "-").strip(),
                            "세부용도": str(fi.get("etcPurps", "")).strip() or "-",
                            "면적(㎡)": _clean_num_str(fi.get("area", "")) or "-",
                            "구분": str(fi.get("mainAtchGbCdNm", "")).strip() or "-",
                        }
                    )
        except Exception:
            pass

        # 4) 전유부 조회 (동/호수 입력 시 매칭 + 전체 전유부 목록 보관)
        unit_info: dict[str, str] = {}
        all_expos_rows: list[dict[str, str]] = []
        try:
            expos_url = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
            expos_params = dict(base_params)
            expos_params["numOfRows"] = "200"
            if dong.strip():
                expos_params["dongNm"] = dong.strip()
            if ho.strip():
                expos_params["hoNm"] = ho.strip()

            e_resp = _http_get_with_retry(expos_url, params=expos_params, timeout=API_TIMEOUT_SECONDS, max_attempts=2)
            e_items: list[dict[str, Any]] = []
            if e_resp.ok:
                e_items, _ = _parse_data_go_kr_items(e_resp)
                if not e_items and (dong.strip() or ho.strip()):
                    fallback_params = dict(base_params)
                    fallback_params["numOfRows"] = "300"
                    e_resp2 = requests.get(expos_url, params=fallback_params, timeout=API_TIMEOUT_SECONDS)
                    if e_resp2.ok:
                        e_items, _ = _parse_data_go_kr_items(e_resp2)

            if e_items:
                for er in e_items[:150]:
                    all_expos_rows.append(
                        {
                            "동": str(er.get("dongNm", "")).strip() or "-",
                            "호": str(er.get("hoNm", "")).strip() or "-",
                            "층": str(er.get("flrNoNm", "")).strip() or "-",
                            "전유/공용": str(er.get("exposPubuseGbCdNm", "")).strip() or "-",
                            "주용도": str(er.get("mainPurpsCdNm") or er.get("etcPurps") or "-").strip(),
                            "구조": str(er.get("strctCdNm") or er.get("etcStrct") or "-").strip(),
                            "면적(㎡)": _clean_num_str(er.get("area", "")) or "-",
                        }
                    )

                if dong.strip() or ho.strip():
                    matched_rows = [
                        r
                        for r in e_items
                        if _match_unit(str(r.get("dongNm", "")), dong) and _match_unit(str(r.get("hoNm", "")), ho)
                    ]
                    excl_rows = [
                        r for r in matched_rows if "전유" in str(r.get("exposPubuseGbCdNm", ""))
                    ] or matched_rows
                    if excl_rows:
                        total_excl = 0.0
                        for r in excl_rows:
                            try:
                                total_excl += float(str(r.get("area", "0")).replace(",", "") or 0)
                            except ValueError:
                                pass
                        first_u = excl_rows[0]
                        u_dong = str(first_u.get("dongNm", "")).strip() or dong.strip()
                        u_ho = str(first_u.get("hoNm", "")).strip() or ho.strip()
                        part_label = " ".join(p for p in (u_dong, u_ho) if p).strip()
                        unit_info = {
                            "동호수": part_label,
                            "전용면적": _clean_num_str(total_excl),
                            "전유용도": str(first_u.get("mainPurpsCdNm") or first_u.get("etcPurps") or "").strip(),
                            "전유구조": str(first_u.get("strctCdNm") or first_u.get("etcStrct") or "").strip(),
                            "해당층": str(first_u.get("flrNoNm", "")).strip(),
                        }
        except Exception:
            pass

        title_all_summary = [
            {
                "동명칭": str(ti.get("dongNm", "")).strip() or "-",
                "건물명": str(ti.get("bldNm", "")).strip() or "-",
                "주용도": str(ti.get("mainPurpsCdNm") or ti.get("etcPurps") or "-").strip(),
                "주구조": str(ti.get("strctCdNm") or ti.get("etcStrct") or "-").strip(),
                "연면적(㎡)": _clean_num_str(ti.get("totArea", "")) or "-",
                "지상/지하": f"{ti.get('grndFlrCnt', '0')}/{ti.get('ugrndFlrCnt', '0')}층",
                "사용승인일": _format_yyyymmdd(ti.get("useAprDay", "")) or "-",
            }
            for ti in title_items
        ]

        detail = {
            "violation_status": violation_flag,
            "title_kv_rows": _to_labeled_kv_rows(chosen_title, BUILDING_TITLE_FIELD_LABELS),
            "title_all_rows": title_all_summary,
            "basis_kv_rows": _to_labeled_kv_rows(basis_items[0], BUILDING_TITLE_FIELD_LABELS) if basis_items else [],
            "floor_rows": floor_rows,
            "expos_rows": all_expos_rows,
        }

        return {
            "ok": True,
            "error": "",
            "title_info": title_info,
            "unit_info": unit_info,
            "detail": detail,
        }
    except requests.Timeout:
        return {
            "ok": False,
            "error": "공공데이터포털 건축물대장 API 응답 시간이 초과되었습니다. 잠시 후 다시 시도해 주세요.",
            "title_info": {},
            "unit_info": {},
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": _friendly_http_error("공공데이터포털(국토교통부 건축HUB) 건축물대장", exc),
            "title_info": {},
            "unit_info": {},
            "detail": {},
        }


def query_public_ledgers(
    address: str,
    vworld_api_key: str,
    data_go_kr_api_key: str,
    dong: str = "",
    ho: str = "",
) -> dict[str, Any]:
    """주소 -> PNU 변환 -> 토지대장 + 건축물대장을 순차 조회해 통합 결과를 반환한다."""
    pnu_res = resolve_address_to_pnu(address, vworld_api_key)
    if not pnu_res.get("ok"):
        return {
            "ok": False,
            "pnu_info": pnu_res,
            "land_res": {"ok": False, "error": pnu_res.get("error", ""), "data": {}},
            "building_res": {"ok": False, "error": pnu_res.get("error", ""), "title_info": {}, "unit_info": {}},
            "error": pnu_res.get("error", "주소 변환 실패"),
        }

    if pnu_res.get("vworld_blocked"):
        land_res = {
            "ok": False,
            "vworld_blocked": True,
            "error": (
                "브이월드 토지대장 API는 해외 클라우드 IP(Streamlit Cloud) 접속이 제한되어 있습니다. "
                "아래 '토지이음 바로가기'에서 지적도·토지대장을 바로 확인하시거나 데스크탑 PC에서 조회해 주세요."
            ),
            "data": {},
            "detail": {},
        }
    else:
        land_res = fetch_vworld_land_ledger(pnu_res["pnu"], vworld_api_key)

    bldg_res = fetch_building_hub_ledger(
        sigungu_cd=pnu_res["sigungu_cd"],
        bjdong_cd=pnu_res["bjdong_cd"],
        plat_gb_cd=pnu_res["plat_gb_cd"],
        bun=pnu_res["bun"],
        ji=pnu_res["ji"],
        data_go_kr_api_key=data_go_kr_api_key,
        dong=dong,
        ho=ho,
    )

    overall_ok = bool(land_res.get("ok") or bldg_res.get("ok"))
    return {
        "ok": overall_ok,
        "pnu_info": pnu_res,
        "land_res": land_res,
        "building_res": bldg_res,
        "error": "" if overall_ok else (bldg_res.get("error") or land_res.get("error") or "조회 결과가 없습니다."),
    }


def parse_registry_pdf(pdf_bytes: bytes) -> dict[str, Any]:
    """③ 등기부등본 PDF에서 pypdf로 텍스트를 추출하고 소재지·소유자(갑구)·주요 권리관계 키워드를 요약한다."""
    if not pdf_bytes:
        return {"ok": False, "error": "업로드된 PDF 파일이 비어 있습니다."}

    try:
        from pypdf import PdfReader
    except ImportError:
        return {
            "ok": False,
            "error": "`pypdf` 패키지가 설치되어 있지 않습니다. `requirements.txt`를 확인하거나 `pip install pypdf`를 실행해 주세요.",
        }

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        page_texts: list[str] = []
        for idx, page in enumerate(reader.pages, 1):
            txt = page.extract_text() or ""
            page_texts.append(txt)
        full_text = "\n".join(page_texts).strip()
        if not full_text:
            return {
                "ok": False,
                "error": (
                    "PDF에서 텍스트를 추출하지 못했습니다(스캔된 이미지형 PDF일 수 있습니다). "
                    "인터넷등기소에서 전자발급(열람용/발급용) PDF 원본을 업로드하거나, "
                    "상단 '증빙서류 촬영·AI 자동 채우기'를 이용해 주세요."
                ),
            }

        lines = [re.sub(r"\s+", " ", ln).strip() for ln in full_text.splitlines() if ln.strip()]

        # 1) 부동산 구분 및 소재지 추출
        prop_kind = ""
        address = ""
        for ln in lines[:40]:
            m_addr = re.search(r"\[(토지|건물|집합건물)\]\s*(.+)", ln)
            if m_addr:
                prop_kind = m_addr.group(1)
                address = m_addr.group(2).strip()
                break
        if not address:
            for ln in lines[:40]:
                if re.search(r"(특별시|광역시|특별자치시|특별자치도|경기도|강원|충청|전라|경상|제주)\s+\S+", ln):
                    address = ln
                    break

        # 2) 갑구 / 을구 구간 분리
        gap_text = full_text
        eul_text = ""
        m_eul = re.search(r"【\s*을\s*구\s*】", full_text)
        m_gap = re.search(r"【\s*갑\s*구\s*】", full_text)
        if m_gap and m_eul and m_eul.start() > m_gap.start():
            gap_text = full_text[m_gap.start() : m_eul.start()]
            eul_text = full_text[m_eul.start() :]
        elif m_eul:
            eul_text = full_text[m_eul.start() :]

        # 3) 소유자(갑구) 추출 — '소유자 홍길동 750101-*******' 또는 '공유자 ...' 패턴
        owners: list[str] = []
        for m_own in re.finditer(
            r"(?:소유자|공유자|수탁자)\s+([가-힣A-Za-z0-9\(\)주식회사유한회사재단법인사회복지법인·\s]{2,28}?)(?:\s+(\d{6}-\*{5,7}|\d{6}-\d{7}|\d{6}-\d{6}|\d{3}-\d{2}-\d{5})|\s+지분|\n|$)",
            gap_text,
        ):
            name = re.sub(r"\s+", " ", m_own.group(1)).strip(" ,.")
            rrn_or_id = (m_own.group(2) or "").strip()
            if name and len(name) >= 2 and name not in ("소유자", "공유자"):
                entry = f"{name} ({rrn_or_id})" if rrn_or_id else name
                if entry not in owners:
                    owners.append(entry)

        # 주요 등기사항 요약 섹션에 소유자가 정리되어 있는 경우 보완
        summary_owners: list[str] = []
        m_sum = re.search(r"주요\s*등기사항\s*요약.*", full_text, flags=re.DOTALL)
        if m_sum:
            sum_txt = m_sum.group(0)
            for m_so in re.finditer(r"([가-힣]{2,6})\s*\(소유자\)\s*(\d{6}-\*{5,7})?", sum_txt):
                nm = m_so.group(1).strip()
                rid = (m_so.group(2) or "").strip()
                ent = f"{nm} ({rid})" if rid else nm
                if ent not in summary_owners:
                    summary_owners.append(ent)

        final_owners = summary_owners or owners[-3:]
        primary_owner_name = ""
        if final_owners:
            primary_owner_name = re.sub(r"\s*\(.*\)$", "", final_owners[-1]).strip()

        # 4) 주요 권리관계 키워드 탐지 및 발췌
        keyword_specs = [
            ("근저당권", "notice", r"근저당권(?:설정|이전|변경)?"),
            ("전세권", "notice", r"전세권(?:설정|이전|변경)?"),
            ("임차권등기", "danger", r"임차권등기(?:명령)?|주택임차권|상가임차권"),
            ("압류", "danger", r"(?<![가])압류"),
            ("가압류", "danger", r"가압류"),
            ("가처분", "danger", r"가처분"),
            ("경매개시결정", "danger", r"(?:임의|강제)?경매개시결정"),
            ("신탁", "danger", r"신탁(?:등기|원부)?"),
            ("가등기", "danger", r"(?:소유권이전청구권)?가등기"),
            ("지상권", "notice", r"지상권"),
        ]

        detected_rights: list[dict[str, Any]] = []
        risk_flags: list[str] = []
        for label, level, pat in keyword_specs:
            matches = [ln for ln in lines if re.search(pat, ln)]
            if matches:
                detected_rights.append(
                    {
                        "keyword": label,
                        "level": level,
                        "count": len(matches),
                        "samples": matches[:3],
                    }
                )
                if level == "danger":
                    risk_flags.append(label)

        # 채권최고액 추출 (을구 또는 전체 텍스트)
        bond_amounts: list[int] = []
        search_bond_src = eul_text or full_text
        for m_b in re.finditer(r"채권최고액\s*(?:금\s*)?([0-9,]+)\s*원", search_bond_src):
            digits = m_b.group(1).replace(",", "")
            if digits.isdigit():
                val = int(digits)
                if val > 0:
                    bond_amounts.append(val)

        return {
            "ok": True,
            "error": "",
            "page_count": len(reader.pages),
            "prop_kind": prop_kind,
            "address": address,
            "owners": final_owners,
            "primary_owner_name": primary_owner_name,
            "detected_rights": detected_rights,
            "risk_flags": risk_flags,
            "bond_amounts": bond_amounts,
            "max_bond_total": sum(bond_amounts) if bond_amounts else 0,
            "raw_preview": full_text[:3000],
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"등기부등본 PDF 분석 중 오류가 발생했습니다: {type(exc).__name__}: {exc}",
        }
