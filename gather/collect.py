#!/usr/bin/env python3
"""Collect what a Claude Code session showed the human, for the /gather skill (AI-209).

    python3 -I collect.py list   --session ID [--evidence]
    python3 -I collect.py bundle --session ID --key KEY [--evidence]

The source is the session log written by the presented-paths Stop hook
(~/ai/hooks/presented-paths): ~/.local/state/ai-presented-paths/<session-id>.jsonl, one JSON
record per line with "kind" ("file", "dir" or "pr") and "value".

list prints one JSON object:
  files     files to bundle, in the order they were first shown
  evidence  files under ~/evidence/ that were shown, or that sit inside a shown evidence
            directory; bundled only with --evidence
  dropped   [{"path", "reason"}] files left out: no longer present, not text, or an earlier
            gather bundle
  prs       pull request URLs, in the order shown (their state is checked by the skill)
  log       the log path; "log_found" says whether it exists

bundle runs `gather --non-interactive` on the files (plus the evidence with --evidence) and
writes ~/tmp/gather-<KEY>-session-<YYYY-MM-DD-HH-MM>.md, replacing a bundle of the same name
from the same minute. It prints the same JSON with "output" (the path written) added. Exit 0 on
success; 1 when there is nothing to bundle or gather fails (gather's own message on stderr);
2 for a usage error.

"Text" follows gather's own rule, so gather never refuses a file this passes: empty, or valid
UTF-8 throughout with no control character other than TAB, LF, CR and form feed.

Standard library only. No network.
"""

import argparse
import json
import os
import re
import subprocess
import sys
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


def earlier_bundle(path):
    tmp = os.path.join(home(), "tmp")
    name = os.path.basename(path)
    return os.path.dirname(path) == tmp and name.startswith("gather-")


def collect(session):
    ev_root = os.path.join(home(), "evidence")
    lp = log_path(session)
    recs = read_log(lp)
    files, evidence, dropped, prs, seen = [], [], [], [], set()

    def consider(path, is_evidence):
        if path in seen:
            return
        seen.add(path)
        if not os.path.isfile(path):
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


def output_name(key, now=None):
    stamp = time.strftime("%Y-%m-%d-%H-%M", time.localtime(now))
    return f"gather-{key}-session-{stamp}.md"


def bundle(result, key, with_evidence):
    chosen = result["files"] + (result["evidence"] if with_evidence else [])
    if not chosen:
        print("collect: nothing to bundle", file=sys.stderr)
        return 1
    name = output_name(key)
    cmd = ["gather", "--non-interactive", "--dir", "/", "--output", name,
           "--title", f"{key} session bundle", "--overwrite"]
    for f in chosen:
        cmd += ["--file", f]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
    if proc.returncode != 0:
        return 1
    result["output"] = proc.stdout.strip()
    result["bundled"] = chosen
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Collect a session's presented files for /gather.")
    ap.add_argument("action", choices=("list", "bundle"))
    ap.add_argument("--session", required=True)
    ap.add_argument("--key")
    ap.add_argument("--evidence", action="store_true")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"[0-9A-Za-z-]{1,64}", args.session):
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
