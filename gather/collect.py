#!/usr/bin/env python3
"""Collect what a Claude Code session showed the human, for the /gather skill (AI-209, AI-229).

    python3 -I collect.py list --session ID
    python3 -I collect.py prs  --session ID --key KEY [discovery options]
    python3 -I collect.py run  --session ID --key KEY [discovery options] [--evidence]
                               [--prgather URL]... [--prdiff URL]...

list prints the presented files as JSON, from the log the presented-paths Stop hook writes
(~/ai/hooks/presented-paths): ~/.local/state/ai-presented-paths/<session-id>.jsonl.
  files     files to bundle, in the order they were first shown
  evidence  files under ~/evidence/, shown or inside a shown evidence directory
  dropped   [{"path", "reason"}] files left out
  prs       pull request URLs the replies named; log_found says whether the log exists
The rules that leave a file out look at the path as shown and at what it resolves to. A Claude
Code transcript or tool result is recognised from its path and never opened.

prs finds the pull requests and reads each one's state from its forge. Discovery options:
  --created URL            this session created it (the agent saw it being created)
  --mentioned URL=REASON   this session only referred to it
  --issue KEY              another issue this session worked; --key is always included
  --repo HOST/OWNER/REPO   a repository this session pushed a branch to
  --context-complete       the agent still has its whole conversation, and the options above are
                           everything it knows; or
  --context-incomplete WHY it does not
Neither forge records which session created a pull request, so creation is what the agent states.
The hook log, the issue's own export, each repository's newest pull requests and a Gitea-wide
search are checked against that. One found there that the agent did not place has provenance
"unknown": it is kept, never dropped, and reported. A pull request is required ("eligible") unless
the forge says it is merged or the agent says it was only mentioned.

run does everything and writes ~/tmp/gather-<KEY>-<YYYY-MM-DD-HH-MM>.tar.gz (mode 0600; "-2" and
so on is added when the name is taken), with one top-level directory holding:
  MANIFEST.md                                    what is here, what is not, and the status
  <KEY>-issue.md                                 a fresh yt-export
  <KEY>-session-bundle.md                        gather over the files (evidence with --evidence)
  <host>+<owner>+<repo>+pr<n>-full.diff          the forge's full diff of each eligible PR
  <host>+<owner>+<repo>+pr<n>-prgather.md, ...-prdiff.diff    those asked for, open PRs only
Everything is collected in a staging directory of the same name, which is removed only after the
archive has been read back and compared. It prints JSON with "status":
  COMPLETE    exit 0  every required artifact is present and verified, and nothing is uncertain
  INCOMPLETE  exit 3  an archive was made, but something is missing or could not be established
  FAILED      exit 1  no verified archive; "kept" names the directory with the collected files
Exit 2 is a usage error.

Standard library only. The forges are read through the installed prr (its API routes and
credentials), `gh pr diff`, and the Gitea command prr itself uses.
"""

import argparse
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

MAX_EVIDENCE_FILES = 500
CONTROL_OK = {0x09, 0x0A, 0x0C, 0x0D}
KEY_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*-[0-9]+")
NAME = r"[A-Za-z0-9._-]+"  # an owner or repository; "+" joins them in file names, so never in one
REPO_RE = re.compile(rf"(?:https://)?([A-Za-z0-9.-]+(?::\d+)?)/({NAME})/({NAME})/?")
PR_RE = re.compile(rf"https://([A-Za-z0-9.-]+(?::\d+)?)/({NAME})/({NAME})/pulls?/(\d+)(?:[/?#]\S*)?")
PR_IN_TEXT = re.compile(rf"https://[A-Za-z0-9.-]+(?::\d+)?/{NAME}/{NAME}/pulls?/\d+")
GITHUB = "github.com"
COMPLETE, INCOMPLETE, FAILED = "COMPLETE", "INCOMPLETE", "FAILED"
EXIT = {COMPLETE: 0, INCOMPLETE: 3, FAILED: 1}


def home():
    return os.environ.get("HOME") or os.path.expanduser("~")


def tmp_dir():
    return os.path.join(home(), "tmp")


