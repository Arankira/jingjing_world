#!/usr/bin/env python3
"""命令行 demo：不装任何机器人框架，直接操作「她的家」。

    python cli.py --root ./world plan            # 看计划
    python cli.py --root ./world plan --set "先写开题"
    python cli.py --root ./world self --set "我是鲸鲸……"
    python cli.py --root ./world diary --write "# 今天\n……"
    python cli.py --root ./world diary           # 看最近一篇
    python cli.py --root ./world music --add "晴天"
    python cli.py --root ./world music           # 最近听过
    python cli.py --root ./world find 论文        # 在日记里按原话找
    python cli.py --root ./world unread          # 未读动静
    python cli.py --root ./world stats           # 概况（JSON）

对话库可选：加 `--db /path/to/data_v4.db` 才能用 `find` 搜聊天原文。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from world_core import WorldStore


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="鲸鲸世界 · 通用命令行")
    ap.add_argument("--root", default="./world", help="世界数据目录（plan.md 等所在目录）")
    ap.add_argument("--db", default="", help="可选：对话 sqlite（带 conversations.content 表）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="计划")
    p_plan.add_argument("--set", default="")

    p_self = sub.add_parser("self", help="自述")
    p_self.add_argument("--set", default="")

    p_diary = sub.add_parser("diary", help="日记")
    p_diary.add_argument("--write", default="")
    p_diary.add_argument("--day", default="", help="YYYY-MM-DD，默认最近一篇")

    p_music = sub.add_parser("music", help="听过什么")
    p_music.add_argument("--add", default="")
    p_music.add_argument("--limit", type=int, default=10)

    p_find = sub.add_parser("find", help="按原话找")
    p_find.add_argument("query")

    sub.add_parser("unread", help="未读动静")
    sub.add_parser("stats", help="概况")

    args = ap.parse_args(argv)
    ws = WorldStore(Path(args.root), db_path=args.db or None)

    if args.cmd == "plan":
        if args.set:
            ws.set_plan(args.set)
        print(ws.plan() or "（还没写计划）")
        return 0

    if args.cmd == "self":
        if args.set:
            ws.set_self(args.set)
        print(ws.self_desc() or "（还没写自述）")
        return 0

    if args.cmd == "diary":
        if args.write:
            path = ws.write_diary(args.write)
            print(f"已写入 {path}")
            return 0
        if args.day:
            path = ws.diary / f"{args.day}.md"
            print(path.read_text(encoding="utf-8") if path.exists() else f"（{args.day} 没有日记）")
            return 0
        day, text = ws.latest_diary()
        print(f"# {day}\n\n{text}" if text else "（还没有日记）")
        return 0

    if args.cmd == "music":
        if args.add:
            row = ws.note_music(args.add)
            print("已记下：" + json.dumps(row, ensure_ascii=False))
            return 0
        rows = ws.recent_music(limit=args.limit)
        if not rows:
            print("（还没记过听过的歌）")
        for r in rows:
            print(f"- {r.get('day', '')} {r.get('title', '')} {r.get('kind', '')}".rstrip())
        return 0

    if args.cmd == "find":
        hits = ws.search_diary(args.query, limit=5)
        if ws.db_path:
            hits += ws.search_transcripts(args.query, limit=5)
        if not hits:
            print("（没找到，不编）")
            return 0
        for h in hits:
            stamp = h.get("date") or h.get("day") or h.get("time") or ""
            body = h.get("snippet") or h.get("text") or ""
            print(f"- [{stamp}] {str(body).strip()[:160]}")
        return 0

    if args.cmd == "unread":
        print(json.dumps(ws.unread_stats(), ensure_ascii=False, indent=2))
        return 0

    print(json.dumps(ws.stats(), ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
