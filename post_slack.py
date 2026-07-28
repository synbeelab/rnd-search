#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""post_slack.py — survey.jsonl을 읽어 SynBEE R&D 공고 서베이를 Slack에 게시.

GitHub Actions에서 cloud_crawl.py 실행 직후 호출된다. 표준 라이브러리만 사용
(urllib)하며 Slack Web API chat.postMessage로 봇 토큰 게시한다.

환경변수:
  SLACK_BOT_TOKEN  (필수)  xoxb-... 봇 토큰. chat:write 권한 + 채널 초대 필요.
  SLACK_CHANNEL    (선택)  기본 C0BKW7H4ABU (#일정)
  SLACK_ERR_CHANNEL(선택)  오류 게시 채널. 기본 C0B2QJ179K6 (#papers-daily)
  SURVEY_PATH      (선택)  기본 survey.jsonl

메시지가 3500자를 넘으면 핵심 섹션을 부모로 올리고 관련 섹션을 스레드로 잇는다.
"""
import datetime as _dt
import json
import os
import sys
import urllib.request

CHANNEL = os.environ.get("SLACK_CHANNEL", "C0BKW7H4ABU")
ERR_CHANNEL = os.environ.get("SLACK_ERR_CHANNEL", "C0B2QJ179K6")
SURVEY = os.environ.get("SURVEY_PATH", "survey.jsonl")
MAX_RELATED = 30
SLACK_API = "https://slack.com/api/chat.postMessage"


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


def line(r):
    dd = r.get("d_day")
    dds = f"D-{dd}" if isinstance(dd, int) else "D-?"
    end = r.get("apply_end") or "마감미정"
    ag = r.get("agency") or "—"
    return f"• {dds} | {end} | <{r['url']}|{r['title']}> — {ag}"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔/러너 로그 한글
    token = os.environ.get("SLACK_BOT_TOKEN")
    dry = os.environ.get("DRY_RUN") == "1"
    if not token and not dry:
        print("SLACK_BOT_TOKEN 미설정 (테스트는 DRY_RUN=1)", file=sys.stderr)
        return 1

    kst = (_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=9))
    wd = ["월", "화", "수", "목", "금", "토", "일"][kst.weekday()]
    date_str = f"{kst:%Y-%m-%d} ({wd})"

    try:
        recs = [json.loads(l) for l in open(SURVEY, encoding="utf-8") if l.strip()]
    except Exception as e:  # noqa: BLE001
        post(token, ERR_CHANNEL, f":warning: R&D 공고 서베이 오류: survey 읽기 실패 — {e}")
        return 1

    core = [r for r in recs if r.get("relevance") == "핵심"]
    rel = [r for r in recs if r.get("relevance") == "관련"]

    def keyf(r):
        dd = r.get("d_day")
        return dd if isinstance(dd, int) else 10 ** 9
    core.sort(key=keyf)
    rel.sort(key=keyf)

    header = (f":test_tube: *SynBEE R&D 공고 서베이 — {date_str}*\n"
              f"현재 접수중 · 화공·생공·바이오 · 핵심 {len(core)}건 / 관련 {len(rel)}건  "
              f"(교육 제외, 시상·학술상 포함)")

    if not core and not rel:
        post(token, CHANNEL,
             f"{header}\n이번 주 접수중인 화공·생공·바이오 R&D 공고 중 "
             f"핵심/관련 항목이 없습니다.")
        return 0

    core_block = ":dart: *핵심*\n" + ("\n".join(line(r) for r in core)
                                     if core else "_해당 없음_")
    rel_items = rel[:MAX_RELATED]
    rel_block = ":microscope: *관련*\n" + ("\n".join(line(r) for r in rel_items)
                                          if rel_items else "_해당 없음_")
    if len(rel) > MAX_RELATED:
        rel_block += f"\n…외 {len(rel) - MAX_RELATED}건"

    full = f"{header}\n\n{core_block}\n\n{rel_block}"
    if dry:
        print(f"[DRY_RUN] len={len(full)} chars, split={'yes' if len(full) > 3500 else 'no'}\n")
        print(full)
        return 0
    if len(full) <= 3500:
        post(token, CHANNEL, full)
    else:  # 분할: 핵심(부모) + 관련(스레드)
        parent_ts = post(token, CHANNEL, f"{header}\n\n{core_block}")
        post(token, CHANNEL, rel_block, thread_ts=parent_ts)
    print(f"posted: 핵심 {len(core)} / 관련 {len(rel)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
