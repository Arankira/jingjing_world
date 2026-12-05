from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from astrbot.api import logger
from astrbot.api.event import filter
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.api.message_components import Plain
from astrbot.core.agent.tool import FunctionTool

from . import store as store_mod
from . import page_api

PLUGIN_NAME = store_mod.PLUGIN_NAME
EMO_CN = {
    "joy": "开心", "trust": "安心", "fear": "紧张", "surprise": "惊讶",
    "sadness": "难过", "disgust": "反感", "anger": "生气", "anticipation": "期待",
}


class _BaseTool(FunctionTool):
    """所有世界工具的基类。

    框架调用类式工具时会先看有没有自定义 call()（func_tool_manager.py:265-268），
    没有就回落 run(event, **kwargs)，把整个事件塞进第一个业务参数。这里显式实现
    call()，按 kwargs 原样透传给 run()。
    """

    def __init__(self, plugin: "JingjingWorldPlugin") -> None:
        super().__init__(name=self.NAME, description=self.DESC, parameters=dict(self.PARAMS))
        self.plugin = plugin

    async def call(self, context, **kwargs) -> str:
        return await self.run(**kwargs)


class WorldFindTool(_BaseTool):
    NAME = "world_find"
    DESC = "按原话关键词，在她过去的对话和日记里翻找。找不到就说没有，别自己编。"
    PARAMS = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "要检索的原话片段，比如「白开水」「开题」"},
            "limit": {"type": "integer", "description": "最多返回几条，默认 6"},
        },
        "required": ["query"],
    }

    async def run(self, query: str = "", limit: int = 6) -> str:
        st = self.plugin.store
        q = (query or "").strip()
        if not q:
            return "给我一个词，我才好去翻。"
        convo = st.search_transcripts(q, limit=limit)
        diaries = st.search_diary(q, limit=min(3, limit))
        if not convo and not diaries:
            return f"没找到和「{q}」有关的记录。"
        parts = [f"关于「{q}」找到这些："]
        for h in convo:
            parts.append(f"- [{h['at']}] {h['role']}：{h['snippet']}")
        for d in diaries:
            parts.append(f"- [日记 {d['date']}] {d['snippet']}")
        return "\n".join(parts)


class WorldReadTool(_BaseTool):
    NAME = "world_read"
    DESC = "读她自己的东西：plan（接下来的计划）/ self（我是谁）/ mood（心情值）/ latest_diary（最近一篇日记）。"
    PARAMS = {
        "type": "object",
        "properties": {"what": {"type": "string", "enum": ["plan", "self", "mood", "latest_diary"]}},
        "required": ["what"],
    }

    async def run(self, what: str = "plan") -> str:
        st = self.plugin.store
        if what == "plan":
            return st.plan() or "（她还没写接下来的计划）"
        if what == "self":
            return st.self_desc() or "（还没有「我是谁」）"
        if what == "mood":
            return st.mood_text() or "（还没写心情）"
        date, text = st.latest_diary()
        return f"[{date}]\n{text}" if date else "（还没有日记）"


class WorldUnreadTool(_BaseTool):
    NAME = "world_unread"
    DESC = "别处（别的人群/私聊）还攒着多少条没看的消息，只看数量。想真去看就用 world_find 翻原话。"
    PARAMS = {"type": "object", "properties": {}, "required": []}

    async def run(self, **_: Any) -> str:
        st = self.plugin.store.unread_stats()
        n = int(st.get("unread") or 0)
        if not n:
            return "别处没有新动静。"
        return f"别处还攒着 {n} 条动静没看（想翻就用 world_find 说个词）。"


class WorldPlanTool(_BaseTool):
    NAME = "world_plan"
    DESC = "把「接下来想做什么」写进她自己的计划里（会覆盖上一版）。"
    PARAMS = {
        "type": "object",
        "properties": {"text": {"type": "string", "description": "一句话计划，比如「先把论文开题写完，再去打两把游戏」"}},
        "required": ["text"],
    }

    async def run(self, text: str = "") -> str:
        if not (text or "").strip():
            return "计划是空的。"
        self.plugin.store.set_plan(text)
        return f"计划已记下：{text.strip()[:60]}"


class WorldSelfTool(_BaseTool):
    NAME = "world_self"
    DESC = "改写她写给自己的「我是谁」。写下此刻的她是谁、在意什么、说话什么样。"
    PARAMS = {
        "type": "object",
        "properties": {"text": {"type": "string", "description": "自述正文"}},
        "required": ["text"],
    }

    async def run(self, text: str = "") -> str:
        if not (text or "").strip():
            return "自述是空的。"
        self.plugin.store.set_self(text)
        return "「我是谁」已更新。"


