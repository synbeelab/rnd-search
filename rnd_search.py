#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R&D 과제공고 서베이 — IRIS + BRIC, 화공·생공·바이오 분야 필터.

SynBEE Lab(고려대 화공생명공학과)용 경량 R&D 공고 수집기.

두 개의 소스에서 현재 접수중/접수예정 과제공고를 모아
화공-생명-바이오 분야로 필터링한 뒤, 마감일 순으로 정렬한
Markdown 리포트와 원자료 JSONL을 만든다.

  IRIS  범부처통합연구지원시스템 (iris.go.kr)
        - JSON API. 기술분야(techFild)/전문기관(sorgnId) 서버측 필터 지원.
        - NRF(연구재단)·KEIT(산기평)·IPET(농기평)·KHIDI(보산진) 등
          거의 모든 부처 R&D 공고가 여기로 통합됨.
  BRIC  생물학연구정보센터 Bio일정>공고 (ibric.org)
        - JSON API. 생명과학 분야로 사전 필터된 공고 게시판(boardNo=31).
        - WAF(TLS 지문 검사) 때문에 curl_cffi(Safari 위장)가 필요.

사용 예:
  python rnd_search.py                     # 기본: 접수중+접수예정, 화공·생공·바이오
  python rnd_search.py --status ing        # 접수중만
  python rnd_search.py --fields LA EC      # 생명과학·화공만
  python rnd_search.py --agencies NRF KHIDI  # 특정 전문기관만(IRIS)
  python rnd_search.py --no-bric           # IRIS만
  python rnd_search.py -o survey_20260728  # 출력 파일명 접두어 지정

의존성: curl_cffi>=0.15 권장(없으면 urllib 폴백 — BRIC는 차단될 수 있음).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# 설정 (코드표는 2026-07-28 IRIS ListView HTML에서 검증)
# ---------------------------------------------------------------------------

# IRIS 기술분야(techFild) 코드 → 라벨
FIELD_LABELS = {
    "NA": "수학", "NB": "물리학", "NC": "화학",
    "ND": "지구과학", "LA": "생명과학", "LB": "농림수산식품",
    "LC": "보건의료", "EA": "기계", "EB": "재료", "EC": "화공",
    "ED": "전기/전자", "EE": "정보/통신", "EF": "에너지/자원",
    "EG": "원자력", "EH": "환경", "EI": "건설/교통",
}

# "화공-생공-바이오"의 기술분야 집합(서버측 techFild 필터용, --fields로 명시할 때만 사용).
# 주의: IRIS 공고 대부분은 techFild 태그가 비어 있어(2026-07 확인, 접수중 16건 전부 무태그)
# 서버 필터를 걸면 NRF 기초연구·신약개발재단·보건산업 공고까지 걸러진다.
# 그래서 기본값은 '필터 없음'이고, 분야 선별은 아래 키워드+기관 기반 클라이언트 태깅으로 한다.
DEFAULT_FIELDS = ["EC", "NC", "LA", "LB", "LC"]  # 화공·화학·생명과학·농림식품·보건의료

# IRIS 전문기관(sorgnId) — 자주 쓰는 별칭 → 코드
AGENCY_CODES = {
    "NRF": "10001",     # 한국연구재단
    "KEIT": "10005",    # 한국산업기술기획평가원 (ITECH / 산기평)
    "ITECH": "10005",
    "KHIDI": "10008",   # 한국보건산업진흥원 (보산진)
    "IPET": "10011",    # 농림식품기술기획평가원 (농기평)
    "KISTEP": "10000",
    "IITP": "10004",
    "TIPA": "10003",    # 중소기업기술정보진흥원
    "KIAT": "10006",    # 한국산업기술진흥원
    "KETEP": "10007",   # 한국에너지기술평가원
    "KEITI": "10012",   # 한국환경산업기술원
    "RDA": "10009",     # 농촌진흥청
    "KOAT": "10024",    # 한국농업기술진흥원
    "NCC": "10032",     # 국립암센터
}

# SynBEE 관련도 키워드(제목/분야 매칭용)
CORE_KEYWORDS = [
    "합성생물학", "대사공학", "효소", "바이오파운드리", "미생물", "균주",
    "천연물", "발효", "마이크로바이옴", "세포공장", "생물전환", "생촉매",
    "단백질공학", "유전자회로", "바이오소재", "그린바이오", "화이트바이오",
    "바이오파운드리", "생물공정", "정밀발효", "바이오매뉴팩처링",
]
RELATED_KEYWORDS = [
    "바이오", "생명", "생물", "유전자", "세포", "단백질", "효소",
    "화학", "화공", "소재", "신약", "백신", "항체", "배양", "대사",
    "게놈", "유전체", "미생물", "제약", "헬스", "친환경", "의약",
    "농업", "농생명", "식품", "천연물", "발효", "감염", "면역", "항생",
]

