#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""post_slack.py — survey.jsonl을 읽어 SynBEE R&D 공고 서베이를 Slack에 게시.

GitHub Actions에서 cloud_crawl.py 실행 직후 호출된다. 표준 라이브러리만 사용
(urllib)하며 Slack Web API chat.postMessage로 봇 토큰 게시한다.

매주 같은 공고가 반복되면 읽을 가치가 없으므로 seen.json(레포에 커밋되는 상태 파일)
으로 이미 알린 공고를 기억하고 다음만 보여 준다.
  🆕 신규 접수중 공고(핵심/관련) — 교수 대상과 🎓 학생·포닥 대상 구분
  ⏰ 이미 알렸지만 마감이 7일 이내로 다가온 공고
  📅 곧 열릴 공고(작년 같은 시기 IRIS 공고 기준, 새로 창에 들어온 것만) — 스레드

환경변수:
  SLACK_BOT_TOKEN  (필수)  xoxb-... 봇 토큰. chat:write 권한 + 채널 초대 필요.
  SLACK_CHANNEL    (선택)  기본 C0BKW7H4ABU (#일정)
  SLACK_ERR_CHANNEL(선택)  오류 게시 채널. 기본 C0B2QJ179K6 (#papers-daily)
  SURVEY_PATH      (선택)  기본 survey.jsonl
  SEEN_PATH        (선택)  기본 seen.json — 게시 성공 후에만 갱신
  DRY_RUN=1        게시·seen 갱신 없이 메시지만 출력
"""
import datetime as _dt
import json
import os
import sys
import urllib.request

CHANNEL = os.environ.get("SLACK_CHANNEL", "C0BKW7H4ABU")
ERR_CHANNEL = os.environ.get("SLACK_ERR_CHANNEL", "C0B2QJ179K6")
SURVEY = os.environ.get("SURVEY_PATH", "survey.jsonl")
STATUS = os.environ.get("STATUS_PATH", "crawl_status.json")
SEEN = os.environ.get("SEEN_PATH", "seen.json")
SOURCE_LABELS = {"iris": "IRIS", "nrf": "NRF 신규사업공모", "bric": "BRIC",
                 "forecast": "IRIS 공고이력(예측)"}
LIVE_SOURCES = {"iris", "nrf", "bric"}
SLACK_API = "https://slack.com/api/chat.postMessage"
SLACK_LIMIT = 3500
URGENT_DAYS = 7          # 이미 알린 공고라도 D-7 이내면 다시 띄운다
SEEN_RETENTION_DAYS = 400  # 예측은 연 단위 주기라 1년 넘게 기억해야 재알림이 안 난다
STUDENT_TAG = "🎓 "


def post(token, channel, text, thread_ts=None):
    payload = {"channel": channel, "text": text, "unfurl_links": False,
               "unfurl_media": False}
    if thread_ts:
        payload["thread_ts"] = thread_ts
    req = urllib.request.Request(
        SLACK_API, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8",
                 "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("ok"):
        raise RuntimeError(f"Slack API error: {data.get('error')}")
    return data.get("ts")


# ---------------------------------------------------------------- seen 상태
def item_key(r):
    if r.get("status") == "예상":
        return f"forecast:{r.get('series') or r.get('id')}"
    return f"{r.get('source')}:{r.get('id')}"


def load_seen(path):
    """없거나 깨졌으면 빈 상태 — 첫 실행은 전부 '신규'로 게시된다."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def updated_seen(seen, recs, today):
    """게시한 공고를 오늘 날짜로 추가하고 오래된 항목을 정리한 새 dict."""
    cutoff = (today - _dt.timedelta(days=SEEN_RETENTION_DAYS)).isoformat()
    out = {k: v for k, v in seen.items() if v >= cutoff}
    for r in recs:
        out.setdefault(item_key(r), today.isoformat())
    return out


def save_seen(path, seen):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(seen.items())), f, ensure_ascii=False, indent=1)
        f.write("\n")


# ---------------------------------------------------------------- 분류·서식
def _dd(r):
    dd = r.get("d_day")
    return dd if isinstance(dd, int) else 10 ** 9