def tilde(path):
    return "~" + path[len(home()):] if under(path, home()) else path


# --- presented files -----------------------------------------------------------------------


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
        except (ValueError, AttributeError):
            continue
    return recs


def is_text(path):
    """gather's own rule: empty, or UTF-8 with no control character but TAB, LF, CR and FF."""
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


def inside(path, root):
    """path relative to root, for the path as shown and for what it resolves to, where inside."""
    pairs = ((os.path.normpath(path), os.path.normpath(root)),
             (os.path.realpath(path), os.path.realpath(root)))
    return [os.path.relpath(p, r) for p, r in pairs if under(p, r)]


def is_evidence(path):
    return bool(inside(path, os.path.join(home(), "evidence")))


def earlier_bundle(path):
    """Earlier output: ~/tmp/gather-*, or anything inside a kept or unpacked ~/tmp/gather-*/."""
    return any(rel.startswith("gather-") for rel in inside(path, tmp_dir()))


def claude_private(path):
    """A Claude Code transcript or tool result, which agents may not read."""
    return any(rel.endswith(".jsonl") or "tool-results" in rel.split("/")
               for rel in inside(path, os.path.join(home(), ".claude", "projects")))


def collect(session):
    lp = log_path(session)
    files, evidence, dropped, prs, seen, real = [], [], [], [], set(), {}

    def consider(path, from_evidence=False):
        if path in seen:
            return
        seen.add(path)
        target = os.path.realpath(path)
        if claude_private(path):  # before anything that opens the file
            why = "Claude Code session transcript or tool result"
        elif not os.path.isfile(path):
            why = "no longer present"
        elif earlier_bundle(path):
            why = "an earlier gather bundle"
        elif target in real:
            why = f"the same file as {real[target]}"
        elif not is_text(path):
            why = "not text"
        else:
            real[target] = path
            (evidence if from_evidence or is_evidence(path) else files).append(path)
            return
        dropped.append({"path": path, "reason": why})

    for rec in read_log(lp):
        kind, value = rec["kind"], rec["value"]
        if kind == "pr":
            if value not in prs:
                prs.append(value)
        elif kind == "file":
            consider(value)
        elif kind == "dir" and is_evidence(value) and os.path.isdir(value):
            found = 0
            for dirpath, dirnames, filenames in os.walk(value):
                dirnames.sort()
                for name in sorted(filenames):
                    if found < MAX_EVIDENCE_FILES:
                        consider(os.path.join(dirpath, name), True)
                    found += 1
            if found > MAX_EVIDENCE_FILES:
                dropped.append({"path": value, "reason": f"{found - MAX_EVIDENCE_FILES} of its files, "
                                f"over the limit of {MAX_EVIDENCE_FILES}"})
    return {"session": session, "log": str(lp), "log_found": lp.exists(), "files": files,
            "evidence": evidence, "dropped": dropped, "prs": prs}


# --- running tools ---------------------------------------------------------------------------


def run_tool(cmd):
    """(stdout, stderr, "") on success, or (None, None, why it failed)."""
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except OSError as exc:
        return None, None, f"{cmd[0]}: {exc}"
    if proc.returncode != 0:
        return None, None, proc.stderr.strip() or f"{cmd[0]} exited {proc.returncode} with no message"
    return proc.stdout, proc.stderr, ""


# --- pull requests: the forges ---------------------------------------------------------------


class ForgeError(Exception):
    """Why something could not be read from a forge."""


def load_prr():
    """The installed prr as a module: it has the API routes and credentials for both forges."""
    path = shutil.which("prr")
    if not path:
        raise ForgeError("prr is not on PATH")
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("gather_prr", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("gather_prr", loader))
    sys.modules["gather_prr"] = module
    loader.exec_module(module)
    return module