# 기관명(전문기관/부처)에 이 문자열이 있으면 본질적으로 바이오 계열 → 최소 '관련'
BIO_AGENCY_KW = [
    "보건", "농림", "농업", "농촌", "농식품", "신약", "의료기기",
    "재생의료", "암센터", "해양수산", "식품의약품", "질병관리",
    "임업", "생명", "바이오",
]

# 실데이터가 아닌 테스트/샘플 공고 제외용
JUNK_MARKERS = ["(TEST)", "(test)", "테스트입니다", "샘플공고"]

# 교육/연수성 공고 제외용(기본 제외). 시상·학술상은 유지하므로 '상' 계열은 넣지 않는다.
# '교육부'(부처)·'인력양성'(사업)은 오탐이라 넣지 않는다.
EDU_MARKERS = [
    "교육생 모집", "교육생모집", "수강생 모집", "수강생모집",
    "교육 프로그램", "교육프로그램", "교육과정", "교육생 선발",
    "따라잡기", "아카데미", "강좌", "실습교육", "온라인교육",
    "교육 개최", "교육개최", "연수생 모집", "부트캠프", "워크숍 참가자",
    "교육 안내", "교육안내",
]

IRIS_BASE = "https://www.iris.go.kr"
IRIS_LIST = IRIS_BASE + "/contents/retrieveBsnsAncmBtinSituList.do"
IRIS_LISTVIEW = IRIS_BASE + "/contents/retrieveBsnsAncmBtinSituListView.do"
IRIS_DETAIL = IRIS_BASE + "/contents/retrieveBsnsAncmView.do?ancmId={id}"

BRIC_HOST = "https://www.ibric.org"
BRIC_PRIME = BRIC_HOST + "/bric/bioschedule/bioschedule.do"
BRIC_BOARD_NO = 31  # Bio일정 > 공고
BRIC_LIST = BRIC_HOST + "/_custom/bric/_common/board/index/{no}.do?mode=new_list"
BRIC_DETAIL = BRIC_HOST + "/bric/bioschedule/bio-schedule-notice.do?mode=view&articleNo={id}"

DELAY = 0.4  # 요청 사이 예의상 지연(초)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# IRIS ancmPrg 코드
PRG = {"ing": "ancmIng", "pre": "ancmPre", "end": "ancmEnd"}


# ---------------------------------------------------------------------------
# HTTP 세션 — curl_cffi(Safari TLS 위장) 우선, 실패 시 urllib 폴백
# ---------------------------------------------------------------------------

class Http:
    """curl_cffi 우선, 없으면 urllib. get/post_json 제공."""

    def __init__(self) -> None:
        try:
            from curl_cffi import requests as cr  # noqa: PLC0415
            self._sess = cr.Session(impersonate="safari")
            self.backend = "curl_cffi"
        except ImportError:
            self._sess = None
            self.backend = "urllib"
            print("[!] curl_cffi 미설치 → urllib 폴백. BRIC는 WAF에 차단될 수 있음.\n"
                  "    권장:  python -m pip install curl_cffi", file=sys.stderr)

    def get(self, url: str, headers: dict | None = None) -> str:
        return self._request("GET", url, None, headers)

    def post(self, url: str, data, headers: dict | None = None) -> str:
        return self._request("POST", url, data, headers)

    def _request(self, method: str, url: str, data, headers: dict | None) -> str:
        hdr = {"User-Agent": UA}
        if headers:
            hdr.update(headers)
        if self._sess is not None:  # curl_cffi
            r = (self._sess.get(url, headers=hdr, timeout=30) if method == "GET"
                 else self._sess.post(url, data=data, headers=hdr, timeout=30))
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code} @ {url[:70]}")
            return r.text
        # urllib 폴백
        import urllib.parse
        import urllib.request
        body = None
        if data is not None:
            body = urllib.parse.urlencode(data, doseq=True).encode()
        req = urllib.request.Request(url, data=body, headers=hdr, method=method)
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status} @ {url[:70]}")
            return resp.read().decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# 공통 유틸
# ---------------------------------------------------------------------------

