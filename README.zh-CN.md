# Agent Bridge

> 一个压缩包，让下一个 AI 接着上一个 AI 干到一半的活。

**版本：0.8.0** · 2026-12-25

[English](README.md)

## 这是什么

agent-bridge 是给 AI 用的交接工具。AI 干完一段活、活还没干完的时候，它会把"做了什么、现在到哪一步、下一个要注意什么"写成一份说明，再把这份说明和项目文件打成一个压缩包。下一个 AI 打开这个包就能接着干，不用你再解释一遍。

## 为什么是压缩包

没有它的时候，交接靠人手：把上一个对话里的重点复制出来，粘到下一个对话框里，文件再一个个发过去。慢，而且漏了什么没人知道——漏掉的那部分，下一个 AI 根本不知道自己没拿到。压缩包把两样东西装在同一个文件里：说明和文件。发一个文件就够了，对方下载下来接着做。

## 为什么是 skill

各家 AI 应用都有自己的办法让 AI 之间传活，在自家应用里很省事，不用你自己搬东西。

| 谁家的 | 它怎么做 |
|---|---|
| [TRAE Agent Team](https://docs.trae.cn/ide_agent-team) | 在 TRAE 里组一个"AI 团队"：一个"总管"AI 记着全部情况，给产品、设计、开发、测试各个 AI 分活，它们同时干，互相发消息对齐进度。 |
| [DeepSeek Super-agent](https://github.com/deepseek-ai/dsh-superagent-prototype) | DeepSeek 团队公开的一套做法和开源样例：一个常驻的"总管"接需求、派给各管一摊的 AI 去做，人不用来回传话。 |
| [Claude Code agent teams](https://code.claude.com/docs/en/agent-teams) | 几个 Claude Code 窗口像一个团队：一个当组长派活，其他各自干活，靠一张共享的待办清单和互相发消息配合。还在试验阶段。 |
| [Codex subagents](https://developers.openai.com/codex/subagents) | 任务大的时候，ChatGPT 和 Codex 同时派出几个专业 AI 分头做，最后把结果汇成一个回答。 |
| [Gemini CLI subagents](https://geminicli.com/docs/core/subagents) | 主对话需要时叫来"专家"AI，各自在单独的对话里做事，做完把结论报回来。 |
| [GitHub Agent HQ](https://github.blog/news-insights/product-news/welcome-home-agents) | GitHub 把 Anthropic、OpenAI、Google 等好几家的 AI 接到同一个平台，在 GitHub、VS Code、手机和命令行里用同一个界面管理。 |

它们止步的地方：

- 好不好用，各家差别很大。
- 都只在自家应用里管用。GitHub Agent HQ 算是跨厂商的，但办法是把各家的 AI 请到 GitHub 这一个地方来。没有一家能把做到一半的活从 A 应用搬到 B 应用。
- 听起来像少数情况，其实很常见：不同的人用不同的 AI，团队里常常同时用着好几个。你在一个应用里起了头，同事在另一个应用里接着做，两边的对话、记录、待办都不互通，上面这些功能在这条线上就全断了。
- 剩下的办法，就是手动复制粘贴。

skill 是 AI 应用普遍支持的一种"说明书"：一个小文件夹，写清楚遇到这类任务该怎么做，AI 需要时自己打开照着做。它已经成了各家通用的格式，有 70 多个 AI 平台支持。（[Anthropic，2026 年 10 月](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation)、[规范](https://agentskills.io/specification)）

所以把交接做成 skill，对方用哪家 AI 都行：包是同一个包，脚本是同一个脚本，说明也是同一套格式。转发压缩包，对方下载下来接着做。agent-bridge 做成 skill，就是这个原因。

## 工作流程

1. **记录**：AI 把经过写成八小段：目标、限制、已完成、现在到哪一步、卡在哪、做过什么决定、还有什么要你拍板、哪些文件和命令重要；再列出要带走的文件。
2. **打包**：一个小脚本把这份记录做成压缩包：说明存成 `HANDOFF.md`，再加上文件。
3. **交付**：AI 把压缩包发给你，只附一句文件名。

下面这部分，写给想安装或者想看细节的人。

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

需要 Python 3.8 及以上，不依赖第三方包。从下面两个平台任选一个克隆，再把文件夹放进你的技能目录，命名为 `agent-bridge`。

| 平台 | 仓库 | 克隆命令 |
|---|---|---|
| GitHub | [Quality-Project-Creator/agent-bridge](https://github.com/Quality-Project-Creator/agent-bridge) | `git clone https://github.com/Quality-Project-Creator/agent-bridge.git` |
| Gitee | [Quality-Project-Creator/agent-bridge](https://gitee.com/Quality-Project-Creator/agent-bridge) | `git clone https://gitee.com/Quality-Project-Creator/agent-bridge.git` |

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
- 已经压缩过的文件（图片、视频、压缩包、PDF、Office 文档）原样存入，不再重复压缩：再压一遍只会多花时间，省不下体积。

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
├── references/
│   ├── checkpoint-format.md
│   ├── handoff.example.json
    └── handoff.schema.json
├── tests/
│   └── test_packaging.py
└── .github/
    └── workflows/
        └── ci.yml
```



## 许可

MIT，见 [LICENSE](LICENSE)。
