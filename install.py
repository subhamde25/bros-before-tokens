#!/usr/bin/env python3
"""Install or remove the handover skill for Claude Code and OpenCode. Standard library only.

  python install.py               install everything
  python install.py --no-watch    skip the Claude Code usage warning and the automatic zip at the limit
  python install.py --uninstall   remove everything this installed and restore your settings
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

MARK = "installed by bros-before-tokens (handover)"
MARKS = (MARK, "installed by tagteam handover")  # the name this had before release
SRC = Path(__file__).resolve().parent / "skill" / "handover"
OPENCODE_CMD = """---
description: Hand over or continue an editing job (handover skill)
---
<!-- {mark} -->
Read the file `{skill}` and follow its instructions exactly.

The user's argument, which may be empty: $ARGUMENTS
"""
GLOBAL_START = "<!-- handover:global-start -->"
GLOBAL_END = "<!-- handover:global-end -->"
GLOBAL_RULE = GLOBAL_START + """
## Video-editing jobs: handover (bros-before-tokens)
When the user starts a video-editing job (footage, renders, motion graphics, voice or music for a video) and the project has no `.handover/` folder yet, follow the START steps of the handover skill (`{skill}`) before the first edit.
Plan paid-first: steps that need a paid or licensed tool, connector or account (AI voice, AI video or image generation, licensed stock or music, paid plugins, upscalers, paid export apps) go before the free steps, as early as their inputs allow, and you do them first.
After every finished step, update `.handover/handover.json` and `.handover/HANDOVER.md`.
""" + GLOBAL_END + "\n"


def ours(obj):
    return "handover.py" in json.dumps(obj)


def is_our_command(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    return any(m in text for m in MARKS)


def read_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        sys.exit(f"{path} is not valid JSON, so it was left alone. Fix it and run the installer again.")


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def paths():
    home = Path.home()
    return {
        "skill": home / ".claude" / "skills" / "handover",
        "opencode_dir": home / ".config" / "opencode",
        "opencode_cmd": home / ".config" / "opencode" / "commands" / "handover.md",
        "opencode_rules": home / ".config" / "opencode" / "AGENTS.md",
        "claude_rules": home / ".claude" / "CLAUDE.md",
        "settings": home / ".claude" / "settings.json",
        "config": home / ".handover",
    }


def add_block(path, block, cfg):
    """Append the global rule without rewriting what is already in the file."""
    existed = path.exists()
    data = path.read_bytes() if existed else b""
    if GLOBAL_START.encode() in data:
        return False
    sep = b"" if not data else (b"\n" if data.endswith(b"\n") else b"\n\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab") as f:
        f.write(sep + block.encode("utf-8"))
    cfg.setdefault("global_rules", {})[str(path)] = {"sep": sep.decode(), "created": not existed}
    return True


def remove_block(path, info):
    if not path.exists():
        return
    data = path.read_bytes()
    start = data.find(GLOBAL_START.encode())
    end = data.find(GLOBAL_END.encode(), start) if start >= 0 else -1
    if end < 0:
        return
    end += len(GLOBAL_END)
    if data[end:end + 1] == b"\n":
        end += 1
    sep = (info or {}).get("sep", "").encode()
    if sep and data[start - len(sep):start] == sep:
        start -= len(sep)
    rest = data[:start] + data[end:]
    if not rest and (info or {}).get("created"):
        path.unlink()
    else:
        path.write_bytes(rest)
    print(f"Removed the editing rule from {path}")


def wire_claude(p, run, threshold, cfg):
    settings = read_json(p["settings"], {})
    backup = p["settings"].with_name("settings.json.handover-backup")
    if p["settings"].exists() and not backup.exists():
        shutil.copy2(p["settings"], backup)
    current = settings.get("statusLine")
    if not ours(current):
        if isinstance(current, dict) and current.get("type") == "command" and current.get("command"):
            cfg["prev_statusline"] = current["command"]  # keeps showing your status line; we only read usage
            cfg["prev_statusline_full"] = current
            settings["statusLine"] = dict(current, command=f"{run} statusline")
        elif current:
            print("Your Claude Code status line has a format this installer doesn't know, so it was left alone.\n"
                  "The early usage warning needs it; the automatic zip at the limit works without it.")
        else:
            settings["statusLine"] = {"type": "command", "command": f"{run} statusline"}
    hooks = settings.setdefault("hooks", {})
    wanted = {
        "PostToolUse": {"matcher": "*", "hooks": [{"type": "command", "command": f"{run} hook", "timeout": 10}]},
        # Fires when a turn dies because usage or credits ran out: zips the job with no AI.
        "StopFailure": {"matcher": "rate_limit|billing_error",
                        "hooks": [{"type": "command", "command": f"{run} limit", "timeout": 30}]},
    }
    for event, group in wanted.items():
        groups = hooks.setdefault(event, [])
        groups[:] = [g for g in groups if not ours(g)] + [group]  # replace an older copy of ours
    cfg["threshold"] = threshold
    write_json(p["settings"], settings)
    print(f"Claude Code: usage warning at {threshold:.0f}%, and an automatic zip when the limit hits "
          f"({p['settings']})")
    if backup.exists():
        print(f"  Backup of your previous settings: {backup}")


def install(p, watch, threshold):
    if p["skill"].exists() and not (p["skill"] / "handover.py").exists():
        sys.exit(f"{p['skill']} already holds a different skill, so it was left alone.")
    cfg = read_json(p["config"] / "config.json", {})
    p["skill"].mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC / "handover.py", p["skill"] / "handover.py")
    py = Path(sys.executable).resolve().as_posix()
    run = f'"{py}" "{(p["skill"] / "handover.py").as_posix()}"'
    skill_md = (p["skill"] / "SKILL.md").as_posix()
    (p["skill"] / "SKILL.md").write_text((SRC / "SKILL.md").read_text(encoding="utf-8").replace("{{RUN}}", run),
                                         encoding="utf-8")
    print(f"Skill installed: {p['skill']}  (Claude Code: /handover)")

    cmd = p["opencode_cmd"]
    has_opencode = p["opencode_dir"].exists() or shutil.which("opencode")
    if cmd.exists() and not is_our_command(cmd):
        print(f"{cmd} already exists and isn't ours, so it was left alone.")
    elif has_opencode:
        cmd.parent.mkdir(parents=True, exist_ok=True)
        cmd.write_text(OPENCODE_CMD.format(mark=MARK, skill=skill_md), encoding="utf-8")
        print(f"OpenCode command installed: {cmd}  (OpenCode: /handover)")
    else:
        print("OpenCode isn't installed, so its /handover command was skipped. Run this again after installing it.")

    rule = GLOBAL_RULE.replace("{skill}", skill_md)
    targets = [p["claude_rules"]]
    if p["opencode_rules"].exists():  # otherwise OpenCode reads ~/.claude/CLAUDE.md, which gets the rule
        targets.append(p["opencode_rules"])
    for path in targets:
        if add_block(path, rule, cfg):
            print(f"Paid-first editing rule added to {path}")

    if watch:
        wire_claude(p, run, threshold, cfg)
    write_json(p["config"] / "config.json", cfg)
    print("Done. Restart Claude Code and OpenCode so they pick it up.")


def uninstall(p):
    cfg = read_json(p["config"] / "config.json", {})
    if (p["skill"] / "handover.py").exists():
        shutil.rmtree(p["skill"])
        print(f"Removed {p['skill']}")
    cmd = p["opencode_cmd"]
    if cmd.exists() and is_our_command(cmd):
        cmd.unlink()
        print(f"Removed {cmd}")
    for path in (p["claude_rules"], p["opencode_rules"]):
        remove_block(path, cfg.get("global_rules", {}).get(str(path)))
    if p["settings"].exists():
        settings = read_json(p["settings"], {})
        if ours(settings.get("statusLine")):
            if cfg.get("prev_statusline_full"):
                settings["statusLine"] = cfg["prev_statusline_full"]
            else:
                settings.pop("statusLine")
        hooks = settings.get("hooks")
        if isinstance(hooks, dict):
            for event in ("PostToolUse", "StopFailure"):
                if event in hooks:
                    kept = [g for g in hooks[event] if not ours(g)]
                    if kept:
                        hooks[event] = kept
                    else:
                        hooks.pop(event)
            if not hooks:
                settings.pop("hooks")
        write_json(p["settings"], settings)
        print(f"Removed the usage warning and automatic zip from {p['settings']}")
    if p["config"].exists():
        shutil.rmtree(p["config"])
    print("Done. Zips in your Handover folder were left alone.")


def main():
    if sys.version_info < (3, 8):
        sys.exit("handover needs Python 3.8 or newer.")
    ap = argparse.ArgumentParser(description="Install the handover skill.")
    ap.add_argument("--uninstall", action="store_true", help="remove everything this installed")
    ap.add_argument("--no-watch", action="store_true",
                    help="skip the Claude Code usage warning and the automatic zip at the limit")
    ap.add_argument("--threshold", type=float, default=85, help="warn at this %% of a usage limit (default 85)")
    a = ap.parse_args()
    if a.uninstall:
        uninstall(paths())
    else:
        install(paths(), not a.no_watch, a.threshold)


if __name__ == "__main__":
    main()
