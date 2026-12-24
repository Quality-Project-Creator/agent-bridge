# Agent Bridge

> 把智能体做过的事，打包成另一个智能体或人可以直接接手的交接包。

[English](README.md)

## 这是什么

`agent-bridge` 是一个用于交接的智能体 skill。智能体先按 8 段式 Checkpoint（MiniMax Code 用于上下文压缩的格式）记录自己做了什么，并列出要一起带走的项目文件和文件夹；skill 自带的 Python 脚本把这份记录做成一个 zip：一份记录做了什么、现在到哪一步的 `HANDOFF.md`，加上要继续做的项目文件。

它面向的是"会话结束了，工作还没结束"的时刻：同事、客户或下一个智能体要在没有对话记录的情况下接着做。

## 工作流程

1. **记录**：智能体写一份 JSON 清单：`checkpoint`（Goal；Constraints & Preferences；Completed Work；Current State；Blockers；Key Decisions；Pending User Asks；Critical Context & Relevant Files）和 `files`（路径，可带说明）。
2. **打包**：`scripts/build_handoff.py` 校验清单并生成 zip，同时输出一份 JSON 摘要，说明哪些进了包、哪些没进。
3. **交付**：智能体把 zip 发给用户，附一句简短说明：这是什么包、有什么没包含或没验证。不写给接收方的使用说明（agent 打开包会自己看懂结构），除非用户问起，也不提制作过程。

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

## 来源

8 段式 Checkpoint 沿用 [MiniMax Code](https://github.com/MiniMax-AI/minimax-code)（MIT）的上下文压缩 checkpoint 协议。清单格式、打包脚本和 skill 说明是本项目自己的。

## 许可

MIT，见 [LICENSE](LICENSE)。