class Forge:
    def __init__(self):
        self._prr = None

    @property
    def prr(self):
        if self._prr is None:
            try:
                self._prr = load_prr()
            except ForgeError:
                raise
            except Exception as exc:
                raise ForgeError(f"prr could not be loaded: {exc}") from None
        return self._prr

    def get(self, host, owner, repo, endpoint, mode="anonymous-first"):
        prr = self.prr
        try:
            return prr.make_api(prr.PullRef(host, owner, repo, 0), mode, no_input=True).get(endpoint)
        except Exception as exc:  # prr's own error, a network error or a timeout: all "not read"
            raise ForgeError(str(exc) or type(exc).__name__) from None

    def pull(self, pr):
        """The state of one pull request, only when the forge's answer is usable."""
        d = self.get(pr["host"], pr["owner"], pr["repo"],
                     f"/repos/{pr['owner']}/{pr['repo']}/pulls/{pr['number']}")
        if (not isinstance(d, dict) or d.get("number") != pr["number"]
                or d.get("state") not in ("open", "closed") or not isinstance(d.get("merged"), bool)):
            raise ForgeError("the forge's answer does not give its state and merge status")
        if d["merged"] and d["state"] == "open":
            raise ForgeError("the forge says it is both open and merged")
        return d

    def recent(self, host, owner, repo):
        """The repository's newest pull requests: up to 100 on GitHub, 50 on Gitea."""
        query = ("state=all&sort=created&direction=desc&per_page=100" if host == GITHUB
                 else "state=all&limit=50")
        return self.listing(self.get(host, owner, repo, f"/repos/{owner}/{repo}/pulls?{query}"))

    def search_gitea(self, key):
        """Pull requests anywhere on Gitea whose text has the key; private ones need the login."""
        return self.listing(self.get(self.prr.GITEA_HOST, "", "", "/repos/issues/search?type=pulls&state=all"
                                     f"&limit=50&q={key}", mode="auth"))

    @staticmethod
    def listing(found):
        if not isinstance(found, list) or not all(isinstance(i, dict) for i in found):
            raise ForgeError("the forge's answer is not a list of pull requests")
        return found

    def diff(self, pr):
        """The full diff against the merge base, as bytes, as the forge makes it."""
        env = None
        if pr["host"] == GITHUB:
            cmd, label = ["gh", "pr", "diff", pr["url"], "--color", "never"], "gh pr diff"
        else:
            prr = self.prr
            try:
                prr.check_supported(prr.PullRef(pr["host"], pr["owner"], pr["repo"], pr["number"]))
                env, identity, _ = prr.gitea_approle_env(os.environ)
                cmd, label = prr.parzival_command(
                    f"/repos/{pr['owner']}/{pr['repo']}/pulls/{pr['number']}.diff", identity)
            except Exception as exc:
                raise ForgeError(str(exc) or type(exc).__name__) from None
        try:
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, env=env,
                                  cwd=tempfile.gettempdir(), timeout=180)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ForgeError(f"{label}: {type(exc).__name__}") from None
        if proc.returncode != 0:  # its text is not shown: it comes from a process with a credential
            raise ForgeError(f"{label} exited {proc.returncode}")
        return proc.stdout


# --- pull requests: discovery ------------------------------------------------------------------


def parse_pr(url):
    m = PR_RE.fullmatch(url.strip())
    if not m or {m[2], m[3]} & {".", ".."}:
        return None
    host, owner, repo, number = m[1].lower(), m[2], m[3], int(m[4])
    word = "pull" if host == GITHUB else "pulls"
    return {"url": f"https://{host}/{owner}/{repo}/{word}/{number}", "host": host, "owner": owner,
            "repo": repo, "number": number}


def ident(pr):
    return pr["host"], pr["owner"].lower(), pr["repo"].lower(), pr["number"]


def names_key(text, keys):
    """The first of keys that text names as a whole: AI-22 is not in AI-229."""
    for key in keys:
        if re.search(rf"(?<![A-Za-z0-9-]){re.escape(key)}(?![A-Za-z0-9])", text or "", re.I):
            return key
    return None


