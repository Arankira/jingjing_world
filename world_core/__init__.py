"""鲸鲸世界 · 框架无关核心（world_core）

只依赖 Python 标准库：把「她的家」落到磁盘上的几个文件 + 一个 sqlite 检索。

```python
from world_core import WorldStore

ws = WorldStore("D:/bots/mybot/world")          # 直接给数据目录
ws.set_plan("先把论文开题写完，再去打两把游戏")
print(ws.plan())

ws.write_diary("# 今天\n\n和阿然聊了会儿。")
print(ws.latest_diary())
```

「最近几轮对话」和「按原话翻旧账」需要宿主提供入口（见 `_load_messages` 的注释）：
传一个 `callable(umo) -> list[dict]`、直接传消息列表，或传 AstrBot 的 plugin 对象都行。
"""

from .store import (
    DEFAULT_PLUGIN_NAME,
    EMO_CN,
    KV_UNREAD,
    WorldStore,
    plugin_data_dir,
)

__all__ = [
    "WorldStore",
    "EMO_CN",
    "KV_UNREAD",
    "DEFAULT_PLUGIN_NAME",
    "plugin_data_dir",
]
__version__ = "1.1.0"
