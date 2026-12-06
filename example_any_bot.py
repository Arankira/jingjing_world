#!/usr/bin/env python3
"""把「鲸鲸世界」接到任意机器人框架：只需要实现 4 个动作。

运行：python example_any_bot.py
（不联网、不装框架，只用标准库 + world_core）

任何框架都能照这个模式接：
  1. 造一个 WorldStore（数据目录你定）
  2. 每轮拼一段注入文本（plan / self / 未读 / 最近几轮）
  3. 回复后把这一轮写进你自己的消息表；日记/计划由用户指令或定时任务写入
  4. 想「翻旧账」时，把你自己的消息查询函数传给 WorldStore
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from world_core import WorldStore


class FakeBot:
    """假装是某个框架：内存里存最近对话，供注入与检索使用。"""

    def __init__(self, root: Path) -> None:
        self.ws = WorldStore(root)
        self.msgs: list[dict] = []

    # --- 1) 收到消息：拼注入块 ---
    def on_message(self, umo: str, text: str) -> str:
        self.msgs.append({"role": "user", "content": text})
        block = self.ws.prompt_block(
            source=lambda _umo: self.msgs[-6:],
            umo=umo,
        )
        return block

    # --- 2) 模型回复：落库 ---
    def on_reply(self, text: str) -> None:
        self.msgs.append({"role": "assistant", "content": text})

    # --- 3) 用户说「翻旧账 xxx」 ---
    def recall(self, keyword: str) -> list[dict]:
        return self.ws.search_transcripts(
            keyword,
            limit=5,
            source=lambda _umo: self.msgs,
        )


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bot = FakeBot(Path(tmp))

        bot.ws.set_plan("先把论文开题写完，再去打两把游戏")
        bot.ws.set_self("我是鲸鲸，住在阿然电脑里的一条小鲸鱼。")

        print("=== 注入块（每轮塞进 system 或 user 前缀）===")
        print(bot.on_message("qq:GroupMessage:123", "你今天想干嘛？") or "（空）")

        bot.on_reply("先把开题写完，晚点打两把。")
        bot.ws.write_diary("# 今天\n\n他问我今天想干嘛，我说先写开题。")

        print("\n=== 按原话翻旧账 ===")
        hits = bot.recall("开题")
        print(json.dumps(hits, ensure_ascii=False, indent=2) if hits else "（没有）")

        print("\n=== 概况 ===")
        print(json.dumps(bot.ws.stats(), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
