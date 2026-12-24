# Agent Bridge

> Package what an agent did into a handoff zip that another agent or person can pick up.

[简体中文](README.zh-CN.md)

## What it is

`agent-bridge` is an agent skill for handoffs. The agent records what it did as an eight-section Checkpoint, lists the project files and folders that belong with it, and a bundled Python script turns that record into one zip: a `HANDOFF.md` that records what was done and where things stand, and the project files to work on.

It exists for the moment a session ends and the work does not: another agent has to continue without the conversation.

## Why a skill

Agent apps have their own answers to this, and inside one app they can be smoother than any file: context moves between agents on its own.

- **TRAE Agent Team** (launched December 2026) is a multi-agent mode in which a team assistant holding the full context coordinates product, design, development and test agents; they work on subtasks in parallel and stay in sync through messages and task lists. ([docs](https://docs.trae.cn/ide_agent-team), [launch post](https://forum.trae.cn/t/topic/612674))
- **DeepSeek Super-agent** (published by the DeepSeek Harness team on 31 October 2026) is an architecture exploration with an open-source research prototype: a persistent Router dispatches tasks to Workers that each keep their own context, so session management and context sync move from the person to the system. ([prototype](https://github.com/deepseek-ai/dsh-superagent-prototype), [report](https://3w.huanqiu.com/a/c36dc8/4TqWPXmdLEt))

Two limits come with them. How well it works differs from product to product. And each one coordinates agents inside its own app: two different agent apps share no session, no context and no task list, so between them a handoff has nothing to travel on.

Skills are the extension mechanism that has spread across agent platforms: a folder with a `SKILL.md` that the agent loads when the task calls for it, now an open standard under the Agentic AI Foundation and integrated by more than 70 agent platforms. ([Anthropic, October 2026](https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation), [specification](https://agentskills.io/specification))

A handoff built as a skill therefore travels with the agents: the same package, the same script and the same document whichever apps sit on the two sides. That is why agent-bridge is a skill.

## How it works

1. **Record.** The agent writes one JSON manifest: `checkpoint` (Goal; Constraints & Preferences; Completed Work; Current State; Blockers; Key Decisions; Pending User Asks; Critical Context & Relevant Files) and `files` (paths, each with an optional note).
2. **Build.** `scripts/build_handoff.py` validates the manifest and writes the zip. It prints a JSON summary of what went in and what did not.
3. **Deliver.** The agent sends the zip with a one-line message naming the package. Everything else stays out of the message: no instructions for the receiver, no caveats about the contents (the package documents itself), and no build steps unless asked.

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

Requires Python 3.8 or newer. No third-party packages.

```bash
git clone https://github.com/Quality-Project-Creator/agent-bridge.git
```

Copy the folder into your agent's skills directory and name it `agent-bridge`.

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
└── references/
    ├── checkpoint-format.md
    ├── handoff.example.json
    └── handoff.schema.json
```



## License

MIT. See [LICENSE](LICENSE).
