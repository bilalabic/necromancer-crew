# Night shift: scheduled jobs, heartbeats, Task Runner, Telegram

Design only. Nothing here has been created, registered or started. Facts are for Kiro Crew 0.14.1 on Windows 11 (PowerShell 5). Every format is cited as `crew-docs/<file>` (the Crew docs folder `...\kiro_crew\docs`) or `crew-src/<file>` (the Crew source next to it) where the docs are silent.

## Recommendation

1. **Start the runs by hand before bed, not from a 01:30 cron.** On Windows a headless run (`kirocrew run` or a cron start; a `task_run` call too, by the source, see 5.3) cannot use the shell tool, and only the dashboard Task Runner page lets a run pick its agent. Start up to 3 runs there with Agent = `necro-builder`, one per independent spec.
2. **Watch with zero-token script crons:** CI red, panel/worker up, runner stalled, 2-hourly status. They report to Telegram.
3. **Review in the morning, merge by squash PR:** `necro-reviewer` (Opus, read-only) reviews each `kirocrew/task/<id>` branch. The human pushes the branch and opens a pull request; it reaches `main` only as a squash merge whose title is a Conventional Commit (for example `feat(resolver): add Kaggle adapter`). The runner's `step n: title` commits are never rewritten: that would need a force push.
4. **Blockers before the first night:** Telegram is not configured (section 6.1) and the panel/worker URLs are unknown (section 9). `scripts/verify.py` now exists in the product repo, so `test_command` and the push gate both have something to run (section 5.1).

## 1. Goal and constraints

Goal: while the human sleeps (roadmap: Dec 3 01:45-08:00 and Dec 4 01:00-07:30, Istanbul time), Crew runs the Task Runner on the queued specs, watches CI, the panel/worker and the runner itself, and reports to Telegram. In the morning the human reviews branches; nothing is merged or pushed by Crew.

