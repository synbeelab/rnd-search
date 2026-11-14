"""지원자격·대상·예측·seen 로직 단위 테스트 (네트워크 없음)."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cloud_crawl as cc  # noqa: E402
import post_slack as ps  # noqa: E402

TODAY = dt.date(2026, 11, 14)


# ------------------------------------------------------------ 지원자격(A)
def test_nrf_basic_research_is_core_without_bio_words():
    title = "2027년도 과학기술정보통신부 기초연구사업 1차 신규과제 공모"
    assert cc.relevance(title, "", "과학기술정보통신부") == "핵심"


def test_company_only_calls_are_excluded():
    cases = [
        ("2026년 그린바이오 소재 첨단분석시스템 활성화 지원사업(장비활용) 수혜기업 모집 공고", "포항테크노파크"),
        ("2026년 한국합성생물학발전협의회 회원모집 안내", "한국합성생물학발전협의회"),
        ("[10x Genomics] 혈액 싱글셀 RNA·단백질 동시 분석 키트 무상 지원 프로그램", "10x Genomics"),
        ("2026년도 올해의 생명과학보도상 공고", "생화학분자생물학회"),
        ("2026년도 딥테크 챌린지 프로젝트(DCP)생태계혁신형 시행계획 공고",
         "중소벤처기업부 / 중소기업기술정보진흥원"),
    ]
    for title, agency in cases:
        assert cc.relevance(title, "", agency) == "제외", title


def test_student_programs_are_tagged_and_kept():
    title = "2026년 한미 이공분야 학생인력교류 프로그램(NSF IRES) 운영지원사업 신규과제 공모"
    assert cc.audience(title) == "학생"
    assert cc.relevance(title, "", "과학기술정보통신부 / 한국연구재단") == "관련"
    assert cc.audience("2026년도 1차 개인기초연구(세종과학펠로우십(국내트랙)) 신규과제 공모") == "학생"
    assert cc.audience("2026년도 1차 개인기초연구(신진연구(유형A)) 신규과제 공모") == "교수"


def test_irrelevant_ict_call_stays_other():
    assert cc.relevance("AI 기반 주파수 간섭분석 기술 개발사업", "",
                        "과학기술정보통신부 / 정보통신기획평가원") == "기타"


# ------------------------------------------------------------ 예측(B)
def _fc(title, start, rel="핵심"):
    return {"title": title, "relevance": rel, "junk": False, "edu": False,
            "status": "예상", "last_year_start": start, "id": title}


def test_series_key_ignores_year_round_and_revision():
    a = cc.series_key("2026년도 제1차 보건의료기술 연구개발사업 신규지원 대상과제 통합공고(수정)")
    b = cc.series_key("2027년도 1차 보건의료기술 연구개발사업 신규지원 대상과제 통합공고")
    assert a == b


def test_select_forecast_dedups_and_skips_open_and_irrelevant():
    fc = [
        _fc("2026년도 바이오·의료기술개발 사업 신규과제 제1차 공모", "2026-01-09"),
        _fc("2026년도 바이오·의료기술개발 사업 신규과제 제1차 공모(수정)", "2026-01-12"),
        _fc("2026년도 리더연구 후속과제 공모", "2025-12-12"),
        _fc("2026년 AI 반도체 개발사업 신규과제 공모", "2025-12-12", rel="기타"),
    ]
    open_recs = [{"title": "2027년도 리더연구 후속과제 공모"}]
    picked = cc.select_forecast(fc, open_recs)
    assert [p["last_year_start"] for p in picked] == ["2026-01-09"]
    assert picked[0]["series"]


def test_forecast_crawl_keeps_only_last_year_window(monkeypatch):
    rows = [
        {"ancmId": "1", "ancmTl": "2026년도 개인기초연구 신규과제 공모", "rcveStrDe": "2025.12.03",
         "ancmDe": "2025-12-01", "sorgnNm": "한국연구재단"},
        {"ancmId": "2", "ancmTl": "2026년도 개인기초연구 2차 공모", "rcveStrDe": "2026.03.03",
         "ancmDe": "2026-03-01", "sorgnNm": "한국연구재단"},
        {"ancmId": "3", "ancmTl": "옛 공고", "rcveStrDe": "2025.08.01",
         "ancmDe": "2025-08-01", "sorgnNm": "한국연구재단"},
    ]

    class FakeSession:
        def get(self, *a, **k):
            return None

    monkeypatch.setattr(cc, "iris_page", lambda s, prg, page, sorgn="": (rows if page == 1 else [], {}))
    got = cc.crawl_iris_forecast(FakeSession(), TODAY)
    assert [g["id"] for g in got] == ["1"]
    assert got[0]["status"] == "예상" and got[0]["last_year_start"] == "2025-12-03"


# ------------------------------------------------------------ 신규만(C)
def _live(i, dd, rel="핵심"):
    return {"source": "iris", "id": str(i), "title": f"공고{i}", "relevance": rel,
            "d_day": dd, "status": "접수중", "url": "u", "agency": "a"}


def test_classify_splits_new_urgent_and_repeat():
    recs = [_live(1, 20), _live(2, 5), _live(3, 30), _live(4, 10, rel="기타")]
    seen = {"iris:2": "2026-11-07", "iris:3": "2026-11-07"}
    new, urgent, rest, fc_new, fc_old = ps.classify(recs, seen)
    assert [r["id"] for r in new] == ["1"]
    assert [r["id"] for r in urgent] == ["2"]
    assert [r["id"] for r in rest] == ["3"]
    assert fc_new == [] and fc_old == []


def test_forecast_shown_once():
    f = dict(_fc("2026년도 리더연구 후속과제 공모", "2025-12-12"), series="리더연구후속과제공모")
    _, _, _, fc_new, _ = ps.classify([f], {})
    assert len(fc_new) == 1
    seen = ps.updated_seen({}, [f], TODAY)
    _, _, _, fc_new2, fc_old2 = ps.classify([f], seen)
    assert fc_new2 == [] and len(fc_old2) == 1


def test_updated_seen_prunes_old_and_does_not_mutate():
    seen = {"iris:old": "2025-01-01", "iris:keep": "2026-10-01"}
    out = ps.updated_seen(seen, [_live(9, 3)], TODAY)
    assert "iris:old" not in out and "iris:keep" in out and out["iris:9"] == "2026-11-14"
    assert "iris:old" in seen  # 원본 불변


def test_load_seen_missing_or_corrupt(tmp_path):
    assert ps.load_seen(str(tmp_path / "none.json")) == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert ps.load_seen(str(bad)) == {}


def test_chunk_respects_limit():
    blocks = ["h" * 50, "\n".join("x" * 40 for _ in range(30))]
    msgs = ps.chunk(blocks, limit=300)
    assert all(len(m) <= 300 for m in msgs)
    assert "".join(msgs).count("x") == 40 * 30


def test_build_messages_quiet_week():
    body, thread = ps.build_messages("2026-11-14 (토)", [_live(1, 20)], {"iris:1": "2026-11-07"})
    assert "새로 올라온" in body[0] and thread == []


# ------------------------------------------------------------ NRF 신규사업공모
NRF_HTML = '''
<div class="public-notice-block"><div class="pnb-state">
 <div class="state-block style--color-red"><span class="block-text"> 접수대기 </span></div></div>
 <div class="pnb-title"><a href="javascript:;" class="title-name view_btn" data-post_no="285270"
  data-post_close_yn="N" data-biz_no="142">2027년도 과학기술정보통신부 기초연구사업 1차 신규과제 공모</a></div>
 <span class="bread-crumb-text">${item?.bizCatNm}</span>
 <ul class="pnb-info"><li><span class="info-text"><b>접수일자</b> : 2026-11-25 14:00 ~ 2026-12-07 18:00</span></li></ul>
</div>
<div class="public-notice-block"><div class="pnb-state">
 <div class="state-block"><span class="block-text"> 접수마감 </span></div></div>
 <div class="pnb-title"><a class="title-name view_btn" data-post_no="1" data-biz_no="2">옛 공고</a></div>
</div>
'''


def test_parse_nrf_blocks():
    rows = cc.parse_nrf_blocks(NRF_HTML)
    assert rows[0] == ("285270", "2027년도 과학기술정보통신부 기초연구사업 1차 신규과제 공모",
                       "접수대기", "", "2026-11-25 14:00 ~ 2026-12-07 18:00")
    assert rows[1][2] == "접수마감"


def test_crawl_nrf_keeps_pending_and_drops_closed():
    class FakeResp:
        def __init__(self, text):
            self.text = text

    class FakeSession:
        def get(self, url, **k):
            return FakeResp(NRF_HTML if "pageNum=1" in url else "")

    got = cc.crawl_nrf(FakeSession(), TODAY)
    assert len(got) == 1
    r = got[0]
    assert r["status"] == "접수예정" and r["relevance"] == "핵심"
    assert r["apply_start"] == "2026-11-25" and r["d_day"] == 23


def test_student_rule_skips_unrelated_fields():
    ag = "한국연구재단"
    assert cc.relevance("2027년 반도체 글로벌 첨단 팹 연계활용사업 해외(Imec) 인턴십 연수생 선정 공고", "", ag) == "기타"
    assert cc.relevance("2027년도 CERN 협력사업 이론물리 공동연구 대학원생 파견 공고", "", ag) == "기타"


def test_forecast_drops_last_year_typed_calls_when_unified_call_is_open():
    fc = [_fc("2026년도 1차 개인기초연구(신진연구(유형A)) 신규과제 공모", "2025-12-03"),
          _fc("2026년도 리더연구 후속과제 공모", "2025-12-12")]
    open_recs = [{"title": "2027년도 과학기술정보통신부 기초연구사업 1차 신규과제 공모"}]
    picked = cc.select_forecast(fc, open_recs)
    assert [p["title"] for p in picked] == ["2026년도 리더연구 후속과제 공모"]


def test_pending_line_shows_open_date():
    r = dict(_live(1, 23), status="접수예정", apply_start="2026-11-25", apply_end="2026-12-07")
    assert "(접수 11-25부터)" in ps.line(r)


# ------------------------------------------------------------ 2026-11-14 감사에서 놓친 유형
def test_audit_misses_are_now_caught():
    ag = "과학기술정보통신부 / 한국연구재단"
    core = ["2026년도 휴먼프론티어과학프로그램(HFSP) 협력사업 신규과제 공고",
            "2026년도 국가과학자지원사업(리더급 국가과학기술자) 공모",
            "2026년도 2차 개인기초연구(핵심연구(기본연구B)) 신규과제 공모(수정)"]
    related = ["2026년도 한-프랑스(ANR) 공동연구사업 신규과제 공모",
               "2027년도 한-일(JSPS) 협력사업 신규과제 공모(협력연구·공동세미나)",
               "2026년도 미래개척융합과학기술개발사업 신규과제 제1차 공모",
               "2026년도 국가연구소(NRL2.0)사업 신규과제 공모",
               "2026년도 치매의료기술연구개발사업 1차 신규과제 공모"]
    for t in core:
        assert cc.relevance(t, "", ag) == "핵심", t
    for t in related:
        assert cc.relevance(t, "", ag) == "관련", t
    for t in ["2026년도 이공분야 학술연구지원사업(박사과정생연구장려금지원) 신규과제 공모",
              "2026년 이공계 연구생활장려금 지원 사업 하반기 신규과제 공고",
              "2026년도 이공분야 학술연구지원사업(Post-Doc. 성장형 연구지원(단독연구유형)) 신규과제 공모"]:
        assert cc.relevance(t, "", ag) == "관련" and cc.audience(t) == "학생", t


def test_program_words_ignored_for_other_fields():
    assert cc.relevance("(공고-국-제03호) 2026년 협력거점형 국토교통 국제협력 연구개발사업",
                        "", "국토교통부 / 국토교통과학기술진흥원") == "기타"
    assert cc.relevance("2026년도 SDV대응가혹환경극복자동차반도체핵심IP원천기술개발사업 신규과제 공모",
                        "", "과학기술정보통신부 / 한국연구재단") == "기타"


def test_nrf_category_words_do_not_rescue_other_fields():
    t = "2027년 반도체 글로벌 첨단 팹 연계활용사업 하반기 해외(Imec) 인턴십 연수생 선정 공고 안내"
    crumb = "[미래유망원천기술개발 > 나노·소재기술개발사업 > 반도체 글로벌 첨단 팹 연계 활용 사업]"
    assert cc.relevance(t, crumb, "한국연구재단") == "기타"