def discover(result, keys, repos, created, mentioned, context, issue_text, forge):
    """(pull requests, uncertainties, what was checked).

    created is a list of URLs, mentioned a {url: reason}, context None when the agent has its whole
    conversation or else why not, and issue_text the issue's export or None.
    """
    found, unsure, checked = {}, [], []
    marks = {ident(parse_pr(u)): ("created", "") for u in created}
    marks.update({ident(parse_pr(u)): ("mentioned", why) for u, why in mentioned.items()})

    def add(url, source):
        pr = parse_pr(url)
        if pr is None:
            unsure.append(f"{source} has a pull request URL that cannot be read: {url}")
            return
        pr = found.setdefault(ident(pr), pr)
        pr.setdefault("sources", [])
        if source not in pr["sources"]:
            pr["sources"].append(source)

    for url in created:
        add(url, "created in this conversation")
    for url in mentioned:
        add(url, "mentioned in this conversation")
    for url in result["prs"]:
        add(url, "presented-paths log")
    if result["log_found"]:
        checked.append("the presented-paths log")
    else:
        unsure.append("the presented-paths log does not exist for this session, so files and pull "
                      "requests its replies named are not known from it")
    if context is not None:
        unsure.append(f"the agent's account of what it created may not be complete: {context}")
    if issue_text is None:
        unsure.append(f"the {keys[0]} export could not be read for pull requests recorded on the issue")
    else:
        checked.append(f"the {keys[0]} export")
        for url in PR_IN_TEXT.findall(issue_text):
            add(url, f"{keys[0]} export")

    try:
        for key in keys:
            for item in forge.search_gitea(key):
                if names_key(item.get("title"), [key]) and isinstance(item.get("html_url"), str):
                    add(item["html_url"], f"Gitea search for {key}")
        checked.append(f"Gitea, searched for {', '.join(keys)}")
    except ForgeError as exc:
        unsure.append(f"Gitea could not be searched for {', '.join(keys)}: {exc}")

    where = {(h.lower(), o.lower(), r.lower()): (h.lower(), o, r) for h, o, r in repos}
    for i, pr in found.items():
        if marks.get(i, ("",))[0] != "mentioned":
            where.setdefault(i[:3], (pr["host"], pr["owner"], pr["repo"]))
    for host, owner, repo in where.values():
        name = f"{host}/{owner}/{repo}"
        try:
            for item in forge.recent(host, owner, repo):
                head = item.get("head") if isinstance(item.get("head"), dict) else {}
                key = names_key(" ".join(str(x or "") for x in (item.get("title"), head.get("ref"),
                                                                 head.get("label"))), keys)
                if key and isinstance(item.get("html_url"), str):
                    add(item["html_url"], f"{name}, names {key}")
            checked.append(f"the newest pull requests of {name}")
        except ForgeError as exc:
            unsure.append(f"the pull requests of {name} could not be listed: {exc}")

    for i, pr in found.items():
        pr["provenance"], reason = marks.get(i, ("unknown", ""))
        try:
            d = forge.pull(pr)
            pr.update(state=d["state"], merged=d["merged"], draft=d.get("draft") is True,
                      merged_at=d.get("merged_at"), created_at=d.get("created_at"),
                      changed_files=d.get("changed_files"))
            shown = "merged" if d["merged"] else (
                "closed, not merged" if d["state"] == "closed" else "draft" if pr["draft"] else "open")
        except ForgeError as exc:
            pr.update(state=None, merged=None)
            shown = f"unknown ({exc})"
        pr["status"] = shown
        pr["eligible"] = pr["provenance"] != "mentioned" and pr["merged"] is not True
        if pr["merged"] is True:
            pr["excluded"] = f"merged {pr['merged_at'] or ''}".strip()
        elif pr["provenance"] == "mentioned":
            pr["excluded"] = f"only mentioned by this session: {reason}"
        if pr["eligible"] and pr["provenance"] == "unknown":
            unsure.append(f"{pr['url']}: not known whether this session created it (found in: "
                          f"{'; '.join(pr['sources'])}); included")
        if pr["eligible"] and pr["merged"] is None:
            unsure.append(f"{pr['url']}: merge status {shown}; included")
    return list(found.values()), unsure, checked


