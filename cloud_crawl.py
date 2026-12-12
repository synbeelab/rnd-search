#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cloud_crawl.py — rnd-search의 클라우드 루틴 임베드용 경량 단일파일 버전.

주간 Slack 루틴이 zero-context에서 실행하므로 외부 파일/인자 없이 동작한다.
기본 동작만 수행: IRIS(접수중) + BRIC → 화공·생공·바이오 관련도 태깅
(핵심/관련/기타/제외) → 교육·기업전용 공고 제외, 교수/학생 대상 구분 →
작년 같은 시기 IRIS 공고로 '곧 열릴 공고'(status=예상) 추정 → survey.jsonl 저장.
주간 Slack 게시(GitHub Actions)는 이 파일을 쓴다. 로컬 CLI rnd_search.py는
2026-11-14 이후의 지원자격·예측 규칙을 갖고 있지 않다.

의존성: curl_cffi (BRIC WAF 통과). 실행: python cloud_crawl.py [출력경로]
"""
import datetime as _dt
import json
import os
import re
import sys
import time

# 해외 러너(GitHub Actions)에서 ibric.org 응답이 30초를 넘겨 실패한 적이 있어
# 타임아웃을 늘리고 소스별로 재시도한다. 한 소스가 죽어도 나머지는 반드시 게시.
HTTP_TIMEOUT = 60
CRAWL_ATTEMPTS = 3
RETRY_BACKOFF_SEC = (10, 30)
STATUS_FILENAME = "crawl_status.json"

CORE_KEYWORDS = [
    "합성생물학", "대사공학", "효소", "바이오파운드리", "미생물", "균주",
    "천연물", "발효", "마이크로바이옴", "세포공장", "생물전환", "생촉매",
    "단백질공학", "유전자회로", "바이오소재", "그린바이오", "화이트바이오",
    "생물공정", "정밀발효", "바이오매뉴팩처링",
    # 2026-12-12 점검: 연구실 주제인데 빠져 있던 단어
    "합성생물", "항생제", "항균", "바이오센서", "프로바이오틱", "생균",
    "차세대바이오", "인공지능바이오", "첨단GW바이오", "그린화이트",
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
# 분야와 무관하게 교수가 지원하는 대표 사업 — 제목에 바이오 단어가 없어도 놓치면 안 된다
# (예: "2027년도 이공분야 기초연구사업 신규과제 공모"는 예전 규칙에서 '기타'로 숨었다).
CORE_PROGRAMS = [
    "기초연구사업", "개인기초", "우수신진", "중견연구", "리더연구", "핵심연구",
    "세종과학펠로우십", "바이오·의료기술개발", "바이오의료기술개발",
    "국가과학자", "휴먼프론티어", "HFSP",
]
# 분야 무관 사업명 — 단, 제목이나 기관이 명백히 다른 분야면 무시한다(NONBIO_*).
# 2026-11-14 감사: 지난 1년 IRIS 900건 중 이 목록이 없어 놓친 공고를 근거로 채웠다.
RELATED_PROGRAMS = [
    "신진연구", "기본연구", "생애첫", "선도연구센터", "기초연구실", "집단연구",
    "국가연구소", "NRL2.0", "대학중점연구소", "원천기술개발", "국제공동연구",
    "국제협력", "신진과학자", "과학자교류", "연구기획과제", "학문후속",
    "미래개척융합", "미래도전연구", "글로컬", "기초과학연구역량", "국가연구지원시설",
    "공동연구사업", "공동연구 신규", "공동연구지원", "협력사업", "인력교류",
    "JSPS", "NSFC", "ANR", "FWF", "해외우수과학자", "석학",
    "연구생활장려금", "연구장려금", "Post-Doc", "박사후", "HOPE",
    "치매", "CCU", "CO2", "DAC", "탄소감축", "환경기술",
]
# 학생에게 제안할 수 있는 공고(대학원생·학부연구생·포닥 대상). 교수 대상과 구분해 표시한다.
STUDENT_MARKERS = [
    "학생", "대학원생", "대학원과정", "석사", "박사과정", "박사후", "포닥",
    "학문후속", "펠로우십", "Fellowship", "fellowship", "장학", "인턴",
    "연구참여프로그램", "해외연수", "청년연구자", "Ph.D", "Post-Doc",
    "연구생활장려금", "연구장려금", "HOPE Meeting",
]
# 교수도 학생도 지원할 수 없는 공고: 기업 대상 지원사업·벤더 프로모션·회원모집·언론상 등.
INELIGIBLE_MARKERS = [
    "수혜기업", "참여기업", "입주기업", "수요기업", "공급기업", "기업 모집", "기업모집",
    "기업 지원사업", "창업기업", "예비창업", "회원모집", "회원 모집", "(광고)", "[광고]",
    "광고제", "보도상", "언론", "박람회", "전시회", "바이어", "판로", "투자유치",
    "키트", "무상 지원", "프로모션", "할인", "통합연구지원시스템",
    # 학위과정 입학 모집은 과제공고가 아니다(2026-11-28 '가톨릭상지대 학사과정' 게시).
    "학사과정", "학사학위", "신입생", "편입생", "입학",
]
NONBIO_FIELD_MARKERS = ["반도체", "물리", "양자", "핵입자", "원자력", "원자로", "핵연료",
                        "우주", "항공", "전파", "인문", "사회과학", "이차전지", "배터리",
                        "자동차", "로봇", "국방", "가속기", "초전도", "디스플레이",
                        "정보보호", "디지털혁신", "국토교통", "소프트웨어"]
NONBIO_AGENCIES = ["국토교통과학기술진흥원", "정보통신기획평가원", "우주항공청",
                   "과학치안진흥센터", "한국콘텐츠진흥원", "정보통신산업진흥원"]
INELIGIBLE_AGENCIES = ["중소기업기술정보진흥원", "창업진흥원", "중소벤처기업진흥공단",
                       "소상공인", "테크노파크"]
JUNK_MARKERS = ["(TEST)", "(test)", "테스트입니다", "샘플공고", "공고 테스트"]
# 제목이 통째로 TEST인 더미 공고(2026-12-05 IRIS '범부처재생의료' TEST 게시). '테스트베드'는 살린다.
JUNK_TITLE = re.compile(r"^\W*(test|테스트)\W*\d*\W*$|^\W*\[?\(?test\b", re.I)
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


def is_eligible(title, agency=""):
    """교수 또는 학생이 직접 지원할 수 있는 공고인가(기업 전용·홍보성 공고 제외)."""
    if any(m in (title or "") for m in INELIGIBLE_MARKERS):
        return False
    return not any(a in (agency or "") for a in INELIGIBLE_AGENCIES)


def audience(title):
    """'학생'(대학원생·학부연구생·포닥에게 제안 가능) 또는 '교수'."""
    return "학생" if any(m in (title or "") for m in STUDENT_MARKERS) else "교수"


def relevance(title, field, agency=""):
    text = f"{title} {field}"
    if not is_eligible(title, agency):
        return "제외"
    if any(k in text for k in CORE_KEYWORDS):
        return "핵심"
    # 제목·기관이 명백히 다른 분야면 일반 단어(소재·화학…)나 사업명으로는 살리지 않는다
    # (NRF 사업분류 "나노·소재기술개발사업"의 '소재'에 반도체 인턴십이 걸렸었다).
    other_field = (any(m in title for m in NONBIO_FIELD_MARKERS)
                   or any(a in (agency or "") for a in NONBIO_AGENCIES))
    if not other_field and any(k in title for k in CORE_PROGRAMS):
        return "핵심"
    if not other_field and any(k in text for k in RELATED_KEYWORDS):
        return "관련"
    if not other_field and any(k in title for k in RELATED_PROGRAMS):
        return "관련"
    if any(k in (agency or "") for k in BIO_AGENCY_KW):
        return "관련"
    # 분야 무관 학생 프로그램(예: NSF IRES 학생교류)은 학생에게 제안할 수 있으므로 살린다.
    # 단, 분야가 명백히 다른 것(반도체 인턴십·CERN 이론물리 파견 등)은 뺀다.
    if audience(title) == "학생" and "연구재단" in (agency or "") and not other_field:
        return "관련"
    return "기타"


def is_junk(t):
    return any(m in (t or "") for m in JUNK_MARKERS) or bool(JUNK_TITLE.search(t or ""))


# 사이트마다 가운뎃점이 다르다('바이오‧의료' U+2027, '바이오·의료' U+00B7) — 키워드 매칭 전에 통일.
_DOTS = str.maketrans({"\u2027": "·", "\u30fb": "·", "\u2219": "·", "\u22c5": "·", "\uff65": "·"})


def clean_title(t):
    return re.sub(r"\s+", " ", (t or "").translate(_DOTS)).strip()


def is_edu(t):
    return any(m in (t or "") for m in EDU_MARKERS)


def make_session():
    from curl_cffi import requests as cr
    return cr.Session(impersonate="safari")


IRIS_HEADERS = {"X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Referer": IRIS_LISTVIEW}
# 예측(작년 이맘때 공고)에 쓰는 기관: NRF / KEIT / KHIDI / IPET
FORECAST_SORGN = "10001|10005|10008|10011"
FORECAST_LOOKAHEAD_DAYS = 56     # 앞으로 8주 안에 열릴 법한 공고
FORECAST_MAX_PAGES = 80          # 10건/페이지, 4개 기관 ≈ 연 400건 → 1년 전까지 ~40페이지


def iris_page(s, prg, page, sorgn=""):
    data = {"pageIndex": page, "ancmPrg": prg}
    if sorgn:
        data["sorgnIdArr"] = sorgn
    d = json.loads(s.post(IRIS_LIST, data=data, headers=IRIS_HEADERS,
                          timeout=HTTP_TIMEOUT).text)
    return d.get("listBsnsAncmBtinSitu") or [], d.get("paginationInfo", {})


def iris_record(r, today, status="접수중"):
    title = clean_title(r.get("ancmTl"))
    end = norm_date(r.get("rcveEndDe", ""))
    field = ", ".join(FIELD_LABELS.get(c, c)
                      for c in re.findall(r"[A-Z]{2}", r.get("techFild", "")))
    agency = " / ".join(x for x in (r.get("blngGovdSeNm", ""),
                                    r.get("sorgnNm", "")) if x)
    dd = r.get("dDay") if isinstance(r.get("dDay"), int) else d_day(end, today)
    return {
        "source": "iris", "id": r.get("ancmId", ""), "title": title,
        "agency": agency, "field": field,
        "apply_start": norm_date(r.get("rcveStrDe", "")), "apply_end": end,
        "d_day": dd, "status": status,
        "url": IRIS_DETAIL.format(id=r.get("ancmId", "")),
        "relevance": relevance(title, field, agency), "audience": audience(title),
        "junk": is_junk(title), "edu": is_edu(title),
    }


def crawl_iris(s, today):
    """IRIS 접수중 + 접수예정. 접수예정은 평소 거의 비어 있지만(2026-12 기준 2건)
    '공고예고'가 올라오면 접수 시작 전에 알 수 있는 유일한 IRIS 경로다."""
    s.get("https://www.iris.go.kr/main.do", timeout=HTTP_TIMEOUT)
    out = []
    for prg, status in (("ancmIng", "접수중"), ("ancmPre", "접수예정")):
        for page in range(1, 11):
            rows, pg = iris_page(s, prg, page)
            out += [iris_record(r, today, status=status) for r in rows]
            if page >= pg.get("totalPageCount", 1) or not rows:
                break
    return out


def _parse(d):
    try:
        return _dt.date.fromisoformat(norm_date(d))
    except ValueError:
        return None


def crawl_iris_forecast(s, today):
    """작년 같은 시기(오늘-1년 ~ +8주)에 접수를 시작했던 마감 공고 = 올해 곧 열릴 후보.

    IRIS의 '접수예정' 목록은 사실상 비어 있어(2026-11 기준 2건, 그중 1건은 테스트)
    연례 공고 주기를 이력으로 추정한다. 목록은 공고일 내림차순이라 창보다 30일
    이전 공고가 나오면 멈춘다.
    """
    s.get("https://www.iris.go.kr/main.do", timeout=HTTP_TIMEOUT)
    win_start = today - _dt.timedelta(days=365)
    win_end = win_start + _dt.timedelta(days=FORECAST_LOOKAHEAD_DAYS)
    stop_before = win_start - _dt.timedelta(days=30)
    out = []
    for page in range(1, FORECAST_MAX_PAGES + 1):
        rows, _ = iris_page(s, "ancmEnd", page, FORECAST_SORGN)
        if not rows:
            break
        for r in rows:
            start = _parse(r.get("rcveStrDe", ""))
            if start and win_start <= start <= win_end:
                rec = iris_record(r, today, status="예상")
                rec["last_year_start"] = start.isoformat()
                out.append(rec)
        oldest = _parse(rows[-1].get("ancmDe", ""))
        if oldest and oldest < stop_before:
            break
    return out


NRF_LIST = "https://www.nrf.re.kr/biz/notice/list?menuNo=362&bizNotGubn=guide&pageNum={page}"
NRF_DETAIL = "https://www.nrf.re.kr/biz/notice/view?menuNo=362&postNo={id}"
NRF_STATUS = {"접수중": "접수중", "접수대기": "접수예정"}   # 접수마감은 버린다
NRF_MAX_PAGES = 10


def parse_nrf_blocks(page_html):
    """NRF 신규사업공모 목록 HTML → [(postNo, 제목, 상태, 사업분류, 접수기간)]."""
    import html as _html
    out = []
    for b in page_html.split('class="public-notice-block"')[1:]:
        t = re.search(r'data-post_no="(\d+)"[^>]*>([^<]+)</a>', b)
        if not t:
            continue
        st = re.search(r'pnb-state.*?block-text">\s*([^<]+?)\s*</span>', b, re.S)
        crumb = [c for c in re.findall(r'bread-crumb-text">([^<]+)', b) if "${" not in c]
        rcv = re.search(r"접수일자</b>\s*:\s*([^<]+)", b)
        out.append((t[1], clean_title(_html.unescape(t[2])), st[1].strip() if st else "",
                    clean_title(_html.unescape(crumb[-1])) if crumb else "",
                    re.sub(r"<[^>]+>", " ", rcv[1]).strip() if rcv else ""))
    return out


def crawl_nrf(s, today):
    """NRF 홈페이지 '신규사업공모'. IRIS보다 먼저 '접수대기'로 올라온다 —
    2027 기초연구사업 1차 공모는 11-13 NRF 게시, IRIS 접수중 반영은 11-25(접수 시작)였다."""
    out = []
    for page in range(1, NRF_MAX_PAGES + 1):
        rows = parse_nrf_blocks(s.get(NRF_LIST.format(page=page), timeout=HTTP_TIMEOUT).text)
        if not rows:
            break
        for post_no, title, state, crumb, period in rows:
            status = NRF_STATUS.get(state)
            if not status:
                continue
            dates = re.findall(r"\d{4}-\d{2}-\d{2}", period)
            start, end = (dates + ["", ""])[:2]
            out.append({
                "source": "nrf", "id": post_no, "title": title,
                "agency": "한국연구재단", "field": crumb,
                "apply_start": start, "apply_end": end, "d_day": d_day(end, today),
                "status": status, "url": NRF_DETAIL.format(id=post_no),
                "relevance": relevance(title, crumb, "한국연구재단"),
                "audience": audience(title),
                "junk": is_junk(title), "edu": is_edu(title),
            })
    return out


NRF_NOTICE_LIST = ("https://www.nrf.re.kr/biz/notice/list?menuNo=364&bizNotGubn=notice"
                   "&pageNum={page}")
NRF_NOTICE_DETAIL = "https://www.nrf.re.kr/biz/notice/view?menuNo=364&postNo={id}"
NRF_NOTICE_PAGES = 3
# 사업일반공지에는 설명회·보고서·사업비 안내가 섞여 있다. 공고 전에 미리 알리는 글만 본다.
PRE_MARKERS = ["사전공고", "사전 공고", "제안요구서", "RFP", "의견수렴", "의견 수렴", "기획공고"]
OPINION_WORDS = ("의견수렴", "의견 수렴", "의견제출", "의견 제출", "접수일자", "접수기간")


def is_pre_announcement(title):
    return any(m in (title or "") for m in PRE_MARKERS)


def parse_nrf_notice(page_html):
    """사업일반공지 목록 HTML → [(postNo, 제목, 사업분류, 기간문자열)].

    신규사업공모와 같은 템플릿이지만 상태 뱃지가 없고, 블록 클래스가 다를 수 있어
    data-post_no 링크 단위로 자른다.
    """
    import html as _html
    out = []
    parts = re.split(r'(?=<a[^>]*data-post_no=")', page_html)
    for b in parts[1:]:
        t = re.search(r'data-post_no="(\d+)"[^>]*>([^<]+)</a>', b)
        if not t:
            continue
        crumb = [c for c in re.findall(r'bread-crumb-text">([^<]+)', b) if "${" not in c]
        # 실제 목록은 태그·공백 배치가 들쭉날쭉해 라벨 뒤 160자 안의 날짜 두 개를 읽는다.
        rcv = re.search(r"접수일자(?:\s|<[^>]*>|&nbsp;|:)*((?:[^~]|<[^>]*>){0,80}~(?:[^<]|<[^>]*>){0,80})", b)
        out.append((t[1], clean_title(_html.unescape(t[2])),
                    clean_title(_html.unescape(crumb[0])) if crumb else "",
                    re.sub(r"<[^>]+>", " ", rcv[1]).strip() if rcv else ""))
    return out


_YMD = r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})"
# "2026. 12. 11.(금) ~ 12 .18.(금) 13:00"처럼 끝 날짜에 연도가 빠지는 경우가 많다.
_RANGE = re.compile(_YMD + r"[^~]{0,20}~\s*(?:(20\d{2})\s*[.\-/년]\s*)?(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_REG_META = re.compile(r"(등록일|수정일|작성일)\s*:?\s*20\d{2}[-.]\d{1,2}[-.]\d{1,2}[\d: ]*")


def opinion_deadline(page_html):
    """상세 본문에서 의견수렴(제출) 마감일을 찾는다. 못 찾으면 ''.

    제목의 '연구자의견수렴' 바로 뒤에 오는 등록일을 마감으로 잡지 않도록 메타 정보를 지우고,
    'A ~ B' 기간이 있으면 B(끝 날짜)를 우선한다."""
    text = re.sub(r"<[^>]+>", " ", page_html or "")
    text = re.sub(r"&nbsp;|\s+", " ", text)
    text = _REG_META.sub(" ", text)
    # 상세 상단의 구조화된 '신청 기간 : 2026-12-04 15:00 ~ 2026-12-10 18:00'이 있으면 그것이 가장 정확하다
    # (본문에는 '2027. 12. 4.'처럼 연도를 잘못 적은 경우가 있었다).
    sk = re.search(r"신청\s*기간\s*:?\s*" + _YMD + r"[^~]{0,20}~\s*" + _YMD, text)
    if sk:
        return f"{sk[4]}-{int(sk[5]):02d}-{int(sk[6]):02d}"
    ends, singles = [], []
    for m in re.finditer("|".join(map(re.escape, OPINION_WORDS)), text):
        window = text[m.start(): m.start() + 300]
        for y, mo, d, y2, mo2, d2 in _RANGE.findall(window):
            yy = int(y2) if y2 else int(y) + (1 if int(mo2) < int(mo) else 0)
            ends.append(f"{yy}-{int(mo2):02d}-{int(d2):02d}")
        for y, mo, d in re.findall(_YMD, window):
            singles.append(f"{y}-{int(mo):02d}-{int(d):02d}")
    if ends:
        return max(ends)
    return max(singles) if singles else ""


def crawl_nrf_notice(s, today):
    """NRF '사업일반공지'의 사전공고·RFP·연구자 의견수렴.

    바이오·의료기술개발사업 같은 큰 사업은 본공고 전에 여기서 RFP를 먼저 공개한다
    (2026-11~12 신약단·차세대바이오단 사전공고 4건이 기존 봇에 한 번도 안 떴다).
    관련 있는 글만 상세를 열어 의견수렴 마감일을 붙인다.
    """
    out = []
    for page in range(1, NRF_NOTICE_PAGES + 1):
        rows = parse_nrf_notice(s.get(NRF_NOTICE_LIST.format(page=page),
                                      timeout=HTTP_TIMEOUT).text)
        if not rows:
            break
        for post_no, title, crumb, period in rows:
            if not is_pre_announcement(title):
                continue
            rel = relevance(title, crumb, "한국연구재단")
            end = ""
            dates = re.findall(r"\d{4}-\d{2}-\d{2}", period)
            if len(dates) >= 2:
                end = dates[1]
            elif rel in ("핵심", "관련"):
                try:
                    end = opinion_deadline(s.get(NRF_NOTICE_DETAIL.format(id=post_no),
                                                 timeout=HTTP_TIMEOUT).text)
                except Exception as e:  # noqa: BLE001 — 마감일은 부가 정보
                    print(f"[nrf_pre] {post_no} 상세 실패 — {e}", file=sys.stderr)
            out.append({
                "source": "nrf_pre", "id": post_no, "title": title,
                "agency": "한국연구재단", "field": crumb,
                "apply_start": "", "apply_end": end, "d_day": d_day(end, today),
                "status": "사전공고", "url": NRF_NOTICE_DETAIL.format(id=post_no),
                "relevance": rel, "audience": audience(title),
                "junk": is_junk(title), "edu": is_edu(title),
            })
    return out


def crawl_bric(s, today, max_items=200):
    s.get(BRIC_PRIME, timeout=HTTP_TIMEOUT)
    hdr = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
    out, start = [], 0
    while start < max_items:
        d = json.loads(s.post(BRIC_LIST, data={"start": start, "limit": 30},
                              headers=hdr, timeout=HTTP_TIMEOUT).text)
        rows = d.get("articleList") or []
        if not rows:
            break
        for r in rows:
            title = clean_title(r.get("articleTitle"))
            end = norm_date(r.get("etcChar3", ""))
            agency = (r.get("etcChar2") or "").strip()
            out.append({
                "source": "bric", "id": str(r.get("articleNo", "")), "title": title,
                "agency": agency, "field": "생명과학(BRIC)",
                "apply_start": "", "apply_end": end, "d_day": d_day(end, today),
                "status": "접수중" if (d_day(end, today) or 0) >= 0 else "마감",
                "url": BRIC_DETAIL.format(id=r.get("articleNo", "")),
                "relevance": relevance(title, "", agency), "audience": audience(title),
                "junk": is_junk(title), "edu": is_edu(title),
            })
        total = d.get("ingTotalCount") or d.get("totalCount") or 0
        start += 30
        if start >= total:
            break
    return out[:max_items]


def _tkey(t):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", re.sub(r"^\s*20\d{2}\s*년?도?\s*", "", t or ""))


SERIES_NOISE = re.compile(r"\((수정|연장|재공고|변경|정정)\)|제?\s*\d+\s*차|20\d{2}\s*년?도?")


def series_key(t):
    """연도·차수·수정표기를 지운 사업 시리즈 키 — 작년 공고와 올해 공고를 잇는 데 쓴다."""
    return re.sub(r"[^0-9A-Za-z가-힣]", "", SERIES_NOISE.sub("", t or ""))


def _round(t):
    """'1차'·'제1차' → '1'. 차수 표기가 없으면 '1'(첫 공고)로 본다."""
    m = re.search(r"(\d+)\s*차", t or "")
    return m[1] if m else "1"


def select_forecast(forecast, open_recs):
    """예측 후보 중 지원 가능·관련 공고만, 이미 열린 공고와 겹치지 않게, 시리즈당 1건."""
    open_keys = {series_key(r["title"]) for r in open_recs}
    open_basic_rounds = {_round(r["title"]) for r in open_recs if "기초연구사업" in r["title"]}
    picked = {}
    for r in sorted(forecast, key=lambda x: x.get("last_year_start", "")):
        k = series_key(r["title"])
        if (r["relevance"] not in ("핵심", "관련") or r["junk"] or r["edu"]
                or len(k) < 6 or k in open_keys):
            continue
        # 작년엔 유형별 개별 공고(개인기초연구(신진연구(유형A)) 등), 올해는 통합 공고
        # ("기초연구사업 1차 신규과제 공모")라 시리즈 키가 안 맞는다 — 같은 차수면 이미 열린 것.
        if (("개인기초연구" in r["title"] or "기초연구사업" in r["title"])
                and _round(r["title"]) in open_basic_rounds):
            continue
        picked.setdefault(k, r)  # 같은 시리즈의 수정·연장 공고는 가장 이른 것 하나
    for k, r in picked.items():
        r["series"] = k
    return list(picked.values())


def crawl_with_retry(name, fn, today):
    """소스 하나를 재시도하며 크롤. 끝내 실패해도 예외를 올리지 않고

    (records, error_message)를 돌려준다. 한 소스의 장애가 다른 소스의 공고까지
    통째로 날려버리는 일(= 조용한 누락)을 막는 것이 목적이다.
    세션은 시도마다 새로 만든다(타임아웃된 커넥션 재사용 방지).
    """
    last_err = ""
    for attempt in range(1, CRAWL_ATTEMPTS + 1):
        try:
            return fn(make_session(), today), ""
        except Exception as e:  # noqa: BLE001 — 네트워크/파싱 모든 실패를 흡수
            last_err = f"{type(e).__name__}: {e}"
            print(f"[{name}] 시도 {attempt}/{CRAWL_ATTEMPTS} 실패 — {last_err}",
                  file=sys.stderr)
            if attempt < CRAWL_ATTEMPTS:
                time.sleep(RETRY_BACKOFF_SEC[attempt - 1])
    return [], last_err


def write_status(out_path, ok_sources, failed, counts):
    """post_slack.py가 읽는 수집 상태 파일. 부분 실패를 반드시 드러내기 위한 것."""
    status = {
        "generated_kst": (_dt.datetime.now(_dt.timezone.utc)
                          + _dt.timedelta(hours=9)).strftime("%Y-%m-%d %H:%M"),
        "ok_sources": ok_sources,
        "failed_sources": failed,
        "counts": counts,
    }
    path = os.path.join(os.path.dirname(os.path.abspath(out_path)), STATUS_FILENAME)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)
    return path


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/survey.jsonl"
    # KST 기준 오늘(러너가 UTC여도 d_day가 한국 날짜 기준으로 맞도록)
    today = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=9)).date()

    sources = [("iris", crawl_iris), ("nrf", crawl_nrf), ("nrf_pre", crawl_nrf_notice),
               ("bric", crawl_bric), ("forecast", crawl_iris_forecast)]
    # 평일 알림 실행은 '새로 올라온 공고'만 본다. 예측(약 3분)은 주간 다이제스트에서만.
    if os.environ.get("SKIP_FORECAST") == "1":
        sources = [x for x in sources if x[0] != "forecast"]
    recs, forecast, ok_sources, failed, counts = [], [], [], {}, {}
    for name, fn in sources:
        got, err = crawl_with_retry(name, fn, today)
        counts[name] = len(got)
        if err:
            failed[name] = err
        else:
            ok_sources.append(name)
            print(f"[{name}] {len(got)}건 수집")
        if name == "forecast":
            forecast = got
        else:
            recs += got

    # (source,id) 완전중복 제거 → 교차소스 제목중복은 IRIS 우선 → 테스트/교육 제외
    seen, uniq = set(), []
    for r in recs:
        k = (r["source"], r["id"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    # 같은 공고가 여러 소스에 있으면 IRIS > NRF > BRIC 순으로 하나만 남긴다.
    iris_titles = {_tkey(r["title"]) for r in uniq if r["source"] == "iris"}
    nrf_titles = {_tkey(r["title"]) for r in uniq if r["source"] == "nrf"}

    def dup(r):
        k = _tkey(r["title"])
        if len(k) < 8:
            return False
        if r["source"] == "nrf":
            return k in iris_titles
        return r["source"] == "bric" and (k in iris_titles or k in nrf_titles)
    recs = [r for r in uniq if not dup(r)]
    recs = [r for r in recs if not r["junk"] and not r["edu"]]
    forecast = select_forecast(forecast, [r for r in uniq if r["source"] in ("iris", "nrf")])
    print(f"[forecast] 작년 이맘때 공고 중 곧 열릴 후보 {len(forecast)}건")
    recs.sort(key=lambda r: (0, r["d_day"]) if isinstance(r["d_day"], int) and r["d_day"] >= 0
              else (2, -r["d_day"]) if isinstance(r["d_day"], int) else (1, 10 ** 9))

    with open(out_path, "w", encoding="utf-8") as f:
        for r in recs + forecast:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    core = sum(1 for r in recs if r["relevance"] == "핵심")
    rel = sum(1 for r in recs if r["relevance"] == "관련")
    status_path = write_status(out_path, ok_sources, failed, counts)
    print(f"saved {len(recs)} records to {out_path} (핵심 {core} / 관련 {rel})")
    print(f"status → {status_path}: ok={ok_sources or '없음'} failed={list(failed) or '없음'}")

    if failed:
        # 부분 실패는 exit 0으로 두고 post_slack.py가 경고와 함께 게시한다.
        # 전멸이면 게시할 내용 자체가 없으므로 실패로 표시(게시 스텝은 always()로 실행).
        print(f"수집 실패 소스: {', '.join(f'{k} ({v})' for k, v in failed.items())}",
              file=sys.stderr)
    # 예측은 부가 정보다. 접수중 소스(iris/bric)가 하나라도 살아 있으면 게시한다.
    return 1 if not set(ok_sources) & {"iris", "nrf", "nrf_pre", "bric"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
