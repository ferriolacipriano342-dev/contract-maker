"""별도 특약 문서(.txt / .docx / .pdf / .hwpx) 파싱 및 조항 자동 분리 유틸리티.

- .txt : UTF-8(BOM 포함) 및 CP949/EUC-KR 인코딩 자동 판별
- .docx: python-docx 기반 문단(및 표) 텍스트 추출
- .pdf : pypdf 기반 전체 페이지 텍스트 추출
- .hwpx: 파이썬 기본 내장 zipfile + xml.etree.ElementTree로 Contents/section*.xml 텍스트 추출
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any


SUPPORTED_CLAUSE_EXTENSIONS = ("docx", "hwpx", "pdf", "txt")

# 번호/조항 시작 패턴 (예: "1.", "2)", "(3)", "①", "제1조", "제2항", "특약1.", "•", "-", "▪", "※")
_CLAUSE_START_RE = re.compile(
    r"^\s*(?:"
    r"제\s*\d+\s*[조항](?:\s*[\(\[【][^\)\]】]{1,40}[\)\]】])?"
    r"|특약\s*\d+\s*[\.\):]?"
    r"|\d{1,2}\s*[\.\)]"
    r"|\(\d{1,2}\)"
    r"|[①-⑳]"
    r"|[•▪▫■□▶▷◆◇●○※]"
    r"|[-*]\s+"
    r")\s*"
)

# 단순 숫자/불릿 접두어만 제거할 때 사용 (제1조(제목) 같은 조항명은 보존)
_STRIP_PLAIN_PREFIX_RE = re.compile(
    r"^\s*(?:\d{1,2}\s*[\.\)]|\(\d{1,2}\)|[①-⑳]|[•▪▫■□▶▷◆◇●○※]|[-*])\s+"
)

# 문서 제목/머리말 등 특약 조항이 아닌 짧은 헤더 줄 판별
_DOC_TITLE_ONLY_RE = re.compile(
    r"^\s*[\[\(<【]?\s*(?:특\s*약\s*사\s*항|별\s*지\s*특\s*약(?:\s*사\s*항)?|추\s*가\s*특\s*약(?:\s*사\s*항)?|계\s*약\s*특\s*약(?:\s*사\s*항)?)\s*[\]\)>】]?\s*$"
)


def _natural_section_key(name: str) -> tuple[int, str]:
    m = re.search(r"section(\d+)\.xml$", name, flags=re.IGNORECASE)
    return (int(m.group(1)) if m else 9999, name.lower())


def _extract_text_from_txt(file_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return file_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return file_bytes.decode("utf-8", errors="replace")


def _extract_text_from_docx(file_bytes: bytes) -> str:
    from docx import Document  # type: ignore

    doc = Document(io.BytesIO(file_bytes))
    lines: list[str] = []
    seen: set[str] = set()

    for para in doc.paragraphs:
        txt = (para.text or "").strip()
        if txt:
            lines.append(txt)
            seen.add(txt)

    # 표(table) 안에 특약이 정리된 Word 문서도 함께 지원
    for tbl in doc.tables:
        for row in tbl.rows:
            row_cells: list[str] = []
            for cell in row.cells:
                c_txt = " ".join((cell.text or "").split()).strip()
                if c_txt and c_txt not in row_cells:
                    row_cells.append(c_txt)
            if not row_cells:
                continue
            joined = " ".join(row_cells).strip()
            if joined and joined not in seen:
                lines.append(joined)
                seen.add(joined)

    return "\n".join(lines)


def _extract_text_from_pdf(file_bytes: bytes) -> str:
    from pypdf import PdfReader  # type: ignore

    reader = PdfReader(io.BytesIO(file_bytes))
    page_texts: list[str] = []
    for page in reader.pages:
        try:
            t = (page.extract_text() or "").strip()
        except Exception:
            t = ""
        if t:
            page_texts.append(t)
    return "\n".join(page_texts)


def _extract_text_from_hwpx(file_bytes: bytes) -> str:
    """외부 패키지 없이 zipfile + xml.etree.ElementTree로 HWPX(Contents/section*.xml) 텍스트를 추출한다."""
    paragraphs: list[str] = []
    with zipfile.ZipFile(io.BytesIO(file_bytes), "r") as zf:
        section_files = [
            name
            for name in zf.namelist()
            if re.match(r"^contents/section\d+\.xml$", name, flags=re.IGNORECASE)
        ]
        section_files.sort(key=_natural_section_key)
        if not section_files:
            raise ValueError("HWPX 내부에서 본문 파일(Contents/section*.xml)을 찾을 수 없습니다.")

        for sec_name in section_files:
            xml_bytes = zf.read(sec_name)
            root = ET.fromstring(xml_bytes)

            sec_paras: list[str] = []
            for elem in root.iter():
                local_tag = elem.tag.rsplit("}", 1)[-1]
                if local_tag == "p":
                    t_chunks: list[str] = []
                    for sub in elem.iter():
                        sub_tag = sub.tag.rsplit("}", 1)[-1]
                        if sub_tag == "t" and sub.text:
                            t_chunks.append(sub.text)
                    line = "".join(t_chunks).strip()
                    if line:
                        sec_paras.append(line)

            if sec_paras:
                paragraphs.extend(sec_paras)
            else:
                # <p> 구조가 특이한 경우 모든 <t> 노드 폴백
                fallback_chunks = [
                    elem.text.strip()
                    for elem in root.iter()
                    if elem.tag.rsplit("}", 1)[-1] == "t" and elem.text and elem.text.strip()
                ]
                if fallback_chunks:
                    paragraphs.append(" ".join(fallback_chunks))

    return "\n".join(paragraphs)


def split_text_into_clauses(raw_text: str) -> list[str]:
    """추출된 텍스트를 번호(1., 2., 제1조 등) 또는 줄바꿈 기준으로 특약 조항 리스트로 분리한다."""
    if not raw_text or not raw_text.strip():
        return []

    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in normalized.split("\n")]
    lines = [ln for ln in raw_lines if ln and not _DOC_TITLE_ONLY_RE.match(ln)]
    if not lines:
        return []

    # 번호/조항 마커로 시작하는 줄이 2개 이상이면 번호 기준으로 묶고, 이어지는 설명 줄은 직전 조항에 결합
    marker_hits = sum(1 for ln in lines if _CLAUSE_START_RE.match(ln))
    grouped: list[str] = []
    if marker_hits >= 2:
        current = ""
        for ln in lines:
            if _CLAUSE_START_RE.match(ln):
                if current:
                    grouped.append(current)
                current = ln
            else:
                if current:
                    current = f"{current} {ln}"
                else:
                    current = ln
        if current:
            grouped.append(current)
    else:
        grouped = list(lines)

    # 각 조항의 단순 숫자/불릿 접두어 정리(순서 이동 ▲/▼ 및 자동 재번호와 자연스럽게 연동)
    cleaned_clauses: list[str] = []
    for item in grouped:
        text = item.strip()
        if not text:
            continue
        # "제1조..." 는 그대로 보존, "1. " / "2) " / "(1) " / "① " / "- " 등 단순 번호·기호만 제거
        if not re.match(r"^\s*제\s*\d+\s*[조항]", text):
            stripped = _STRIP_PLAIN_PREFIX_RE.sub("", text, count=1).strip()
            if stripped:
                text = stripped
        if len(text) >= 2:
            cleaned_clauses.append(text)

    return cleaned_clauses


def parse_clause_file(filename: str, file_bytes: bytes) -> dict[str, Any]:
    """업로드된 특약 문서(.docx / .hwpx / .pdf / .txt)에서 특약 조항 목록을 추출한다."""
    if not file_bytes:
        return {"ok": False, "clauses": [], "raw_text": "", "error": "업로드된 파일이 비어 있습니다."}

    ext = Path(filename or "").suffix.lower().lstrip(".")
    if ext not in SUPPORTED_CLAUSE_EXTENSIONS:
        return {
            "ok": False,
            "clauses": [],
            "raw_text": "",
            "error": f"지원하지 않는 파일 형식(.{ext or '알 수 없음'})입니다. .docx, .hwpx, .pdf, .txt 파일을 업로드해 주세요.",
        }

    try:
        if ext == "txt":
            raw_text = _extract_text_from_txt(file_bytes)
        elif ext == "docx":
            raw_text = _extract_text_from_docx(file_bytes)
        elif ext == "pdf":
            raw_text = _extract_text_from_pdf(file_bytes)
        else:
            raw_text = _extract_text_from_hwpx(file_bytes)

        clauses = split_text_into_clauses(raw_text)
        if not clauses:
            return {
                "ok": False,
                "clauses": [],
                "raw_text": raw_text,
                "error": "문서에서 추출할 수 있는 텍스트 특약 조항을 찾지 못했습니다. (스캔 이미지 PDF의 경우 상단 증빙 AI 추출을 이용해 주세요.)",
            }

        return {
            "ok": True,
            "clauses": clauses,
            "raw_text": raw_text,
            "file_type": ext.upper(),
            "error": "",
        }
    except zipfile.BadZipFile:
        return {
            "ok": False,
            "clauses": [],
            "raw_text": "",
            "error": "올바른 HWPX(ZIP) 파일 형식이 아닙니다. 한글에서 '한글 문서(*.hwpx)'로 다시 저장해 주세요.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "clauses": [],
            "raw_text": "",
            "error": f"문서 분석 중 오류가 발생했습니다: {type(exc).__name__}: {exc}",
        }
