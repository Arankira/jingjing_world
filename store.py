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

PLUGIN_NAME = "astrbot_plugin_jingjing_world"


def data_dir(core_dir: Path) -> Path:
    return Path(core_dir) / "data" / "plugin_data" / PLUGIN_NAME


KV_UNREAD = "unread_last_seen"


class WorldStore:
    def __init__(self, core_dir: Path) -> None:
        self.core = Path(core_dir)
        self.base = data_dir(self.core)
        self.world = self.base / "world"
        self.room = self.world / "room"
        self.diary = self.world / "diary"
        self.plan_file = self.world / "plan.md"
        self.self_file = self.world / "self.md"
        self.mood_file = self.world / "mood.md"
        for p in (self.world, self.room, self.diary):
            p.mkdir(parents=True, exist_ok=True)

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
    def recent_turns(self, plugin: Any, umo: str, limit: int = 6, width: int = 90) -> list[str]:
        try:
            cm = plugin.context.conversation_manager
            cid = cm.get_curr_conversation_id(umo)
            if not cid:
                return []
            conv = cm.get_conversation(cid, umo.split(":")[0] if ":" in umo else "qq")
            hist = getattr(conv, "history", None) or "[]"
            msgs = json.loads(hist) if isinstance(hist, str) else hist
        except Exception:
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
    def search_transcripts(self, query: str, limit: int = 8, width: int = 200) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        db = self.core / "data" / "data_v4.db"
        if not db.exists():
            return []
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
    def digest_today(self, plugin: Any, umos: list[str], width: int = 120) -> str:
        lines: list[str] = []
        for umo in umos:
            turns = self.recent_turns(plugin, umo, limit=40, width=width)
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

    def _db_path(self) -> Path:
        return self.core / "data" / "data_v4.db"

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
