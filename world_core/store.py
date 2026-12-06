from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timedelta

EMO_CN = {"joy": "开心", "trust": "安心", "fear": "紧张", "surprise": "惊讶",
          "sadness": "难过", "disgust": "反感", "anger": "生气", "anticipation": "期待"}
from pathlib import Path
from typing import Any

DEFAULT_PLUGIN_NAME = "astrbot_plugin_jingjing_world"


def plugin_data_dir(core_dir: Path, plugin_name: str = DEFAULT_PLUGIN_NAME) -> Path:
    """AstrBot 布局下的插件数据目录（其他框架不需要用它）。"""
    return Path(core_dir) / "data" / "plugin_data" / plugin_name


KV_UNREAD = "unread_last_seen"


class WorldStore:
    """世界数据存储：plan / self / mood / diary / music / 未读游标。

    只依赖标准库，任何机器人框架都能直接用。

    ```python
    ws = WorldStore(Path("/srv/mybot/world"))       # 直接给数据目录
    ws = WorldStore.from_core_dir(Path("/srv/astrbot"))  # AstrBot 布局
    ```
    """

    def __init__(self, root: Path | str, *, db_path: Path | str | None = None) -> None:
        self.world = Path(root)
        self.base = self.world.parent
        self.room = self.world / "room"
        self.diary = self.world / "diary"
        self.plan_file = self.world / "plan.md"
        self.self_file = self.world / "self.md"
        self.mood_file = self.world / "mood.md"
        # 可选的对话库（用于「按原话翻旧账」）；不给就跳过检索
        self.db_path = Path(db_path) if db_path else None
        self.core = self.db_path.parent.parent if self.db_path else self.world
        for p in (self.world, self.room, self.diary):
            p.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_core_dir(cls, core_dir: Path | str, plugin_name: str = DEFAULT_PLUGIN_NAME) -> "WorldStore":
        """AstrBot 布局：<core>/data/plugin_data/<plugin>/world + <core>/data/data_v4.db"""
        core = Path(core_dir)
        return cls(plugin_data_dir(core, plugin_name) / "world", db_path=core / "data" / "data_v4.db")

    # ---- 文件 ----
    def read(self, path: Path, default: str = "") -> str:
        try:
            return path.read_text(encoding="utf-8")
        except Exception:
            return default

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def plan(self) -> str:
        return self.read(self.plan_file).strip()

    def set_plan(self, text: str) -> None:
        self.write(self.plan_file, text.strip() + "\n")

    def self_desc(self) -> str:
        return self.read(self.self_file).strip()

    def set_self(self, text: str) -> None:
        self.write(self.self_file, text.strip() + "\n")

    def mood_text(self) -> str:
        return self.read(self.mood_file).strip()

    def set_mood(self, text: str) -> None:
        self.write(self.mood_file, text.strip() + "\n")

    def today_diary(self) -> Path:
        return self.diary / f"{datetime.now():%Y-%m-%d}.md"

    def write_diary(self, text: str) -> Path:
        p = self.today_diary()
        self.write(p, text.strip() + "\n")
        return p

    def latest_diary(self) -> tuple[str, str]:
        files = sorted(self.diary.glob("*.md"))
        if not files:
            return "", ""
        p = files[-1]
        return p.stem, self.read(p)

    # ---- 心情（读情感插件） ----
    def mood_snapshot(self) -> dict[str, Any]:
        db = self.core / "data" / "plugin_data" / "astrbot_plugin_jingjing_emotion" / "emotion.db"
        if not db.exists():
            return {}
        try:
            con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True, timeout=2)
            con.row_factory = sqlite3.Row
            row = con.execute(
                "SELECT dominant, intensity, reason, valence, updated_at FROM mood ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            con.close()
            return dict(row) if row else {}
        except Exception:
            return {}

    # ---- 近况原文 ----
    def _load_messages(self, source: Any, umo: str) -> list[dict]:
        try:
            if isinstance(source, (list, tuple)):
                return [m for m in source if isinstance(m, dict)]
            if callable(source):
                data = source(umo)
                return json.loads(data) if isinstance(data, str) else list(data or [])
            cm = source.context.conversation_manager
            cid = cm.get_curr_conversation_id(umo)
            if not cid:
                return []
            conv = cm.get_conversation(cid, umo.split(":")[0] if ":" in umo else "qq")
            hist = getattr(conv, "history", None) or "[]"
            return json.loads(hist) if isinstance(hist, str) else list(hist or [])
        except Exception:
            return []

    def recent_turns(self, source: Any, umo: str = "", limit: int = 6, width: int = 90) -> list[str]:
        """把最近的对话整理成「她：… / 对方：…」几行。

        source 可以是三种东西，适配层按自己框架挑一种：
          * callable(umo) -> list[dict] | json str  —— 最通用
          * list[dict]（已经取好的消息，忽略 umo）
          * AstrBot 的 plugin 对象（内部走 conversation_manager）
        """
        msgs = self._load_messages(source, umo)
        if not msgs:
            return []
        out: list[str] = []
        for m in msgs[-limit:]:
            role = "她" if str(m.get("role")) in ("assistant", "bot") else "对方"
            text = str(m.get("content") or "")
            text = re.sub(r"\s+", " ", text).strip()
            if not text:
                continue
            out.append(f"{role}：{text[:width]}{'…' if len(text) > width else ''}")
        return out

    # ---- 按原话检索 ----
    def search_transcripts(
        self,
        query: str,
        limit: int = 8,
        width: int = 200,
        source: Any = None,
        umo: str = "",
    ) -> list[dict[str, Any]]:
        """按原话找聊天记录。

        先查 sqlite（如果给了 db_path），再用 `source` 里现成的消息补一遍
        （没有数据库的框架也能用）。返回 `{at, role, snippet}`，找不到就是空列表 —— 不编。
        """
        if not query.strip():
            return []
        hits: list[dict[str, Any]] = []
        db = self._db_path()
        if db is not None and db.exists():
            hits = self._search_sqlite(query, limit, width)
        if len(hits) < limit and source is not None:
            hits.extend(self._search_messages(source, query, limit - len(hits), width, umo))
        return hits[:limit]

    def _search_sqlite(self, query: str, limit: int, width: int) -> list[dict[str, Any]]:
        db = self._db_path()
        hits: list[dict[str, Any]] = []
        try:
            con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True, timeout=3)
            con.row_factory = sqlite3.Row
            rows = con.execute(
                "SELECT updated_at, content FROM conversations ORDER BY updated_at DESC LIMIT 400"
            ).fetchall()
            con.close()
        except Exception:
            return []
        for row in rows:
            raw = row["content"] or "[]"
            try:
                msgs = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                continue
            for m in msgs if isinstance(msgs, list) else []:
                text = str(m.get("content") or "")
                if not text or query not in text:
                    continue
                idx = text.find(query)
                start = max(0, idx - 80)
                hits.append({
                    "at": str(row["updated_at"]),
                    "role": "她" if str(m.get("role")) in ("assistant", "bot") else "对方",
                    "snippet": text[start:start + width],
                })
                if len(hits) >= limit:
                    return hits
        return hits

    def _search_messages(
        self,
        source: Any,
        query: str,
        limit: int,
        width: int,
        umo: str = "",
    ) -> list[dict[str, Any]]:
        """在调用方给的现成消息里搜（内存消息 / 自己的 DB 适配器都行）。"""
        hits: list[dict[str, Any]] = []
        for m in self._load_messages(source, umo):
            text = str(m.get("content") or "")
            if not text or query not in text:
                continue
            idx = text.find(query)
            hits.append({
                "at": str(m.get("at") or m.get("time") or ""),
                "role": "她" if str(m.get("role")) in ("assistant", "bot") else "对方",
                "snippet": text[max(0, idx - 80):max(0, idx - 80) + width],
            })
            if len(hits) >= limit:
                break
        return hits

    # ---- 注入块（拼给任意框架用） ----
    def prompt_block(
        self,
        source: Any = None,
        umo: str = "",
        *,
        max_chars: int = 900,
        turns: int = 6,
        turn_chars: int = 90,
        self_max_chars: int = 400,
        latest_diary_chars: int = 300,
        include_plan: bool = True,
        include_self: bool = True,
        include_mood: bool = True,
        include_recent: bool = True,
        include_diary: bool = True,
        include_music: bool = True,
        include_unread: bool = True,
    ) -> str:
        """把「她的家」拼成一段可注入的文本（默认 ≤900 字）。

        与 AstrBot 适配层 `_build_block` 同一套口径，其他框架直接调这个即可。
        最近几轮那段特意写明「是别人说的，不许照抄」——防止小模型复述用户原话。
        """
        parts: list[str] = ["# 你的世界（这是你自己过日子的地方，不是设定）"]

        if include_plan:
            plan = self.plan()
            if plan:
                parts.append(f"接下来想做的事：{plan[:200]}")
        if include_self:
            desc = self.self_desc()
            if desc:
                parts.append("你写下的自己：\n" + desc[:self_max_chars])
        if include_mood:
            mood = self.mood_snapshot()
            if mood:
                dom = EMO_CN.get(str(mood.get("dominant")), str(mood.get("dominant") or ""))
                reason = str(mood.get("reason") or "").strip()
                parts.append(f"此刻心情：{dom}，强度 {mood.get('intensity', 0)}" + (f"（{reason}）" if reason else ""))
            mood_text = self.mood_text()
            if mood_text:
                parts.append("心情值（你自己写的）：\n" + "\n".join(mood_text.splitlines()[:8]))
        if include_recent and source is not None:
            recent = self.recent_turns(source, umo, limit=turns, width=turn_chars)
            if recent:
                parts.append(
                    "刚才这几句（是**别人**说过的原文，只用来理解上下文，"
                    "绝不要照抄、改写或复述其中任何一句）：\n" + "\n".join(recent)
                )
        if include_diary:
            date, text = self.latest_diary()
            if date:
                parts.append(f"最近一篇日记（{date}）：\n{text[:latest_diary_chars]}")
        if include_music:
            try:
                mus = self.recent_music(limit=2)
                if mus:
                    parts.append("【最近听过】" + "；".join(
                        str(m.get("title") or "") + (f"（{m.get('uploader')}）" if m.get("uploader") else "")
                        for m in mus
                    ))
            except Exception:
                pass
        if include_unread:
            try:
                n = int(self.unread_stats().get("unread") or 0)
                if n > 0:
                    parts.append(f"【别处】还有 {n} 条消息没看（只报数量；想看细节就用 world_find）。")
            except Exception:
                pass

        block = "\n\n".join(parts)
        return block[:max_chars] + ("…" if len(block) > max_chars else "")

    def search_diary(self, query: str, limit: int = 5, width: int = 220) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        hits: list[dict[str, Any]] = []
        for p in sorted(self.diary.glob("*.md"), reverse=True):
            text = self.read(p)
            if query not in text:
                continue
            idx = text.find(query)
            start = max(0, idx - 90)
            hits.append({"date": p.stem, "snippet": text[start:start + width]})
            if len(hits) >= limit:
                break
        return hits

    # ---- 每日回顾 ----
    def digest_today(self, source: Any, umos: list[str], width: int = 120) -> str:
        lines: list[str] = []
        for umo in umos:
            turns = self.recent_turns(source, umo, limit=40, width=width)
            if turns:
                lines.append(f"## {umo}\n" + "\n".join(f"- {t}" for t in turns))
        return "\n\n".join(lines)

    def write_auto_diary(self, body: str) -> Path:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        head = f"# {datetime.now():%Y-%m-%d}\n\n> 由鲸鲸世界自动整理（{stamp}）\n\n"
        text = head + (body or "今天很安静，没什么特别的事。")
        mus = self.music_section(datetime.now().strftime("%Y-%m-%d"))
        if mus:
            text += "\n\n" + mus
        return self.write_diary(text)



