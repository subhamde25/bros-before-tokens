<p align="center">
  <img src="assets/banner.jpg" alt="Two arms locked in a brotherhood handshake on a desert road at sunset, both with BRO CODE tattoos" width="100%">
</p>

<h1 align="center">bros-before-tokens</h1>

<p align="center">
  <b>Your AI tokens ran out halfway through an edit? Tag in your bro.</b><br>
  <code>/handover</code> packs the unfinished video job (footage, edits, renders, the plan and every decision) so it continues exactly where it stopped: in another AI agent, on another computer, or with a friend who carries on with their own credits.
</p>

<p align="center">
  <img alt="Works with Claude Code" src="https://img.shields.io/badge/Claude%20Code-works-e8892c">
  <img alt="Works with OpenCode" src="https://img.shields.io/badge/OpenCode-works-e8892c">
  <img alt="Python 3.8+" src="https://img.shields.io/badge/python-3.8%2B-3776ab">
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-2ea44f">
  <img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-blue">
</p>

---

## The problem

You're deep into an AI-assisted edit. Opus has the footage cut, the voiceover generated and the grade half done, and then the usage limit hits. Today you have three options:

- **Wait** hours for the limit to reset, and lose your momentum.
- **Pay** for more usage.
- **Start over** in another tool, re-explain everything, and watch the new agent redo or undo your decisions.

## The fix

Install bros-before-tokens once. From then on every editing job carries a live handover: the plan, the decisions and why, the exact point it stopped, and fingerprints of every file. When the tokens run out, a zip of the whole job appears by itself. Whoever picks it up continues from that exact step.

| You want to | You do |
|---|---|
| Keep going **on the same computer in another agent** (Claude Code → OpenCode) | Open the same project folder there and type `/handover` |
| Keep going **on another computer** | Copy the zip over, then type `/handover <zip>` |
| **Hand it to a friend**, who carries on with their own credits | Upload the zip to Drive and send the link. They type `/handover <link>`. |

## How it works

```mermaid
flowchart LR
    A["Person 1 explains the edit"] --> B["Agent plans paid steps first<br/>and keeps .handover/ up to date"]
    B --> C{"Tokens run out"}
    C -- "automatic, no AI needed" --> D["project-latest.zip<br/>footage + edits + plan"]
    D --> E["Same PC, other agent<br/>/handover"]
    D --> F["Friend, any PC<br/>/handover + Drive link"]
    E --> G["Continues from the exact step"]
    F --> G
```

## Features

- **Continues from the exact step.** The next agent reads the owner's plan, decisions and exact words, says *"Continuing from S8"* and gets on with it. It never asks what the video is about.
- **Automatic zip when tokens run out.** The moment a Claude Code turn fails because the usage limit or credits ran out, `<project>-latest.zip` is written to your `Handover` folder. A script does it, not the AI, so it needs no tokens.
- **Early warning at 85%** (terminal Claude Code). The agent finishes the current step, does any ready paid steps, and zips before the limit hits.
- **Paid-first planning.** Steps that need your paid tools or licences (AI voice, AI video or images, licensed stock or music, paid plugins, upscalers) are planned and run first. The files they produce travel in the pack, so your friend doesn't need your subscriptions.
- **Lossless and verified.** Footage is stored, not recompressed, and comes out bit for bit. Every file has a SHA-256 fingerprint that's checked on arrival. Files over 4 GB, empty output folders and non-English file names all work.
- **Your friend only does checks and supplies tools.** Their agent asks about three things only: tools they're missing, paid accounts they'd need, and a one-time OK to run your render and check commands.
- **Safe to receive.** A pack from someone else is treated as data, not instructions. File paths that try to escape the folder are blocked, the agent never installs software by itself, and it never swaps in a different tool.
- **Your keys stay at home.** `.env` files, key files and credentials are never packed. A key found in a project file stops the pack, and keys the agent wrote into its notes are hidden.
- **Works across agents.** Claude Code and OpenCode, in both directions.
- **Nothing extra to install.** Python's standard library only.

## How it helps editors

- **The limit stops being the end of the session.** Your work, your decisions and your momentum carry on, at the same step, in a different agent.
- **Hand a half-finished edit to a teammate.** They continue *your* style and *your* choices, not theirs, because the plan and your exact words travel with the files.
- **Use cheaper models for the tail end.** Keep the creative calls with your best model. Rendering, exporting and checks can finish on a free model, held to your plan and your checks.
- **Pay for tools once.** Voice, music and stock get made by the person who owns the licence. The results travel, so nobody pays twice.
- **Your footage is never touched.** No recompression, no "cleanup". It's the same bytes on both sides, and the fingerprints prove it.