# --- the run ---------------------------------------------------------------------------------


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


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Run:
    """The artifacts of one run: what is required, and what was collected and checked."""

    def __init__(self, stage):
        self.stage, self.required, self.digests = stage, [], {}

    def want(self, what, name, make):
        """Require one artifact. make() returns its bytes, already checked, or raises ForgeError."""
        item = {"artifact": what, "name": name, "collected": False, "reason": ""}
        self.required.append(item)
        try:
            self.put(name, make())
            item["collected"] = True
        except (ForgeError, OSError) as exc:
            item["reason"] = str(exc)

    def put(self, name, data):
        """Write one file, never over another."""
        path = os.path.join(self.stage, name)
        try:
            with open(path, "xb") as fh:
                fh.write(data)
        except FileExistsError:
            raise ForgeError(f"{name} is already taken by another artifact") from None
        self.digests[name] = sha(data)


def issue_export(key):
    """A fresh yt-export, as bytes, once its heading shows it is this issue."""
    out, _, why = run_tool(["yt-export", key, "-o", "-"])
    if out is None:
        raise ForgeError(why)
    if not re.match(rf"# {re.escape(key)}(?![A-Za-z0-9-])", out, re.I):
        raise ForgeError(f"yt-export's output is not an export of {key}")
    return out.encode()


def session_bundle(stage, key, chosen):
    # gather writes only into ~/tmp, so it writes under this run's own unique name.
    name = os.path.basename(stage) + "-session.md"
    cmd = ["gather", "--non-interactive", "--dir", "/", "--output", name,
           "--title", f"{key} session bundle"]
    for f in chosen:
        cmd += ["--file", f]
    out, _, why = run_tool(cmd)
    if out is None:
        raise ForgeError(why)
    data = take(os.path.join(tmp_dir(), name), keep=False)
    lines = set(data.decode("utf-8", "replace").splitlines())
    lost = [f for f in chosen if f"## {f}" not in lines]
    if lost:
        raise ForgeError(f"gather's bundle does not have {', '.join(lost)}")
    return data


def take(path, keep):
    """The bytes of a tool's output file in ~/tmp, which is then removed unless keep."""
    if os.path.islink(path) or not os.path.isfile(path):
        raise ForgeError(f"{path} was not written")
    data = Path(path).read_bytes()
    if not keep:
        os.unlink(path)
    return data


def full_diff(forge, pr):
    data = forge.diff(pr)
    want, got = pr.get("changed_files"), len(re.findall(rb"^diff --git ", data, re.M))
    if data and not data.startswith(b"diff --git "):
        raise ForgeError("not a Git diff: " + " ".join(data[:200].decode("utf-8", "replace").split()))
    if isinstance(want, bool) or not isinstance(want, int):
        raise ForgeError("the forge gave no count of changed files to check the diff against")
    if got != want:
        raise ForgeError(f"the diff has {got} files and the pull request changes {want}")
    return data


def extra(tool, pr):
    """The output of prgather or prdiff for one open pull request."""
    if not pr or not pr["eligible"] or pr["state"] != "open":
        raise ForgeError("only for an open pull request this run includes")
    before = set(os.listdir(tmp_dir()))
    _, err, why = run_tool([tool, "--no-input", pr["url"]])
    if err is None:
        raise ForgeError(why)
    m = re.search(rf"^{tool}: wrote (.+) \(", err, re.M)
    path = os.path.normpath(m[1]) if m else ""
    name = os.path.basename(path)
    if os.path.dirname(path) != tmp_dir() or not name.startswith("gather-"):
        raise ForgeError(f"{tool} did not say which file in ~/tmp it wrote")
    data = take(path, keep=name in before)
    if not data:
        raise ForgeError(f"{tool} wrote an empty file")
    return data


def file_name(pr, suffix):
    host = pr["host"].replace(":", "~")
    return f"{host}+{pr['owner']}+{pr['repo']}+pr{pr['number']}-{suffix}"


