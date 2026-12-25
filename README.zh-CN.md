# Agent Bridge

> 把智能体做过的事，打包成另一个智能体或人可以直接接手的交接包。

[English](README.md)

## 这是什么

`agent-bridge` 是一个用于交接的智能体 skill。智能体先按 8 段式 Checkpoint 记录自己做了什么，并列出要一起带走的项目文件和文件夹；skill 自带的 Python 脚本把这份记录做成一个 zip：一份记录做了什么、现在到哪一步的 `HANDOFF.md`，加上要继续做的项目文件。

它面向的是"会话结束了，工作还没结束"的时刻：下一个智能体要在没有对话记录的情况下接着做。

## 为什么是压缩包

没有交接包的时候，交接靠人手：把上下文从一个对话里复制出来，粘到下一个对话里，文件另外发。慢不说，还取决于粘贴的人知不知道哪些重要；漏掉的部分不会有人发现。一个 zip 把两半装在同一个文件里：做了什么，和文件本身。转发这个文件，对方下载下来接着做就行。

## 为什么是 skill

各家 agent 应用都有自己的解法。在自家应用里，交接可以比任何文件都顺：上下文自己在智能体之间流转。

| 方案 | 做什么 |
|---|---|
| [TRAE Agent Team](https://docs.trae.cn/ide_agent-team)（2026 年 12 月） | 拥有全量上下文的团队助理协调产品、设计、研发、测试等智能体；子任务并行，靠消息传递和任务列表同步。 |
| [DeepSeek Super-agent](https://github.com/deepseek-ai/dsh-superagent-prototype)（2026 年 10 月） | 一套架构探索和开源研究原型：常驻的 Router 分派任务，Worker 各自维护独立上下文。 |
| [Claude Code agent teams](https://code.claude.com/docs/en/agent-teams) | 一个会话当负责人，队友各在自己的上下文窗口里干活，靠共享任务列表和直接发消息协调。实验功能。 |
| [Codex subagents](https://developers.openai.com/codex/subagents) | ChatGPT 和 Codex 并行衍生专用智能体，把结果收进同一个回复里。 |
| [Gemini CLI subagents](https://geminicli.com/docs/core/subagents) | 主会话按需雇"专家"，各自在独立的上下文窗口里执行，完成后回报。 |
| [GitHub Agent HQ](https://github.blog/news-insights/product-news/welcome-home-agents)（2025 年 10 月） | GitHub 把 Anthropic、OpenAI、Google、Cognition、xAI 的智能体接到同一个平台上，在 GitHub、VS Code、移动端和 CLI 里用同一套界面管理。 |

它们止步的地方：

- 做得好不好，各家不一样。
- 它们协调的都是自家产品里的智能体。连跨厂商的 Agent HQ，靠的也是把各家智能体请到同一个平台上来。没有一个能把做到一半的工作带出它开始的那个应用。
- 不同的人用不同的 AI，团队协作时常常同时用着好几个。这听起来像边缘情况，直到它发生在自己身上：一个人在 A 应用里起了头，同事在 B 应用里接着做，两边没有共同的会话、上下文和任务列表，上面这些功能在边界上就全断了。
- 剩下的办法，就是上一节说的手动复制粘贴。

skill 是已经渗透到各家智能体里的扩展方式：一个带 `SKILL.md` 的文件夹，任务需要时智能体自己加载。它是开放标准，现在由 Agentic AI Foundation 维护，已有 70 多个智能体平台接入。（[Anthropic，2026 年 10 月](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)、[规范](https://agentskills.io/specification)）

所以把交接做成 skill，它就能跟着智能体走：两边是什么应用，包、脚本、文档都是同一套。转发 zip，对方下载下来接着做。agent-bridge 做成 skill，就是这个原因。

## 工作流程

1. **记录**：智能体写一份 JSON 清单：`checkpoint`（Goal；Constraints & Preferences；Completed Work；Current State；Blockers；Key Decisions；Pending User Asks；Critical Context & Relevant Files）和 `files`（路径，可带说明）。
2. **打包**：`scripts/build_handoff.py` 校验清单并生成 zip，同时输出一份 JSON 摘要，说明哪些进了包、哪些没进。
3. **交付**：智能体把 zip 发给用户，只附一句：包名。说明里不写别的：不写给接收方的使用说明，不写包里缺了什么或什么没验证（包自己会说明），除非用户问起，也不提制作过程。

## 交接包长什么样

```text
checkout-retry-handoff/
├── HANDOFF.md      # 8 段式内容，以及包里有什么、没放什么
├── handoff.json    # 智能体写的原始清单
└── project/        # 清单里列出的文件和文件夹
    ├── src/
    └── tests/
```

## 安装

需要 Python 3.8 及以上，不依赖第三方包。

```bash
git clone https://github.com/Quality-Project-Creator/agent-bridge.git
```

把文件夹复制到智能体的技能目录，命名为 `agent-bridge`。

## 使用

对智能体说，例如：

- "打个交接包，我要交给同事接着做。"
- "Hand this off so someone else can continue."

智能体会先读 `SKILL.md`，再写清单、运行脚本、把 zip 发给你。

## 清单格式

```json
{
  "title": "Checkout retry fix — handoff",
  "project_root": "/workspace/shop-api",
  "checkpoint": {
    "goal": "支付网关超时时不再重复扣款。",
    "constraints_and_preferences": ["不引入新依赖。"],
    "completed_work": ["修复 src/shop/payments.py；`pytest -q` → 142 passed。"],
    "current_state": "分支 fix/checkout-retry，commit a41c9e2；本地测试通过，未部署。",
    "blockers": "部署到 staging 需要只有用户能授予的密钥。",
    "key_decisions": ["不加队列：网关支持幂等键。"],
    "pending_user_asks": ["确认是否部署到 staging。"],
    "critical_context_and_relevant_files": "运行 `pytest -q tests/test_retry.py`。"
  },
  "files": [
    { "path": "src/shop/payments.py", "note": "本次修复" },
    { "path": "tests/test_retry.py", "note": "回归测试" }
  ]
}
```

| 字段 | 必填 | 含义 |
|---|---|---|
| `title` | | 文档标题，同时用于默认的 zip 文件名。 |
| `agent`、`created_at` | | 显示在文档头部。 |
| `project_root` | | 相对路径的基准目录，默认是清单所在文件夹。 |
| `checkpoint` | 是 | 8 段式内容，每段是 Markdown 字符串或字符串列表。 |
| `files` | 是 | 要打包的文件和文件夹：字符串，或 `{"path", "note", "exclude"}`。 |
| `exclude` | | 替换默认的文件夹排除规则，对所有条目生效。 |
| `output` | | zip 路径，相对清单所在文件夹。 |
| `max_file_mb`、`max_total_mb` | | 体积上限，默认 50 和 200。 |
| `include_secrets` | | 设为 `true` 时打包看起来像密钥的文件。 |

完整 schema 和完整示例见 [references/handoff.schema.json](references/handoff.schema.json)、[references/handoff.example.json](references/handoff.example.json)。

## 脚本

```bash
python3 scripts/build_handoff.py MANIFEST [--out ZIP] [--dry-run]
                             [--max-file-mb N] [--max-total-mb N] [--allow-secrets]
```

- 输出一份 JSON：zip 路径、文件数、每个条目的文件数、`skipped`（被跳过的项及原因）、`excluded`（命中的排除规则）和 `warnings`。
- 退出码：0 成功；2 清单有问题（未知字段、路径不存在、类型不对）；1 环境问题。
- `--dry-run` 只报告将要打包的内容，不写文件。
- zip 写完后会重新打开校验，通过后才替换旧文件。

## 默认的安全规则

- 看起来像凭据的文件（`.env`、`*.pem`、`*.key`、`id_rsa`、`.npmrc` 等）不会进包，并列在 "Not Included" 里；`.env.example` 这类模板照常打包。
- 列出的文件夹内部会跳过 `.git`、`node_modules`、`__pycache__`、虚拟环境和缓存目录。直接列出这些文件夹本身，或单独列出一个文件，都会照常打包。
- 超过 50 MB 的单个文件，或累计超过 200 MB 之后的文件，会被跳过并注明原因。
- 不跟随指向文件夹的符号链接；指向 `project_root` 之外的符号链接也不打包。
- 每一处遗漏都会出现在脚本摘要和 `HANDOFF.md` 的清单里。

## 目录结构

```text
agent-bridge/
├── SKILL.md
├── README.md
├── README.zh-CN.md
├── LICENSE
├── scripts/
│   └── build_handoff.py
└── references/
    ├── checkpoint-format.md
    ├── handoff.example.json
    └── handoff.schema.json
```



## 许可

MIT，见 [LICENSE](LICENSE)。