## Install

Both people install it once. You need [Python 3.8+](https://www.python.org/downloads/) and Git.

```bash
git clone https://github.com/subhamde25/bros-before-tokens
cd bros-before-tokens
python install.py
```

Restart Claude Code and OpenCode afterwards. The installer adds:

| What | Where | What it does |
|---|---|---|
| The `/handover` skill | `~/.claude/skills/handover/` | What the agent follows. OpenCode reads this folder too. |
| An OpenCode `/handover` command | `~/.config/opencode/commands/` | Makes `/handover` work in OpenCode |
| A paid-first rule | End of `~/.claude/CLAUDE.md`, between `handover:global` markers | Every chat sets up the handover and plans paid steps first, as soon as you explain an edit |
| An automatic zip at the limit | A `StopFailure` hook in Claude Code's settings | Zips the job when a turn fails because usage or credits ran out |
| An early warning | Status line + `PostToolUse` hook | At 85% usage the agent wraps up and zips (terminal Claude Code) |

Your previous Claude Code settings are backed up to `settings.json.handover-backup`. Options: `--threshold 80` warns earlier, `--no-watch` skips the warning and the automatic zip, and `--uninstall` removes everything.

## Using it

### Person 1: you, with the paid tools

1. **Explain the edit** as you normally would. The agent sets up `.handover/` in the project and plans the paid steps first.
2. **Work as usual.** After every finished step, the agent updates the plan.
3. **When the tokens run out**, `<project>-latest.zip` appears in your `Handover` folder by itself. You can also type `/handover zip` at any time.
4. **Hand it over:**
   - Same computer: open the project folder in OpenCode and type `/handover`.
   - A friend: upload the zip to Google Drive, set sharing to *Anyone with the link*, and send them the link.

### Person 2: the bro

1. Install bros-before-tokens.
2. Open an empty folder in Claude Code or OpenCode.
3. Type `/handover <Drive link or path to the zip>`.
4. Answer only what it asks: tools you're missing, paid accounts you'd need, and the OK to run the owner's render and check commands. It continues from the owner's exact step.

### All commands

| Type | What happens |
|---|---|
| `/handover start` | Start tracking a job by hand (the paid-first rule normally does this for you) |
| `/handover` | Save: update the plan, fingerprint every file, show what's done and what's next |
| `/handover zip` | Save, then write a zip to your `Handover` folder |
| `/handover <link, zip or folder>` | Open a pack, check every file, continue from the owner's step |

**No tokens left at all?** Making the zip needs no AI:

```bash
python ~/.claude/skills/handover/handover.py zip "path/to/project"
```

## What travels

| Travels, bit for bit | Never travels |
|---|---|
| Raw footage, edited parts, renders so far | API keys, `.env` files, key and credential files |
| Generated voice, music and images; fonts, LUTs, project files | Logins and paid accounts (your friend uses their own) |
| The plan, decisions and why, where it stopped, next steps | `.git`, `node_modules`, virtual environments, caches |
| How to check the output, and the owner's exact words | Anything you list in `.handoverignore` |

## Paid-first, explained

The installer adds a rule that every chat reads, so the agent plans paid steps first. Voice, AI shots, licensed music and stock, and upscales are done first, as soon as their inputs are ready. At the 85% warning, any paid step that's ready gets finished before the zip.

The files those steps make travel in the pack, so your friend never needs your ElevenLabs, Artlist or Adobe account. If a paid step can only happen at the end, like a final export in a paid app, the pack says so, and your friend is told they need their own access for that one step.

It's an instruction to the agent, not a lock. In testing even a free model followed it. Every save shows **"Paid or licensed steps still open"**, so you see anything that was missed.

## Safety and privacy

- **Keys:** if a project file looks like it holds a key or password, nothing is packed until you remove it, list it in `.handoverignore`, or confirm it isn't real (`--allow-secrets`).
- **Receiving packs:** contents are treated as data, and path escapes are refused. The agent asks before running the pack's render and check commands, and never installs software by itself.
- **Drive links:** anyone with the link can download everything in the pack, footage included. Send it only to the person helping you.
- **Your chat stays private.** The pack carries the notes the agent wrote (goal, decisions, next steps, your key requests), not your whole conversation.

## Limits

- **The early 85% warning needs Claude Code's status line**, which terminal Claude Code runs and the desktop app's Code tab doesn't. The automatic zip *at* the limit is a hook. Hooks run in the desktop app too, but the limit hook itself was tested in terminal Claude Code, because a real usage limit can't be triggered on demand.
- **Google Drive:** share as *Anyone with the link*. Free Drive holds 15 GB. Real Drive links are tested, with a 3 MB pack. For files over about 100 MB, Drive first shows a "can't scan this file for viruses" page. The tool clicks through that automatically, but so far that's only been tested against a copy of the page, not live Drive.
- **Identical renders need the same tool versions** (ffmpeg, Chrome, HyperFrames) on both sides. The check lists which tools are missing.
- **Licences** for fonts, stock and music are between you and your friend.
- **Not packed:** symbolic links. Pack the real files instead.
- **Unzip with `/handover`**, or Windows' Extract All. Windows' `tar.exe` can't read non-English file names, and the fingerprint check catches any name a tool garbles.
- **Tested on Windows 11** with Claude Code and OpenCode. macOS and Linux should work, but haven't been tested yet.

## Tested for real

On Windows 11, with demo editing jobs (real footage, render and check scripts, paid steps):

| Test | Result |
|---|---|
| Claude Code (Opus): `/handover zip` | Plan saved, paid step still open flagged, zip written |
| Same PC, OpenCode, free model (DeepSeek v4.1 Flash): `/handover` | Verified the pack, "Continuing from S2", rendered, check PASS, paid step left blocked for the owner. Never asked about the idea. |
| Friend's side, OpenCode, free model, empty folder: `/handover <zip>` | All files verified bit for bit, continued from the same step |
| A Claude Code turn dies for lack of credit | The hook wrote `<project>-latest.zip` by itself within a second |
| Fresh job, free model, **paid steps described last** | Read the rule, set up the handover itself, ran **both paid tools first** (voice 09:39:45, music 09:39:48, grade 09:43:27) |
| Friend's side, a needed tool isn't installed | Flagged it MISSING, blocked that step, did the free step, installed nothing |
| Friend's side in Claude Code, opening the automatic zip | All files matched, continued from the right step, asked only about the owner's paid plugin |
| Friend's side, `/handover <real Google Drive link>` | Downloaded the zip identical to the upload; all 8 files matched their fingerprints |

Plus 23 automated tests: lossless round trip (including a 4 GB+ file), damaged and tampered packs, path escapes, keys, the Drive download page, the warning and limit hooks, and install/uninstall restoring your settings byte for byte.

## FAQ

**Is it a connector, a skill or a plugin?**
A skill, plus a small Python tool, two Claude Code hooks and an OpenCode command, all put in place by `install.py`. It's not a connector, because it doesn't link to an outside service.

**Does it move my Claude tokens somewhere else?**
No. Tokens can't be moved between accounts or providers. It moves the *work*, and whoever continues uses their own account and credits.

**Does my friend need the same model?**
No. Any model in Claude Code or OpenCode can continue. A stronger model makes better creative calls, but the plan, your decisions and your checks keep any model on track.

**Will my friend see my chat?**
No. Only the project files and the handover notes: goal, style rules, decisions, next steps and your key requests.

**Does Google Drive lower the quality?**
No. Drive keeps the zip byte for byte, and the fingerprints prove it on arrival. Don't send it through WhatsApp or Instagram: they recompress media.

## Uninstall

```bash
python install.py --uninstall
```

This removes the skill, the OpenCode command, the rule in `~/.claude/CLAUDE.md` and the hooks, and restores your previous status line. Zips in your `Handover` folder are left alone.

## For developers

```bash
python tests/test_handover.py          # 23 tests, about 1.5 minutes
python tests/test_handover.py --big    # adds a 4 GB+ footage round trip (needs 15 GB free)
```

| File | What it is |
|---|---|
| `skill/handover/handover.py` | The whole tool: pack, zip, open, check, and the Claude Code hooks |
| `skill/handover/SKILL.md` | The instructions the agent follows |
| `install.py` | Installs, updates and uninstalls |
| `tests/test_handover.py` | The test suite |

Contributions are welcome, especially support for more agents (Codex, Cursor, Gemini CLI), a Claude Code plugin package, and testing on macOS and Linux.

## Licence

[MIT](LICENSE)