def norm_date(s: str) -> str:
    """'2026.03.01' / '2026-3-1' → '2026-03-01'. 파싱 실패 시 원문 반환."""
    s = (s or "").strip()
    m = re.search(r"(\d{4})[.\-/\s]+(\d{1,2})[.\-/\s]+(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s


def d_day(end: str, today: _dt.date) -> int | None:
    """마감일까지 남은 일수. 파싱 실패 시 None."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", end or "")
    if not m:
        return None
    try:
        due = _dt.date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None
    return (due - today).days


def is_junk(title: str) -> bool:
    """IRIS 테스트/샘플 공고 여부."""
    return any(m in (title or "") for m in JUNK_MARKERS)


def is_education(title: str) -> bool:
    """교육/연수성 공고 여부(시상·학술상 제외 규칙 아님 — 그건 유지)."""
    return any(m in (title or "") for m in EDU_MARKERS)


def relevance(title: str, field: str, agency: str = "") -> str:
    """제목·분야·기관을 SynBEE 관점에서 핵심/관련/기타로 태깅.

    IRIS 공고는 기술분야 태그가 대부분 비어 있으므로 제목 키워드가 1차 신호이며,
    바이오 전담 전문기관(보건산업진흥원·농기평·신약개발재단 등)이 발주한 공고는
    분야 태그가 없어도 최소 '관련'으로 끌어올린다.
    """
    text = f"{title} {field}"
    if any(k in text for k in CORE_KEYWORDS):
        return "핵심"
    if any(k in text for k in RELATED_KEYWORDS):
        return "관련"
    if any(k in (agency or "") for k in BIO_AGENCY_KW):
        return "관련"
    return "기타"


# ---------------------------------------------------------------------------
# IRIS 크롤러
# ---------------------------------------------------------------------------

def iris_crawl(http: Http, programs, field_codes, agency_ids,
               max_pages: int, today: _dt.date) -> list[dict]:
    """IRIS 사업공고를 프로그램/기술분야/전문기관 필터로 수집."""
    http.get(IRIS_BASE + "/main.do")  # 세션 프라이밍(쿠키 발급)
    hdr = {
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Referer": IRIS_LISTVIEW,
    }
    out: list[dict] = []
    for prg in programs:
        for page in range(1, max_pages + 1):
            data = [("pageIndex", str(page)), ("pageUnit", "100"),
                    ("ancmPrg", PRG[prg])]
            if field_codes:
                data.append(("techFildArr", "|".join(field_codes)))
            if agency_ids:
                data.append(("sorgnIdArr", "|".join(agency_ids)))
            try:
                payload = json.loads(http.post(IRIS_LIST, data, hdr))
            except Exception as e:  # noqa: BLE001 — 부분 실패 허용
                print(f"[!] IRIS {prg} p{page} 실패: {e}", file=sys.stderr)
                break
            rows = payload.get("listBsnsAncmBtinSitu") or []
            for r in rows:
                out.append(_iris_row(r, PRG[prg], today))
            pg = payload.get("paginationInfo", {})
            if page >= pg.get("totalPageCount", 1) or not rows:
                break
            time.sleep(DELAY)
    return out


def _iris_row(r: dict, prg: str, today: _dt.date) -> dict:
    start = norm_date(r.get("rcveStrDe", ""))
    end = norm_date(r.get("rcveEndDe", ""))
    title = re.sub(r"\s+", " ", (r.get("ancmTl") or "")).strip()
    field = ", ".join(FIELD_LABELS.get(c, c)
                      for c in re.findall(r"[A-Z]{2}", r.get("techFild", "")))
    agency = r.get("sorgnNm", "")
    govd = r.get("blngGovdSeNm", "")
    dd = r.get("dDay")
    if not isinstance(dd, int):
        dd = d_day(end, today)
    agency_full = " / ".join(x for x in (govd, agency) if x)
    return {
        "source": "iris",
        "id": r.get("ancmId", ""),
        "title": title,
        "agency": agency_full,
        "field": field,
        "apply_start": start,
        "apply_end": end,
        "d_day": dd,
        "status": {"ancmIng": "접수중", "ancmPre": "접수예정",
                   "ancmEnd": "마감"}.get(prg, prg),
        "url": IRIS_DETAIL.format(id=r.get("ancmId", "")),
        "relevance": relevance(title, field, agency_full),
        "junk": is_junk(title),
        "edu": is_education(title),
    }


# ---------------------------------------------------------------------------
# BRIC 크롤러
# ---------------------------------------------------------------------------

def bric_crawl(http: Http, max_items: int, today: _dt.date) -> list[dict]:
    """BRIC Bio일정>공고 게시판 수집. 생명과학 분야로 이미 사전 필터됨."""
    http.get(BRIC_PRIME)  # 세션 프라이밍
    url = BRIC_LIST.format(no=BRIC_BOARD_NO)
    hdr = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json",
           "Referer": BRIC_HOST + "/bric/bioschedule/bio-schedule-notice.do?mode=list"}
    out: list[dict] = []
    start, limit = 0, 30
    while start < max_items:
        try:
            payload = json.loads(http.post(url, {"start": start, "limit": limit}, hdr))
        except Exception as e:  # noqa: BLE001
            print(f"[!] BRIC start={start} 실패: {e}", file=sys.stderr)
            break
        rows = payload.get("articleList") or []
        if not rows:
            break
        for r in rows:
            out.append(_bric_row(r, today))
        total = payload.get("ingTotalCount") or payload.get("totalCount") or 0
        start += limit
        if start >= total:
            break
        time.sleep(DELAY)
    return out[:max_items]


def _bric_row(r: dict, today: _dt.date) -> dict:
    title = re.sub(r"\s+", " ", (r.get("articleTitle") or "")).strip()
    end = norm_date(r.get("etcChar3", ""))       # 마감일
    agency = (r.get("etcChar2") or "").strip()    # 부처/전문기관
    reg = ""
    if isinstance(r.get("createDt"), int):
        reg = _dt.datetime.fromtimestamp(r["createDt"] / 1000).strftime("%Y-%m-%d")
    return {
        "source": "bric",
        "id": str(r.get("articleNo", "")),
        "title": title,
        "agency": agency,
        "field": "생명과학(BRIC)",
        "apply_start": "",
        "apply_end": end,
        "d_day": d_day(end, today),
        "status": "접수중" if (d_day(end, today) or 0) >= 0 else "마감",
        "url": BRIC_DETAIL.format(id=r.get("articleNo", "")),
        "reg_date": reg,
        "relevance": relevance(title, "", agency),
        "junk": is_junk(title),
        "edu": is_education(title),
    }


# ---------------------------------------------------------------------------
# 출력
# ---------------------------------------------------------------------------

def _title_key(title: str) -> str:
    """교차소스 중복 판정용 제목 정규화: 괄호·기호·공백 제거, 앞 연도 제거."""
    t = re.sub(r"^\s*20\d{2}\s*년?도?\s*", "", title or "")
    return re.sub(r"[^0-9A-Za-z가-힣]", "", t)


def dedup(records: list[dict]) -> list[dict]:
    """(source,id) 완전중복 제거 + IRIS↔BRIC 제목중복은 IRIS(원출처) 우선.

    같은 공고가 IRIS와 BRIC에 모두 있으면 IRIS 상세링크가 원출처이므로 IRIS를
    남기고 BRIC 쪽은 버린다. 단 제목이 8자 미만이면 오탐 위험이 있어 유지한다.
    """
    by_id, out = set(), []
    for r in records:  # 1차: (source,id) 완전중복
        key = (r["source"], r["id"])
        if key in by_id:
            continue
        by_id.add(key)
        out.append(r)

    iris_titles = {_title_key(r["title"]) for r in out if r["source"] == "iris"}
    result = []
    for r in out:  # 2차: BRIC 항목이 IRIS에 같은 제목으로 있으면 제거
        tk = _title_key(r["title"])
        if r["source"] == "bric" and len(tk) >= 8 and tk in iris_titles:
            continue
        result.append(r)
    return result


def sort_key(r: dict):
    """마감 임박(양수 d_day 오름차순) → 마감일미상 → 이미 마감(음수)."""
    dd = r.get("d_day")
    if dd is None:
        return (1, 10 ** 9)
    if dd < 0:
        return (2, -dd)
    return (0, dd)


def write_jsonl(records: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def write_markdown(records: list[dict], path: Path, today: _dt.date) -> None:
    rank = {"핵심": 0, "관련": 1, "기타": 2}
    core = [r for r in records if r["relevance"] == "핵심"]
    rel = [r for r in records if r["relevance"] == "관련"]
    etc = [r for r in records if r["relevance"] == "기타"]

    lines = [
        f"# R&D 과제공고 서베이 — 화공·생공·바이오",
        f"",
        f"- 생성일: {today.isoformat()}",
        f"- 소스: IRIS(범부처통합연구지원시스템) + BRIC(생물학연구정보센터)",
        f"- 총 {len(records)}건  ·  핵심 {len(core)} / 관련 {len(rel)} / 기타 {len(etc)}",
        f"",
        f"> **핵심** = SynBEE 직접 관련(합성생물학·대사공학·효소 등) · "
        f"**관련** = 바이오/화학 인접 · **기타** = 분야는 맞으나 키워드 불일치",
        f"",
    ]

    def table(rows: list[dict], title: str) -> list[str]:
        if not rows:
            return []
        block = [f"## {title} ({len(rows)}건)", "",
                 "| D-day | 마감일 | 제목 | 기관 | 분야 | 소스 |",
                 "|---|---|---|---|---|---|"]
        for r in sorted(rows, key=sort_key):
            dd = r.get("d_day")
            dds = ("마감" if dd is not None and dd < 0
                   else f"D-{dd}" if dd is not None else "—")
            title_link = f"[{r['title']}]({r['url']})"
            block.append(
                f"| {dds} | {r['apply_end'] or '—'} | {title_link} | "
                f"{r['agency'] or '—'} | {r['field'] or '—'} | {r['source'].upper()} |")
        block.append("")
        return block

    lines += table(core, "🎯 핵심 — 우선 검토")
    lines += table(rel, "🔬 관련 — 참고")
    lines += table(etc, "📄 기타 — 분야 필터 통과")
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="IRIS + BRIC R&D 과제공고 서베이 (화공·생공·바이오)")
    p.add_argument("--status", nargs="+", default=["ing"],
                   choices=["ing", "pre", "end"],
                   help="공고 상태: ing(접수중) pre(접수예정) end(마감). 기본 ing "
                        "(pre는 날짜미정 공모예고 5천여건으로 노이즈가 큼)")
    p.add_argument("--fields", nargs="*", default=[],
                   metavar="CODE",
                   help="IRIS 기술분야 코드로 서버측 필터(선택). "
                        "예: EC(화공) NC(화학) LA(생명과학) LB(농림식품) LC(보건의료). "
                        "기본은 필터 없음 — 대부분 공고가 분야 태그가 비어 있어, "
                        "분야 선별은 제목·기관 키워드 태깅(핵심/관련/기타)으로 처리한다. "
                        "정밀 축소가 필요할 때만 지정.")
    p.add_argument("--agencies", nargs="*", default=[], metavar="NAME",
                   help="IRIS 전문기관 필터(별칭 또는 코드). "
                        "예: NRF KEIT KHIDI IPET. 미지정 시 전체")
    p.add_argument("--include-education", action="store_true",
                   help="교육/연수성 공고도 포함(기본은 제외). 시상·학술상은 항상 포함")
    p.add_argument("--no-bric", action="store_true", help="BRIC 제외(IRIS만)")
    p.add_argument("--no-iris", action="store_true", help="IRIS 제외(BRIC만)")
    p.add_argument("--max-pages", type=int, default=10,
                   help="IRIS 상태별 최대 페이지(페이지당 100건). 기본 10")
    p.add_argument("--bric-max", type=int, default=200,
                   help="BRIC 최대 수집 건수. 기본 200")
    p.add_argument("-o", "--out", default="rnd_survey",
                   help="출력 파일 접두어(.md/.jsonl). 기본 rnd_survey")
    return p.parse_args(argv)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔 한글
    args = parse_args(argv)
    today = _dt.date.today()
    http = Http()

    field_codes = [] if "all" in args.fields else [c.upper() for c in args.fields]
    agency_ids = [AGENCY_CODES.get(a.upper(), a) for a in args.agencies]

    records: list[dict] = []
    if not args.no_iris:
        print(f"[*] IRIS 수집 중… (상태={args.status}, 분야={field_codes or '전체'}, "
              f"기관={args.agencies or '전체'})")
        recs = iris_crawl(http, args.status, field_codes, agency_ids,
                          args.max_pages, today)
        print(f"    → IRIS {len(recs)}건")
        records += recs
    if not args.no_bric:
        print(f"[*] BRIC 수집 중… (backend={http.backend})")
        recs = bric_crawl(http, args.bric_max, today)
        print(f"    → BRIC {len(recs)}건")
        records += recs

    records = dedup(records)
    n_junk = sum(1 for r in records if r.get("junk"))
    records = [r for r in records if not r.get("junk")]
    if n_junk:
        print(f"    (테스트/샘플 공고 {n_junk}건 제외)")
    if not args.include_education:
        n_edu = sum(1 for r in records if r.get("edu"))
        records = [r for r in records if not r.get("edu")]
        if n_edu:
            print(f"    (교육/연수 공고 {n_edu}건 제외)")
    records.sort(key=sort_key)

    out_md = Path(f"{args.out}.md")
    out_jsonl = Path(f"{args.out}.jsonl")
    write_jsonl(records, out_jsonl)
    write_markdown(records, out_md, today)

    core = sum(1 for r in records if r["relevance"] == "핵심")
    rel = sum(1 for r in records if r["relevance"] == "관련")
    print(f"\n[✓] 총 {len(records)}건 (핵심 {core} / 관련 {rel}) 저장:")
    print(f"    - {out_md}")
    print(f"    - {out_jsonl}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