# ---------------------------------------------------------------- 未读动静

    def _db_path(self) -> Path | None:
        return self.db_path

    def note_music(self, title: str, *, kind: str = "", uploader: str = "", seconds: float = 0.0, source: str = "", mood: str = "") -> dict:
        """记一条「今天听到的歌/音频」。"""
        title = (title or "").strip()[:120]
        if not title:
            try:
                title = os.path.splitext(os.path.basename(str(source or "")))[0][:80]
            except Exception:
                title = ""
        title = title or "（没名字的音频）"
        row = {"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "title": title, "kind": (kind or "")[:40], "uploader": uploader[:60],
               "seconds": round(float(seconds or 0), 1), "source": source[:200],
               "mood": EMO_CN.get((mood or "").strip(), (mood or "").strip())[:20]}
        p = self.world / "music.jsonl"
        try:
            with p.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except Exception:
            pass
        rows = self.recent_music(limit=20)
        lines = ["# 听过的歌", ""]
        for r in rows:
            mm = int((r.get("seconds") or 0) // 60)
            ss = int((r.get("seconds") or 0) % 60)
            who = (" · " + r["uploader"]) if r.get("uploader") else ""
            mo = (" · 当时心情 " + r["mood"]) if r.get("mood") else ""
            lines.append(f"- {r.get('at','')[:16]}  {r.get('title')}{who}（{mm}:{ss:02d}）{mo}")
        try:
            self.write(self.world / "music.md", "\n".join(lines) + "\n")
        except Exception:
            pass
        return {"ok": True, "row": row, "total": len(rows)}

    def music_rows(self, day: str = "") -> list:
        """读全部音乐记录；给 day 就只留那一天。"""
        p = self.world / "music.jsonl"
        out = []
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if day and not str(row.get("at") or "").startswith(day):
                    continue
                out.append(row)
        except Exception:
            return []
        return out

    def music_window(self, days: int = 0) -> list:
        """按「最近 N 天」过滤；days<=0 表示全部。"""
        rows = self.music_rows()
        if days <= 0:
            return rows
        cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        return [r for r in rows if str(r.get("at") or "") >= cut]

    def music_by_day(self, days: int = 0) -> list:
        """按天聚合：[{day, n, seconds, titles}]，新日子在前。"""
        buckets: dict[str, dict] = {}
        for row in self.music_window(days):
            day = str(row.get("at") or "")[:10] or "未知"
            b = buckets.setdefault(day, {"day": day, "n": 0, "seconds": 0.0, "titles": []})
            b["n"] += 1
            b["seconds"] += float(row.get("seconds") or 0)
            if row.get("title"):
                b["titles"].append(str(row["title"])[:60])
        rows = sorted(buckets.values(), key=lambda x: x["day"], reverse=True)
        for r in rows:
            r["seconds"] = round(r["seconds"], 1)
        return rows

    def music_by_mood(self, day: str = "", days: int = 0) -> list:
        """按心情聚合：[{mood, n, seconds, titles:[…]}]，按条数降序。days>0 只算最近 N 天。"""
        buckets: dict[str, dict] = {}
        src = self.music_window(days) if (days and not day) else self.music_rows(day)
        for row in src:
            mo = str(row.get("mood") or "").strip() or "没记心情"
            b = buckets.setdefault(mo, {"mood": mo, "n": 0, "seconds": 0.0, "titles": []})
            b["n"] += 1
            b["seconds"] += float(row.get("seconds") or 0)
            if row.get("title") and row["title"] not in b["titles"]:
                b["titles"].append(str(row["title"])[:60])
        rows = list(buckets.values())
        rows.sort(key=lambda x: (-x["n"], -x["seconds"]))
        for r in rows:
            r["seconds"] = round(r["seconds"], 1)
        return rows

    def music_section(self, day: str = "") -> str:
        """日记里的「今天听了什么」。没有记录返回空串。"""
        rows = self.music_rows(day)
        if not rows:
            return ""
        lines = ["## 今天听了什么"]
        for r in rows[-12:]:
            mm = int((r.get("seconds") or 0) // 60)
            ss = int((r.get("seconds") or 0) % 60)
            who = (" / " + r["uploader"]) if r.get("uploader") else ""
            mo = ("（当时心情：" + r["mood"] + "）") if r.get("mood") else ""
            lines.append(f"- {str(r.get('at') or '')[11:16]}  {r.get('title')}{who}（{mm}:{ss:02d}）{mo}")
        agg = self.music_by_mood(day)
        if agg:
            lines.append("")
            lines.append("按心情：")
            for a in agg:
                lines.append(f"- {a['mood']}：{a['n']} 条，共 {int(a['seconds'] // 60)} 分钟")
        return "\n".join(lines)

    def recent_music(self, limit: int = 5) -> list:
        p = self.world / "music.jsonl"
        out = []
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
        except Exception:
            return []
        return out[-limit:]

    def unread_stats(self) -> dict:
        """别处攒了多少条消息没看（只看用户消息，按 data_v4.db 的 platform_message_history）。"""
        db = self._db_path()
        if not db.exists():
            return {"ok": False, "error": "找不到 data_v4.db", "unread": 0, "last_seen": ""}
        try:
            conn = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True, timeout=5)
        except Exception as exc:
            return {"ok": False, "error": repr(exc)[:120], "unread": 0, "last_seen": ""}
        try:
            row = conn.execute("SELECT MAX(created_at) FROM platform_message_history").fetchone()
            newest = (row[0] or "") if row else ""
            last = str(self.kv_get(KV_UNREAD) or "")
            if not last:
                # 第一次运行：把当前最新一条当已读，避免一次性砸出历史积压
                if newest:
                    self.kv_set(KV_UNREAD, newest)
                return {"ok": True, "unread": 0, "last_seen": newest, "newest": newest, "first_run": True}
            n = conn.execute(
                "SELECT COUNT(*) FROM platform_message_history WHERE created_at > ? AND content LIKE ?",
                (last, '%"type": "user"%'),
            ).fetchone()[0]
            return {"ok": True, "unread": int(n or 0), "last_seen": last, "newest": newest}
        finally:
            conn.close()

    def mark_unread_seen(self) -> dict:
        st = self.unread_stats()
        newest = st.get("newest") or ""
        if not newest:
            db = self._db_path()
            try:
                conn = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True, timeout=5)
                newest = conn.execute("SELECT MAX(created_at) FROM platform_message_history").fetchone()[0] or ""
                conn.close()
            except Exception:
                newest = ""
        self.kv_set(KV_UNREAD, newest)
        return {"ok": True, "seen": newest, "was": st.get("unread", 0)}

    def kv_get(self, key: str, default: str = "") -> str:
        p = self.world / "kv.json"
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except Exception:
            data = {}
        v = data.get(key)
        return default if v is None else str(v)

    def kv_set(self, key: str, value: str) -> None:
        p = self.world / "kv.json"
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except Exception:
            data = {}
        data[key] = str(value or "")
        self.write(p, json.dumps(data, ensure_ascii=False, indent=2))

    def migrate_legacy_diary(self, legacy_dir: str | Path | None = None) -> dict:
        """把「旧日记目录」里的 *.md 搬进世界的 diary（不删原件）。

        `legacy_dir` 留空时读环境变量 `JINGJING_LEGACY_DIARY_DIR`；都没有就跳过，
        这样仓库里不会有任何写死的本机路径。
        """
        raw = str(legacy_dir or os.environ.get("JINGJING_LEGACY_DIARY_DIR") or "").strip()
        moved = []
        if not raw:
            return {"ok": True, "moved": 0, "skipped": "no legacy dir"}
        legacy = Path(raw)
        if not legacy.is_dir():
            return {"ok": True, "moved": 0, "skipped": f"not a dir: {legacy}"}
        for src in sorted(legacy.glob("*.md")):
            dst = self.diary / src.name
            if dst.exists():
                continue
            try:
                text = src.read_text(encoding="utf-8")
                dst.write_text(text, encoding="utf-8")
                moved.append(src.name)
            except Exception:
                pass
        return {"ok": True, "moved": len(moved), "fields": moved[-3:]}


    def stats(self) -> dict[str, Any]:
        diaries = sorted(self.diary.glob("*.md"))
        return {
            "world": str(self.world),
            "diaries": len(diaries),
            "latest_diary": diaries[-1].stem if diaries else "",
            "plan_chars": len(self.plan()),
            "self_chars": len(self.self_desc()),
            "mood": self.mood_snapshot(),
        }
