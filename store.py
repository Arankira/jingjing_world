"""兼容层：AstrBot 适配层（main.py / page_api.py）从这里拿 WorldStore。

旧的 `WorldStore(core_dir)` 签名保持不变；真正的实现在 `world_core/store.py`，
不依赖 AstrBot —— 其他框架直接 `from world_core import WorldStore` 即可。

（这里做了 sys.path 兜底：AstrBot 加载插件时的工作目录不一定在插件目录，
但插件目录本身会被加进 sys.path；两种情况下都能 import 到 world_core。）
"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from world_core.store import (  # noqa: E402,F401
    DEFAULT_PLUGIN_NAME,
    EMO_CN,
    KV_UNREAD,
    WorldStore as CoreWorldStore,
    plugin_data_dir,
)

PLUGIN_NAME = DEFAULT_PLUGIN_NAME
data_dir = plugin_data_dir


class WorldStore(CoreWorldStore):  # noqa: D101 - 保留旧签名
    def __init__(self, core_dir: Path | str) -> None:
        core = Path(core_dir)
        super().__init__(
            plugin_data_dir(core) / "world",
            db_path=core / "data" / "data_v4.db",
        )
