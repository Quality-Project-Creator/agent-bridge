# Agent Bridge

> One file that lets the next AI pick up where the last one stopped.

**Version 0.8.0** · 2026-12-25

[简体中文](README.zh-CN.md)

## What it is

agent-bridge is a handoff tool for AI. When an AI has finished a chunk of work and the job is not done, it writes down what it did, where things stand and what the next one needs to know, then packs that note together with the project files into a single zip. The next AI opens the zip and carries on, without you explaining anything again.

## Why a zip

Without it, a handoff is done by hand: copy the important parts out of one chat, paste them into the next chat, and send the files one by one. It is slow, and whatever gets left out of the paste is gone, because the next AI has no way of knowing what it was never told. A zip holds both halves in one file, the note and the files. You send one file; the other side downloads it and continues.

## Why a skill

The big AI apps have their own ways of passing work between AIs, and inside one app they are convenient: you do not have to carry anything yourself.

| Feature | What it does |
|---|---|
| [TRAE Agent Team](https://docs.trae.cn/ide_agent-team) | Inside TRAE you put together a team of AIs: one "manager" AI keeps the whole picture and hands out work to product, design, development and test AIs, which work at the same time and message each other to stay aligned. |
| [DeepSeek Super-agent](https://github.com/deepseek-ai/dsh-superagent-prototype) | A design and an open-source prototype published by the DeepSeek team: one always-on "manager" takes in requests and hands them to AIs that each mind their own piece, so people no longer have to pass messages along. |
| [Claude Code agent teams](https://code.claude.com/docs/en/agent-teams) | Several Claude Code windows work as a team: one is the lead and assigns tasks, the others work on their own and coordinate through a shared to-do list and direct messages. Still experimental. |
| [Codex subagents](https://developers.openai.com/codex/subagents) | When a task is big, ChatGPT and Codex send out several specialist AIs at once and collect their results into one answer. |
| [Gemini CLI subagents](https://geminicli.com/docs/core/subagents) | The main chat calls in "expert" AIs when it needs them; each works in its own conversation and reports back when done. |
| [GitHub Agent HQ](https://github.blog/news-insights/product-news/welcome-home-agents) | GitHub brings AIs from Anthropic, OpenAI, Google and others onto one platform, so they can be managed from the same screen in GitHub, VS Code, the phone and the command line. |

Where they stop:

- How well each one works varies a lot from app to app.
- Each only works inside its own app. GitHub Agent HQ does span several vendors, but by bringing their AIs to one place, GitHub. None of them can move a half-finished job out of the app it started in.
- It sounds like an edge case, but it is common: people use different AIs, and a team often uses several at once. You start something in one app, a colleague continues in another, and the two do not share chats, notes or to-do lists. Every feature above stops working at that line.
- What is left is the copy-paste.

A skill is the kind of add-on that AI apps widely support: a small folder that tells the AI how to handle a certain kind of task, which the AI opens when it needs it. It has become a format every major vendor supports, with more than 70 AI platforms on board. ([Anthropic, October 2026](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation), [specification](https://agentskills.io/specification))

So a handoff built as a skill works whichever AI is on the other side: same package, same script, same note. Send the zip; they download it and continue. That is why agent-bridge is a skill.

## How it works

1. **Record.** The AI writes down what happened in eight short parts: the goal, the limits, what is done, where things stand, what is blocked, the decisions made, what is still waiting on you, and the files and commands that matter. It also lists the files to include.
2. **Build.** A small script turns that record into the zip: the note, saved as `HANDOFF.md`, plus the files.
3. **Deliver.** The AI sends you the zip with one line: the file name.

The rest of this page is for people who want to install it or look inside.

## What a package looks like

```text
checkout-retry-handoff/
├── HANDOFF.md      # the eight sections, then what the package contains and what it left out
├── handoff.json    # the manifest as the agent wrote it
└── project/        # the listed files and folders
    ├── src/
    └── tests/
```

## Install

Requires Python 3.8 or newer. No third-party packages. Clone it from either platform, then copy the folder into your agent's skills directory and name it `agent-bridge`.

| Platform | Repository | Clone |
|---|---|---|
| GitHub | [Quality-Project-Creator/agent-bridge](https://github.com/Quality-Project-Creator/agent-bridge) | `git clone https://github.com/Quality-Project-Creator/agent-bridge.git` |
| Gitee | [Quality-Project-Creator/agent-bridge](https://gitee.com/Quality-Project-Creator/agent-bridge) | `git clone https://gitee.com/Quality-Project-Creator/agent-bridge.git` |

## Use

Ask the agent, for example:

- "Hand this off so someone else can continue."
- "打个交接包，我要交给同事接着做。"

The agent reads `SKILL.md`, writes the manifest, runs the script and sends the zip.

## The manifest

```json
{
  "title": "Checkout retry fix — handoff",
  "project_root": "/workspace/shop-api",
  "checkpoint": {
    "goal": "Stop duplicate charges when the payment gateway times out.",
    "constraints_and_preferences": ["No new dependencies."],
    "completed_work": ["Fixed src/shop/payments.py; `pytest -q` → 142 passed."],
    "current_state": "Branch fix/checkout-retry, commit a41c9e2; tested locally, not deployed.",
    "blockers": "Staging deploy needs a secret only the user can grant.",
    "key_decisions": ["No queue: the gateway supports idempotency keys."],
    "pending_user_asks": ["Confirm the staging deploy."],
    "critical_context_and_relevant_files": "Run `pytest -q tests/test_retry.py`."
  },
  "files": [
    { "path": "src/shop/payments.py", "note": "the fix" },
    { "path": "tests/test_retry.py", "note": "regression test" }
  ]
}
```

| Field | Required | Meaning |
|---|---|---|
| `title` | | Document title; also used in the default zip name. |
| `agent`, `created_at` | | Shown in the document header. |
| `project_root` | | Base for relative paths. Default: the manifest's folder. |
| `checkpoint` | yes | The eight sections. Each value is a Markdown string or a list of strings. |
| `files` | yes | Files and folders to package. A string, or `{"path", "note", "exclude"}`. |
| `exclude` | | Replaces the default folder exclusions for every entry. |
| `output` | | Zip path, relative to the manifest's folder. |
| `max_file_mb`, `max_total_mb` | | Size caps (defaults 50 and 200). |
| `include_secrets` | | `true` packages files that look like secrets. |

Full schema and a complete example: [references/handoff.schema.json](references/handoff.schema.json), [references/handoff.example.json](references/handoff.example.json).

## The script

```bash
python3 scripts/build_handoff.py MANIFEST [--out ZIP] [--dry-run]
                             [--max-file-mb N] [--max-total-mb N] [--allow-secrets]
```

- Prints one JSON object: the zip path, file count, per-entry counts, `skipped` items with reasons, `excluded` patterns and `warnings`.
- Exit code 0 on success, 2 for a manifest problem (unknown key, missing path, wrong type), 1 for an environment problem.
- `--dry-run` reports what would be packaged without writing anything.
- The written zip is re-opened and verified before it replaces the previous file.
- Files that are already compressed (images, video, archives, PDFs, Office documents) are stored as they are; compressing them again would cost time and save nothing.

## Defaults that keep packages safe

- Files that look like credentials (`.env`, `*.pem`, `*.key`, `id_rsa`, `.npmrc`, ...) are left out and listed under "Not Included". `.env.example` and friends still go in.
- Inside a listed folder, `.git`, `node_modules`, `__pycache__`, virtualenvs and caches are skipped. Listing one of them directly packages it, and so does a file listed on its own.
- Files over 50 MB, or beyond 200 MB in total, are left out with a reason.
- Symlinked folders are not followed, and symlinks that point outside `project_root` are left out.
- Every omission is reported in the script's summary and in the `HANDOFF.md` inventory.

## Layout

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
│   └── handoff.schema.json
├── tests/
│   └── test_packaging.py
└── .github/
    └── workflows/
        └── ci.yml
```



## License

MIT. See [LICENSE](LICENSE).