def classify(recs, seen):
    """(신규, 마감임박, 계속, 예측-신규, 예측-기존) — 각 목록은 마감/시작일 순."""
    live = [r for r in recs if r.get("status") != "예상"
            and r.get("relevance") in ("핵심", "관련") and _dd(r) >= 0]
    fc = [r for r in recs if r.get("status") == "예상"]
    new = sorted((r for r in live if item_key(r) not in seen), key=_dd)
    old = [r for r in live if item_key(r) in seen]
    urgent = sorted((r for r in old if _dd(r) <= URGENT_DAYS), key=_dd)
    rest = [r for r in old if _dd(r) > URGENT_DAYS]
    fc_new = sorted((r for r in fc if item_key(r) not in seen),
                    key=lambda r: (r.get("relevance") != "핵심", r.get("last_year_start", "")))
    fc_old = [r for r in fc if item_key(r) in seen]
    return new, urgent, rest, fc_new, fc_old


def tag(r):
    return STUDENT_TAG if r.get("audience") == "학생" else ""


def line(r):
    dd = r.get("d_day")
    dds = f"D-{dd}" if isinstance(dd, int) else "D-?"
    end = r.get("apply_end") or "마감미정"
    if r.get("status") == "접수예정" and r.get("apply_start"):
        end += f" (접수 {r['apply_start'][5:]}부터)"
    ag = r.get("agency") or "—"
    return f"• {tag(r)}{dds} | {end} | <{r['url']}|{r['title']}> — {ag}"


def forecast_line(r):
    start = r.get("last_year_start", "")
    when = f"작년 {start[5:7]}/{start[8:10]} 접수시작" if len(start) >= 10 else "작년 접수"
    return f"• {tag(r)}{when} | <{r['url']}|{r['title']}> — {r.get('agency') or '—'}"


def header_line(date_str):
    return f":test_tube: *SynBEE R&D 공고 서베이 — {date_str}*"


def section(title, items, fmt=line):
    if not items:
        return ""
    return f"{title}\n" + "\n".join(fmt(r) for r in items)


def new_sections(new):
    core = [r for r in new if r.get("relevance") == "핵심"]
    rel = [r for r in new if r.get("relevance") == "관련"]
    return [section(":new: :dart: *신규 · 핵심*", core),
            section(":new: :microscope: *신규 · 관련*", rel)]


def chunk(blocks, limit=SLACK_LIMIT):
    """블록을 순서대로 limit 이하 메시지들로 묶는다(블록이 limit을 넘으면 줄 단위로 자름)."""
    msgs, cur = [], ""
    for b in (x for x in blocks if x):
        for piece in _split_block(b, limit):
            if cur and len(cur) + 2 + len(piece) > limit:
                msgs.append(cur)
                cur = piece
            else:
                cur = f"{cur}\n\n{piece}" if cur else piece
    if cur:
        msgs.append(cur)
    return msgs


def _split_block(block, limit):
    if len(block) <= limit:
        return [block]
    parts, cur = [], ""
    for ln in block.split("\n"):
        if cur and len(cur) + 1 + len(ln) > limit:
            parts.append(cur)
            cur = ln
        else:
            cur = f"{cur}\n{ln}" if cur else ln
    return parts + ([cur] if cur else [])


def build_messages(date_str, recs, seen, warn_head=""):
    """(본문 메시지 목록, 스레드 메시지 목록)."""
    new, urgent, rest, fc_new, fc_old = classify(recs, seen)
    summary = (f"접수중 신규 *{len(new)}*건 · 마감임박 {len(urgent)}건 · "
               f"이전에 알린 공고 {len(rest)}건(생략) · 곧 열릴 후보 신규 {len(fc_new)}건")
    head = f"{header_line(date_str)}\n{summary}\n_{STUDENT_TAG}= 학생·포닥에게 제안 가능 · 기업 전용·홍보성 공고 제외_"
    if warn_head:
        head += f"\n{warn_head}"
    body = [head, *new_sections(new),
            section(f":alarm_clock: *마감 임박 (D-{URGENT_DAYS} 이내, 이전에 알림)*", urgent)]
    if not new and not urgent:
        body.append("_이번 주 새로 올라온 화공·생공·바이오 공고는 없습니다._")
    thread = []
    if fc_new:
        intro = (":calendar: *곧 열릴 공고 — 작년 같은 시기(오늘~8주 뒤) IRIS 공고 기준 예측*\n"
                 "_연례 공고라 올해도 비슷한 시기에 열릴 가능성이 높습니다. "
                 "이미 열린 공고와 같은 사업일 수 있습니다._")
        thread = chunk([section(intro, fc_new, forecast_line)])
    return chunk(body), thread


