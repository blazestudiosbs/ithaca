# Ithaca

*Home base for your coding agents. Like Odysseus's Ithaca, it's where you come back to: sign in from any
machine and you're right where you left off.*

A terminal workspace for coding agents. [OpenCode](https://github.com/anomalyco/opencode) on your own home models
fills the screen; tabs across the top switch between it,
a free local AI, Sidecar, an agent monitor and your shell; a shortcut bar along the bottom always shows the keys
that work right there. It runs in a container and you reach it over SSH, so the same session follows you from
laptop to desktop to phone.

![Ithaca: tabs across the top, the agent in the middle, the shortcut bar along the bottom](docs/screenshots/claude.png)

| | |
| --- | --- |
| ![The project picker (Alt+P)](docs/screenshots/picker.png) | ![The command palette (Alt+K)](docs/screenshots/palette.png) |
| **Project picker** (Alt+P): branch, changes, what's running, last activity | **Command palette** (Alt+K): type what you want to do |
| ![Sidecar showing a diff](docs/screenshots/sidecar.png) | ![The robot's greeting in the Shell tab](docs/screenshots/shell.png) |
| **Sidecar** follows the project you're working on | **The robot** greets you with what's working and what's waiting |

<img src="docs/screenshots/phone.png" alt="The phone layout: numbered tabs and a compact shortcut bar" width="360" align="right">

On a phone (under 80 columns) the tabs shrink to numbers and a row of buttons to tap replaces the Alt keys.
The screenshots use made-up demo projects and were taken before the Coding tab moved to OpenCode.
<br clear="right">

## What's in it

| Tab | What it is |
| --- | --- |
| **1 Coding** | The agent: [OpenCode](https://github.com/anomalyco/opencode) on your home machines only (llama.cpp servers such as Macs running Qwen, or Ollama), one conversation per project, with Ithaca's boundary. A watcher reads OpenCode's own state, so the tab bar, your phone and Command Center know whether it's working, waiting for you or idle. See *The agent* below. |
| **2 Local AI** | OpenCode on your own [Ollama](https://ollama.com) models, set up the plain way. If the machine running them is asleep, the tab waits and says so. |
| **3 Sidecar** | [Sidecar](https://github.com/marcus/sidecar): git diffs, files and conversations for the project you're in. It follows the project you're working on. |
| **4 Agents** | [abtop](https://github.com/graykode/abtop): every agent with its tokens, context, processes and ports. Enter jumps to one. |
| **5 Shell** | zsh with a two-line [Starship](https://starship.rs) prompt, fzf, zoxide, eza, bat, [lazygit](https://github.com/jesseduffield/lazygit) and btop. |
| **6 Ask** | A general-purpose assistant for any question, free on your home models (it knows the status feed's facts). `/new` starts a fresh conversation. **It is an agent**: when a model can use tools it lists, reads, searches, writes and edits files and runs shell commands itself (code, tests, builds, installs) in the project picked with `/project <name>`, else in its own scratch folder (`~/.local/state/ithaca/ask/scratch`), up to `ITHACA_AGENT_ROUNDS` (default 25) tool rounds a reply; each call shows as a dim `⎿` line and the conversation keeps a `[Tools used: …]` note. Changes stay uncommitted. Paths can't leave that folder; `sudo` and the never-run commands below (network, other machines, git push, wiping things) are refused; a command stops after 5 minutes. No web search. `ITHACA_AGENT=0` turns it back into a plain chat. |
| **7 Blackhat** | A full-screen tool (`ith-blackhat`) around a chat on an uncensored model on your home machines, kept apart from Ask. Everything it does is on screen while it happens, no shell needed: **Chat** (replies word by word under ⏺, the model's thinking dimmed above them and folded afterwards, Ctrl-T shows it; time, tokens and speed under each reply), **Tasks** (each sub-agent's state, model, time and latest action, what runs next, messages waiting their turn, code waiting for `/merge`, earlier jobs), **Live** (the sub-agents' thinking, the files they read and edit with their diffs, and the commands and test runs as they go; with nothing running, the last job's record) and **Links** (connectors: whether the home models answer and what is on the GPU, the GPU swap's timer, the chat and code models, OpenCode, your `gh` login, the project, and the cloud, which Blackhat never uses). Wide screens show Chat beside Tasks and Live; a phone shows one pane at a time with tabs on top. Tab or a click picks a pane, PgUp/PgDn or the wheel scrolls it. Jobs and replies run in the background, so you can keep typing (messages wait their turn) and Esc stops what runs; questions (run these sub-agents? allow this command?) show above the input and take y or n. The chat is an agent like Ask's: it reads, edits and runs code itself in the picked project (or `~/.local/state/ithaca/blackhat/scratch`), with each tool call as a `⎿` line in Chat and its output in Live; a chat model without tools (dolphin) hands the turn to the code model. With `ITHACA_AGENT=0` it goes back to the older way: with a project picked the chat never offers to walk you through changes: when you ask for something done in the project it says what it will do and ends with a `DO:` line, which the screen runs straight away as a code job (planned, done, run and tested in the job's copy); what really changed goes back into the chat and one question brings it into the project. `ith-ask --blackhat` is the plain-terminal version. It uses `ITHACA_BLACKHAT_MODEL`, else the first installed model named dolphin, uncensored or abliterated; it never falls back to an ordinary model. `/pull` downloads one (`dolphin3:8b` by default, 4.9 GB, fits an 8 GB GPU) and `/model` switches. It never sends anything off your machines, leaves out the home facts, and keeps its conversations in `~/.local/state/ithaca/blackhat`. The GPU keeps your main model (`ITHACA_MAIN_MODEL`, default `qwen3.5:9b`) loaded; Blackhat's first message swaps it out for the uncensored one, and it is swapped back only after `ITHACA_BLACKHAT_IDLE_MINUTES` (default 10) quiet minutes after the last reply — even with the tab closed — or when you say so: `/done`, or Alt+K → "give the GPU back". `/big <job>` splits a big job into 2–6 steps; after your yes each step runs as its own sub-agent (it sees the goal, its step and short notes from the steps before), one after another, followed in Tasks and Live, and the model then combines the results into the answer. With `/project <name>` picked, `/big` also plans *code* steps: a tool-capable uncensored model (`ITHACA_BLACKHAT_CODE_MODEL`, default `huihui_ai/qwen3-abliterated:8b`) works in OpenCode inside the job's own copy of the project (branch `ithaca/blackhat-<job>`, each step a commit), reading, editing and creating files, running the code it writes (python3, node, go, make, npm, pip, …), file commands and the usual test/build commands; commands that reach the network, other machines or outside the copy (curl, ssh, git push, docker, `rm -rf ~`, …) never run. Any other command is turned down during the step and asked about after it (one you allow runs exactly as written and the same sub-agent carries on); `sudo` and OpenCode's JavaScript execute tool never run. After each code step Blackhat runs the project's own tests itself; if they fail, the same sub-agent gets the error and up to two more tries, and the job ends with what really changed (from git and those checks, not the model's word). A step stops after `ITHACA_BLACKHAT_STEP_MINUTES` (default 20). `/merge` brings the branch into the project with the same rules as the other agents' merges, `/discard` throws it away. Without a project, sub-agents only write text. `/projects` lists your projects (branch, `*` = uncommitted changes) and, through your own `gh` login, your GitHub repos that aren't cloned yet; `/project owner/repo` (or a repo's name) clones one into the projects folder after a yes. With a project picked, the chat sees a short summary of it (branch, changes, recent commits, files, the start of its README), `/read <file>` shows the model one of its files and `/git <log\|diff\|show\|status\|…>` one read-only git command's output. |

- **The agent** (Coding tab): OpenCode, reached through its background service (`opencode service`), on your home
  machines only. `bin/ith-agent-config` writes its settings: a provider per machine (`ITHACA_MODEL_URL`,
  `ITHACA_MODEL_URL_2`, the laptop's Ollama, and any machine Command Center sends a task to), the key read from
  `data/etc/model_key` by OpenCode itself (never copied into the settings), OpenCode's hosted models and session
  sharing switched off, and the working rules (`config/opencode/QWEN.md`, `config/agent/ithaca.md`). `ith-home-model use
  <url>` picks which server new windows use. Nothing in Ithaca uses Claude or Anthropic.
- **The boundary** (`bin/ith_boundary.py`, written into OpenCode's permission rules): commands are allowed by their
  arguments, not just their program. Everyday reading (ls, cat, grep, find, git status/diff/log…), the project's own
  tests and builds, git add/commit and file commands inside the project run; anything that reaches outside the project
  (absolute paths, `~`, `..`), redirection, `$(…)`, `git -c`, `find -exec`, `sed -i`, `rm -r`, editing `.git`,
  `.opencode` or `opencode.json`, secret-looking files, web fetches and everything else asks you first. Asks answered
  from your phone are always "this once", never "always".
- **What leaves Ithaca is scrubbed**: questions and replies sent to your phone or Slack go through `ith-voice`, which
  leaves out anything that matches Ithaca's own secrets or looks like a key or token, and turns links and images into
  plain text; Slack pings have link previews off.
- **Projects**: each folder in your projects folder can be open in Coding, Local AI or both. The second line of
  the top bar lists what's open in the current tab, with a dot for working (●), waiting for you (◐) or idle (○).
- **The robot** in the top-left corner sums it up: ◕‿◕ something's working, ◕?◕ something's waiting for you,
  –‿– all resting. A bigger one greets you in the Shell tab.
- **Separate copies**: each agent works in its own [git worktree](https://git-scm.com/docs/git-worktree) on its own
  branch (`ithaca/agent`, `ithaca/local`; copies made before the move to OpenCode keep `ithaca/claude`), so two
  agents never edit the same files. Alt+K → *Bring this
  agent's work into the project* merges it (never over uncommitted work, backing out on conflicts); *Update this
  agent from the project* brings it up to date.
- **`ith-local`** hands a small, mechanical job to your Ollama model in a separate copy and gives back a patch to
  review and apply.
- **Slack pings** when an agent is waiting for you, or finishes a turn that took more than two minutes.
- **Restarts**: what was open comes back, each agent continuing its last conversation.
- **Phones**: under 80 columns the bars shrink to numbers and icons, and a row of buttons appears under the tabs to tap instead of Alt keys: Menu, + Project, previous/next project, Esc, Shift+Tab, and *Exit scroll* when a stray swipe has put the screen in scroll mode. Every tab, chip and button can be tapped.
- **Themes**: holo, ocean, rose, emerald, graphite (`ith-theme pick`, or Alt+K → Change the colour theme).

## The desktop editor

[Ithaca's desktop editor](https://github.com/blazestudiosbs/loca-editor) (a VS Code-style app) uses the same agent in
a chat panel. It asks the workspace through one command, `ith-editor`, which answers in JSON:

| Command | Does |
| --- | --- |
| `ith-editor hello` / `status` | who and where, the agent (`opencode`) and protocol (`acp`), the home model and whether it answers |
| `ith-editor projects` | the project folders, with branch and number of uncommitted changes |
| `ith-editor chat <folder>` | runs the agent in that project folder without a screen (`ith-run editor`), speaking the [Agent Client Protocol](https://agentclientprotocol.com) on stdin/stdout |
| `ith-editor chat --scratch` | the same with no project, for general questions: runs in `~/.local/state/ithaca/editor/scratch` (`status` names it as `scratch`, for the editor to open the session there) |

It is the Coding tab's agent with the same settings and boundary, working in the project's own folder (not a separate
copy), so the files open in the editor are the ones it edits. `chat` only starts in a folder under your projects folder.
Version 2 of `hello` means ACP; editors built for version 1 spoke Claude Code's JSON stream and need updating.

## On your phone

The desktop editor also runs in a browser, served from this workspace, so your phone gets the same editor: files,
code, the agent chat on your home models and the Caporia panel. On a narrow screen it shows one thing at a time,
with **Files**, **Code** and **Chat** buttons along the bottom; a wider browser gets the usual side bars.

On the machine running Ithaca, with [Tailscale](https://tailscale.com) on it and on your phone:

```sh
ithaca phone        # or: ithaca phone ~/Downloads/ithaca-web-linux-x64.tar.gz
```

It installs the web version (with no file, the latest `web-latest` release of the editor repo, through `gh` signed
in inside the workspace), starts it, serves it on your tailnet with HTTPS (`tailscale serve` on port 8443, so
anything you already serve on 443 is left alone) and prints a link. Open the link once on the phone: it signs that
browser in for a year. Then **Share → Add to Home Screen** (iPhone, Safari) or **⋮ → Add to Home screen** (Android,
Chrome) and it opens full screen with the Ithaca icon.

- The first time, Tailscale may ask for permission (`sudo tailscale set --operator=$USER`) and for HTTPS certificates
  to be turned on in its admin console (DNS page). `ithaca phone` says so when it's needed.
- The link is a password. Delete `data/etc/web_token` and run `ithaca exec ith-web restart` to sign every device out.
- It's never on the internet: port 18080 listens on this machine only (`ITHACA_WEB_BIND`), and the tailnet address
  reaches only your own devices. Everything, the chat panel included, loads from this machine.
- Inside: `ith-web status | start | stop | restart | link | install [file]`. `ITHACA_WEB=off` never starts it.
- It adds a few hundred MB to the container's memory; raise `ITHACA_MEMORY` if 4 GB gets tight.

## Keys

Alt is Option on a Mac (turn on "Use Option as Meta key" in your terminal's settings).

| Keys | Does |
| --- | --- |
| Alt+K | the command palette: type what you want to do |
| Alt+1 … Alt+7 | tabs (or click / tap them) |
| Alt+P | project picker. Enter opens in this tab, Ctrl+O in Coding, Ctrl+L in Local AI, Ctrl+S in Sidecar |
| Alt+← / Alt+→ | previous / next project in this tab (or click a project) |
| Alt+/ | hide or show the shortcut bar |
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
ithaca status         # running and healthy?
ithaca rebuild        # rebuild from this checkout and restart (asks first: it closes the windows inside)
ithaca help           # also: up, logs, stop, exec
```

Set `ITHACA_BUSY_CHECK` to a command that fails while work is running, and `rebuild`/`stop` refuse until it passes.
The launcher never runs `docker compose down -v`.

Optional:
- **Your home models**: set `ITHACA_MODEL_URL` (and `ITHACA_MODEL_URL_2`) to llama.cpp `llama-server`s, for example
  Macs running Qwen, with their API key in `data/etc/model_key`, and/or `ITHACA_OLLAMA_URL` to an Ollama server. The
  Coding tab uses them (a window waits while they're asleep); Local AI, Ask and Blackhat use Ollama.
  `ITHACA_MAIN_MODEL` (default `qwen3.5:9b`) is the GPU's main Ollama model.
- **One tab** (`ITHACA_TABS=coding`): Ithaca shows only **Coding**. A home window offers the project picker until a
  project is open; the projects that were open come back after a restart. The other tabs, their Alt keys, the menu's
  entries for them and tmux's own new-window and split keys are off. `ITHACA_SHELL=on` adds "Emergency shell" to the
  menu. Unset `ITHACA_TABS` to get every tab back.
- **Coding tasks from Command Center**: `ith-answer task_start` makes a copy of the project (branch
  `ithaca/task-<id>`), an OpenCode session there on the machine Command Center picked (kind `llamacpp` or `ollama`;
  anything else is refused), sends the task and opens a window on it.
- **Slack pings**: put a Slack incoming-webhook URL in `data/etc/slack_webhook`. It's read from that private file
  and never shown or logged.
- **A status feed from your own dashboard**: set `ITHACA_STATUS_URL` to a URL that returns
  `{"greeting": ["a line", ...], "theme": "holo", "details": {...}}` and put its read token in
  `data/etc/status_token`. Its lines join the robot's greeting, the colour theme follows it until you pick one,
  and the agent gets a read-only `home_status` tool (a tiny MCP server) that returns `details`. For a feed served
  on the same machine, use `http://host.docker.internal:<port>/...`; if the host's firewall blocks containers,
  allow just this one: `sudo ufw allow in on ithaca0 to any port <port> proto tcp`.
- **Pictures from your own image machine**: set `ITHACA_IMAGE_URL` to a text-to-image server on one of your machines
  (e.g. stable-diffusion.cpp's `sd-server` running Z-Image Turbo on the laptop's GPU, or Draw Things' HTTP API on a
  Mac) and the agent gets a `make_image` tool (`bin/ith-mcp-image`): "draw a hero image for the site" saves a new
  picture inside the project, and the agent can open it to check it. `ITHACA_IMAGE_API` is `sdapi` (the
  AUTOMATIC1111 form, default) or `openai` (`/v1/images/generations`); a key, if the server wants one, goes in
  `data/etc/image_key`. Pictures are only written inside the projects folder, never over an existing file. When the
  image machine is the laptop whose Ollama is `ITHACA_OLLAMA_URL`, Ollama is asked to unload its models first (an 8 GB
  GPU can't hold both); it loads them again on its next request. Command Center sets the laptop up with
  `scripts/msi/msi.sh image-setup` and `image-link`.

- **Answer by voice**: with a dashboard that speaks (Command Center's Hands-free page), the agent's questions and
  permission asks, and turns that took a while, are read out on your phone, and you answer out loud. Set
  `ITHACA_EVENTS_URL` to its events address and put its token in `data/etc/events_token`; `bin/ith-agent-watch`
  follows OpenCode's sessions and `bin/ith-voice` sends them (scrubbed). Answers come back over SSH with a key whose
  `authorized_keys` line can run only `bin/ith-answer`:
  `restrict,command="/opt/ithaca/bin/ith-answer" ssh-ed25519 AAAA... command-center-voice`.
  `ith-answer` answers through OpenCode's API, only the exact permission ask or question you were read (by its id),
  and only "this once" or "no", never "always".
- **Host jobs** (`ith-host`): the container has no Docker, so a few named jobs run on the host instead:
  `ith-host status`, `merge-cc-worktree`, `deploy-command-center`, `build-vera-app`, `train-wakeword` (also nightly at 03:30), `command-center-logs`, `setup-ithaca-voice` and `deploy-ithaca`. Command Center (not Ithaca's sessions) also queues `infra-look` (OpenCode on the host with your home model, read-only commands only, works out a problem and proposes a fix) and `infra-fix` (carries out a plan only if Command Center recorded the owner's spoken yes for exactly that plan in its own config folder). Training and the infra jobs run in the background with their own locks, so they don't hold up a deploy.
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

Ithaca installs these tools and doesn't include their code: OpenCode (MIT),
Sidecar (MIT), abtop (MIT), Starship (ISC), lazygit (MIT), Node.js (MIT), plus Ubuntu packages.

## License

MIT
