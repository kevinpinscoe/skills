#!/usr/bin/env python3
"""Collect what a Claude Code session showed the human, for the /gather skill (AI-209, AI-229).

    python3 -I collect.py list    --session ID
    python3 -I collect.py bundle  --session ID --key KEY [--evidence]
    python3 -I collect.py archive --stage DIR [--add FILE]...

The source is the session log written by the presented-paths Stop hook
(~/ai/hooks/presented-paths): ~/.local/state/ai-presented-paths/<session-id>.jsonl, one JSON
record per line with "kind" ("file", "dir" or "pr") and "value".

list prints one JSON object:
  files     files to bundle, in the order they were first shown
  evidence  files under ~/evidence/ that were shown, or that sit inside a shown evidence
            directory; bundled only with --evidence
  dropped   [{"path", "reason"}] files left out: a Claude Code session transcript or tool result
            (decided on the path, never opened), no longer present, not text, or earlier output
            of this skill, prgather or prdiff
  prs       pull request URLs, in the order shown (their state is checked by the skill)
  log       the log path; "log_found" says whether it exists

bundle creates the run's staging directory, ~/tmp/gather-<KEY>-<YYYY-MM-DD-HH-MM>/ (mode 0700;
"-2" and so on is added when that name is taken), and puts two files in it:
  <KEY>-session-bundle.md  gather --non-interactive over the files (and evidence with --evidence)
  <KEY>-issue.md           a fresh yt-export of the issue
It prints the same JSON with "stage", "bundled", "outputs" (the files made) and "problems" (what
could not be made, and why). One failing does not stop the other, so read "problems".

The skill then writes each pull request's full Git diff into the staging directory as
<owner>-<repo>-pr<n>-full.diff, and archive finishes the run. Each --add FILE (a prgather or
prdiff output directly in ~/tmp) is moved in first. A *-full.diff that is not a Git diff is left
out: `tea api` exits 0 with a JSON error body. The rest is written to <stage>.tar.gz (mode 0600,
one top-level directory), read back and compared, and only then is the staging directory removed.
If anything fails the staging directory is kept. It prints "archive", "members" and "problems".

Exit 0 on success; 1 when the run failed (message on stderr); 2 for a usage error.

"Text" follows gather's own rule, so gather never refuses a file this passes: empty, or valid
UTF-8 throughout with no control character other than TAB, LF, CR and form feed.

Standard library only. No network of its own; yt-export reads YouTrack.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import shutil
import sys
import tarfile
import tempfile
import time
from pathlib import Path

MAX_EVIDENCE_FILES = 500
CONTROL_OK = {0x09, 0x0A, 0x0C, 0x0D}


def home():
    return os.environ.get("HOME") or os.path.expanduser("~")


def log_path(session):
    return Path(home(), ".local", "state", "ai-presented-paths", f"{session}.jsonl")


def read_log(path):
    recs = []
    if not path.exists():
        return recs
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rec = json.loads(raw)
            if rec.get("kind") in ("file", "dir", "pr") and isinstance(rec.get("value"), str):
                recs.append(rec)
        except ValueError:
            continue
    return recs


def is_text(path):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return not any(ord(c) < 0x20 and ord(c) not in CONTROL_OK or ord(c) == 0x7F for c in text)


def under(path, root):
    root = root.rstrip("/")
    return path == root or path.startswith(root + "/")


def tmp_dir():
    return os.path.join(home(), "tmp")


def earlier_bundle(path):
    """Earlier output: ~/tmp/gather-*, or anything inside a kept or unpacked ~/tmp/gather-*/."""
    tmp = tmp_dir()
    return under(path, tmp) and os.path.relpath(path, tmp).startswith("gather-")


def claude_private(path):
    """Whether path is a Claude Code transcript or tool result, which agents may not read.

    Those are *.jsonl and everything in a tool-results directory under ~/.claude/projects. Both
    the path as shown and the file it resolves to are checked; the file is never opened.
    """
    root = os.path.join(home(), ".claude", "projects")
    for p, r in ((os.path.normpath(path), root), (os.path.realpath(path), os.path.realpath(root))):
        if under(p, r) and (p.endswith(".jsonl") or "tool-results" in p[len(r):].split("/")):
            return True
    return False


def collect(session):
    ev_root = os.path.join(home(), "evidence")
    lp = log_path(session)
    recs = read_log(lp)
    files, evidence, dropped, prs, seen = [], [], [], [], set()

    def consider(path, is_evidence):
        if path in seen:
            return
        seen.add(path)
        if claude_private(path):  # before anything that opens the file
            dropped.append({"path": path, "reason": "Claude Code session transcript or tool result"})
        elif not os.path.isfile(path):
            dropped.append({"path": path, "reason": "no longer present"})
        elif earlier_bundle(path):
            dropped.append({"path": path, "reason": "an earlier gather bundle"})
        elif not is_text(path):
            dropped.append({"path": path, "reason": "not text"})
        else:
            (evidence if is_evidence else files).append(path)

    for rec in recs:
        kind, value = rec["kind"], rec["value"]
        if kind == "pr":
            if value not in prs:
                prs.append(value)
        elif kind == "file":
            consider(value, under(value, ev_root))
        elif kind == "dir" and under(value, ev_root) and os.path.isdir(value):
            found = 0
            for dirpath, dirnames, filenames in os.walk(value):
                dirnames.sort()
                for name in sorted(filenames):
                    if found >= MAX_EVIDENCE_FILES:
                        break
                    found += 1
                    consider(os.path.join(dirpath, name), True)
    return {"session": session, "log": str(lp), "log_found": lp.exists(), "files": files,
            "evidence": evidence, "dropped": dropped, "prs": prs}


def make_stage(key, now=None):
    """Create and return this run's staging directory; its name is the archive's too."""
    stamp = time.strftime("%Y-%m-%d-%H-%M", time.localtime(now))
    base = os.path.join(tmp_dir(), f"gather-{key}-{stamp}")
    os.makedirs(tmp_dir(), mode=0o700, exist_ok=True)
    stage, n = base, 1
    while True:
        if not os.path.lexists(stage + ".tar.gz"):
            try:
                os.mkdir(stage, 0o700)
                return stage
            except FileExistsError:
                pass
        n += 1
        stage = f"{base}-{n}"


def run_tool(cmd):
    """(stdout, "") on success, or (None, why it failed)."""
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except OSError as exc:
        return None, f"{cmd[0]}: {exc}"
    if proc.returncode != 0:
        return None, (proc.stderr.strip() or f"{cmd[0]} exited {proc.returncode} with no message")
    return proc.stdout, ""


def session_bundle(stage, key, chosen):
    if not chosen:
        return None, "nothing to bundle: no presented file qualified"
    # gather writes only into ~/tmp, so it writes under the run's own unique name and is moved.
    name = os.path.basename(stage) + "-session.md"
    cmd = ["gather", "--non-interactive", "--dir", "/", "--output", name,
           "--title", f"{key} session bundle"]
    for f in chosen:
        cmd += ["--file", f]
    out, why = run_tool(cmd)
    if out is None:
        return None, why
    dest = os.path.join(stage, f"{key}-session-bundle.md")
    try:
        os.rename(os.path.join(tmp_dir(), name), dest)
    except OSError as exc:
        return None, f"gather's output could not be collected: {exc}"
    return dest, ""


def issue_export(stage, key):
    dest = os.path.join(stage, f"{key}-issue.md")
    out, why = run_tool(["yt-export", key, "-o", dest])
    if out is not None:
        try:
            if key.upper() in Path(dest).read_text(encoding="utf-8").upper():
                return dest, ""
            why = f"yt-export's output does not name {key}"
        except (OSError, UnicodeDecodeError) as exc:
            why = f"yt-export's output cannot be read: {exc}"
    if os.path.lexists(dest):
        os.unlink(dest)
    return None, why


def bundle(result, key, with_evidence):
    chosen = result["files"] + (result["evidence"] if with_evidence else [])
    stage = make_stage(key)
    result.update(stage=stage, bundled=[], outputs=[], problems=[])
    for what, (path, why) in (("session bundle", session_bundle(stage, key, chosen)),
                              ("issue export", issue_export(stage, key))):
        if path:
            result["outputs"].append(path)
        else:
            result["problems"].append({"what": what, "reason": why})
        if what == "session bundle" and path:
            result["bundled"] = chosen
    return 0


def digest(fh):
    return hashlib.sha256(fh.read()).hexdigest()


def verify(archive, top, stage, names):
    """Raise ValueError unless the archive holds exactly these files, byte for byte."""
    want = {top: None}
    for n in names:
        with open(os.path.join(stage, n), "rb") as fh:
            want[f"{top}/{n}"] = digest(fh)
    got = {}
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar:
            if m.name in got or not (m.isfile() or (m.isdir() and m.name == top)):
                raise ValueError(f"unexpected member {m.name}")
            got[m.name] = digest(tar.extractfile(m)) if m.isfile() else None
    if got != want:
        raise ValueError("its contents do not match the collected files")


def archive(stage, adds):
    """Finish a run: move the added files in, write and check <stage>.tar.gz, remove the stage."""
    stage = os.path.normpath(stage)
    top, tmp = os.path.basename(stage), tmp_dir()
    if (os.path.dirname(stage) != tmp or not top.startswith("gather-")
            or os.path.islink(stage) or not os.path.isdir(stage)):
        print(f"collect: --stage must be a staging directory made by bundle, not {stage}", file=sys.stderr)
        return 2, None
    problems = []
    for path in adds:
        path = os.path.normpath(path)
        name = os.path.basename(path)
        dest = os.path.join(stage, name)
        if os.path.dirname(path) != tmp or not name.startswith("gather-"):
            why = "not a prgather or prdiff output in ~/tmp"
        elif os.path.islink(path) or not os.path.isfile(path):
            why = "not a regular file"
        elif os.path.lexists(dest):
            why = "a file of that name is already collected"
        else:
            os.rename(path, dest)
            continue
        problems.append({"what": path, "reason": why})

    names = []
    for name in sorted(os.listdir(stage)):
        path = os.path.join(stage, name)
        if os.path.islink(path) or not os.path.isfile(path):
            print(f"collect: {path} is not a regular file; everything is kept in {stage}", file=sys.stderr)
            return 1, None
        if name.endswith("-full.diff"):
            with open(path, "rb") as fh:
                head = fh.read(300)
            if not head.startswith(b"diff --git "):
                got = " ".join(head.decode("utf-8", "replace").split()) or "an empty file"
                problems.append({"what": name, "reason": f"not a Git diff: {got}"})
                os.unlink(path)
                continue
        names.append(name)
    if not names:
        os.rmdir(stage)
        print("collect: nothing to archive", file=sys.stderr)
        return 1, {"archive": None, "members": [], "problems": problems}

    dest = stage + ".tar.gz"
    fd, part = tempfile.mkstemp(prefix=".gather-", suffix=".tar.gz", dir=tmp)  # mode 0600
    try:
        with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz") as tar:
            tar.add(stage, arcname=top, recursive=False)
            for name in names:
                tar.add(os.path.join(stage, name), arcname=f"{top}/{name}", recursive=False)
        verify(part, top, stage, names)
        os.link(part, dest)  # unlike a rename, never replaces an existing archive
    except (OSError, ValueError, tarfile.TarError) as exc:
        print(f"collect: the archive could not be made: {exc}; everything is kept in {stage}", file=sys.stderr)
        return 1, None
    finally:
        os.unlink(part)
    shutil.rmtree(stage)
    return 0, {"archive": dest, "members": names, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect a session's presented files for /gather.")
    ap.add_argument("action", choices=("list", "bundle", "archive"))
    ap.add_argument("--session")
    ap.add_argument("--key")
    ap.add_argument("--evidence", action="store_true")
    ap.add_argument("--stage")
    ap.add_argument("--add", action="append", default=[], metavar="FILE")
    args = ap.parse_args(argv)
    if args.action == "archive":
        if not args.stage:
            print("collect: archive needs --stage, the directory bundle printed", file=sys.stderr)
            return 2
        rc, result = archive(args.stage, args.add)
        if result is not None:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        return rc
    if not re.fullmatch(r"[0-9A-Za-z-]{1,64}", args.session or ""):
        print("collect: --session must be the session id", file=sys.stderr)
        return 2
    if args.action == "bundle" and not (args.key and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,40}", args.key)):
        print("collect: bundle needs --key, an issue key such as AI-209", file=sys.stderr)
        return 2
    result = collect(args.session)
    rc = 0
    if args.action == "bundle":
        rc = bundle(result, args.key, args.evidence)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