| Constraint | Source |
| --- | --- |
| Windows only. A `command` cron needs a POSIX `/bin/sh` and "never runs on Windows"; every deterministic job below is therefore a Python `script` cron. | crew-docs/cron-and-scheduling.md ("Script and Command Crons") |
| The gateway (desktop app) must stay open and the machine awake. Crew does not describe a Windows service install. | roadmap "Where it runs" |
| Scripts are Python only, stdlib only (the script child runs Crew's own interpreter, no `uv` environment), `subprocess` with argument lists. | product `.kiro/steering/kiroween.md` ("Windows development notes"); crew-docs/cron-and-scheduling.md |
| No secrets in files or logs. The Telegram token is read by Crew from `TELEGRAM_BOT_TOKEN`; scripts never see or need it. | crew-docs/telegram-integration.md |
| Crew never pushes or merges. Task Runner commits go to local branches only. | necro-pm prompt ("Ask the human before"); crew-src/git_coord.py |
| Credits: 8,000 total, downgrade above 5,000. Zero-token jobs are preferred. | roadmap "Roles and models" |

## 2. Live state (read only, 2026-12-03 01:37 +03)

| Check | Result |
| --- | --- |
| `kirocrew cron list` | `No cron jobs.` (no `~/.kiro/crew/crons.json` file either) |
| `kirocrew config get taskrunner` | `enabled: true`, `max_parallel_steps: 0`, `workspace_dir: ""`, `test_command: []`, `require_verification: false` |
| `kirocrew config get heartbeat` | `default_deliver: "slack"`, `keep_backoff: false` |
| `kirocrew config get telegram` | `enabled: false`, `bot_token: ""`, `allowed_user_ids: []`, `owner_user_id: 0` |
| `kirocrew config get hooks` | `{}` (no `auto_approve_tools`) |
| `kirocrew config get agent.sandbox` | `auto` |
| `TELEGRAM_BOT_TOKEN` present? | Process: **False**; User: **False**; Machine: **False**; `~/.kiro/crew/.env`: does not exist |
| Config timezone | empty, so jobs must carry their own `timezone` |

## 3. Scheduled jobs (`crons.json`)

### 3.1 Format

- Location: `~/.kiro/crew/crons.json` (`KIROCREW_HOME` overrides). crew-src/cron.py module docstring; crew-docs/cron-and-scheduling.md ("Skipping Dates" mentions the same store).
- Document: `{"version": 3, "jobs": [ <record>, ... ]}`. crew-src/cron_service/store.py (`_STORE_DOCUMENT_KEYS = {"version", "jobs"}`, `LOCAL_DEFAULT_STORE_VERSION = 3`, `job_record()`).
- Required in a record: `id`, `name`, `message`, `schedule.kind`. Every other key is read with a default. crew-src/cron_service/store.py `_job_from_record`.
- `schedule` is `{"kind": "every"|"at"|"cron", "every_secs", "at_ts", "cron_expr"}`; `every` has a 60 s minimum; `cron_expr` is `min hour dom month dow`; the wall clock is read in the job's `timezone` (an `every` job has no wall clock). crew-docs/cron-and-scheduling.md ("Schedule Types"), crew-src/cron_service/model.py `CronSchedule`.
- Script job: `script` = `~/.kiro/crew/crons/<file>.py:<function>`, the file must already be there; `timeout` (0..3600 s, default 30 s) bounds the script subprocess, `timeout_secs` (default 1800) bounds the wake and must be at least `timeout` + 5. crew-docs/cron-and-scheduling.md; `kirocrew cron add --help`.
- Script contract: `def run(ctx)`; `ctx.message`, `ctx.notify(text, **kwargs)`, `raise Skip()` (quiet tick), `raise Report(msg)` (deliver, keep job), `raise Done(msg)`. crew-docs/cron-and-scheduling.md.
- Delivery to Telegram: `ctx.notify(text, session="telegram")` (a DM to the single configured Telegram owner, bell fallback), or the job-level pair `channel_type` + `target_id` (`user:<id>` or `topic:<id>:<topic id>`). crew-docs/telegram-integration.md ("Pictures, and what else comes back"); send_message tool schema.
- Other fields used: `silent`, `persistent_session`, `minimal_context`, `hide_in_chat`, `strict_schedule`, `approval_mode`, `agent_id`, `auto_pause_after_failures` (0 = never pause, backoff after the 5th failure), `alert_after_failures`, `managed_by`. crew-docs/cron-and-scheduling.md; `kirocrew cron add --help`.
- Fields the docs do not define and this design does not use: none invented. `created_ts` is stored by Crew; it is left out and defaults.

Do not hand-edit the live file while the gateway runs: the gateway rewrites `jobs[]` wholesale from memory (crew-src/cron_service/store.py `_save` note) and `cron adopt` guidance says direct edits are possible but unguarded (crew-docs/cron-and-scheduling.md, "Which chat session owns a job"). Register with the CLI instead (validated, one locked write, `--managed-by` makes re-install idempotent) and treat the JSON below as the intended end state:

```text
kirocrew cron remove --managed-by necromancer-crew:night-shift   # per job key on re-install
kirocrew cron add "<name>" "<message>" ... --managed-by necromancer-crew:night-shift
```

Two things the CLI cannot set (crew-docs/cron-and-scheduling.md, "Execution Jitter" and "Approval Mode"): `strict_schedule` (CLI has no flag; use the Schedule page toggle or `cron_update`) and the Telegram `channel_type`/`target_id` pair (Schedule page "Telegram destination"). Without `strict_schedule`, a daily job is delayed by 0-59 minutes of jitter. The watcher jobs below are interval jobs, so jitter does not matter for them.

### 3.2 Proposed entries

`<TELEGRAM_USER_ID>` is the numeric ID the human gets from @userinfobot. `<PANEL_URL>` and `<WORKER_URL>` are open questions (section 9). The scripts are not written yet; once the plan is approved they go in this repo under `crew/crons/` and the installer copies them to `~/.kiro/crew/crons/`.

```json
{
  "version": 3,
  "jobs": [
    {
      "id": "necro-status-2h",
      "name": "necro: 2-hourly status",
      "message": "{\"repo\": \"bilalabic/notebook-necromancer\"}",
      "schedule": {"kind": "every", "every_secs": 7200, "at_ts": null, "cron_expr": null},
      "script": "~/.kiro/crew/crons/necro_status.py:run",
      "command": "",
      "timeout": 120,
      "timeout_secs": 180,
      "persistent_session": false,
      "minimal_context": true,
      "hide_in_chat": true,
      "silent": true,
      "auto_pause_after_failures": 0,
      "alert_after_failures": 2,
      "managed_by": "necromancer-crew:night-shift:status"
    },
    {
      "id": "necro-hb-ci",
      "name": "necro: heartbeat GitHub Actions red",
      "message": "{\"repo\": \"bilalabic/notebook-necromancer\", \"branches\": [\"main\"]}",
      "schedule": {"kind": "every", "every_secs": 900, "at_ts": null, "cron_expr": null},
      "script": "~/.kiro/crew/crons/necro_hb_ci.py:run",
      "command": "",
      "timeout": 60,
      "timeout_secs": 120,
      "persistent_session": false,
      "minimal_context": true,
      "hide_in_chat": true,
      "silent": true,
      "auto_pause_after_failures": 0,
      "alert_after_failures": 2,
      "managed_by": "necromancer-crew:night-shift:hb-ci"
    },
    {
      "id": "necro-hb-up",
      "name": "necro: heartbeat panel and worker up",
      "message": "{\"urls\": [\"<PANEL_URL>\", \"<WORKER_URL>\"], \"timeout_s\": 8}",
      "schedule": {"kind": "every", "every_secs": 600, "at_ts": null, "cron_expr": null},
      "script": "~/.kiro/crew/crons/necro_hb_up.py:run",
      "command": "",
      "timeout": 60,
      "timeout_secs": 120,
      "persistent_session": false,
      "minimal_context": true,
      "hide_in_chat": true,
      "silent": true,
      "auto_pause_after_failures": 0,
      "alert_after_failures": 2,
      "managed_by": "necromancer-crew:night-shift:hb-up"
    },
    {
      "id": "necro-hb-runner",
      "name": "necro: heartbeat Task Runner stalled 60 min",
      "message": "{\"repo\": \"C:\\\\Users\\\\bilal\\\\projects\\\\KiroWeen\\\\notebook-necromancer\", \"stall_minutes\": 60}",
      "schedule": {"kind": "every", "every_secs": 900, "at_ts": null, "cron_expr": null},
      "script": "~/.kiro/crew/crons/necro_hb_runner.py:run",
      "command": "",
      "timeout": 60,
      "timeout_secs": 120,
      "persistent_session": false,
      "minimal_context": true,
      "hide_in_chat": true,
      "silent": true,
      "auto_pause_after_failures": 0,
      "alert_after_failures": 2,
      "managed_by": "necromancer-crew:night-shift:hb-runner"
    }
  ]
}
```

(Omitted keys take the defaults in crew-src/cron_service/store.py. Job `id` values are free text here; the CLI mints its own, which is why the CLI route is preferred.)

### 3.3 Job kind per entry

| Job | Kind | Why |
| --- | --- | --- |
| Night queue start | **No cron (rejected)** | An unattended start would be an agent job calling the `task_run` MCP tool, and that prompts unless the job runs with `approval_mode: auto` (crew-docs/cron-and-scheduling.md "Approval Mode"). Auto approves every tool call of that turn, and `necro-pm` mounts `@github`, so pushes, merges and remote writes would rest on one sentence in the job message (necro-reviewer, review of this plan). `task_run` also has no agent argument, so the runs would use the default agent instead of `necro-builder`. `command` is impossible on Windows, and a `script` that runs `kirocrew run` is capped at 3600 s. The human starts the runs from the dashboard before bed (Recommendation 1). |
| 2-hourly status | **Script, no LLM** | Counts open issues per milestone, PR and check state, and Task Runner branch progress with `gh` and `git`, formats the five lines done / running / blocked / next / risk and sends them with `ctx.notify(text, session="telegram")`. Zero credits; 12 wakes a night-and-day cycle would otherwise cost model turns. If a narrative is wanted, a second agent job on `necro-pm` with `persistent_session: false` is the fallback (costs credits). |
| GitHub Actions red | **Script** | `gh run list --repo <repo> --branch main --limit 1 --json status,conclusion,url,name`; red when `conclusion` is `failure`; keeps the last alerted run id in a small state file so a red build alerts once, not every 15 min; `raise Skip()` otherwise. |
| Panel / worker up | **Script** | `urllib.request` GET with timeout on each URL from `message`; alert on non-2xx, timeout or connection refused, with the same once-per-incident state. |
| Task Runner stalled | **Script** | See 4.5: newest commit time across `kirocrew/task/*` branches versus a run that is `running`; stalled when the newest step commit is older than `stall_minutes`. |

Common job settings and their reasons: `persistent_session: false`, `minimal_context: true`, `hide_in_chat: true` for polling (about 200 tokens a wake, no chat tab; crew-docs/cron-and-scheduling.md "Stateless Cron"); `silent: true` so a quiet tick says nothing; `auto_pause_after_failures: 0` so a watcher is never paused by a flaky network (it backs off to at most one run an hour instead); `alert_after_failures: 2` so one transient failure only rings the bell (crew-docs/cron-and-scheduling.md "Reliability"). Scripts have no sandbox on Windows (the doc describes the sandbox for Linux and macOS only), so `gh` can read its own credentials; this is unverified here, so run `kirocrew cron preview <script>:run -m '<message JSON>'` once per script before go-live (crew-docs/cron-and-scheduling.md; preview prints notifications instead of sending).

## 4. Heartbeats

### 4.1 What Crew calls a heartbeat

| Mechanism | What it does | Source |
| --- | --- | --- |
| `HEARTBEAT.md` queue | A 60-second tick reads task lines from `HEARTBEAT.md` in the workspace and sends each to the `kirocrew-heartbeat` agent. Tasks are one-shot: done tasks are removed unless the reply contains `HEARTBEAT_KEEP`. Optional `<!-- deliver:xxx -->` per line. 30-minute limit per task. No per-task interval. | crew-src/heartbeat.py (module docstring, `_DEFAULT_INTERVAL = 60`, `_KEEP_SENTINEL`, `HEARTBEAT_TASK_TIMEOUT_SECS`); crew-docs/configuration.md "Heartbeat" |
| Bot Heartbeat | A switch on a Bot's Schedules tab, only once the Bot has a goal: wakes the Bot every 30 min, 1 h (default), 2 h or 4 h, optionally inside a whole-hour window, and each wake uses credits. | crew-docs/crew-members.md ("Heartbeat") |
| Settings | `heartbeat.keep_backoff` (default `false`; retained tasks wait 1, 2, 4, 8, then 15 min) and `heartbeat.default_deliver` (current value `"slack"`; present in config, not described in the docs). | crew-docs/configuration.md; `kirocrew config get heartbeat` |

### 4.2 Verdict on the roadmap heartbeats

The roadmap table (Actions red 15 min, panel/worker 10 min, runner stalled 15 min) cannot be expressed as native heartbeats: the queue has no cadence, the Bot heartbeat floor is 30 minutes and costs a model turn per wake. They are implemented as the zero-token script crons in 3.2. The Task Runner also notifies on its own when a run makes no task progress for 60 minutes (`STALL_TIMEOUT = 3600`, crew-src/task_models.py); the git-based watcher stays because that notification's route to Telegram is not verified. The Bot heartbeat is left off for the night shift (it would burn credits on an empty goal), or set to 2 h in a window, if the human wants necro-pm to look for work on its own; that is optional and not in the plan.

### 4.3 Heartbeat settings to apply

| Setting | Value | Reason |
| --- | --- | --- |
| `heartbeat.keep_backoff` | leave `false` (no `HEARTBEAT.md` tasks are used) | nothing to space out |
| `heartbeat.default_deliver` | leave `"slack"` until Slack is wired; whether `"telegram"` is accepted is not documented, ask before changing | undocumented value set |
| Bot Heartbeat | off | credits |

### 4.4 State kept by the watcher scripts

Alert de-duplication needs one small JSON state file per script (last alerted run id, incident start). Put it under the Crew data home, for example `~/.kiro/crew/crons/state/necro_*.json`, written atomically. The docs do not define a state API for scripts; this is the script's own file. A script writing there is a go-live item to confirm with `cron preview`.

### 4.5 Stall detection source

The Task Runner exposes `GET /api/taskrunner` (status of runs) to the owner, but a cron script has no documented GET helper (`ctx` only exposes `notify`, `call_tool` and session helpers; `_post` is private). The design therefore reads git: Task Runner worktrees live in `<repo parent>\.kirocrew-work\<task_id>` on branch `kirocrew/task/<task_id>` and each step commit is `step <n>: <title>` (crew-src/git_coord.py `init_workspace`, `commit_step`). Stalled = a `kirocrew/task/*` branch exists and its newest commit (or its worktree's newest file change) is older than 60 minutes while the worktree directory still exists (finalize removes it when the run ends). Limitation: a long step with no commit yet looks the same as a hang; a step's own timeout still applies. Using `/api/taskrunner` would be exact but is unverified from a script (open question).

## 5. Task Runner

### 5.1 Setup

| Item | Setting | Source |
| --- | --- | --- |
| Command | `kirocrew run <path>\tasks.md` (flags: `--name`, `--no-test`, `--fresh`, `--timeout`, `--no-jail`; no `--agent`, no `--branch`) | `kirocrew run --help`; crew-docs/task-runner.md |
| Spec format | any non-empty text or Markdown; the decomposer derives steps; no required schema | crew-docs/task-runner.md "Spec File Format" |
| `taskrunner.test_command` | one global argument list, run without a shell in the run's worktree after every step, exit 0 = verified. Proposed: `["uv", "run", "python", "scripts/verify.py"]` with a wrapper in the product repo that runs `ruff check`, `ruff format --check`, `mypy` and `pytest` (and the web checks when `apps/web` changed). It is global, so it applies to every repo and spec | crew-docs/task-runner.md "Test Verification"; crew-docs/configuration.md |
| `taskrunner.require_verification` | `true`: a step passes only when the command exits 0, and a run with no command fails before step 1 | crew-docs/task-runner.md |
| `taskrunner.max_parallel_steps` | `1` (parallel steps inside one run off; concurrency comes from up to 3 runs). `0` means the host-safe automatic cap | crew-docs/task-runner.md; crew-src/taskrunner_parts/run_inputs.py `_clamp_parallel_steps` |
| `taskrunner.workspace_dir` | leave empty | crew-docs/configuration.md |
| `hooks.auto_approve_tools` | narrow allowlist, see 5.3 | crew-docs/task-runner.md "Tool Approval" |
| Applying | edit `~/.kiro/crew/config.json` (or `kirocrew config set`) and restart the gateway; the doc says to restart after `test_command` | crew-docs/task-runner.md |

Set it with the CLI, which validates the value and needs no hand-editing:

```
kirocrew config set taskrunner.test_command --value-base64=WyJ1diIsInJ1biIsInB5dGhvbiIsInNjcmlwdHMvdmVyaWZ5LnB5Il0=
```

That base64 decodes to `["uv", "run", "python", "scripts/verify.py"]`. `uv run` is used so the
command runs in the project's virtual environment rather than whatever `python` resolves to.

**`test_command` is global. Clear it before running the Task Runner in any other project.**
There is no per-project form: the runner takes the operator's argv and, in the source's words,
never infers it from the project (crew-src/taskrunner.py, `_test_cmd`). `taskrunner.workspace_dir`
is not a substitute, because it pins *every* run to one folder.

On Windows a missing `scripts/verify.py` does **not** come back as `skipped`. The start check
returns early off POSIX (crew-src/task_executor.py `_test_command_start_problem`), so `uv`
starts, fails to find the script and exits non-zero, which is `FAILED`; and a `FAILED` verdict
fails the step and burns a retry even with `require_verification` set to `false`
(crew-src/task_executor.py, the `verdict == VerificationStatus.FAILED` branch). So while this
value is set, every step of a Task Runner run in a folder without that script fails. Clear it
with `kirocrew config set taskrunner.test_command --value='[]'` and restart before running the
Task Runner anywhere else.

A wrapper that exits 0 when the script is absent was rejected: the step would report `passed`
having verified nothing.

### 5.2 How a step runs and what each roadmap claim maps to

| Roadmap claim | Crew 0.14.1 | How we reach it / what is missing |
| --- | --- | --- |
| Splits `tasks.md` into steps | Native: the decomposer derives steps from the file | crew-docs/task-runner.md |
| Each step in its own session | Native (per-step session; review uses `...:review`) | crew-src/task_executor.py |
| If tests pass, the step is committed | Native when the workspace is a git repo: `git add -A` then `git commit -m "step <n>: <title>"`; the commit message is fixed by Crew and cannot be changed | crew-src/git_coord.py `commit_step`. Commit text is not Conventional Commits; it is never rewritten. The branch reaches `main` through a squash-merge pull request with a Conventional Commit title (Recommendation 3) |
| A separate reviewer session checks the actual diff | Native but **not `necro-reviewer`**: `self_review` opens a fresh session on the **same agent as the step**, shows it the step diff (first 8000 chars) and expects `{"ok": true}` or `{"ok": false, "issue": ...}` | crew-src/task_executor.py `self_review`. A step with no diff is failed as unverified. `necro-reviewer` (Opus, read-only) is reached out of band, see 5.4 |
| If review fails, the commit is reverted and the step retried | Native: `git_coord.revert_step`, then the step re-runs | crew-src/task_executor.py |
| 3 retries per step | Native: `MAX_RETRIES = 3` | crew-src/task_models.py |
| 2 replans per run | Native: `MAX_REPLAN = 2` | crew-src/task_models.py |
| At most 50 tasks | Native: `MAX_TOTAL_TASKS = 50` hard cap, replans included; a spec with 49 tasks leaves no room to replan | crew-src/task_models.py |
| At most 3 concurrent runs | Native, fixed: `_MAX_CONCURRENT_TASKS = 3` (a code constant, not a setting) | crew-src/taskrunner_parts/run_lifecycle.py |
| Each run on its own git branch | Native in a git repo: worktree `<repo parent>\.kirocrew-work\<task_id>`, branch `kirocrew/task/<task_id>`, based on the repo's current branch. A non-git folder runs in place with no commit/revert/review | crew-src/git_coord.py `init_workspace` |
| Independent specs run in parallel | Native by starting several runs (cap 3) | same |
| Approval gate for irreversible steps, "stops even in auto-approve" | **Native per step.** A step carries `requires_approval` and `force_approval` ("blocks even in YOLO mode"); the decomposer may set them, and a YAML plan sets them explicitly. With no approval handler (headless), a `force_approval` step fails closed, while a `requires_approval` step is auto-approved with a warning | crew-src/task_models.py `Task`; crew-src/task_planner.py (`_YAML_APPROVAL_KEYS`); crew-src/task_executor.py. Use the dashboard's **From YAML** plan and mark migrations and deletions `force_approval: true`; never rely on `requires_approval` alone overnight |
| Stop on failure | Partly: a step that exhausts 3 retries triggers a replan (max 2) and then the run fails; a tool call refused in a headless run fails the step and the run at once (no retry, no replan). There is no "stop the whole queue" switch | crew-docs/task-runner.md; crew-src/task_unattended.py. Queue-level stop: the human starts only independent specs; a failed run is not restarted before the morning review |
| `necro-task-runner` skill, one commit per task | The runner already commits once per step. The skill (this repo, `skills/necro-task-runner`, mapped to necro-builder by `crew/agents/overlays.json`) tells the agent **not** to run `git add` or `git commit` when it runs inside a Task Runner worktree: a step that commits itself leaves no diff, and the runner then fails it as unverified ("the step left no diff to review") | crew-src/task_executor.py `self_review`. Outside the Task Runner (a sub-agent or chat session) the skill makes one Conventional Commit per task |
| Choose the agent per run | Per run only: Task Runner page selector or the `agent` field of `POST /api/taskrunner`. `kirocrew run` and the `task_run` tool have no agent argument, so those runs use the default agent (`agent.default_agent`, which is global and should not be changed for this) | crew-docs/task-runner.md "Choosing the Agent"; `kirocrew run --help`; task_run tool schema |
| Unattended `kirocrew run` with shell tools on Windows | **Not possible**: headless shell auto-approve is declined entirely on Windows. Steps can read and write files, and the runner itself runs `test_command` and git, but a step cannot run `pytest`, `uv`, `ruff` or `git` through the shell tool | crew-docs/task-runner.md "Tool Approval" |

### 5.3 Approvals in a headless night run

Every start path except the dashboard is unattended: `kirocrew run`, a cron start and an MCP `task_run` start have no approval handler, so a tool runs only when it matches `hooks.auto_approve_tools`, and a refused call fails the step and the run (`reason: headless_no_authorization`) (crew-docs/task-runner.md; crew-src/task_unattended.py). The two sources differ on one case: crew-docs/task-runner.md says a `task_run` started from a dashboard chat prompts interactively, while crew-src/task_unattended.py treats every MCP start as having no handler. This plan does not start runs through `task_run`, so it does not depend on which is right. The gateway has a per-run `auto_approve` flag on `POST /api/taskrunner`, but it is gated to dashboard-context callers and is not documented; do not rely on it from a cron (crew-src/dashboard/handlers/taskrunner.py `_gate_auto_approve`). Gateway-wide `--approval yolo` needs an isolated `KIROCREW_HOME` and is not proposed (crew-docs/use-cases.md "Unattended overnight runs").

A dashboard run started before bed asks for approval on every call its allowlist and the agent's permission rules do not answer, and nobody answers overnight. With per-run auto-approve on, the limits are necro-builder's permission rules (shell allow list without `git push`, denies for `git push*`, `git reset --hard*`, `git clean*`, `rm -rf *`) and the necro-guard hook, which denies every push and PR merge from a necro agent, force pushes, destructive deletes, `.env` access and writes to the protected `.kiro` folders.

Proposed narrow allowlist, file tools only, no shell (patterns match the tool title with `*` globs; crew-docs/task-runner.md):

```json
{
  "hooks": {
    "auto_approve_tools": ["read", "Reading *", "fs_write"]
  }
}
```

- This is the documented example minus the shell pattern, which Windows declines anyway. The exact title strings of the write tools on the KAS backend (`Editing <path>`, from crew-src/hook_runtime/hook_dispatch.py, where the tool title is the matched name) are not confirmed against the allowlist matcher; a path-scoped pattern such as one ending in `\.kirocrew-work\*` would limit writes to run worktrees but is unverified. Both are go-live checks (refused calls appear in the audit log with `reason: headless_no_authorization`).
- Consequence: every spec must be written so that a step only edits files; verification and git are done by Crew (`test_command`, commit, review), not by the step.
- This is the normal path (Recommendation 1): the human starts each run from the dashboard Task Runner before sleeping and approves or switches on per-run auto-approve there (crew-docs/task-runner.md "Via Dashboard"; crew-docs/use-cases.md).

### 5.4 Reviewer session and at most 3 concurrent runs

- The built-in per-step review (5.2) is the only review the Task Runner runs, and it uses the step's agent.
- `necro-reviewer` (Opus 5.5, read and git only) reviews each finished branch after the run: a conductor session (agent `kirocrew-conductor`, skill `goal-conductor`, work ledger) creates one item per finished run `kirocrew/task/<task_id>` and binds a worker on `necro-reviewer`. The acceptance kinds are fixed (`pr_checks`, `pr_merged`, `edition_check`, `file`, `git_commit`, `human_approval`), so "git_commit: the branch carries a commit past base" is the available evidence; there is no "run this command" kind. (crew-docs/work-ledger.md; goal-conductor skill, "Work-item qualification".) The conductor has no file-writing tool and `spawn_*`, `task_run` and `session_stop` prompt for approval, so this stage is attended: it is done in the morning, not overnight.
- Concurrency: 3 runs is a fixed Crew limit. If a conductor also spawns reviewers, pin `agent.max_subagents` to 3 (the docs allow a positive integer of 3 or more; the default `0` is auto up to 32). That setting is global to all subagents, not only the night shift (crew-docs/configuration.md; crew-docs/subagents.md "Max concurrent").

### 5.5 How work reaches `main`

| Who | May do | Enforced by |
| --- | --- | --- |
| necro-* agents (night runs included) | Commit locally. Never push, never merge a PR, never write a branch through gh | necro-guard (hooks R2) |
| Other sub-agents and Task Runner runs (not necro-*) | Push a named feature branch; never `main` | necro-push-gate (hooks R9) |
| Everyone | Push only as `git push origin <branch>:<branch>` (optionally `-u`, optionally after `git -C <absolute repo>`), as its own command. Every other push spelling, git aliases or variables in place of a git command, and `git config` changes to push-related settings are refused | necro-push-gate (hooks R9) |
| The human | Squash-merge each night-run PR with a Conventional Commit title | GitHub |
| The main chat session | `git push origin main` (or `git -C <absolute repo> push origin main`) in notebook-necromancer or necromancer-crew, as its own command. Only with `main` checked out, a clean working tree, and in notebook-necromancer only when `python scripts/verify.py` exits 0. The hook runs verify itself, right before the push | necro-push-gate (hooks R9) |

Crew's built-in rule `git-publish-push-protected-branch-name` still refuses every push to
`main` on top of the gate. The owner waives it for that one call with **Allow once** on the
dashboard card. The rule matches the command line only, so it cannot tell sessions apart, run
verify or check the tree. It stays on, and the hook adds those conditions.
`scripts/verify.py` now exists in notebook-necromancer, so a push to its `main` is verified
rather than refused outright. The gate runs it on each attempt and refuses the push on any
non-zero exit.

### 5.6 Accepted residual risk: a command name built while the line runs

Both hooks read one command line. A shell can build the word `git` or `push` out of parts, so
the name in the command position is not always literal. The hooks therefore check the
**shape** of that position rather than listing the tricks: a segment is refused when its
command-name token carries `$`, `%`, `^`, `{`, `}`, `[`, `]`, a `( ... )` group or `::` and an
argument follows it (`runtime_built_name` in `crew/hooks/necro_guard.py`, used by
`analyze_tokens` for necro roles and by `runtime_name_problem` in
`crew/hooks/necro_push_gate.py` for every session). This covers `& $a $b origin HEAD:main`,
`& ('gh') pr merge 5`, `& (-join('g','i','t')) ...`, `& ('{0}{1}' -f 'gi','t') ...`,
`& "g$('i')t" ...`, `g^it`, `g%z%it` and `[char]` casts in one rule, because it never asks
*how* the name was built.

What stays unguarded, and why that is accepted:

| Residual risk | Why it is accepted |
| --- | --- |
| A spelling that puts no checked character in the command position (a name resolved by `$PATH` or `$env:PATHEXT` games, a renamed copy of `git.exe`, a compiled helper) | The hooks are friction against mistakes and prompt injection, not a sandbox. A session that can write and run an arbitrary program is already outside what a command-line parser can decide. |
| A bare non-literal with no argument (`(Get-Date)`, `$_.Name`) is allowed | Requiring an argument is what keeps the rule usable; denying every bare expression blocked ordinary PowerShell. A push needs its arguments, and a `( ... )` group's inner text is also parsed as its own segment, so a push written inside the group is still read. |
| Environment variables left set by an earlier call in a persistent shell | One tool call is all a PreToolUse hook sees. |
| A script-invoker method whose whole command is one literal string, such as `$ExecutionContext.InvokeCommand.InvokeScript('git push origin main')` or a `[scriptblock]::Create(...)` saved and run with `&`. The segment is a single token, so the command-name rule's argument condition skips it, and necro-guard alone does **not** stop it | necro-push-gate denies it for every session: the line contains the literal word `git` and its first token starts with `$` or `[`, which `indirect_git` refuses. So the never-push rule rests on the gate for this spelling, not on the guard. Getting past the gate as well would mean also building the word `git` out of parts, which is the first row of this table. |

The exposure is bounded by who can reach it. necro-* agents are refused **every** push and
every `gh` merge outright, so no night run or Task Runner step can push `main` whatever it
spells. A push to `main` additionally needs the main chat session, a clean tree, `main`
checked out, `verify.py` green, and the owner's **Allow once** on Crew's built-in
protected-branch card. The main chat session is the owner's own and is not treated as an
adversary. Chasing further spellings of the same class was stopped deliberately: the list of
ways a shell can join two strings has no end, and each round bought no new protection for the
agents that actually run unattended.

## 6. Telegram notifications

### 6.1 Status: not configured

`TELEGRAM_BOT_TOKEN` is absent at Process, User and Machine scope, `~/.kiro/crew/.env` does not exist, and `telegram.enabled` is `false` with an empty `allowed_user_ids`. Nothing can be sent to Telegram until the human does the following (nothing was changed by this design):

1. Create a bot with @BotFather (`/newbot`) and copy the token. Do not paste it into a chat.
2. Get the numeric user ID from @userinfobot.
3. In Crew: Settings, Messaging Channels, Telegram: paste the token and the user ID. The panel verifies the token, stores it in `~/.kiro/crew/.env` and writes `telegram.enabled` and `telegram.allowed_user_ids` to `config.json`. (Manual alternative: `TELEGRAM_BOT_TOKEN=...` in `~/.kiro/crew/.env`, `"telegram": {"enabled": true, "allowed_user_ids": [<id>]}` in `config.json`.) crew-docs/telegram-integration.md.
4. Restart (`kirocrew restart`), send the bot one message, and look for `Telegram channel started` in the gateway log.
5. Optional: set `telegram.owner_user_id` to the same ID so approval buttons and `/yolo` accept only the owner.

The token is read from the `TELEGRAM_BOT_TOKEN` environment variable first; `telegram.bot_token` is only a fallback and the doc recommends the env var (crew-docs/telegram-integration.md "Settings reference"). Crew reads the `.env` itself, so the Windows user environment variable is not required.

### 6.2 Routes

| Event | Route | Source |
| --- | --- | --- |
| Done / failed / blocked task (the human's phone) | Task Runner step notifications use titles such as `Done: Task i/n` and `Error: Task i/n failed` (crew-src/task_executor.py `on_notify`). Whether the gateway forwards them to Telegram for a run not started from Telegram is **not documented and not verified**. Reliable path: the Task Runner watcher script (4.5, extended) sends a message on each state change it sees (new `kirocrew/task/*` commit = done step; run ended = branch finished; stall = blocked) using `ctx.notify(text, session="telegram")` | crew-docs/telegram-integration.md; send_message tool schema |
| Run started from Telegram | `/task run <spec>`, `/task status`, `/task cancel` drive the same runner | crew-docs/telegram-integration.md "Commands" |
| Blocked on a human decision | necro-pm uses `send_message(session="telegram")`; a tool approval prompt in a Telegram conversation arrives as Approve / Deny / Trust buttons for the owner | crew-docs/telegram-integration.md "Approving a tool" |
| Script job messages | `ctx.notify(text, session="telegram", format="markdown")`; plain text by default | crew-docs/telegram-integration.md |
| Agent job result | job-level `channel_type: "telegram"` and `target_id: "user:<id>"` | crew-docs/telegram-integration.md ("Schedule" destination); store.py `job_record` |
| Failure of any cron | the failed run's reason goes to the bell and, with a destination, to Telegram; `alert_after_failures` sets how many failures first | crew-docs/cron-and-scheduling.md "Reliability" |

A message is capped at 4,000 characters; the 5-line status is far below that (crew-docs/telegram-integration.md).

## 7. Go-live checklist

| # | Check | Evidence |
| --- | --- | --- |
| 1 | Telegram configured per 6.1; `Telegram channel started` in the log; one test message received | gateway log |
| 2 | Sleep set to Never when plugged in, lid action Nothing; desktop app stays open | roadmap "Where it runs" |
| 3 | The 7 necro agents exist in `~/.kiro/agents` (KAS reads only that folder) and `kirocrew agent validate` is clean | `python scripts/sync_crew.py --check`; crew-docs/agent-spec-fields.md ("Project shadowing") |
| 4 | Product repo is clean on the base branch, Docker Desktop is running, `scripts/verify.py` exists and exits 0 on a clean tree | `git status`, manual run |
| 5 | `taskrunner.test_command` set, `require_verification: true`, `max_parallel_steps: 1`, gateway restarted | `kirocrew config get taskrunner` |
| 6 | `hooks.auto_approve_tools` set to the narrow list; a smoke `kirocrew run` on a 2-step spec that edits one file succeeds, and a deliberate shell step is refused with `headless_no_authorization` | run output, audit log |
| 7 | Smoke run leaves a worktree `...\.kirocrew-work\<id>` and branch `kirocrew/task/<id>` with `step 1: ...` commits; delete both afterwards by hand | `git worktree list`, `git log` |
| 8 | Each script passes `kirocrew cron preview <script>:run -m '<message>'`; `gh auth status` works from that environment | preview output |
| 9 | Watcher jobs registered with `kirocrew cron add ... --managed-by`; `kirocrew cron list` shows the four jobs and their next runs | `kirocrew cron list` |
| 10 | `kirocrew cron trigger <hb-ci id>` and `<hb-up id>` return a message to Telegram on a forced failure (point the URL at a closed port once) | Telegram |
| 11 | At most 3 independent specs chosen for the night, each with 40 tasks or fewer (the 50-task cap includes replans); irreversible steps marked `force_approval: true` in a YAML plan | the specs |
| 12 | Morning review plan: list `kirocrew/task/*` branches, run the `necro-reviewer` conductor stage, report spend against 8,000 credits | next day |

## 8. Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Windows headless runs cannot use the shell tool | Steps cannot run tests or git themselves; a spec that asks for it fails the run on step 1 | Write file-only steps, let Crew run `test_command`; or start attended from the dashboard (5.3) |
| Reviewer is not `necro-reviewer` inside the runner | Review quality is that of the builder's model | Out-of-band Opus review per branch (5.4) |
| The step commits itself | Run fails as unverified (no diff) | `necro-task-runner` skill forbids `git add`/`git commit`; check in smoke run |
| Commit messages are fixed (`step n: title`) | Not Conventional Commits | Never rewritten (that needs a force push); the branch lands on `main` as one squash-merge PR with a Conventional Commit title |
| One global `test_command` | A wrong command fails every step in every repo, or a weak one verifies nothing. On Windows a run in a folder without `scripts/verify.py` fails every step and retries, since the missing script is `FAILED` and not `skipped` (5.1) | Wrapper `scripts/verify.py`; `require_verification: true`; smoke run; clear the key before running the Task Runner in another project (5.1) |
| 50-task cap includes replans | A near-50 spec cannot replan | Specs of 40 tasks or fewer |
| Worktrees under `<repo parent>\.kirocrew-work` | Outside the repo, easy to forget; failed runs may leave them | Add to the morning checklist; do not delete automatically |
| Gateway or machine stops | Cron jobs and runs stop; a run resumes from its checkpoint on restart (restart is "Run task with auto-resume") | Sleep off, app open; Task Runner watcher alerts on stall; jobs missed while asleep are not caught up |
| Runs wait for approval overnight | A dashboard run without per-run auto-approve stops at the first call nobody answers | Smoke-run the spec's first step before bed; the stall watcher alerts after 60 minutes |
| Telegram absent or wrong user | No alerts at all | 6.1 first; also check the bell and `kirocrew cron history <id>` |
| Alert spam or silence from scripts | Spam: state file broken; silence: script crashes | `alert_after_failures: 2`, `auto_pause_after_failures: 0`, de-dup state, preview before go-live |
| Credits | Night runs and the reviewer burn the budget | Zero-token watchers; necro-pm reports spend; downgrade order from the roadmap above 5,000 |
| Git stays local | The builder's `git push*` deny is a prefix glob, so `git -C <dir> push` or `cmd /c git push` does not match it | necro-guard denies every `git push` and `gh pr merge` from a necro-* agent in any spelling it parses (hooks R2), once Kiro Crew has been restarted to load the hooks; Crew's own rule also refuses any push to `main` (built-in rule `git-publish-push-protected-branch-name`, seen refusing `git push origin main` from a Crew chat on 2026-12-03; listed under Settings → Security) |

## 9. Open questions

1. Real `<PANEL_URL>` and `<WORKER_URL>` health endpoints: they come from the web-panel and worker design docs (`.kiro/specs/web-panel/design.md` and the worker's design), which are not written yet. The panel/worker heartbeat stays unregistered until then.
2. Does the gateway forward Task Runner `Done:` and `Error:` notifications to Telegram for runs not started from Telegram? Not found in the docs or source read; the design does not depend on it.
3. Can a cron script call `GET /api/taskrunner` (owner-only route, internal-secret path) for exact run state? `ctx` has no public helper; stall detection uses git instead.
4. Exact tool-title strings of the KAS write tools for `hooks.auto_approve_tools`, and whether a path-scoped pattern works.
5. Is `heartbeat.default_deliver = "telegram"` valid? Undocumented.
6. Per-run auto-approve on the dashboard Task Runner: is it acceptable overnight with necro-builder's permission rules and the necro-guard hook as the only limits?
7. Which specs run on each night (the roadmap names resolver and code-pulse for Dec 3)?
8. Resolved: necro-* agents never push or merge. necro-guard denies every `git push` and `gh pr merge` from a necro-* agent (hooks R2); every push goes to a branch, and the human merges each PR into `main`.
9. Resolved: `scripts/verify.py` now exists in notebook-necromancer, so the main-push gate (5.5) can verify a push and the Task Runner's `test_command` (5.1) has something to run. What the script checks is owned by the product repo, not here.
