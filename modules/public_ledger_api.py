"""브이월드·공공데이터포털 공적장부 조회 및 등기부등본 PDF 파싱 독립 모듈.

- 모든 API 키는 st.secrets (또는 로컬 .streamlit/secrets.toml / 환경변수)에서만 안전하게 읽는다.
- 키 미등록·네트워크 오류·XML 오류 응답 등 모든 예외를 내부 처리해 앱 중단을 방지한다.
"""

from __future__ import annotations

import io
import os
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
SECRETS_TOML_PATH = BASE_DIR / ".streamlit" / "secrets.toml"
API_TIMEOUT_SECONDS = 12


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
    resp = requests.get(url, params=params, timeout=API_TIMEOUT_SECONDS)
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
    resp = requests.get(url, params=params, timeout=API_TIMEOUT_SECONDS)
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
    resp = requests.get(url, params=params, timeout=API_TIMEOUT_SECONDS)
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
        return {
            "ok": False,
            "error": "VWORLD_API_KEY가 등록되지 않았습니다. Streamlit Secrets에 브이월드 인증키를 등록해 주세요.",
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
            # 도로명 검색으로 좌표만 얻은 경우 역지오코딩으로 정확한 지번 PNU 확보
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
            "parcel_addr": parcel_addr or query,
            "road_addr": road_addr,
            **parts,
        }
    except requests.Timeout:
        return {"ok": False, "error": "브이월드 주소 변환 서버 응답이 지연되고 있습니다. 잠시 후 다시 시도해 주세요."}
    except Exception as exc:
        return {"ok": False, "error": f"브이월드 주소/PNU 변환 중 오류가 발생했습니다: {type(exc).__name__}: {exc}"}


def fetch_vworld_land_ledger(pnu: str, vworld_api_key: str) -> dict[str, Any]:
    """② 브이월드 국가중점 API(토지임야목록조회)로 토지대장 정보(지목·면적·대장구분)를 조회한다."""
    if not pnu or len(pnu) != 19:
        return {"ok": False, "error": "유효한 19자리 PNU가 없어 토지대장을 조회할 수 없습니다.", "data": {}}
    if not vworld_api_key:
        return {"ok": False, "error": "VWORLD_API_KEY가 설정되지 않았습니다.", "data": {}}

    try:
        url = "https://api.vworld.kr/ned/data/ladfrlList"
        params = {
            "pnu": pnu,
            "format": "json",
            "numOfRows": "10",
            "pageNo": "1",
            "key": vworld_api_key,
        }
        resp = requests.get(url, params=params, timeout=API_TIMEOUT_SECONDS)
        resp.raise_for_status()
        payload = resp.json()

        # 브이월드 응답 구조: {"ladfrlVOList": {"ladfrlVOList": [...]}} 또는 에러 메시지
        vo_wrap = payload.get("ladfrlVOList") or {}
        if isinstance(vo_wrap, dict) and vo_wrap.get("message") and not vo_wrap.get("ladfrlVOList"):
            return {"ok": False, "error": f"브이월드 토지대장 조회 응답: {vo_wrap.get('message')}", "data": {}}

        rows = vo_wrap.get("ladfrlVOList") if isinstance(vo_wrap, dict) else []
        if isinstance(rows, dict):
            rows = [rows]
        if not rows:
            return {"ok": False, "error": "해당 PNU에 대한 토지대장 정보가 조회되지 않았습니다.", "data": {}}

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
        return {"ok": True, "error": "", "data": parsed}
    except requests.Timeout:
        return {"ok": False, "error": "브이월드 토지대장 API 응답 시간이 초과되었습니다.", "data": {}}
    except Exception as exc:
        return {"ok": False, "error": f"토지대장 조회 중 오류 발생: {type(exc).__name__}: {exc}", "data": {}}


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
        # 1) 표제부 조회
        title_url = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
        t_resp = requests.get(title_url, params=base_params, timeout=API_TIMEOUT_SECONDS)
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

        # 2) 전유부 조회 (동/호수 입력 시 또는 집합건물 전용면적 확인)
        unit_info: dict[str, str] = {}
        if dong.strip() or ho.strip():
            expos_url = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
            expos_params = dict(base_params)
            expos_params["numOfRows"] = "200"
            if dong.strip():
                expos_params["dongNm"] = dong.strip()
            if ho.strip():
                expos_params["hoNm"] = ho.strip()

            e_resp = requests.get(expos_url, params=expos_params, timeout=API_TIMEOUT_SECONDS)
            if e_resp.ok:
                e_items, _ = _parse_data_go_kr_items(e_resp)
                # 파라미터 필터로 못 찾았으면 전체 200건에서 유연 매칭 재시도
                if not e_items and (dong.strip() or ho.strip()):
                    fallback_params = dict(base_params)
                    fallback_params["numOfRows"] = "300"
                    e_resp2 = requests.get(expos_url, params=fallback_params, timeout=API_TIMEOUT_SECONDS)
                    if e_resp2.ok:
                        e_items, _ = _parse_data_go_kr_items(e_resp2)

                matched_rows = [
                    r
                    for r in e_items
                    if _match_unit(str(r.get("dongNm", "")), dong) and _match_unit(str(r.get("hoNm", "")), ho)
                ]
                # 전유 부분 합산 (전유/공용 중 '전유' 행 우선)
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

        return {
            "ok": True,
            "error": "",
            "title_info": title_info,
            "unit_info": unit_info,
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
            "error": f"건축물대장 조회 중 오류 발생: {type(exc).__name__}: {exc}",
            "title_info": {},
            "unit_info": {},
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
