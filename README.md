# Ithaca

*Home base for your coding agents. Like Odysseus's Ithaca, it's where you come back to: sign in from any
machine and you're right where you left off.*

A terminal workspace for coding agents. Claude Code fills the screen; tabs across the top switch between it,
a free local AI, Sidecar, an agent monitor and your shell; a shortcut bar along the bottom always shows the keys
that work right there. It runs in a container and you reach it over SSH, so the same session follows you from
laptop to desktop to phone.

![Ithaca: tabs across the top, Claude Code in the middle, the shortcut bar along the bottom](docs/screenshots/claude.png)

| | |
| --- | --- |
| ![The project picker (Alt+P)](docs/screenshots/picker.png) | ![The command palette (Alt+K)](docs/screenshots/palette.png) |
| **Project picker** (Alt+P): branch, changes, what's running, last activity | **Command palette** (Alt+K): type what you want to do |
| ![Sidecar showing a diff](docs/screenshots/sidecar.png) | ![The robot's greeting in the Shell tab](docs/screenshots/shell.png) |
| **Sidecar** follows the project you're working on | **The robot** greets you with what's working and what's waiting |

<img src="docs/screenshots/phone.png" alt="The phone layout: numbered tabs and a compact shortcut bar" width="360" align="right">

On a phone (under 80 columns) the tabs shrink to numbers and a row of buttons to tap replaces the Alt keys.
The screenshots use made-up demo projects; Claude Code is on its first-run screen.
<br clear="right">

## What's in it

| Tab | What it is |
| --- | --- |
| **1 Claude** | [Claude Code](https://docs.claude.com/en/docs/claude-code), one conversation per project. Its own hooks report whether it's working, waiting for you or idle. With your own models set up it's **local-first**: see below. |
| **2 Local AI** | [OpenCode](https://github.com/anomalyco/opencode) on your own [Ollama](https://ollama.com) models only, so it's free and private and never reaches Claude. If the machine running them is asleep, the tab waits and says so. |
| **3 Sidecar** | [Sidecar](https://github.com/marcus/sidecar): git diffs, files and conversations for the project you're in. It follows the project you're working on. |
| **4 Agents** | [abtop](https://github.com/graykode/abtop): every agent with its tokens, context, processes and ports. Enter jumps to one. |
| **5 Shell** | zsh with a two-line [Starship](https://starship.rs) prompt, fzf, zoxide, eza, bat, [lazygit](https://github.com/jesseduffield/lazygit) and btop. |
| **6 Ask** | A general-purpose assistant for any question, free on your home models (it knows the status feed's facts). `/claude <question>` hands a harder one to Claude Code, which can search the web but can't run commands or change files from there. `/new` starts a fresh conversation. **It is an agent**: when a model can use tools it lists, reads, searches, writes and edits files and runs shell commands itself (code, tests, builds, installs) in the project picked with `/project <name>`, else in its own scratch folder (`~/.local/state/ithaca/ask/scratch`), up to `ITHACA_AGENT_ROUNDS` (default 25) tool rounds a reply; each call shows as a dim `⎿` line and the conversation keeps a `[Tools used: …]` note. Changes stay uncommitted. Paths can't leave that folder; `sudo` and the never-run commands below (network, other machines, git push, wiping things) are refused; a command stops after 5 minutes. No web search. `ITHACA_AGENT=0` turns it back into a plain chat. |
| **7 Blackhat** | A full-screen tool (`ith-blackhat`) around a chat on an uncensored model on your home machines, kept apart from Ask. Everything it does is on screen while it happens, no shell needed: **Chat** (replies word by word under ⏺, the model's thinking dimmed above them and folded afterwards, Ctrl-T shows it; time, tokens and speed under each reply), **Tasks** (each sub-agent's state, model, time and latest action, what runs next, messages waiting their turn, code waiting for `/merge`, earlier jobs), **Live** (the sub-agents' thinking, the files they read and edit with their diffs, and the commands and test runs as they go; with nothing running, the last job's record) and **Links** (connectors: whether the home models answer and what is on the GPU, the GPU swap's timer, the chat and code models, OpenCode, your `gh` login, the project, and Claude/the cloud, which Blackhat never uses). Wide screens show Chat beside Tasks and Live; a phone shows one pane at a time with tabs on top. Tab or a click picks a pane, PgUp/PgDn or the wheel scrolls it. Jobs and replies run in the background, so you can keep typing (messages wait their turn) and Esc stops what runs; questions (run these sub-agents? allow this command?) show above the input and take y or n. The chat is an agent like Ask's: it reads, edits and runs code itself in the picked project (or `~/.local/state/ithaca/blackhat/scratch`), with each tool call as a `⎿` line in Chat and its output in Live; a chat model without tools (dolphin) hands the turn to the code model. With `ITHACA_AGENT=0` it goes back to the older way: with a project picked the chat never offers to walk you through changes: when you ask for something done in the project it says what it will do and ends with a `DO:` line, which the screen runs straight away as a code job (planned, done, run and tested in the job's copy); what really changed goes back into the chat and one question brings it into the project. `ith-ask --blackhat` is the plain-terminal version. It uses `ITHACA_BLACKHAT_MODEL`, else the first installed model named dolphin, uncensored or abliterated; it never falls back to an ordinary model. `/pull` downloads one (`dolphin3:8b` by default, 4.9 GB, fits an 8 GB GPU) and `/model` switches. It never hands anything to Claude, leaves out the home facts, and keeps its conversations in `~/.local/state/ithaca/blackhat`. The GPU keeps your main model (`ITHACA_MAIN_MODEL`, default `qwen3.5:9b`) loaded; Blackhat's first message swaps it out for the uncensored one, and it is swapped back only after `ITHACA_BLACKHAT_IDLE_MINUTES` (default 10) quiet minutes after the last reply — even with the tab closed — or when you say so: `/done`, or Alt+K → "give the GPU back". `/big <job>` splits a big job into 2–6 steps; after your yes each step runs as its own sub-agent (it sees the goal, its step and short notes from the steps before), one after another, followed in Tasks and Live, and the model then combines the results into the answer. With `/project <name>` picked, `/big` also plans *code* steps: a tool-capable uncensored model (`ITHACA_BLACKHAT_CODE_MODEL`, default `huihui_ai/qwen3-abliterated:8b`) works in OpenCode inside the job's own copy of the project (branch `ithaca/blackhat-<job>`, each step a commit), reading, editing and creating files, running the code it writes (python3, node, go, make, npm, pip, …), file commands and the usual test/build commands; commands that reach the network, other machines or outside the copy (curl, ssh, git push, docker, `rm -rf ~`, …) never run. Any other command is turned down during the step and asked about after it (one you allow runs exactly as written and the same sub-agent carries on); `sudo` and OpenCode's JavaScript execute tool never run. After each code step Blackhat runs the project's own tests itself; if they fail, the same sub-agent gets the error and up to two more tries, and the job ends with what really changed (from git and those checks, not the model's word). A step stops after `ITHACA_BLACKHAT_STEP_MINUTES` (default 20). `/merge` brings the branch into the project with the same rules as the other agents' merges, `/discard` throws it away. Without a project, sub-agents only write text. `/projects` lists your projects (branch, `*` = uncommitted changes) and, through your own `gh` login, your GitHub repos that aren't cloned yet; `/project owner/repo` (or a repo's name) clones one into the projects folder after a yes. With a project picked, the chat sees a short summary of it (branch, changes, recent commits, files, the start of its README), `/read <file>` shows the model one of its files and `/git <log\|diff\|show\|status\|…>` one read-only git command's output. |

- **Local-first Claude**: with `ITHACA_OLLAMA_URL` set, the Claude tab keeps Claude Code's whole screen but its
  model calls go to `ith-router` on the same machine, which answers each one with your home models (the small one
  for background requests, the main one on the GPU for the work). It hands the job to the real Claude Code, run
  the ordinary way on your own plan in the same folder (`hand_to_claude`), only when it's needed: the last three
  tool calls failed, the conversation no longer fits the home model even after trimming old output and leaving
  out its oldest turns (Claude Code keeps them; the home model gets a note of what you asked in them), the home
  models stop answering, the home model decides the job is beyond it, or you start a message with `!claude`. A
  hand-over gives Claude every request you made in the conversation (and the last `/compact` summary), not just
  your last line, so "are you still on it?" carries the real job. Every decision is logged in `~/.local/state/ithaca/route.jsonl` (no prompt text). If the home models are asleep when
  the tab opens, it's plain Claude; `ITHACA_ROUTER=off` turns routing off.
- **Local only** (`ith-local-only on|off|status`, or Alt+K → *Local only*): never hand anything to Claude. While
  it's on, the router answers everything with the home models: `hand_to_claude` is taken out of the model's tools
  (and refuses if called anyway), `!claude` gets a note instead, a stuck job stays with the home model, and a
  conversation too long for it is asked to `/compact`. A Claude tab opened while the home models are asleep waits
  for them instead of opening plain Claude; a coding task Command Center sent to Claude won't start; Ask's
  `/claude` is refused. It's a file (`~/.config/ithaca/local-only`) read on every request, so it applies at once,
  in conversations already open too. Running `claude` yourself in the shell isn't affected.
- **Model picker** (`ith-model-pick`): each hand-off runs on Haiku, Sonnet or Opus. A model you name ("use opus")
  wins; otherwise small mechanical jobs get Haiku, hard ones (refactors, concurrency, security, migrations, many
  files, repeated failures) get Opus, the rest Sonnet. Near your limits it steps down: Opus becomes Sonnet at 80% of
  the 5-hour or 85% of the weekly limit, and anything becomes cheaper at 95%. `ITHACA_HANDOFF_MODEL` fixes one model;
  `ITHACA_MODEL_PICKER` swaps in another picker (`off` = Claude Code's default).
- **Claude usage**: the top bar shows the 5-hour, weekly and (with `ITHACA_MONTHLY_BUDGET`) monthly limits as one
  bar, a colour each, smaller ones drawn over larger ones; Alt+K → Claude usage has the detail (`ith-usage`).
- **Projects**: each folder in your projects folder can be open in Claude, Local AI or both. The second line of
  the top bar lists what's open in the current tab, with a dot for working (●), waiting for you (◐) or idle (○).
- **The robot** in the top-left corner sums it up: ◕‿◕ something's working, ◕?◕ something's waiting for you,
  –‿– all resting. A bigger one greets you in the Shell tab.
- **Separate copies**: each agent works in its own [git worktree](https://git-scm.com/docs/git-worktree) on its own
  branch (`ithaca/claude`, `ithaca/local`), so two agents never edit the same files. Alt+K → *Bring this
  agent's work into the project* merges it (never over uncommitted work, backing out on conflicts); *Update this
  agent from the project* brings it up to date.
- **/local in Claude** hands a small, mechanical job to your free local model in a separate copy and gives Claude
  the result as a patch to review and apply.
- **Safety lists for Claude**: everyday read-only commands run without asking; `git push`, `rm -rf`, hard resets,
  `docker` and `curl` always ask; `sudo`, force-pushes and reading `.env` or key files never run. Added to your
  own lists, never replacing them.
- **Slack pings** when an agent is waiting for you, or finishes a turn that took more than two minutes.
- **Restarts**: what was open comes back, each agent continuing its last conversation.
- **Phones**: under 80 columns the bars shrink to numbers and icons, and a row of buttons appears under the tabs to tap instead of Alt keys: Menu, + Project, previous/next project, Esc, Shift+Tab, and *Exit scroll* when a stray swipe has put the screen in scroll mode. Every tab, chip and button can be tapped.
- **Themes**: holo, ocean, rose, emerald, graphite (`ith-theme pick`, or Alt+K → Change the colour theme).

## The desktop editor

[Ithaca's desktop editor](https://github.com/blazestudiosbs/loca-editor) (a VS Code-style app) uses the same agent in
a chat panel. It asks the workspace through one command, `ith-editor`, which answers in JSON:

| Command | Does |
| --- | --- |
| `ith-editor hello` / `status` | who and where, whether local-only is on, the home model, the machine serving it and the router's last decision |
| `ith-editor projects` | the project folders, with branch and number of uncommitted changes |
| `ith-editor chat <folder> [--continue \| --resume <id>]` | runs the agent in that project folder without a screen (`ith-run editor`), speaking Claude Code's JSON stream on stdin/stdout |
| `ith-editor chat --scratch` | the same with no project, for general questions: runs in `~/.local/state/ithaca/editor/scratch` |

The chat agent is the Claude tab's agent: through `ith-router` on your home models when they answer, the real Claude
otherwise, and nothing at all while local-only is on and the home models are down. It works in the project's own
folder (not a separate copy), so the files open in the editor are the ones it edits. File edits go ahead; anything
else that Claude Code would ask about is asked in the editor's chat panel. `chat` only starts in a folder under your
projects folder and takes no other options.

## Keys

Alt is Option on a Mac (turn on "Use Option as Meta key" in your terminal's settings).

| Keys | Does |
| --- | --- |
| Alt+K | the command palette: type what you want to do |
| Alt+1 … Alt+7 | tabs (or click / tap them) |
| Alt+P | project picker. Enter opens in this tab, Ctrl+O in Claude, Ctrl+L in Local AI, Ctrl+S in Sidecar |
| Alt+← / Alt+→ | previous / next project in this tab (or click a project) |
| Alt+/ | hide or show the shortcut bar |
| Alt+L | show or hide Claude's checklist beside its conversation |
| Ctrl+B then d | leave; everything keeps running |

## Getting started

You need Docker with Compose.

```sh
git clone https://github.com/blazestudiosbs/ithaca.git && cd ithaca
cp .env.example .env        # set ITHACA_USER, ITHACA_UID (id -u) and ITHACA_PROJECTS
mkdir -p data/etc && cat ~/.ssh/id_ed25519.pub > data/etc/authorized_keys
docker compose up -d --build
ssh -p 2222 <ITHACA_USER>@localhost
```

**The `ithaca` command.** On the machine running the container you don't need SSH: link the launcher onto your
`PATH` once and type `ithaca`.

```sh
ln -sf "$PWD/ithaca" ~/.local/bin/ithaca     # or: sudo ln -sf "$PWD/ithaca" /usr/local/bin/ithaca
ithaca                # open the workspace (starts the container if it isn't running)
ithaca shell          # a plain shell inside
ithaca status         # running and healthy? local-only on?
ithaca local-only on  # never hand a job to Claude (off / status)
ithaca rebuild        # rebuild from this checkout and restart (asks first: it closes the windows inside)
ithaca help           # also: up, logs, stop, exec
```

Set `ITHACA_BUSY_CHECK` to a command that fails while work is running, and `rebuild`/`stop` refuse until it passes.
The launcher never runs `docker compose down -v`.

The first start installs Claude Code into the workspace's home folder; the Claude tab walks you through signing
in (paste the code with Cmd+V on a Mac, Ctrl+V in Windows Terminal). Your claude.ai account's plugins, skills and
connectors come with it.

Optional:
- **Your own models**: set `ITHACA_OLLAMA_URL` to an Ollama server. The Claude tab then works local-first, and
  Local AI, `/local` and Ask use only those models (OpenCode's hosted models are switched off). `ITHACA_MAIN_MODEL` (default `qwen3.5:9b`), `ITHACA_SMALL_MODEL`
  (`qwen2.5-coder:3b`) and `ITHACA_LOCAL_CONTEXT` (`24576`, the main model's `num_ctx`) tune the router.
- **One tab** (`ITHACA_TABS=coding`): Ithaca shows only **Coding**, which is the Claude tab (Claude Code through the
  router on your home model). A home window offers the project picker until a project is open; the projects that were
  open in Coding come back after a restart. Local-only is switched on at every start, so nothing is handed to Claude.
  The other tabs, their Alt keys, the menu's entries for them and tmux's own new-window and split keys are off; the
  windows keep the group `claude`, so hooks, `ith-answer`, voice answers and Command Center's coding tasks work as
  before. `ITHACA_SHELL=on` adds "Emergency shell" to the menu. Unset `ITHACA_TABS` to get every tab back.
- **A llama.cpp server for the Claude tab**: set `ITHACA_MODEL_URL` to a `llama-server` (for example a Mac running Qwen4)
  and put its API key in `data/etc/model_key`. The Claude tab's router then sends its home-model requests there (its own
  router port, 8767), learning the model's name and context from the server; background requests (titles, summaries)
  skip the model's thinking. Before sending, the router has the server count the request exactly and cuts it further
  when it is over (the character estimate runs short on Claude Code's tool schemas); if the server still says the
  context is exceeded, Claude Code gets "prompt is too long" instead of a 500 it would retry nine times. Local AI, Ask and Blackhat keep using Ollama, and Command Center's task windows keep the
  machine Command Center picked: an Ollama machine (kind `ollama`), the llama-server (kind `llamacpp`, same key) or Claude.
  The home models also get working rules for coding (`config/opencode/QWEN.md`: read before editing, small diffs, stop
  after three identical failures, done means checked, no secrets or destructive commands). Local AI and Blackhat's code
  steps list it in OpenCode's `instructions`; the router adds it to what it sends the main home model, never to Claude.
  `ITHACA_MODEL_RULES` points the router at another file.
- **Slack pings**: put a Slack incoming-webhook URL in `data/etc/slack_webhook`. It's read from that private file
  and never shown or logged.
- **A status feed from your own dashboard**: set `ITHACA_STATUS_URL` to a URL that returns
  `{"greeting": ["a line", ...], "theme": "holo", "details": {...}}` and put its read token in
  `data/etc/status_token`. Its lines join the robot's greeting, the colour theme follows it until you pick one,
  and Claude gets a read-only `home_status` tool (a tiny MCP server) that returns `details`. For a feed served
  on the same machine, use `http://host.docker.internal:<port>/...`; if the host's firewall blocks containers,
  allow just this one: `sudo ufw allow in on ithaca0 to any port <port> proto tcp`.

- **Answer by voice**: with a dashboard that speaks (Command Center's Hands-free page), Claude's questions and
  permission prompts, and turns that took a while, are read out on your phone, and you answer out loud. Set
  `ITHACA_EVENTS_URL` to its events address and put its token in `data/etc/events_token`; `bin/ith-voice` sends
  what's on screen. Answers come back over SSH with a key whose `authorized_keys` line can run only
  `bin/ith-answer`:
  `restrict,command="/opt/ithaca/bin/ith-answer" ssh-ed25519 AAAA... command-center-voice`.
  `ith-answer` acts only if that Claude window still shows exactly the question you were asked, and never picks
  options that change Claude's permissions for good ("don't ask again").
- **Host jobs** (`ith-host`): the container has no Docker, so a few named jobs run on the host instead:
  `ith-host status`, `merge-cc-worktree`, `deploy-command-center`, `build-vera-app`, `train-wakeword` (also nightly at 03:30), `command-center-logs`, `setup-ithaca-voice` and `deploy-ithaca`. Command Center (not Ithaca's sessions) also queues `infra-look` (Claude on the host, read-only, works out a problem and proposes a fix) and `infra-fix` (carries out a plan only if Command Center recorded the owner's spoken yes for exactly that plan in its own config folder). Training and the infra jobs run in the background with their own locks, so they don't hold up a deploy.
  Install the runner once, on the host: `cd host-runner && sudo ./install.sh`. A request names a job and
  nothing else; where each project lives is read from its running container. Jobs run as your user, not root.

To reach it from other devices, set `ITHACA_BIND` to a private address, for example your
[Tailscale](https://tailscale.com) IP. Never bind it to a public address.

## Security

- SSH with your keys only: no passwords, no root login.
- The container sees your projects folder and its own home. It has no Docker socket and no extra privileges;
  `sudo` works inside the container only.
- The optional host runner (`host-runner/`) accepts only the job names listed above from
  `<projects>/.ithaca-host/requests`: no commands, paths or arguments. Leave it uninstalled to keep the
  container with no way at all to start anything on the host.
- Each tool the image downloads is pinned to a release and checked against its published SHA-256.

## Credits

Ithaca installs these tools and doesn't include their code: Claude Code (Anthropic), OpenCode (MIT),
Sidecar (MIT), abtop (MIT), Starship (ISC), lazygit (MIT), Node.js (MIT), plus Ubuntu packages.

## License

MIT