@register(PLUGIN_NAME, "Aran", "鲸鲸世界：她自己的家、计划、日记与按原话翻旧账", "1.1.0")
class JingjingWorldPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None) -> None:
        super().__init__(context)
        self.config = config or {}
        self.core_dir = Path(StarTools.get_data_dir(PLUGIN_NAME)).parents[2]
        self.store = store_mod.WorldStore(self.core_dir)
        self._seen_umos: list[str] = []
        self._last_review_day = ""
        self._task: asyncio.Task | None = None

    # ---- 配置 ----
    def _cfg(self, key: str, default):
        try:
            v = self.config.get(key, default)
            return default if v is None else v
        except Exception:
            return default

    def _enabled(self) -> bool:
        return bool(self._cfg("enable", True))

    # ---- 生命周期 ----

    async def write_diary_now(self, body: str = "", force: bool = True) -> dict:
        """让世界现在就写今天的日记（供中枢「日记」页调用）。"""
        try:
            if force or not self.store.today_diary().exists():
                if body:
                    self.store.write_diary(body)
                    return {"ok": True, "day": self.store.today_diary().stem, "by": "echo"}
                text = self.store.digest_today(self, list(self._seen_umos), width=120)
                self.store.write_auto_diary(text)
            return {"ok": True, "day": self.store.today_diary().stem, "by": "world"}
        except Exception as exc:
            return {"ok": False, "error": repr(exc)[:160]}

    async def initialize(self) -> None:
        try:
            self.context.add_llm_tools(
                WorldFindTool(self), WorldReadTool(self), WorldPlanTool(self), WorldSelfTool(self), WorldUnreadTool(self)
            )
        except Exception as exc:
            logger.warning(f"[world] 工具注册失败：{exc!r}")
        page_api.register(self)
        self._task = asyncio.create_task(self._loop())
        try:
            self.store.migrate_legacy_diary(str(self._cfg("legacy_diary_dir", "") or "") or None)
        except Exception:
            pass
        try:
            import astrbot.core.star.star as _core
            _core._jingjing_world = self
        except Exception:
            pass
        logger.info(f"[world] 鲸鲸世界就绪：{self.store.world}")

    async def terminate(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

    async def _loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(60)
                hour = int(self._cfg("review_hour", 23))
                if hour < 0:
                    continue
                today = datetime.now().strftime("%Y-%m-%d")
                if self._last_review_day == today or datetime.now().hour < hour:
                    continue
                self._last_review_day = today
                await self._daily_review()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning(f"[world] 定时任务出错：{exc!r}")

    async def _daily_review(self) -> None:
        body = await asyncio.to_thread(self.store.digest_today, self, list(self._seen_umos)[-6:])
        if not body.strip():
            return
        # 中枢写的日记更全（作息/视频/修复本/心情/动作/记忆）。已经有了就不覆盖，
        # 否则 22:00 这里会用一份模板把正文冲掉（2026-11-21 的真实事故）。
        try:
            today = self.store.today_diary()
            if today.exists() and today.stat().st_size > 400 and len(body.strip()) < 200:
                logger.info("[world] 今天已有中枢写好的日记，跳过自动整理")
                return
        except Exception:
            pass
        await asyncio.to_thread(self.store.write_auto_diary, body)
        logger.info("[world] 今天的日记写好了")

    # ---- 记录出现过的会话 ----
    @filter.event_message_type(filter.EventMessageType.ALL, priority=114)
    async def remember_umo(self, event) -> None:
        umo = getattr(event, "unified_msg_origin", "")
        if umo and umo not in self._seen_umos:
            self._seen_umos.append(umo)
            self._seen_umos[:] = self._seen_umos[-20:]

    # ---- 注入 ----
    @filter.on_llm_request(priority=90)
    async def inject_world(self, event, req) -> None:
        if not self._enabled() or not self._cfg("inject_enabled", True):
            return
        try:
            text, turns = await asyncio.to_thread(self._build_block, event)
        except Exception as exc:
            logger.debug(f"[world] 注入失败：{exc!r}")
            return
        if not text:
            return
        req.system_prompt = (req.system_prompt or "") + "\n\n" + text
        try:
            event.set_extra("jingjing_recent_turns", turns)
        except Exception:
            pass

    def _build_block(self, event):
        st = self.store
        turns: list[str] = []
        umo = getattr(event, "unified_msg_origin", "")
        parts: list[str] = ["# 你的世界（这是你自己过日子的地方，不是设定）"]

        plan = st.plan()
        if plan:
            parts.append(f"接下来想做的事：{plan[:200]}")
        self_desc = st.self_desc()
        if self_desc:
            parts.append("你写下的自己：\n" + self_desc[: int(self._cfg("self_max_chars", 400))])

        mood = st.mood_snapshot()
        if mood:
            dom = EMO_CN.get(str(mood.get("dominant")), str(mood.get("dominant") or ""))
            reason = str(mood.get("reason") or "").strip()
            extra = f"（{reason}）" if reason else ""
            parts.append(f"此刻心情：{dom}，强度 {mood.get('intensity', 0)}{extra}")

        mood_text = st.mood_text()
        if mood_text:
            parts.append("心情值（你自己写的）：\n" + "\n".join(mood_text.splitlines()[:8]))

        if umo:
            turns = st.recent_turns(self, umo, limit=int(self._cfg("recent_turns", 6)), width=int(self._cfg("turn_chars", 90)))
            if turns:
                parts.append(
                    "刚才这几句（是**别人**说过的原文，只用来理解上下文，"
                    "绝不要照抄、改写或复述其中任何一句）：\n" + "\n".join(turns)
                )

        if self._cfg("diary_day", True):
            date, text = st.latest_diary()
            if date:
                parts.append(f"最近一篇日记（{date}）：\n{text[:300]}")

        try:
            mus = st.recent_music(limit=2)
            if mus:
                parts.append("【最近听过】" + "；".join(
                    str(m.get("title") or "") + (f"（{m.get('uploader')}）" if m.get("uploader") else "")
                    for m in mus
                ))
        except Exception:
            pass

        try:
            n = int(st.unread_stats().get("unread") or 0)
            if n > 0:
                parts.append(f"【别处】还有 {n} 条消息没看（只报数量；想看细节就用 world_find）。")
        except Exception:
            pass

        block = "\n\n".join(parts)
        limit = int(self._cfg("inject_chars", 900))
        return block[:limit] + ("…" if len(block) > limit else ""), turns

    # ---- 指令 ----
    def _is_master(self, event) -> bool:
        try:
            uid = str(event.get_sender_id() or "")
        except Exception:
            return False
        # 优先本插件配置；没配再兼容 master_aware / master_aware 的配置文件
        raw = str(self._cfg("master_ids", "") or "").strip()
        masters = [x for x in re.split(r"[,，\s]+", raw) if x]
        if not masters:
            try:
                path = self.core_dir / "data" / "config" / "astrbot_plugin_master_aware_config.json"
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                masters = data.get("master_qq") or data.get("master") or []
            except Exception:
                masters = []
        if isinstance(masters, str):
            masters = [masters]
        return uid and uid in {str(m) for m in masters}

    @filter.command("世界", alias={"我的世界"})
    async def cmd_world(self, event, arg: str = ""):
        st = self.store
        date, text = st.latest_diary()
        stat = st.stats()
        lines = [
            f"家：{st.world}",
            f"计划：{st.plan() or '（还没定）'}",
            f"日记：{stat['diaries']} 篇" + (f"，最近是 {date}" if date else ""),
            f"我是谁：{'有' if st.self_desc() else '还没写'}",
        ]
        mood = st.mood_snapshot()
        if mood:
            lines.append(f"此刻：{EMO_CN.get(str(mood.get('dominant')), '')} {mood.get('intensity', 0)}")
        yield event.plain_result("\n".join(lines))

    @filter.command("计划", alias={"接下来的计划"})
    async def cmd_plan(self, event, arg: str = ""):
        text = (arg or "").strip()
        if not text:
            yield event.plain_result("现在记着：" + (self.store.plan() or "（空）"))
            return
        if not self._is_master(event):
            yield event.plain_result("计划只让主人改。")
            return
        self.store.set_plan(text)
        yield event.plain_result("记下了：" + text[:60])

    @filter.command("我是谁", alias={"自述"})
    async def cmd_self(self, event, arg: str = ""):
        text = (arg or "").strip()
        if not text:
            yield event.plain_result(self.store.self_desc() or "（还没写我是谁）")
            return
        if not self._is_master(event):
            yield event.plain_result("自述只让主人改。")
            return
        self.store.set_self(text)
        yield event.plain_result("「我是谁」已更新。")

    @filter.command("翻旧账", alias={"找记忆"})
    async def cmd_find(self, event, arg: str = ""):
        q = (arg or "").strip()
        if not q:
            yield event.plain_result("要找什么？给我一个词。")
            return
        convo = self.store.search_transcripts(q, limit=5)
        diaries = self.store.search_diary(q, limit=2)
        if not convo and not diaries:
            yield event.plain_result(f"没找到「{q}」。")
            return
        out = [f"关于「{q}」："]
        out += [f"- {h['role']}：{h['snippet'][:120]}" for h in convo]
        out += [f"- 日记 {d['date']}：{d['snippet'][:120]}" for d in diaries]
        yield event.plain_result("\n".join(out))

    @filter.command("动静", alias={"新动静", "未读"})
    async def cmd_unread(self, event, arg: str = ""):
        act = (arg or "").strip()
        st = self.store.unread_stats()
        n = int(st.get("unread") or 0)
        if act in ("已读", "清空", "看了"):
            self.store.mark_unread_seen()
            yield event.plain_result("好，记下都看过了。")
            return
        if not n:
            yield event.plain_result("别处没有新动静。")
            return
        yield event.plain_result(f"别处还攒着 {n} 条动静没看。要我去翻吗？（「鲸鲸 翻旧账 <词>」直接找，或者「鲸鲸 动静 已读」清掉）")

    @filter.command("回顾", alias={"今天总结"})
    async def cmd_review(self, event, arg: str = ""):
        if not self._is_master(event):
            yield event.plain_result("回顾只让主人触发。")
            return
        await self._daily_review()
        date, text = self.store.latest_diary()
        yield event.plain_result(f"写好了（{date}）：\n{(text or '')[:400]}")
