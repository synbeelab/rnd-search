# rnd-search — 화공·생공·바이오 R&D 과제공고 서베이

IRIS와 BRIC에서 현재 접수중인 국가 R&D 과제공고를 모아, 화공-생명-바이오
분야로 관련도를 태깅한 뒤 마감일 순 Markdown 리포트로 만드는 경량 도구.

원조인 [`ir-search`](https://github.com/djfksjd/ir-search)(창업·중소기업 지원사업용)를
참고하되, 학술/국가 R&D 과제공고에 맞게 새로 만든 것이다.

## 왜 이 두 소스인가

- **IRIS** (범부처통합연구지원시스템, iris.go.kr)
  2022년부터 **NRF(연구재단)·KEIT(산기평)·IPET(농기평)·KHIDI(보산진)** 등
  대부분 부처의 R&D 공고가 여기로 통합됐다. 요청한 5개 기관 중 4개가 이 하나로 커버된다.
  깨끗한 JSON API를 제공한다.
- **BRIC** (생물학연구정보센터, ibric.org)
  Bio일정 > 공고 게시판. 애초에 **생명과학 분야로 사전 필터**된 aggregator라
  IRIS가 놓치는 학회·재단·지자체 공고까지 잡아준다.

## 설치

```bash
python -m pip install curl_cffi
```

> `curl_cffi`는 BRIC의 WAF(TLS 지문 검사)를 통과하기 위해 필요하다.
> 미설치 시 IRIS는 동작하지만 BRIC는 차단될 수 있다.

## 사용법

```bash
# 기본: 접수중, 전 분야를 받아 화공·생공·바이오 관련도 태깅
python rnd_search.py

# 접수중 + 접수예정 함께 (접수예정은 공모예고 placeholder가 많아 노이즈 큼)
python rnd_search.py --status ing pre

# IRIS 특정 전문기관만
python rnd_search.py --agencies NRF KHIDI IPET KEIT

# IRIS 기술분야로 서버측 정밀 필터 (태그 있는 공고만 남음 — 좁아짐 주의)
python rnd_search.py --fields EC NC LA LB LC

# IRIS만 / BRIC만
python rnd_search.py --no-bric
python rnd_search.py --no-iris

# 출력 파일명 지정 → survey_20260728.md / .jsonl
python rnd_search.py -o survey_20260728
```

## 출력

- `rnd_survey.md` — 사람이 읽는 리포트. **핵심 / 관련 / 기타** 3구역, 각 구역 마감일 순.
- `rnd_survey.jsonl` — 원자료. 한 줄에 공고 하나(아래 스키마).

```json
{"source":"iris","id":"022737","title":"...","agency":"과기부 / 한국연구재단",
 "field":"생명과학","apply_start":"2026-07-24","apply_end":"2026-08-11",
 "d_day":14,"status":"접수중","url":"https://...","relevance":"관련"}
```

## 관련도 태깅 규칙

| 태그 | 기준 |
|---|---|
| **핵심** | 제목에 SynBEE 직접 키워드(합성생물학·대사공학·효소·마이크로바이옴 등) |
| **관련** | 바이오/화학 인접 키워드 OR 바이오 전담기관(보건산업진흥원·농기평·신약재단 등) 발주 |
| **기타** | 위에 안 걸림 (분야는 통과했으나 키워드 불일치) |

키워드/기관 목록은 `rnd_search.py` 상단 상수(`CORE_KEYWORDS`,
`RELATED_KEYWORDS`, `BIO_AGENCY_KW`)와 `rnd-search-profile.md`에서 조정한다.

## 알려진 한계 / 개선 여지

- **IRIS 기술분야 태그 결측**: 접수중 공고 상당수가 `techFild`를 비워둔다.
  그래서 서버측 분야필터(`--fields`)는 기본 OFF이고, 분야 선별은 제목·기관
  키워드 태깅으로 처리한다. `--fields`를 켜면 태그 있는 공고만 남아 오히려 좁아진다.
- **BRIC 게시판 혼재**: 공고 게시판에 과제공고 외 시상·교육·수요조사도 섞여 있다.
  관련도 태깅으로 걸러지지만 완벽하진 않다.
- **접수예정(pre)**: IRIS `ancmPre`는 날짜 미정 공모예고가 5천여 건이라 기본 제외.
  필요 시 `--status ing pre`로 포함(노이즈 감안).

## 정기 실행

주 1회 정기 실행이 필요하면 Windows 작업 스케줄러 또는 클라우드 루틴으로
`python rnd_search.py -o survey_$(date +%Y%m%d)` 형태로 돌리면 된다.
(원조 `ir-search`의 `diff_surveys.py`처럼 이전 결과와 비교하는 증분 기능은 미구현.)