def write_manifest(res):
    """MANIFEST.md, from the same result that is printed."""
    def section(title, lines):
        return ["", f"## {title}", "", *(lines or ["- None."])]

    done = [r for r in res["required"] if r["collected"]]
    lost = [r for r in res["required"] if not r["collected"]]
    out = [f"# {res['key']} gather manifest", "", f"**Status: {res['status']}**", "",
           f"- YouTrack issue: https://youtrack.kevininscoe.com/issue/{res['key']}",
           f"- Claude Code session: {res['session']}", f"- Made: {res['made']}",
           f"- Files in the session bundle: {len(res['bundled'])}"
           f" (evidence {'included, as approved' if res['evidence_included'] else 'not included'})"]
    if res["note"]:
        out += ["", res["note"]]
    out += section("Required and collected", [f"- {r['artifact']}: `{r['name']}`" for r in done])
    out += section("Missing, with the failure", [f"- {r['artifact']}: {r['reason']}" for r in lost])
    out += section("Completeness that could not be established", [f"- {u}" for u in res["uncertain"]])
    out += section("Pull requests found", [
        f"- {p['url']}: {p['status']}; provenance: {p['provenance']}; found in: "
        f"{'; '.join(p['sources'])}; {'included' if p['eligible'] else 'excluded'}" for p in res["prs"]])
    out += section("Places checked for pull requests", [f"- {c}" for c in res["checked"]])
    out += section("Excluded pull requests", [
        f"- {p['url']}: {p['excluded']}" for p in res["prs"] if not p["eligible"]])
    out += section("Excluded files", [f"- {tilde(d['path'])}: {d['reason']}" for d in res["excluded_files"]])
    return ("\n".join(out) + "\n").encode()


def verify(archive, top, digests, needed):
    """Raise ValueError unless the archive has every needed file and exactly these files' bytes."""
    got = {}
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar:
            if m.name == top and m.isdir():
                continue
            name = m.name[len(top) + 1:]
            if not m.isfile() or m.name != f"{top}/{name}" or name in got:
                raise ValueError(f"unexpected member {m.name}")
            got[name] = sha(tar.extractfile(m).read())
    lost = [n for n in needed if n not in got]
    if lost:
        raise ValueError(f"it lacks {', '.join(lost)}")
    if got != digests:
        raise ValueError("its contents do not match the collected files")


def write_archive(stage, digests, needed):
    """Write <stage>.tar.gz, check it, and only then give it its name. Returns its path."""
    top, dest = os.path.basename(stage), stage + ".tar.gz"
    fd, part = tempfile.mkstemp(prefix=".gather-", suffix=".tar.gz", dir=tmp_dir())  # mode 0600
    try:
        with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz") as tar:
            tar.add(stage, arcname=top, recursive=False)
            for name in sorted(digests):
                tar.add(os.path.join(stage, name), arcname=f"{top}/{name}", recursive=False)
        verify(part, top, digests, needed)
        os.link(part, dest)  # unlike a rename, never replaces an existing archive
    finally:
        os.unlink(part)
    return dest


def run(result, args, keys, repos, mentioned, forge):
    key = keys[0]
    chosen = result["files"] + (result["evidence"] if args.evidence else [])
    excluded = result["dropped"] + ([] if args.evidence else [
        {"path": p, "reason": "evidence, not approved for inclusion"} for p in result["evidence"]])
    stage = make_stage(key)
    r = Run(stage)

    r.want("Fresh YouTrack export of the issue", f"{key}-issue.md", lambda: issue_export(key))
    text = None
    if r.required[0]["collected"]:
        text = Path(stage, f"{key}-issue.md").read_text(encoding="utf-8")
    if chosen:
        r.want("Session bundle", f"{key}-session-bundle.md", lambda: session_bundle(stage, key, chosen))
    bundled = chosen if chosen and r.required[-1]["collected"] else []

    prs, unsure, checked = discover(result, keys, repos, args.created, mentioned, args.why, text, forge)
    for pr in prs:
        if pr["eligible"]:
            r.want(f"Full Git diff of {pr['url']}", file_name(pr, "full.diff"),
                   lambda pr=pr: full_diff(forge, pr))
    by_id = {ident(pr): pr for pr in prs}
    for tool, urls, suffix in (("prgather", args.prgather, "prgather.md"), ("prdiff", args.prdiff, "prdiff.diff")):
        for i, asked in {ident(parse_pr(u)): parse_pr(u) for u in urls}.items():
            r.want(f"{tool} of {asked['url']}, as asked for", file_name(by_id.get(i, asked), suffix),
                   lambda tool=tool, i=i: extra(tool, by_id.get(i)))

    whole = all(x["collected"] for x in r.required) and not unsure
    res = {"status": COMPLETE if whole else INCOMPLETE, "key": key, "session": result["session"],
           "made": time.strftime("%Y-%m-%d %H:%M", time.localtime()), "archive": None, "kept": None,
           "members": [], "required": r.required, "uncertain": unsure, "prs": prs, "checked": checked,
           "bundled": bundled, "evidence_included": args.evidence and bool(bundled),
           "excluded_files": excluded, "note": ""}
    try:
        r.put("MANIFEST.md", write_manifest(res))
        needed = ["MANIFEST.md"] + [x["name"] for x in r.required if x["collected"]]
        res["archive"] = write_archive(stage, r.digests, needed)
    except (ForgeError, OSError, ValueError, tarfile.TarError) as exc:
        res.update(status=FAILED, kept=stage, note=f"the archive could not be made: {exc}")
        # The kept manifest must not claim an archive that does not exist.
        try:
            Path(stage, "MANIFEST.md").write_bytes(write_manifest(res))
        except OSError:
            pass
        return res
    res["members"] = sorted(r.digests)
    try:
        for name in r.digests:
            os.unlink(os.path.join(stage, name))
        os.rmdir(stage)
    except OSError as exc:
        res["note"] = f"the archive is good, but {tilde(stage)} could not be cleared: {exc}"
    return res


