#!/usr/bin/env python3
"""handover: save an unfinished editing job, zip it, open it anywhere, check it.

Standard library only, Python 3.8+.

  start <project>         create .handover/ files and the always-on project rule
  save  <project>         check the handover, hide secrets in it, fingerprint every file
  zip   <project> [-o]    save + one lossless zip, written outside the project
  open  <link|zip|folder> download / extract a pack, verify every fingerprint
  check <project>         verify fingerprints and tools, show done / next / paid steps
  statusline, hook        Claude Code usage watcher (wired up by install.py)
"""
import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path

FORMAT = 1
STATE = ".handover"
STATE_JSON = "handover.json"
NOTES = "HANDOVER.md"
MANIFEST = "manifest.json"
STATUSES = ("done", "doing", "todo", "blocked")
CHUNK = 1 << 20
DRIVE_FREE = 15 * (1 << 30)

# Never packed: version control, rebuildable caches, and files that usually hold keys.
EXCLUDE = [
    ".git", ".svn", ".hg", "node_modules", ".venv", "venv", "__pycache__", ".cache",
    ".DS_Store", "Thumbs.db", "desktop.ini", ".continues-handoff.md",
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
    "credentials*.json", ".npmrc", ".pypirc", ".netrc",
]
TEXT_EXT = {
    ".md", ".txt", ".json", ".jsonc", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py",
    ".html", ".htm", ".css", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".sh",
    ".ps1", ".bat", ".cmd", ".xml", ".srt", ".vtt", ".csv", ".env",
}
HIDDEN = "[hidden by handover]"
SECRETS = [
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"), HIDDEN),
    ("API key", re.compile(r"\bsk-(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}"), HIDDEN),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), HIDDEN),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), HIDDEN),
    ("AWS key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), HIDDEN),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), HIDDEN),
    ("Private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), HIDDEN),
    ("Secret value",
     re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b(['\"]?\s*[:=]\s*)(['\"])[^'\"\s]{12,}\3"),
     r"\1\2\3" + HIDDEN + r"\3"),
]

RULE_START = "<!-- handover:start -->"
RULE = RULE_START + """
## Handover
This project uses the `handover` skill, so the job can continue in another agent, on another device or with another person.
- After every finished step, update `.handover/handover.json` (step status, outputs, tools) and `.handover/HANDOVER.md` (decisions and why, the exact current point, next steps).
- Do steps that need a paid or licensed tool first, as soon as their inputs are ready, so whoever continues never needs that tool.
- Never write API keys, passwords or tokens into these files.
<!-- handover:end -->
"""

NOTES_TEMPLATE = """# Handover: {name}

## Goal
What the video is, who it is for, length, size, format.

## Style rules
Exact rules that must not change: duration, colours, fonts, pacing, tone.

## Decisions and why
Choices already made and the reason for each, so nobody redoes or reverses them.

## Where it stopped
The exact point: the step in progress, how much of it is done, the last file written.

## Next steps
In order. Mark any step that needs a decision from the owner.

## Paid or licensed tools
Which steps used or need them, and which files they already produced.

## How to check the output
Commands to run and what a correct result looks like.

## Owner's words
The owner's key requests, quoted exactly.
"""


class HandoverError(Exception):
    def __init__(self, msg, code=2):
        super().__init__(msg)
        self.code = code


def out(msg=""):
    try:
        print(msg, flush=True)
    except OSError:  # whoever reads the output went away (e.g. piped into head): keep working quietly
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except OSError:
            pass


def warn(msg):
    print(msg, file=sys.stderr, flush=True)


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_json(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def safe_name(name, fallback="handover-project"):
    return re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .") or fallback


def unique(path):
    if not path.exists():
        return path
    for i in range(2, 1000):
        p = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not p.exists():
            return p
    raise HandoverError(f"Too many files named like {path}")


# ---------- the handover state ----------

def validate(s):
    if not isinstance(s, dict):
        return ["the file must hold one JSON object"]
    p = []
    if s.get("format") != FORMAT:
        p.append(f'"format" must be {FORMAT}')
    if not str(s.get("goal", "")).strip():
        p.append('"goal" is empty: write what the video is and who it is for')
    steps = s.get("steps")
    if not isinstance(steps, list) or not steps:
        p.append('"steps" must list the steps of the job')
        steps = []
    tools = s.get("tools", [])
    if not isinstance(tools, list):
        p.append('"tools" must be a list')
        tools = []
    names = set()
    for t in tools:
        if not isinstance(t, dict) or not str(t.get("name", "")).strip():
            p.append('every entry in "tools" needs a "name"')
            continue
        names.add(t["name"])
        if "cmd" in t and not re.fullmatch(r"[A-Za-z0-9._+-]+", str(t["cmd"])):
            p.append(f'tool "{t["name"]}": "cmd" must be a bare program name such as ffmpeg')
    ids = set()
    for i, st in enumerate(steps, 1):
        if not isinstance(st, dict):
            p.append(f"step {i} must be an object")
            continue
        label = st.get("id") or i
        if not st.get("id"):
            p.append(f'step {i} has no "id"')
        elif st["id"] in ids:
            p.append(f'step id "{st["id"]}" is used twice')
        ids.add(st.get("id"))
        if not str(st.get("title", "")).strip():
            p.append(f'step {label} has no "title"')
        if st.get("status") not in STATUSES:
            p.append(f'step {label}: "status" must be one of {", ".join(STATUSES)}')
        needs = st.get("needs", [])
        if not isinstance(needs, list):
            p.append(f'step {label}: "needs" must be a list of tool names')
            continue
        for n in needs:
            if n not in names:
                p.append(f'step {label} needs "{n}", which is not listed in "tools"')
    return p


def load_state(root):
    path = root / STATE / STATE_JSON
    if not path.is_file():
        raise HandoverError(f"No handover in {root}. Start one with: handover start \"{root}\"")
    try:
        s = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as e:
        raise HandoverError(f"{path} is not valid JSON: {e}")
    problems = validate(s)
    if problems:
        raise HandoverError(f"{path} needs fixing:\n  - " + "\n  - ".join(problems))
    return s


def find_root(path):
    path = Path(path).expanduser().resolve()
    if (path / STATE).is_dir():
        return path
    if path.is_dir():
        kids = [k for k in path.iterdir() if k.is_dir() and (k / STATE).is_dir()]
        if len(kids) == 1:  # zip extracted into a folder with one extra level
            return kids[0]
    raise HandoverError(f"No handover found in {path}")


def project_dir(path):
    root = Path(path).expanduser().resolve()
    if not root.is_dir():
        raise HandoverError(f"Not a folder: {root}")
    return root


# ---------- files, secrets, fingerprints ----------

def ignore_patterns(root):
    pats = list(EXCLUDE)
    f = root / ".handoverignore"
    if f.is_file():
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pats.append(line.strip("/"))
    return pats


def is_ignored(rel, name, pats):
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p) for p in pats)


def list_files(root):
    """Files to pack, plus folders that would otherwise vanish (empty ones, like a renders/ output folder)."""
    pats = ignore_patterns(root)
    files, dirs = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        base = d.relative_to(root).as_posix()
        base = "" if base == "." else base + "/"
        dirnames[:] = sorted(
            n for n in dirnames if not is_ignored(base + n, n, pats) and not (d / n).is_symlink())
        dirs.extend(base + n for n in dirnames)
        for n in sorted(filenames):
            rel = base + n
            if rel == f"{STATE}/{MANIFEST}" or is_ignored(rel, n, pats):
                continue
            if (d / n).is_symlink():  # shortcut: links are skipped, not followed; add the real files instead
                continue
            files.append(rel)
    holding = {"/".join(f.split("/")[:i]) for f in files for i in range(1, f.count("/") + 1)}
    return files, [d for d in dirs if d not in holding]


def secret_labels(text):
    return [label for label, rx, _ in SECRETS if rx.search(text)]


def hide_secrets(text):
    for _, rx, repl in SECRETS:
        text = rx.sub(repl, text)
    return text


def hide_secrets_in_state(root):
    hidden = []
    for p in sorted((root / STATE).glob("*")):
        if p.name == MANIFEST or not p.is_file() or p.suffix.lower() not in (".md", ".json", ".txt"):
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        clean = hide_secrets(text)
        if clean != text:
            p.write_text(clean, encoding="utf-8")
            hidden.append(p.name)
    return hidden


def find_secrets(root, files):
    hits = []
    for rel in files:
        if rel.startswith(STATE + "/"):
            continue
        p = root / rel
        if p.suffix.lower() not in TEXT_EXT or p.stat().st_size > 2 * CHUNK:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            labels = secret_labels(line)
            if labels:
                hits.append(f"{rel}, line {i}: {', '.join(labels)}")
    return hits


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare(root, allow_secrets):
    """Shared by save and zip: valid state, secrets hidden or refused, final file list."""
    state = load_state(root)
    hidden = hide_secrets_in_state(root)
    if hidden:
        out(f"Hid secrets written in .handover/: {', '.join(hidden)}")
    state = load_state(root)
    files, dirs = list_files(root)
    hits = find_secrets(root, files)
    if hits and not allow_secrets:
        more = f"\n  ...and {len(hits) - 20} more" if len(hits) > 20 else ""
        raise HandoverError(
            "Possible keys or passwords found, so nothing was saved:\n  " + "\n  ".join(hits[:20]) + more +
            "\nRemove them, list the file in .handoverignore, or run again with --allow-secrets "
            "if they are not real secrets.")
    return state, files, dirs


def zip_time(mtime):
    t = time.localtime(max(mtime, 315532800))  # zip cannot store dates before 1980
    return t[:6] if t.tm_year <= 2107 else (2107, 12, 31, 23, 59, 58)


def manifest_for(state, root, entries, dirs):
    return {"format": FORMAT, "project": state.get("project") or root.name, "saved": now_iso(),
            "files": entries, "dirs": dirs}


def cmd_save(project, allow_secrets=False):
    root = project_dir(project)
    state, files, dirs = prepare(root, allow_secrets)
    entries, total = [], 0
    for rel in files:
        size = (root / rel).stat().st_size
        if size > 512 * CHUNK:
            warn(f"Fingerprinting {rel} ({human(size)})...")
        entries.append({"path": rel, "size": size, "sha256": sha256_file(root / rel)})
        total += size
    write_json(root / STATE / MANIFEST, manifest_for(state, root, entries, dirs))
    out(f"Saved: {len(entries)} files fingerprinted ({human(total)}).")
    print_summary(state, root)
    return 0


def add_to_zip(z, root, rel):
    p = root / rel
    st = p.stat()
    info = zipfile.ZipInfo(rel, date_time=zip_time(st.st_mtime))
    info.compress_type = zipfile.ZIP_STORED  # video is already compressed; storing is lossless and fast
    info.file_size = st.st_size  # lets zipfile switch to zip64 for files over 2 GB
    info.external_attr = 0o644 << 16
    h, n = hashlib.sha256(), 0
    try:
        with open(p, "rb") as src, z.open(info, "w") as dst:
            for chunk in iter(lambda: src.read(CHUNK), b""):
                h.update(chunk)
                dst.write(chunk)
                n += len(chunk)
    except RuntimeError:
        n = -1
    if n != st.st_size:
        raise HandoverError(f"{rel} changed while it was being packed (is a render still running?). "
                            "Wait for it to finish, then run zip again.")
    return {"path": rel, "size": n, "sha256": h.hexdigest()}


def handover_folder():
    folder = Path.home() / "Handover"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def default_zip_path(root, state, latest=False):
    name = safe_name(str(state.get("project") or root.name))
    if latest:  # one always-current zip per project, replaced each time
        return handover_folder() / f"{name}-latest.zip"
    return unique(handover_folder() / f"{name}-{time.strftime('%Y%m%d-%H%M')}.zip")


def cmd_zip(project, out_path=None, allow_secrets=False, latest=False):
    root = project_dir(project)
    state, files, dirs = prepare(root, allow_secrets)
    target = Path(out_path).expanduser().resolve() if out_path else default_zip_path(root, state, latest)
    if os.path.commonpath([str(target), str(root)]) == str(root):
        raise HandoverError("Write the zip outside the project folder, or it would end up inside itself.")
    total = sum((root / rel).stat().st_size for rel in files)
    target.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(target.parent).free < total + 64 * CHUNK:
        raise HandoverError(f"Not enough free space in {target.parent} for a {human(total)} zip.")
    part = target.with_name(target.name + ".part")
    entries = []
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for rel in dirs:
                info = zipfile.ZipInfo(rel + "/")
                info.external_attr = (0o40755 << 16) | 0x10  # folder, for Unix and Windows unzip tools
                z.writestr(info, b"")
            for rel in files:
                if (root / rel).stat().st_size > 512 * CHUNK:
                    warn(f"Packing {rel} ({human((root / rel).stat().st_size)})...")
                entries.append(add_to_zip(z, root, rel))
            manifest = manifest_for(state, root, entries, dirs)
            z.writestr(f"{STATE}/{MANIFEST}", json.dumps(manifest, indent=2, ensure_ascii=False))
        part.replace(target)
    except BaseException:
        if part.exists():
            part.unlink()
        raise
    write_json(root / STATE / MANIFEST, manifest)
    out(f"Zip ready: {target}")
    out(f"Size: {human(target.stat().st_size)}, {len(entries)} files, every file stored bit for bit.")
    if target.stat().st_size > DRIVE_FREE:
        out("Note: bigger than the 15 GB free Google Drive plan.")
    out("Anyone who gets this zip or its link can see everything in it, including footage.")
    print_summary(state, root)
    return 0


# ---------- opening a pack ----------

class _Form(HTMLParser):
    """Reads Drive's 'can't scan this file for viruses' page to find the real download."""

    def __init__(self):
        super().__init__()
        self.action, self.fields = None, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and self.action is None:
            self.action = a.get("action")
        elif tag == "input" and (a.get("type") or "").lower() == "hidden" and a.get("name"):
            self.fields[a["name"]] = a.get("value") or ""


def drive_file_id(url):
    u = urllib.parse.urlparse(url)
    host = u.netloc.lower().split(":")[0]
    if not (host == "drive.google.com" or host == "drive.usercontent.google.com" or host == "docs.google.com"):
        return None
    if "/folders/" in u.path:
        raise HandoverError("That is a Drive folder link. Share the zip file itself "
                            "(right-click the zip > Share > Copy link).")
    m = re.search(r"/d/([A-Za-z0-9_-]{10,})", u.path)
    if m:
        return m.group(1)
    ids = urllib.parse.parse_qs(u.query).get("id")
    if ids and re.fullmatch(r"[A-Za-z0-9_-]{10,}", ids[0]):
        return ids[0]
    raise HandoverError("Could not find the file id in that Drive link.")


def direct_url(url):
    fid = drive_file_id(url)
    if fid:
        return f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", True
    u = urllib.parse.urlparse(url)
    if u.netloc.lower().endswith("dropbox.com"):
        q = dict(urllib.parse.parse_qsl(u.query))
        q["dl"] = "1"
        return urllib.parse.urlunparse(u._replace(query=urllib.parse.urlencode(q))), False
    return url, False


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "handover/1"})
    try:
        return urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as e:
        raise HandoverError(f"The link answered with error {e.code}. Check it is shared as "
                            "'Anyone with the link', or download the zip yourself.")
    except urllib.error.URLError as e:
        raise HandoverError(f"Could not reach the link ({e.reason}). Check your internet connection.")


