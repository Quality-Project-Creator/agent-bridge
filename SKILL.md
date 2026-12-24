---
name: agent-bridge
description: |
  Package an agent's work into a handoff zip for another agent or person to pick up: the agent writes one JSON manifest (an eight-section Checkpoint in MiniMax Code's format, plus project file and folder paths), a bundled Python script builds the zip (HANDOFF.md + project files), and the agent delivers it. Use when the user says "hand off", "make a handoff package", "package this up for someone else", "交接", "打个交接包", "打包交给同事 / 下一个 agent 继续", when a session ends with work someone else must continue, or for a portable snapshot of a project together with its context. Do not use for plain archiving (zip or tar the files directly), when a git commit, branch or PR is the handoff, or when the same session continues and only context compaction or memory is needed.
---

# Agent Bridge

One zip that lets someone without this conversation continue the work: `HANDOFF.md` (the eight checkpoint sections) plus the project files it refers to.

## Inputs to collect

- What the receiver must be able to do after unzipping. Take it from the conversation; ask only when the purpose changes what goes in (for example "for the client" vs "for another agent").
- The project files and folders to include. Confirm each path with the file tools: a path recalled from earlier in the conversation may be gone or renamed.

## Procedure

1. Establish the facts.
   - Re-read the latest user messages. Later requests override earlier ones, and a goal the user dropped belongs in Key Decisions, not Goal.
   - Check the workspace as it is now: files present, `git status` / `git log` in a repo, the test or build output you actually saw. Write "unverified" where you did not check.
   - The receiver acts on this document alone, so a confident wrong statement costs more than an honest gap.

2. Write the manifest, e.g. `<work-dir>/handoff.json`, in a folder you are not packaging.
   - Shape: `title`; optional `agent`, `created_at`, `project_root`, `exclude`, `output`; `checkpoint`; `files`. See `references/handoff.schema.json` and `references/handoff.example.json`.
   - `checkpoint` holds the eight sections under these keys: `goal`, `constraints_and_preferences`, `completed_work`, `current_state`, `blockers`, `key_decisions`, `pending_user_asks`, `critical_context_and_relevant_files`. Each value is a Markdown string or a list of strings.
   - `files` lists what goes into the package: a path string, or `{"path": ..., "note": ..., "exclude": [...]}`. Relative paths resolve against `project_root` (default: the manifest's folder).
   - Write section content in the conversation's language. Keep exact paths, commands, identifiers and errors. Name where a credential comes from, never its value.
   - What belongs in each section: `references/checkpoint-format.md`.

3. Build the package.
   ```bash
   python3 <skill-dir>/scripts/build_handoff.py <work-dir>/handoff.json --out <deliverable-dir>/<name>.zip
   ```
   - `<skill-dir>` is this skill's base directory. Add `--dry-run` first when the tree is large or you are unsure what matches.
   - The script prints one JSON object. Read `skipped`, `excluded` and `warnings` before continuing: a package that quietly lost a file is worse than one that stops.

4. Resolve what the result shows.
   - Skipped for size: raise `--max-file-mb` / `--max-total-mb` when the files matter; otherwise tell the user they are not in the package.
   - Skipped as secret-looking: leave them out unless the user asked for them, because handoff packages get forwarded.
   - Excluded by a default pattern (`node_modules`, `.git`, `__pycache__`, ...) but needed: set `"exclude": []` on that entry.
   - Exit code 2 means the manifest is wrong (missing path, unknown key, bad type). Fix the JSON as the message says and rerun.

5. Deliver the zip as a file and keep the message short.
   - Say what the package is, then what limits it: files left out, work not verified, decisions waiting on the user.
   - Do not write instructions for the receiver. An agent that opens the package works out its structure by itself, so there is no "unzip and read X first" and no paste-ready prompt for the next session.
   - Leave out how it was made (manifest, script, zip layout, section list, validation) unless the user asks about the process.

## Output contract

- One zip at a stable, user-openable path (not a temp folder), containing `<name>/HANDOFF.md`, `<name>/handoff.json` and `<name>/project/...`.
- One short delivery message with the zip attached: what the package is, what limits it, nothing else.

## Failure handling

- Exit code 1 (a file cannot be read, the zip cannot be written) or Python missing: report the exact error. If the zip cannot be built, deliver the eight sections as Markdown in the message and say the files were not packaged.
- Unknown receiver: write for a capable agent or engineer with no context.

## Examples

Delivery message after a refactor session (write it in the user's language):

> Handoff package is ready: refactor-handoff.zip. I left `.env` out because it holds a key, and the Windows build is unverified.

Not this, because the user asked for neither the build steps nor instructions for the receiver:

> I wrote handoff.json with the eight-section checkpoint, ran build_handoff.py, verified the zip...
>
> Give the next agent this: "unzip refactor-handoff.zip, read HANDOFF.md first, then continue."
