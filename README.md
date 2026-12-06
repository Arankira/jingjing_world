# 鲸鲸世界 · astrbot_plugin_jingjing_world

> 给她一个「家」：知道自己**接下来要做什么**、知道**自己是谁**（自述由她自己写）、
> 每天**写日记**、记得**听过什么**，还能按原话**翻旧账**。

AstrBot 插件。把「她是活的」这件事落到可读的文件上，而不是全塞进 system prompt。

## 两种用法

### 1) 当 AstrBot 插件（开箱即用）

把仓库放进 `AstrBot/data/plugins/`（或在面板里从 Git 安装），重载即可；下面的配置表、指令、工具都适用。

### 2) 当普通 Python 库（任意框架）

核心在 `world_core/`，**零第三方依赖**（只用标准库），不 import 任何 AstrBot 模块：

```bash
pip install "git+https://github.com/Arankira/astrbot_plugin_jingjing_world.git"
```

```python
from world_core import WorldStore

ws = WorldStore("/srv/mybot/world")        # 你的数据目录
ws.set_plan("先把论文开题写完，再去打两把游戏")
ws.write_diary("# 今天\n\n他问我今天想干嘛。")

block = ws.prompt_block(source=lambda umo: my_history(umo), umo="guild:1")
# block 直接拼到 system prompt 末尾即可（默认 ≤900 字）
```

接入任何框架只需要实现四个动作：

| 动作 | 怎么做 |
|---|---|
| 注入 | 每轮把 `ws.prompt_block(source=取历史函数, umo=会话ID)` 拼进 system |
| 记回复 | 你自己的消息表里存一份（或让 `source` 返回它） |
| 翻旧账 | `ws.search_transcripts("关键词", source=取历史函数)`；有 sqlite 也可以 `WorldStore(..., db_path=...)` |
| 日记/计划 | 指令或定时任务里调 `write_diary()` / `set_plan()` / `write_auto_diary()` |

命令行 demo（不需要任何框架）：

```bash
python cli.py --root ./world plan --set "先写开题"
python cli.py --root ./world diary --write "# 今天..."
python cli.py --root ./world find 开题
python example_any_bot.py     # 完整接入示例（写一个假框架，跑通注入/检索/日记）
```

AstrBot 适配层（`main.py` / `page_api.py`）只是核心的一层薄壳：它把 `(core_dir)` 翻译成
`<core>/data/plugin_data/<plugin>/world`，其余逻辑全在 `world_core/` 里。

---

## 能做什么

| 能力 | 落到哪里 | 她怎么用 |
|---|---|---|
| **接下来计划** | `world/plan.md` | 每轮注入（≤900 字），指令 `计划`，工具 `world_plan` |
| **她是谁** | `world/self.md` | 一份**她自己写**的自述，每轮注入，指令 `我是谁`，工具 `world_self` |
| **写日记** | `world/diary/YYYY-MM-DD.md` | 每天 `review_hour` 自动写；指令 `回顾` 手动写；面板可读可改 |
| **听过什么** | `world/music.jsonl` | 面板「听过」页；`回顾` 时作为当天素材 |
| **翻旧账** | 对话库 + 日记 | 指令 `翻旧账 <关键词>`、工具 `world_find`，返回**带日期**的原话片段 |
| **别处动静** | `world/kv.json` 游标 | 只报「还有 N 条没看」，想看细节再 `world_find` |

「翻旧账」是纯本地检索：拿关键词去 `data_v4.db` 的会话正文和日记里找，
**只返回原文片段**，找不到就直说找不到，不编。

---

## 安装

1. 把整个目录放到 AstrBot 的 `data/plugins/` 下（目录名保持 `astrbot_plugin_jingjing_world`）
2. 重启 AstrBot（或热重载插件）
3. 首次启动会自动建目录：`data/plugin_data/astrbot_plugin_jingjing_world/world/`

无第三方依赖（只用标准库 + AstrBot 自带组件）。

要求：AstrBot 4.x（用到 `@filter.command` / `@filter.on_llm_request` / 插件页面）。

---

## 配置

| 键 | 默认 | 说明 |
|---|---|---|
| `enable` | `true` | 总开关 |
| `inject_enabled` | `true` | 每轮把「世界」注入系统提示词 |
| `inject_chars` | `900` | 注入块字数上限 |
| `recent_turns` | `6` | 注入最近几轮**原文**（别人说的，只用来理解上下文） |
| `turn_chars` | `90` | 每轮原文截断 |
| `diary_day` | `true` | 注入最近一篇日记 |
| `review_hour` | `23` | 每天几点写日记（`-1` 关闭） |
| `self_max_chars` | `400` | 「我是谁」注入上限 |
| `master_only_write` | `true` | 只有主人能改计划 / 自述 |
| `master_ids` | `""` | 主人 QQ（逗号分隔）；留空则兼容 `master_aware` 的配置 |
| `legacy_diary_dir` | `""` | 可选：旧日记目录，启动时把里面的 `*.md` 复制进来 |

> 注：注入的「最近几轮原文」是**别人的话**，提示词里明确写了「只用来理解上下文，
> 绝不要照抄或复述」——这是防止她变成复读机的关键一条。

---

## 指令

| 指令 | 说明 |
|---|---|
| `世界` | 概览：家在哪、计划、日记数、自述有没有、此刻心情 |
| `计划 [内容]` | 看/改「接下来的计划」（无参数=查看） |
| `我是谁 [内容]` | 看/改她的自述 |
| `翻旧账 <关键词>` | 按原话检索过去对话与日记 |
| `动静` | 「别处」还有多少条没看 |
| `回顾` | 现在就写今天的日记 |

## 给模型用的工具

| 工具 | 用途 |
|---|---|
| `world_find` | 按关键词翻旧账（对话 / 日记），返回带日期的片段 |
| `world_read` | 读世界里的某个文件（`plan` / `self` / `diary/<日期>`） |
| `world_unread` | 别处未读数量 |
| `world_plan` | 读写计划 |
| `world_self` | 读写自述 |

---

## 面板

插件页面 `dashboard`：概览（此刻 / 计划 / 自述 / 心情）、日记（列表 + 正文 + 补写）、
「听过」（按周/月/全部）、「翻旧账」输入框。

---

## 目录结构

```
data/plugin_data/astrbot_plugin_jingjing_world/
└─ world/
   ├─ plan.md          # 接下来的计划
   ├─ self.md          # 我是谁（她自己写的）
   ├─ mood.md          # 心情快照（外部写入）
   ├─ kv.json          # 游标等小状态
   ├─ music.jsonl      # 听过什么
   ├─ room/            # 房间小物件
   └─ diary/
      └─ YYYY-MM-DD.md
```

---

## 设计取舍

- **文件优先**：计划、自述、日记都是人可读的 markdown，坏了能手改，不需要数据库。
- **注入有上限**：整块 ≤900 字，超了截断加 `…`；避免把上下文顶爆。
- **别人的话不复述**：最近几轮原文只做「理解上下文」，并在提示词里明确禁止照抄。
- **补写不伪造**：补过去的日记时，作息段会写明「那天没记到开机/关机时间（补写）」。
- **找不到就说找不到**：`world_find` 没有命中时直接回「没有相关记录」，不编造回忆。

---

## License

MIT