def download(url, folder):
    first, is_drive = direct_url(url)
    resp = fetch(first)
    if resp.headers.get_content_type() == "text/html":
        page = resp.read(2 * CHUNK).decode("utf-8", "replace")
        resp.close()
        form = _Form()
        form.feed(page)
        if not (is_drive and form.action and form.fields):
            raise HandoverError("The link opened a web page, not the file. In Drive, set sharing to "
                                "'Anyone with the link', or download the zip yourself and open that.")
        resp = fetch(urllib.parse.urljoin(first, form.action) + "?" + urllib.parse.urlencode(form.fields))
        if resp.headers.get_content_type() == "text/html":
            resp.close()
            raise HandoverError("Drive did not hand over the file. Download the zip yourself and open that.")
    folder.mkdir(parents=True, exist_ok=True)
    name = safe_name(Path(resp.headers.get_filename() or "handover-pack.zip").name, "handover-pack.zip")
    target = unique(folder / name)
    part = target.with_name(target.name + ".part")
    total = int(resp.headers.get("Content-Length") or 0)
    got, step = 0, max(total // 20, 256 * CHUNK)
    next_report = step
    with resp, open(part, "wb") as f:
        for chunk in iter(lambda: resp.read(CHUNK), b""):
            f.write(chunk)
            got += len(chunk)
            if got >= next_report:
                warn(f"Downloaded {human(got)}" + (f" of {human(total)}" if total else ""))
                next_report += step
    if total and got != total:
        part.unlink()
        raise HandoverError("The download stopped early. Try again.")
    part.replace(target)
    out(f"Downloaded: {target} ({human(got)})")
    return target


def safe_target(dest, name):
    """A pack can come from anyone: refuse paths that would land outside the destination."""
    bad = (not name or name.startswith(("/", "\\")) or "\\" in name or ":" in name or "\x00" in name)
    parts = name.split("/") if not bad else []
    if bad or any(p in ("", ".", "..") for p in parts):
        raise HandoverError(f"Unsafe file path in the pack, stopped: {name!r}", 3)
    target = dest.joinpath(*parts).resolve()
    if os.path.commonpath([str(target), str(dest)]) != str(dest):
        raise HandoverError(f"Unsafe file path in the pack, stopped: {name!r}", 3)
    return target


def extract(zip_path, to=None):
    try:
        z = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise HandoverError(f"{zip_path} is not a complete zip file. Download it again.", 3)
    with z:
        try:
            manifest = json.loads(z.read(f"{STATE}/{MANIFEST}"))
        except KeyError:
            raise HandoverError("This zip is not a handover pack (it has no .handover/manifest.json).")
        except (ValueError, zipfile.BadZipFile):
            raise HandoverError("The pack's fingerprint list is damaged. Get the zip again.", 3)
        name = safe_name(str(manifest.get("project") or Path(zip_path).stem))
        dest = Path(to).expanduser().resolve() if to else (Path.cwd() / name).resolve()
        if dest.exists() and any(dest.iterdir()):
            raise HandoverError(f"{dest} already has files in it. Choose an empty folder with --to.")
        folders = [safe_target(dest, i.filename.rstrip("/")) for i in z.infolist() if i.is_dir()]
        infos = [i for i in z.infolist() if not i.is_dir()]
        targets = [(i, safe_target(dest, i.filename)) for i in infos]  # check every path before writing any
        dest.mkdir(parents=True, exist_ok=True)
        need = sum(i.file_size for i in infos)
        if shutil.disk_usage(dest).free < need + 64 * CHUNK:
            raise HandoverError(f"Not enough free space in {dest}: the pack needs {human(need)}.")
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
        try:
            for info, target in targets:
                if info.file_size > 512 * CHUNK:
                    warn(f"Extracting {info.filename} ({human(info.file_size)})...")
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
                ts = time.mktime(info.date_time + (0, 0, -1))
                os.utime(target, (ts, ts))
        except zipfile.BadZipFile as e:
            raise HandoverError(f"The zip is damaged ({e}). Download it again.", 3)
    out(f"Opened into: {dest}")
    return dest


def cmd_open(source, to=None):
    src = str(source).strip().strip('"').strip("'")
    if re.match(r"(?i)https?://", src):
        zip_path = download(src, Path.home() / "Handover" / "downloads")
    else:
        p = Path(src).expanduser().resolve()
        if p.is_dir():
            return cmd_check(p, strict=True)
        if not p.is_file():
            raise HandoverError(f"Not found: {p}")
        zip_path = p
    return cmd_check(extract(zip_path, to), strict=True)


# ---------- checking ----------

def print_summary(state, root):
    steps = state["steps"]
    tools = {t["name"]: t for t in state.get("tools", [])}
    done = sum(1 for s in steps if s["status"] == "done")
    out()
    out(f"Project: {state.get('project') or root.name}")
    out(f"Folder:  {root}")
    out(f"Goal:    {state['goal']}")
    out(f"Progress: {done} of {len(steps)} steps done")
    for s in steps:
        if s["status"] != "done":
            needs = f"  [needs {', '.join(s['needs'])}]" if s.get("needs") else ""
            out(f"  {s['status'].upper():<7} {s['id']}: {s['title']}{needs}")
    paid = [(s, [n for n in s.get("needs", []) if tools.get(n, {}).get("paid")])
            for s in steps if s["status"] != "done"]
    paid = [(s, names) for s, names in paid if names]
    if paid:
        out("Paid or licensed steps still open:")
        for s, names in paid:
            out(f"  {s['id']} needs {', '.join(names)} (whoever continues needs their own access)")
    else:
        out("Paid or licensed steps still open: none")
    if tools:
        out("Tools:")
        for t in tools.values():
            if t.get("cmd"):
                found = "found" if shutil.which(str(t["cmd"])) else "MISSING, install it"
            else:
                found = "check by hand"
            extra = " (paid)" if t.get("paid") else ""
            how = f" - {t['how']}" if t.get("how") else ""
            out(f"  {t['name']}{extra}: {found}{how}")
    out(f"Read next: {root / STATE / NOTES}")


def cmd_check(project, strict=False):
    root = find_root(project)
    state = load_state(root)
    mpath = root / STATE / MANIFEST
    ok = True
    if mpath.is_file():
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            entries = manifest.get("files", [])
        except (ValueError, AttributeError):
            raise HandoverError(f"{mpath} is damaged.", 3)
        missing = [d + "/" for d in manifest.get("dirs", []) if not safe_target(root, str(d)).is_dir()]
        changed, total = [], 0
        for e in entries:
            p = safe_target(root, str(e.get("path", "")))
            if not p.is_file():
                missing.append(e["path"])
                continue
            if p.stat().st_size != e.get("size") or sha256_file(p) != e.get("sha256"):
                changed.append(e["path"])
            total += e.get("size", 0)
        if missing or changed:
            ok = False
            what = "do NOT match the pack (damaged or edited)" if strict else "changed since the last save"
            out(f"Fingerprints: {len(missing) + len(changed)} of {len(entries)} files {what}:")
            for rel in missing[:20]:
                out(f"  missing: {rel}")
            for rel in changed[:20]:
                out(f"  different: {rel}")
        else:
            out(f"Fingerprints: all {len(entries)} files match, bit for bit ({human(total)}).")
    else:
        out("Fingerprints: none saved yet.")
    print_summary(state, root)
    return 3 if strict and not ok else 0


# ---------- starting ----------

def add_rule(root):
    """Append the always-on rule to the files the agents read, without rewriting what is there."""
    agents, claude = root / "AGENTS.md", root / "CLAUDE.md"
    targets = [agents] if agents.exists() else []
    imports = claude.exists() and "@AGENTS.md" in claude.read_text(encoding="utf-8", errors="replace")
    if claude.exists() and not (agents.exists() and imports):
        targets.append(claude)
    if not targets:
        targets = [claude]  # Claude Code reads CLAUDE.md, and OpenCode falls back to it without AGENTS.md
    changed = []
    for f in targets:
        data = f.read_bytes() if f.exists() else b""
        if RULE_START.encode() in data:
            continue
        lead = b"" if not data else (b"\n" if data.endswith(b"\n") else b"\n\n")
        with open(f, "ab") as fh:
            fh.write(lead + RULE.encode("utf-8"))
        changed.append(f.name)
    return changed


def cmd_start(project):
    root = project_dir(project)
    d = root / STATE
    d.mkdir(exist_ok=True)
    made = []
    if not (d / STATE_JSON).exists():
        write_json(d / STATE_JSON, {"format": FORMAT, "project": root.name, "goal": "", "updated": now_iso(),
                                    "steps": [], "tools": [], "render": {"command": "", "checks": []}})
        made.append(f"{STATE}/{STATE_JSON}")
    if not (d / NOTES).exists():
        (d / NOTES).write_text(NOTES_TEMPLATE.format(name=root.name), encoding="utf-8")
        made.append(f"{STATE}/{NOTES}")
    rules = add_rule(root)
    out(f"Handover started in {root}")
    out(f"Created: {', '.join(made) or 'nothing new'}")
    out(f"Rule added to: {', '.join(rules) or 'already there'}")
    out("Next: fill in both files, then run save.")
    return 0


# ---------- Claude Code usage watcher ----------

def config_dir():
    return Path.home() / ".handover"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def cmd_statusline():
    raw = sys.stdin.buffer.read()
    try:
        data = json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        data = {}
    limits = data.get("rate_limits") if isinstance(data, dict) else None
    if isinstance(limits, dict) and limits:
        cache_path = config_dir() / "usage.json"
        cache = read_json(cache_path, {})
        cache["windows"] = {k: v for k, v in limits.items() if isinstance(v, dict)}
        cache["at"] = int(time.time())
        config_dir().mkdir(parents=True, exist_ok=True)
        write_json(cache_path, cache)
    prev = read_json(config_dir() / "config.json", {}).get("prev_statusline")
    if prev:  # the user's own status line keeps working; we only read the numbers
        try:
            r = subprocess.run(prev, shell=True, input=raw, capture_output=True, timeout=10)
            sys.stdout.buffer.write(r.stdout)
            return 0
        except (OSError, subprocess.SubprocessError):
            pass
    parts = [str((data.get("model") or {}).get("display_name") or "")] if isinstance(data, dict) else []
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        w = (limits or {}).get(key)
        if isinstance(w, dict) and isinstance(w.get("used_percentage"), (int, float)):
            parts.append(f"{label} {w['used_percentage']:.0f}%")
    out(" | ".join(p for p in parts if p) or "handover")
    return 0


def hook_message(pct, label, reset, cwd):
    when = time.strftime("%H:%M", time.localtime(reset))
    has_pack = any((p / STATE / STATE_JSON).is_file() for p in [cwd, *list(cwd.parents)[:5]])
    head = f"[handover] Claude usage is at {pct:.0f}% of the {label} limit (resets {when})."
    if has_pack:
        return (head + " Before it runs out, follow the handover skill's WARNING steps now: finish only "
                "the current small step, do any ready step that needs a paid or licensed tool, then save the "
                "handover and show the user what is done and what is next. Be brief.")
    return (head + " If this session is editing work the user may want to continue elsewhere, tell them "
            "now and offer /handover. Be brief.")


def cmd_hook():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    cache_path = config_dir() / "usage.json"
    cache = read_json(cache_path, {})
    threshold = float(os.environ.get("HANDOVER_THRESHOLD")
                      or read_json(config_dir() / "config.json", {}).get("threshold") or 85)
    worst, now = None, time.time()
    for key, label in (("five_hour", "5-hour"), ("seven_day", "weekly")):
        w = (cache.get("windows") or {}).get(key) or {}
        pct, reset = w.get("used_percentage"), w.get("resets_at")
        if not isinstance(pct, (int, float)) or not isinstance(reset, (int, float)) or reset <= now:
            continue
        if pct >= threshold and (worst is None or pct > worst[0]):
            worst = (float(pct), label, int(reset), key)
    if not worst:
        return 0
    pct, label, reset, key = worst
    tag = f"{key}:{reset}"
    if tag in cache.get("warned", []):
        return 0  # one warning per limit window
    cache["warned"] = (cache.get("warned", []) + [tag])[-20:]
    write_json(cache_path, cache)
    cwd = Path(data.get("cwd") or os.getcwd())
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": hook_message(pct, label, reset, cwd)}}))
    return 0


def find_project(cwd):
    return next((p for p in [cwd, *list(cwd.parents)[:5]] if (p / STATE / STATE_JSON).is_file()), None)


def cmd_limit():
    """StopFailure hook: the turn died because tokens or credits ran out. Zip the job with no AI at all."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    reason = data.get("error")
    if reason not in ("rate_limit", "billing_error"):
        return 0
    root = find_project(Path(data.get("cwd") or os.getcwd()).resolve())
    if root is None:
        return 0
    target = default_zip_path(root, read_json(root / STATE / STATE_JSON, {}), latest=True)
    notes = [root / STATE / STATE_JSON, root / STATE / NOTES]
    newest = max((p.stat().st_mtime for p in notes if p.exists()), default=0)
    log = handover_folder() / "handover-log.txt"
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(log, "a", encoding="utf-8") as fh:
        if target.exists() and target.stat().st_mtime >= newest:
            fh.write(f"{stamp} {reason} in {root}: {target.name} is already up to date.\n")
            return 0
        fh.write(f"{stamp} {reason} in {root}: tokens ran out, making {target}\n")
        fh.flush()
        # Run the zip on its own so the hook returns at once; big footage can take minutes.
        flags = {"creationflags": 0x00000008 | 0x00000200} if os.name == "nt" else {"start_new_session": True}
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "zip", str(root), "--latest"],
                         stdin=subprocess.DEVNULL, stdout=fh, stderr=fh, close_fds=True, **flags)
    return 0


# ---------- command line ----------

def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    ap = argparse.ArgumentParser(prog="handover", description="Hand over an unfinished editing job.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("start", "create the handover files"), ("save", "fingerprint the job"),
                       ("check", "verify and show where the job stands")):
        p = sub.add_parser(name, help=text)
        p.add_argument("project", nargs="?", default=".")
        if name == "save":
            p.add_argument("--allow-secrets", action="store_true")
    p = sub.add_parser("zip", help="save and make a lossless zip")
    p.add_argument("project", nargs="?", default=".")
    p.add_argument("-o", "--out")
    p.add_argument("--latest", action="store_true", help="write <project>-latest.zip, replacing the last one")
    p.add_argument("--allow-secrets", action="store_true")
    p = sub.add_parser("open", help="open a pack from a link, zip or folder")
    p.add_argument("source")
    p.add_argument("--to")
    for name in ("statusline", "hook", "limit"):
        sub.add_parser(name)
    a = ap.parse_args(argv)
    if a.cmd in ("statusline", "hook", "limit"):
        try:  # the watchers must never break Claude Code
            return {"statusline": cmd_statusline, "hook": cmd_hook, "limit": cmd_limit}[a.cmd]()
        except Exception:
            return 0
    try:
        if a.cmd == "start":
            return cmd_start(a.project)
        if a.cmd == "save":
            return cmd_save(a.project, a.allow_secrets)
        if a.cmd == "zip":
            return cmd_zip(a.project, a.out, a.allow_secrets, a.latest)
        if a.cmd == "open":
            return cmd_open(a.source, a.to)
        return cmd_check(a.project)
    except HandoverError as e:
        warn(f"handover: {e}")
        return e.code
    except OSError as e:  # e.g. a file locked by an editing app, a full disk, no permission
        try:
            warn(f"handover: {e}. If another app has the file open, close it and try again.")
        except OSError:
            pass
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
