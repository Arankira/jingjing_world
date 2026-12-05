from __future__ import annotations

from typing import Any

from astrbot.api import logger
from quart import request

from . import store as store_mod

PLUGIN_NAME = store_mod.PLUGIN_NAME
PAGE_NAME = "dashboard"
EDITABLE = {"enable": bool, "inject_enabled": bool, "inject_chars": int, "recent_turns": int,
            "turn_chars": int, "diary_day": bool, "review_hour": int, "self_max_chars": int,
            "master_only_write": bool}
_ROUTES = [
    ("status", "GET"), ("unread", "GET"), ("unread_seen", "POST"), ("world", "GET"), ("plan", "POST"), ("self", "POST"),
    ("diary", "GET"), ("diary_day", "GET"), ("find", "GET"), ("config", "POST"), ("diag", "GET"),
    ("music", "GET"),
]
_REQ_LOG: list[dict[str, Any]] = []


async def _body_of(kwargs: dict) -> dict:
    data: dict = {}
    try:
        args = request.args
        for k in args:
            data[k] = args.get(k)
    except Exception:
        pass
    try:
        body = await request.get_json(silent=True)
        if isinstance(body, dict):
            data.update(body)
    except Exception:
        pass
    data.update(kwargs or {})
    return data


def _wrap(fn, name):
    async def handler(**kwargs):
        t0 = __import__("time").perf_counter()
        try:
            args = await _body_of(kwargs)
            data = await fn(args) if hasattr(fn, "__call__") else fn
            _REQ_LOG.append({"at": __import__("time").strftime("%H:%M:%S"), "ep": name,
                             "ok": True, "ms": int((__import__("time").perf_counter() - t0) * 1000)})
            return {"status": "ok", "data": data}
        except Exception as exc:
            logger.warning(f"[world] 接口 {name} 失败：{exc!r}")
            _REQ_LOG.append({"at": __import__("time").strftime("%H:%M:%S"), "ep": name,
                             "ok": False, "ms": int((__import__("time").perf_counter() - t0) * 1000)})
            return {"status": "error", "message": str(exc), "data": {}}
    handler.__name__ = f"world_page_{name}"
    return handler


class PageApi:
    def __init__(self, plugin):
        self.plugin = plugin

    async def status(self, _):
        st = self.plugin.store
        return {"version": "1.1.0", "stats": st.stats(), "config": self._cfg(),
                "paths": {"world": str(st.world), "diary": str(st.diary)}}

    async def world(self, _):
        st = self.plugin.store
        return {"plan": st.plan(), "self": st.self_desc(), "mood": st.mood_snapshot(),
                "mood_text": st.mood_text(), "stats": st.stats()}

    async def plan(self, args):
        text = str(args.get("text") or "").strip()
        if text:
            self.plugin.store.set_plan(text)
        return {"plan": self.plugin.store.plan()}

    async def self(self, args):
        text = str(args.get("text") or "").strip()
        if text:
            self.plugin.store.set_self(text)
        return {"self": self.plugin.store.self_desc()}

    async def diary(self, args):
        st = self.plugin.store
        day = str(args.get("day") or "").strip()
        if day:
            p = st.diary / f"{day}.md"
            return {"day": day, "text": st.read(p)}
        items = []
        for p in sorted(st.diary.glob("*.md"), reverse=True)[:30]:
            items.append({"day": p.stem, "size": p.stat().st_size if p.exists() else 0})
        return {"items": items, "latest": st.latest_diary()[0]}

    async def diary_day(self, args):
        st = self.plugin.store
        day = str(args.get("day") or "").strip()
        p = st.diary / f"{day}.md"
        return {"day": day, "text": st.read(p)}

    async def music(self, args):
        st = self.plugin.store
        period = str(args.get("period") or "all").lower()
        days = {"week": 7, "month": 30}.get(period, 0)
        rows = st.music_window(days)
        return {
            "ok": True,
            "period": period if days else "all",
            "rows": rows[-60:][::-1],
            "by_day": st.music_by_day(days),
            "by_mood": st.music_by_mood(days=days),
            "total": len(rows),
            "seconds": round(sum(float(r.get("seconds") or 0) for r in rows), 1),
        }

    async def find(self, args):
        st = self.plugin.store
        q = str(args.get("q") or "").strip()
        return {"q": q, "conversations": st.search_transcripts(q, limit=6),
                "diary": st.search_diary(q, limit=3)}

    async def config(self, args):
        cfg = self.plugin.config
        changed = {}
        for key, typ in EDITABLE.items():
            if key not in args:
                continue
            raw = args.get(key)
            try:
                if typ is bool:
                    val = raw if isinstance(raw, bool) else str(raw).lower() in ("1", "true", "yes", "on")
                else:
                    val = int(raw)
                cfg[key] = val
                changed[key] = val
            except Exception:
                continue
        try:
            cfg.save_config()
        except Exception:
            pass
        return {"changed": changed, "config": self._cfg()}

    async def unread(self, _):
        return self.plugin.store.unread_stats()

    async def unread_seen(self, _):
        return self.plugin.store.mark_unread_seen()

    async def diag(self, _):
        return {"routes": [f"/{PLUGIN_NAME}/page/{n}" for n, _ in _ROUTES],
                "requests": _REQ_LOG[-30:], "plugins_dir": str(self.plugin.core_dir / "data" / "plugins")}

    def _cfg(self) -> dict:
        return {k: self.plugin.config.get(k) for k in list(EDITABLE) + ["inject_chars"]}


def register(plugin) -> None:
    api = PageApi(plugin)
    ctx = plugin.context
    for name, method in _ROUTES:
        fn = getattr(api, name)
        handler = _wrap(fn, name)
        for prefix in (f"/{PLUGIN_NAME}/page/{name}", f"/{PLUGIN_NAME}/{name}", f"/{PLUGIN_NAME}/page/dashboard/{name}"):
            try:
                ctx.register_web_api(prefix, handler, [method], f"鲸鲸世界 {name}")
            except Exception as exc:
                logger.warning(f"[world] 路由 {prefix} 注册失败：{exc!r}")