# --- command line ------------------------------------------------------------------------------


def main(argv=None, forge=None):
    ap = argparse.ArgumentParser(description="Collect a session's files, issue and pull requests for /gather.")
    ap.add_argument("action", choices=("list", "prs", "run"))
    ap.add_argument("--session", required=True)
    ap.add_argument("--key")
    ap.add_argument("--evidence", action="store_true")
    for opt in ("--issue", "--repo", "--created", "--mentioned", "--prgather", "--prdiff"):
        ap.add_argument(opt, action="append", default=[])
    ctx = ap.add_mutually_exclusive_group()
    ctx.add_argument("--context-complete", action="store_true")
    ctx.add_argument("--context-incomplete", metavar="WHY")
    args = ap.parse_args(argv)

    def usage(msg):
        print(f"collect: {msg}", file=sys.stderr)
        return 2

    if not re.fullmatch(r"[0-9A-Za-z-]{1,64}", args.session):
        return usage("--session must be the session id")
    result = collect(args.session)
    if args.action == "list":
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if not args.key or not all(KEY_RE.fullmatch(k) for k in [args.key, *args.issue]):
        return usage("--key, and each --issue, must be an issue key such as AI-209")
    keys = list(dict.fromkeys(k.upper() for k in [args.key, *args.issue]))
    repos = [REPO_RE.fullmatch(r) for r in args.repo]
    if not all(repos):
        return usage("--repo must be HOST/OWNER/REPO")
    mentioned = {}
    for m in args.mentioned:
        url, _, why = m.partition("=")
        if not why.strip():
            return usage("--mentioned must be URL=REASON")
        mentioned[url] = why.strip()
    for url in [*args.created, *mentioned, *args.prgather, *args.prdiff]:
        if parse_pr(url) is None:
            return usage(f"not a pull request URL: {url}")
    if {ident(parse_pr(u)) for u in args.created} & {ident(parse_pr(u)) for u in mentioned}:
        return usage("a pull request cannot be both --created and --mentioned")
    args.why = None if args.context_complete else (
        args.context_incomplete or "it did not say whether it still has its whole conversation")
    repos, forge = [m.groups() for m in repos], forge or Forge()

    if args.action == "prs":
        try:
            text = issue_export(keys[0]).decode()
        except ForgeError:
            text = None
        prs, unsure, checked = discover(result, keys, repos, args.created, mentioned, args.why, text, forge)
        print(json.dumps({"prs": prs, "uncertain": unsure, "checked": checked}, indent=2, ensure_ascii=False))
        return 0
    res = run(result, args, keys, repos, mentioned, forge)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return EXIT[res["status"]]


if __name__ == "__main__":
    sys.exit(main())
