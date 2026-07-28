#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cloud_crawl.py — rnd-search의 클라우드 루틴 임베드용 경량 단일파일 버전.

주간 Slack 루틴이 zero-context에서 실행하므로 외부 파일/인자 없이 동작한다.
기본 동작만 수행: IRIS(접수중) + BRIC → 화공·생공·바이오 관련도 태깅
(핵심/관련/기타) → 교육 제외·시상 포함 → /tmp/survey.jsonl 로 저장.
정식 도구는 rnd_search.py(CLI/필터 옵션 다수). 로직 상수는 둘이 동일하게 유지한다.

의존성: curl_cffi (BRIC WAF 통과). 실행: python cloud_crawl.py [출력경로]
"""
import datetime as _dt
import json
import re
import sys

CORE_KEYWORDS = [
    "합성생물학", "대사공학", "효소", "바이오파운드리", "미생물", "균주",
    "천연물", "발효", "마이크로바이옴", "세포공장", "생물전환", "생촉매",
    "단백질공학", "유전자회로", "바이오소재", "그린바이오", "화이트바이오",
    "생물공정", "정밀발효", "바이오매뉴팩처링",
]
RELATED_KEYWORDS = [
    "바이오", "생명", "생물", "유전자", "세포", "단백질", "효소",
    "화학", "화공", "소재", "신약", "백신", "항체", "배양", "대사",
    "게놈", "유전체", "미생물", "제약", "헬스", "친환경", "의약",
    "농업", "농생명", "식품", "천연물", "발효", "감염", "면역", "항생",
]
BIO_AGENCY_KW = [
    "보건", "농림", "농업", "농촌", "농식품", "신약", "의료기기",
    "재생의료", "암센터", "해양수산", "식품의약품", "질병관리",
    "임업", "생명", "바이오",
]
JUNK_MARKERS = ["(TEST)", "(test)", "테스트입니다", "샘플공고"]
EDU_MARKERS = [
    "교육생 모집", "교육생모집", "수강생 모집", "수강생모집",
    "교육 프로그램", "교육프로그램", "교육과정", "교육생 선발",
    "따라잡기", "아카데미", "강좌", "실습교육", "온라인교육",
    "교육 개최", "교육개최", "연수생 모집", "부트캠프", "워크숍 참가자",
    "교육 안내", "교육안내",
]
FIELD_LABELS = {
    "NA": "수학", "NB": "물리학", "NC": "화학", "ND": "지구과학",
    "LA": "생명과학", "LB": "농림수산식품", "LC": "보건의료",
    "EA": "기계", "EB": "재료", "EC": "화공", "ED": "전기/전자",
    "EE": "정보/통신", "EF": "에너지/자원", "EG": "원자력",
    "EH": "환경", "EI": "건설/교통",
}

IRIS_LIST = "https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituList.do"
IRIS_LISTVIEW = "https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituListView.do"
IRIS_DETAIL = "https://www.iris.go.kr/contents/retrieveBsnsAncmView.do?ancmId={id}"
BRIC_PRIME = "https://www.ibric.org/bric/bioschedule/bioschedule.do"
BRIC_LIST = "https://www.ibric.org/_custom/bric/_common/board/index/31.do?mode=new_list"
BRIC_DETAIL = "https://www.ibric.org/bric/bioschedule/bio-schedule-notice.do?mode=view&articleNo={id}"


def norm_date(s):
    s = (s or "").strip()
    m = re.search(r"(\d{4})[.\-/\s]+(\d{1,2})[.\-/\s]+(\d{1,2})", s)
    return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}" if m else s


def d_day(end, today):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", end or "")
    if not m:
        return None
    try:
        return (_dt.date(int(m[1]), int(m[2]), int(m[3])) - today).days
    except ValueError:
        return None


def relevance(title, field, agency=""):
    text = f"{title} {field}"
    if any(k in text for k in CORE_KEYWORDS):
        return "핵심"
    if any(k in text for k in RELATED_KEYWORDS):
        return "관련"
    if any(k in (agency or "") for k in BIO_AGENCY_KW):
        return "관련"
    return "기타"


def is_junk(t):
    return any(m in (t or "") for m in JUNK_MARKERS)


def is_edu(t):
    return any(m in (t or "") for m in EDU_MARKERS)


def make_session():
    from curl_cffi import requests as cr
    return cr.Session(impersonate="safari")


def crawl_iris(s, today):
    s.get("https://www.iris.go.kr/main.do", timeout=30)
    hdr = {"X-Requested-With": "XMLHttpRequest",
           "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
           "Referer": IRIS_LISTVIEW}
    out = []
    for page in range(1, 11):
        data = {"pageIndex": page, "pageUnit": 100, "ancmPrg": "ancmIng"}
        d = json.loads(s.post(IRIS_LIST, data=data, headers=hdr, timeout=30).text)
        rows = d.get("listBsnsAncmBtinSitu") or []
        for r in rows:
            title = re.sub(r"\s+", " ", (r.get("ancmTl") or "")).strip()
            end = norm_date(r.get("rcveEndDe", ""))
            field = ", ".join(FIELD_LABELS.get(c, c)
                              for c in re.findall(r"[A-Z]{2}", r.get("techFild", "")))
            agency = " / ".join(x for x in (r.get("blngGovdSeNm", ""),
                                            r.get("sorgnNm", "")) if x)
            dd = r.get("dDay") if isinstance(r.get("dDay"), int) else d_day(end, today)
            out.append({
                "source": "iris", "id": r.get("ancmId", ""), "title": title,
                "agency": agency, "field": field,
                "apply_start": norm_date(r.get("rcveStrDe", "")), "apply_end": end,
                "d_day": dd, "status": "접수중",
                "url": IRIS_DETAIL.format(id=r.get("ancmId", "")),
                "relevance": relevance(title, field, agency),
                "junk": is_junk(title), "edu": is_edu(title),
            })
        pg = d.get("paginationInfo", {})
        if page >= pg.get("totalPageCount", 1) or not rows:
            break
    return out


def crawl_bric(s, today, max_items=200):
    s.get(BRIC_PRIME, timeout=30)
    hdr = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    out, start = [], 0
    while start < max_items:
        d = json.loads(s.post(BRIC_LIST, data={"start": start, "limit": 30},
                              headers=hdr, timeout=30).text)
        rows = d.get("articleList") or []
        if not rows:
            break
        for r in rows:
            title = re.sub(r"\s+", " ", (r.get("articleTitle") or "")).strip()
            end = norm_date(r.get("etcChar3", ""))
            agency = (r.get("etcChar2") or "").strip()
            out.append({
                "source": "bric", "id": str(r.get("articleNo", "")), "title": title,
                "agency": agency, "field": "생명과학(BRIC)",
                "apply_start": "", "apply_end": end, "d_day": d_day(end, today),
                "status": "접수중" if (d_day(end, today) or 0) >= 0 else "마감",
                "url": BRIC_DETAIL.format(id=r.get("articleNo", "")),
                "relevance": relevance(title, "", agency),
                "junk": is_junk(title), "edu": is_edu(title),
            })
        total = d.get("ingTotalCount") or d.get("totalCount") or 0
        start += 30
        if start >= total:
            break
    return out[:max_items]


def _tkey(t):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", re.sub(r"^\s*20\d{2}\s*년?도?\s*", "", t or ""))


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/survey.jsonl"
    # KST 기준 오늘(러너가 UTC여도 d_day가 한국 날짜 기준으로 맞도록)
    today = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=9)).date()
    s = make_session()
    recs = crawl_iris(s, today) + crawl_bric(s, today)

    # (source,id) 완전중복 제거 → 교차소스 제목중복은 IRIS 우선 → 테스트/교육 제외
    seen, uniq = set(), []
    for r in recs:
        k = (r["source"], r["id"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    iris_titles = {_tkey(r["title"]) for r in uniq if r["source"] == "iris"}
    recs = [r for r in uniq if not (
        r["source"] == "bric" and len(_tkey(r["title"])) >= 8
        and _tkey(r["title"]) in iris_titles)]
    recs = [r for r in recs if not r["junk"] and not r["edu"]]
    recs.sort(key=lambda r: (0, r["d_day"]) if isinstance(r["d_day"], int) and r["d_day"] >= 0
              else (2, -r["d_day"]) if isinstance(r["d_day"], int) else (1, 10 ** 9))

    with open(out_path, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    core = sum(1 for r in recs if r["relevance"] == "핵심")
    rel = sum(1 for r in recs if r["relevance"] == "관련")
    print(f"saved {len(recs)} records to {out_path} (핵심 {core} / 관련 {rel})")


if __name__ == "__main__":
    main()