# ---------------------------------------------------------------- 상태/오류
def read_status():
    """cloud_crawl.py가 남긴 수집 상태. 파일이 없으면 '알 수 없음'으로 취급한다."""
    try:
        with open(STATUS, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def source_warning(status):
    """부분 수집이면 (다이제스트 머리말 경고, 오류채널 상세) 반환. 정상이면 ('', '')."""
    if status is None:
        return (":warning: 수집 상태 파일 없음 — 결과가 불완전할 수 있습니다.",
                "crawl_status.json 이 없습니다. 크롤 단계가 비정상 종료했을 수 있습니다.")
    failed = status.get("failed_sources") or {}
    if not failed:
        return "", ""
    names = ", ".join(SOURCE_LABELS.get(k, k) for k in failed)
    head = (f":warning: *{names} 수집 실패* — 아래 목록에 {names} 공고가 "
            f"빠져 있습니다(누락 가능). 해당 사이트는 직접 확인 필요.")
    detail = "\n".join(f"• {SOURCE_LABELS.get(k, k)}: {v}" for k, v in failed.items())
    return head, detail


def report_total_failure(token, dry, date_str, err_msg):
    if not dry:
        post(token, ERR_CHANNEL, err_msg)
        post(token, CHANNEL,
             f"{header_line(date_str)}\n:rotating_light: *수집 실패* — 이번 주 공고를 "
             f"가져오지 못했습니다. IRIS·BRIC를 직접 확인해 주세요.")
    print(err_msg, file=sys.stderr)
    return 1


def kst_today():
    kst = _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=9)
    wd = ["월", "화", "수", "목", "금", "토", "일"][kst.weekday()]
    return kst.date(), f"{kst:%Y-%m-%d} ({wd})"


def publish(token, dry, body, thread):
    if dry:
        for i, m in enumerate(body + thread):
            kind = "BODY" if i < len(body) else "THREAD"
            print(f"----- [DRY_RUN {kind} {len(m)} chars]\n{m}\n")
        return
    parent = post(token, CHANNEL, body[0])
    for m in body[1:] + thread:
        post(token, CHANNEL, m, thread_ts=parent)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔/러너 로그 한글
    token = os.environ.get("SLACK_BOT_TOKEN")
    dry = os.environ.get("DRY_RUN") == "1"
    if not token and not dry:
        print("SLACK_BOT_TOKEN 미설정 (테스트는 DRY_RUN=1)", file=sys.stderr)
        return 1
    today, date_str = kst_today()
    status = read_status()
    warn_head, warn_detail = source_warning(status)

    try:
        with open(SURVEY, encoding="utf-8") as f:
            recs = [json.loads(l) for l in f if l.strip()]
    except Exception as e:  # noqa: BLE001
        return report_total_failure(token, dry, date_str,
                                    f":rotating_light: R&D 공고 서베이 실패 — survey 읽기 실패: {e}")
    # 접수중 소스가 전부 죽었으면 '0건'으로 조용히 넘기지 않는다(예측만 살아도 실패).
    if status is not None and not set(status.get("ok_sources") or []) & LIVE_SOURCES:
        return report_total_failure(token, dry, date_str,
                                    f":rotating_light: R&D 공고 서베이 전면 실패\n{warn_detail}")
    if warn_detail and not dry:
        post(token, ERR_CHANNEL,
             f":warning: R&D 공고 서베이 부분 실패 — 아래 소스가 빠진 채 게시됩니다.\n{warn_detail}")

    seen = load_seen(SEEN)
    body, thread = build_messages(date_str, recs, seen, warn_head)
    publish(token, dry, body, thread)
    if not dry:
        posted = [r for r in recs if r.get("status") == "예상"
                  or r.get("relevance") in ("핵심", "관련")]
        save_seen(SEEN, updated_seen(seen, posted, today))
    print(f"posted: body {len(body)} msg, thread {len(thread)} msg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
