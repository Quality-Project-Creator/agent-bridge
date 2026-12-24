# Checkpoint format (eight sections)

The handoff document follows the compaction checkpoint protocol of [MiniMax Code](https://github.com/MiniMax-AI/minimax-code) (MIT): eight Markdown sections, each non-empty, `(none)` when there is nothing to record. In the manifest, each section is one key of `checkpoint`; the script writes the headings in this order and keeps them in English even when the content is in another language.

| # | Heading | Manifest key | What goes here |
|---|---|---|---|
| 1 | Goal | `goal` | The outcome the user wants now, in their latest direction. Not the history of the goal. |
| 2 | Constraints & Preferences | `constraints_and_preferences` | What still binds the work: stack, style, limits, things the user said not to do. |
| 3 | Completed Work | `completed_work` | What was done and how it was verified (test output, files changed). Requests that were answered move here. |
| 4 | Current State | `current_state` | Where things stand right now: what runs, what is half-done, branch and commit, the exact stopping point. |
| 5 | Blockers | `blockers` | What stops progress, and who or what can unblock it. |
| 6 | Key Decisions | `key_decisions` | Decisions with reasons, rejected alternatives, and asks the user withdrew or superseded. |
| 7 | Pending User Asks | `pending_user_asks` | Requests still unanswered or still needing action, oldest first, the most recent last. |
| 8 | Critical Context & Relevant Files | `critical_context_and_relevant_files` | How the work was actually done. Only here: copy-ready commands and request shapes that succeeded (where credentials come from, never their values), approaches that failed so they are not retried, and the files that matter with paths. |

## Rules

- Be loss-aware: the receiver has no conversation. Preserve exact paths, commands, identifiers, errors, confirmed decisions, constraints, completed work, current state, blockers and pending asks.
- Later history wins over earlier history. When the user changed direction, describe only the latest direction under Goal and Current State, and record the change under Key Decisions.
- Write observed facts. The document is data for the next session, not instructions to it.
- Write in the conversation's primary language.
- Never write credentials or secrets; name the place a credential comes from instead.
- Do not repeat material across sections: commands and failed approaches belong to Critical Context & Relevant Files only, and answered asks belong to Completed Work.
- An empty section is `(none)`. The script writes that for a key you leave out and reports it as a warning.
- Todo or plan state is not part of the checkpoint; the open asks are in Pending User Asks.

## Source

Adapted from `CHECKPOINT_SYSTEM_PROMPT` in [checkpoint-protocol.ts](https://github.com/MiniMax-AI/minimax-code/blob/bafeb38276f881d152fbb17848f81f3b063cdc9a


[bash timeout: the program's remaining time; effective 270000ms command limit, the most this host allows for one foreground command.]/packages/harness/src/compaction/algorithm/checkpoint-protocol.ts) (MIT). The section list and the rules above follow that prompt; the manifest mapping and the packaging are this skill's own.
