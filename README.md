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
- **접수예정(pre)**: IRIS `ancmPre`는 2026-11 기준 사실상 비어 있다(2건, 그중 1건은 테스트).
  그래서 주간 다이제스트는 접수예정 대신 **작년 같은 시기 공고 이력**으로 곧 열릴 공고를 추정한다(아래).

## 주간 자동 실행 (GitHub Actions → Slack)

`.github/workflows/weekly-digest.yml`가 **매주 토요일 08:00 KST**(= 금 23:00 UTC)에
자동 실행되어 `cloud_crawl.py`로 크롤 → `post_slack.py`로 Slack **#일정**(C0BKW7H4ABU)에 게시한다.

2026-11-14 개편 (`cloud_crawl.py` 전용 — 로컬 CLI `rnd_search.py`에는 없음):
- **지원자격(A)**: 교수 또는 학생이 지원 가능한 공고만. 기업 전용(수혜기업·참여기업·중기부/TIPA·테크노파크),
  벤더 프로모션(키트 무상지원), 회원모집, 광고제·보도상은 `제외`. 학생·포닥 대상은 🎓 표시
  (`STUDENT_MARKERS`). 제목에 바이오 단어가 없어도 NRF 기초연구·우수신진·세종펠로우십 등은
  `CORE_PROGRAMS`/`RELATED_PROGRAMS`로 살린다 — 예전엔 "기초연구사업 1차 공모"가 `기타`로 숨었다.
- **곧 열릴 공고(B)**: IRIS 마감공고 중 NRF·KEIT·KHIDI·IPET(`FORECAST_SORGN`)의 작년 오늘~+8주에
  접수 시작한 공고 → 연도·차수 지운 `series_key`로 묶어 1건씩, 이미 열린 공고와 겹치면 제외. 스레드로 게시.
  약 40페이지 조회(로컬 ~3분).
- **신규만(C)**: 게시 성공 후 `seen.json`(레포 커밋)에 알린 공고를 기록. 다음 주부터는 신규 공고 +
  이전에 알렸지만 D-7 이내인 공고만 본문에, 나머지는 건수만. 예측도 한 번 알린 시리즈는 다시 안 띄운다(400일 보관).
  초기화하려면 `seen.json`을 지우면 된다(그 주는 전부 신규로 게시).
- **NRF 신규사업공모 소스(2026-11-14 추가)**: `nrf.re.kr/biz/notice/list?menuNo=362&bizNotGubn=guide`.
  NRF는 IRIS보다 먼저 '접수대기'로 게시한다 — 2027 기초연구사업 1차는 NRF에 11월 중순 게시, IRIS 접수중은
  접수 시작일(11-25)에야 뜬다. 같은 공고는 IRIS > NRF > BRIC 순으로 하나만.
- **감사(2026-11-14)**: 지난 1년 IRIS 900건을 옛/새 규칙으로 재분류 — 옛 규칙은 개인기초연구 전 주기(25건),
  집단연구, 석·박사과정생 연구장려금, 박사후연수, 양자 공동연구, HFSP, 미래개척융합 등 105건을 '기타'로 숨겼다.
  분야 무관 사업명은 제목·기관이 다른 분야(`NONBIO_FIELD_MARKERS`/`NONBIO_AGENCIES`)면 무시한다.
- 테스트: `python -m pytest -q tests`

2026-12-12 개편 (공고를 바로 받기):
- **평일 알림(`alert.yml`)**: 월–금 09:00·15:00 KST에 새로 올라온 핵심·관련 공고와 사전공고만 #일정에 짧게 게시.
  새 공고가 없으면 아무것도 안 올린다. 토요일 다이제스트는 그 주에 알림으로 보낸 공고를 한 줄씩 다시 모은다.
- **NRF 사업일반공지 소스(`nrf_pre`)**: `menuNo=364`의 사전공고·RFP·연구자 의견수렴 글. 바이오·의료기술개발사업은
  본공고 전에 여기서 먼저 공개한다(11~12월 신약단·차세대바이오단 사전공고 4건이 예전 봇에 안 떴다).
  관련 글은 상세를 열어 의견수렴 마감일을 붙이고 :mega: 섹션으로 따로 보여 준다.
- **IRIS 접수예정**도 함께 본다(평소엔 거의 비어 있음).
- **묶음**: 같은 연도·차수의 기초연구사업(NRF 1건 + IRIS 유형별 여러 건 + BRIC)은 한 줄로 묶는다(`외 N건`).
- **잡음 제거**: 제목이 TEST인 더미 공고, 학사과정·신입생 모집 제외. 가운뎃점(‧/·) 표기 통일.
- **키워드 추가**: 합성생물, 항생제·항균, 바이오센서, 프로바이오틱·생균, 차세대·인공지능·첨단GW바이오.
- **PR 점검(`pr-dry-run.yml`)**: PR마다 실제 사이트를 크롤해 파서가 살아 있는지 annotation으로 남긴다(Slack 게시 없음).

> **왜 GitHub Actions인가**: Anthropic 클라우드 루틴 환경은 egress 정책상
> iris.go.kr·ibric.org 접근이 차단(403)된다. GitHub 러너는 제한이 없어 정상 동작한다.

### 최초 1회 설정 — Slack 봇 토큰 시크릿

레포에 시크릿 `SLACK_BOT_TOKEN`(= SynBEE Paper Bot과 동일한 `xoxb-...` 봇 토큰,
`chat:write` 권한 + 봇이 #일정에 초대돼 있어야 함)을 추가한다:

```bash
gh secret set SLACK_BOT_TOKEN --repo synbeelab/rnd-search   # 실행 후 토큰 붙여넣기
```

또는 웹: 레포 → Settings → Secrets and variables → Actions → New repository secret.

### 수동 테스트 실행

```bash
gh workflow run "Weekly R&D digest → Slack" --repo synbeelab/rnd-search
```

- `cloud_crawl.py` — 루틴/CI용 경량 단일파일 버전(기본 동작만). 로직 상수는 `rnd_search.py`와 동일하게 유지한다.
- `post_slack.py` — survey.jsonl → Slack mrkdwn 게시(stdlib만). `DRY_RUN=1`로 게시 없이 미리보기.
- 이전 결과와 비교하는 증분(diff) 기능은 미구현.
