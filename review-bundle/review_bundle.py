#!/usr/bin/env python3
"""Build one Markdown review bundle for an issue and its pull requests (/review-bundle, AI-213).

    python3 -I review_bundle.py run  --session ID --key KEY [--full]
                                     [--include URL]... [--exclude URL]...
    python3 -I review_bundle.py plan --session ID [--key KEY] [--include URL]... [--exclude URL]...

`run` is the whole skill in one call. It:

  1. reads the pull request URLs this Claude Code session showed the human from the
     presented-paths hook log (~/.local/state/ai-presented-paths/<session>.jsonl), plus any
     --include URL;
  2. reads each pull request from its forge (through prr's own API layer, loaded from the
     installed prdiff/prgather, so authentication is exactly theirs) and keeps the ones that
     belong to KEY: by head branch, else by a title naming KEY alone. A pull request that
     names another issue is left out. One that cannot be placed stops the run with exit 3
     and nothing written, so the skill can ask; --include or --exclude answers it;
  3. exports the issue afresh with `yt-export`;
  4. for each pull request, from the registry of what was last exported
     (~/.local/state/ai-review-bundle/registry.json):
       no baseline, or --full            prgather (a complete export)
       head == baseline                  nothing exported; "unchanged" in the manifest
       baseline still one of its commits prdiff --since <baseline>
       baseline no longer one of them    prgather, with the reason (rebase or force push)
     Merged and closed pull requests are listed, not exported, unless --include names them;
  5. checks every export belongs to the pull request and head it claims (below), retrying
     when the head moves during the export;
  6. joins manifest, issue export, exports and summary with `gather --non-interactive` into
     ~/tmp/review-<KEY>-<YYYY-MM-DD-HH-MM-SS>.md (…-INCOMPLETE.md when anything failed),
     never replacing an existing file, and verifies what gather wrote;
  7. only for a complete, verified bundle, advances every exported baseline at once (an
     incomplete bundle advances none), under a lock, refusing if another run moved one of
     the same baselines meanwhile.

Integrity checks:
  prgather  every section of its bundle is compared with `git show <head>:<path>` in the
            worktree it bundled from, so an uncommitted or stale file fails the export; the
            files bundled must be the pull request's own, and every one of its files left out
            must be one that is not text at the head.
  prdiff    its header must name this pull request's URL, the recorded baseline and the head.
  Both      the tool's output is moved into this run's private staging directory the moment
            the tool reports it, must be newer than the tool's start, and is then checked
            there, so another session's run of the same tool cannot be taken for this one.

Fallback from prdiff to prgather happens only when the forge's own commit list shows the
baseline is no longer in the pull request. Any other prdiff failure (authentication, network,
a missing clone) is reported as a failure, never retried as a full export.

Exit: 0 complete bundle written; 1 bundle written but INCOMPLETE (no baseline advanced);
2 nothing written (usage, missing tool, issue export or gather failure, unreadable state);
3 a decision is needed, nothing written: pull requests listed in "decisions", or "confirm"
when the session has no presented-paths log (rerun with --without-session-log only after the
human confirms; the bundle's title and manifest then say discovery was unavailable).

Stdout is one JSON object. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

STATE_VERSION = 1
DEFAULT_YOUTRACK = "https://youtrack.kevininscoe.com"
ATTEMPTS = 3            # tries per export when the head moves or a check fails
LOCK_WAIT = 60          # seconds to wait for the registry lock
TOOL_TIMEOUT = 900
KEY_RE = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
SESSION_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PR_RE = re.compile(
    r"https://(?P<host>git\.kevininscoe\.com)/(?P<owner>[^/\s]+)/(?P<repo>[^/\s]+)/pulls/(?P<n>[1-9][0-9]*)"
    r"|https://(?P<ghost>github\.com)/(?P<gowner>[^/\s]+)/(?P<grepo>[^/\s]+)/pull/(?P<gn>[1-9][0-9]*)")
CONTROL_OK = {0x09, 0x0A, 0x0C, 0x0D}
UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


class Fatal(Exception):
    """Nothing is written; exit 2."""


class ExportError(Exception):
    """One pull request's export failed."""


class ForgeError(Exception):
    """A forge read failed (authentication, network, unexpected response)."""


# --- paths --------------------------------------------------------------------


def home() -> Path:
    return Path(os.environ.get("HOME") or os.path.expanduser("~"))


def state_dir() -> Path:
    return home() / ".local" / "state" / "ai-review-bundle"


def out_dir() -> Path:
    return home() / "tmp"


def hook_log(session: str) -> Path:
    return home() / ".local" / "state" / "ai-presented-paths" / f"{session}.jsonl"


def tilde(p) -> str:
    s, h = str(p), str(home()).rstrip("/")
    return "~" + s[len(h):] if s == h or s.startswith(h + "/") else s


def now_local() -> dt.datetime:
    return dt.datetime.now().astimezone()


def is_text(data: bytes) -> bool:
    """gather's rule: empty, or UTF-8 with no control character but TAB, LF, FF, CR."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return not any((ord(c) < 0x20 and ord(c) not in CONTROL_OK) or ord(c) == 0x7F for c in text)


# --- pull requests --------------------------------------------------------------


class PR:
    def __init__(self, host, owner, repo, number):
        self.host, self.owner, self.repo, self.number = host, owner, repo, int(number)

    @classmethod
    def parse(cls, url: str) -> "PR | None":
        m = PR_RE.fullmatch((url or "").strip().split("#")[0].split("?")[0].rstrip("/"))
        if not m:
            return None
        if m.group("host"):
            return cls(m.group("host"), m.group("owner"), m.group("repo"), m.group("n"))
        return cls(m.group("ghost"), m.group("gowner"), m.group("grepo"), m.group("gn"))

    @property
    def url(self) -> str:
        sep = "pull" if self.host == "github.com" else "pulls"
        return f"https://{self.host}/{self.owner}/{self.repo}/{sep}/{self.number}"

    @property
    def ident(self) -> str:
        return f"{self.host}/{self.owner}/{self.repo}#{self.number}"

    @property
    def forge(self) -> str:
        return "github" if self.host == "github.com" else "gitea"

    @property
    def slug(self) -> str:
        """The repository part of prgather/prdiff's own output names (repo and number only)."""
        return f"{UNSAFE.sub('-', self.repo)}-pr{self.number}"

    @property
    def stage_slug(self) -> str:
        """This run's staging names: forge host, owner, repository and number, so two
        repositories of the same name on different forges or owners never share a name."""
        return f"{UNSAFE.sub('-', f'{self.host}-{self.owner}-{self.repo}')}-pr{self.number}"


class ToolsForge:
    """Forge reads through the installed prdiff (which loads prgather and prr): the same
    API routes and credentials those tools use, and prgather's own ticket-key rules."""

    def __init__(self, prdiff_path: str):
        loader = SourceFileLoader("review_bundle_prdiff", prdiff_path)
        spec = spec_from_loader("review_bundle_prdiff", loader)
        mod = module_from_spec(spec)
        sys.modules["review_bundle_prdiff"] = mod
        loader.exec_module(mod)
        self.pd, self.pg, self.prr = mod, mod.pg, mod.prr
        self.errors = (mod.PrdiffError, mod.pg.PrgatherError, mod.prr.PrrError, OSError,
                       subprocess.SubprocessError, ValueError)
        self._api = {}

    def _ref_api(self, pr: PR):
        ref = self.prr.parse_pr_url(pr.url)
        if pr.ident not in self._api:
            self._api[pr.ident] = self.prr.make_api(ref)
        return ref, self._api[pr.ident]

    def pull(self, pr: PR) -> dict:
        try:
            ref, api = self._ref_api(pr)
            d = api.get(f"/repos/{ref.owner}/{ref.repo}/pulls/{ref.number}")
        except self.errors as exc:
            raise ForgeError(str(exc)) from None
        if not isinstance(d, dict) or not isinstance(d.get("head"), dict) or not d["head"].get("sha"):
            raise ForgeError("unexpected API response for the pull request")
        return {"state": d.get("state", ""), "merged": bool(d.get("merged") or d.get("merged_at")),
                "head": d["head"]["sha"], "branch": d["head"].get("ref", "") or "",
                "title": d.get("title", "") or "", "commits": d.get("commits")}

    def commits(self, pr: PR, meta: dict):
        """Every commit hash in the pull request, or None when the forge truncates the list."""
        try:
            ref, api = self._ref_api(pr)
            shas = self.pd.fetch_commits(api, ref)
        except self.errors as exc:
            raise ForgeError(str(exc)) from None
        total = meta.get("commits")
        if isinstance(total, int) and total > len(shas):
            return None
        return shas

    def files(self, pr: PR):
        try:
            ref, api = self._ref_api(pr)
            _pr, files = self.prr.fetch_pull(api, ref)
        except self.errors as exc:
            raise ForgeError(str(exc)) from None
        return [{"filename": f.get("filename"), "status": f.get("status")}
                for f in files if isinstance(f, dict)]

    def branch_key(self, branch: str):
        if self.pg.TICKET_RE.fullmatch(branch or ""):
            return branch
        m = self.pg.PREFIXED_BRANCH_RE.fullmatch(branch or "")
        return m.group(1) if m else None

    def title_keys(self, title: str):
        pat = self.pg.TICKET_RE.pattern
        return sorted(set(re.findall(rf"(?<![A-Za-z0-9-]){pat}(?![A-Za-z0-9])", title or "")))


def associate(forge, key: str, meta: dict):
    """("yes"|"no"|"ask", why)."""
    bk = forge.branch_key(meta["branch"])
    if bk == key:
        return "yes", f"head branch {meta['branch']}"
    if bk:
        return "no", f"head branch {meta['branch']} names {bk}"
    keys = forge.title_keys(meta["title"])
    if keys == [key]:
        return "yes", "title names it"
    if key in keys:
        return "ask", f"title names {', '.join(keys)}"
    if keys:
        return "no", f"title names {', '.join(keys)}"
    return "ask", "neither the head branch nor the title names an issue key"


# --- state ------------------------------------------------------------------------


class Registry:
    """registry.json and history.jsonl under one flock'd lock file."""

    def __init__(self, root: Path):
        self.root = root
        self.path = root / "registry.json"
        self.history = root / "history.jsonl"
        self.lockpath = root / "lock"
        self._fd = None

    def __enter__(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._fd = os.open(self.lockpath, os.O_RDWR | os.O_CREAT, 0o600)
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.monotonic() > deadline:
                    os.close(self._fd)
                    raise Fatal(f"another review-bundle run holds {tilde(self.lockpath)}")
                time.sleep(0.2)

    def __exit__(self, *exc):
        fcntl.flock(self._fd, fcntl.LOCK_UN)
        os.close(self._fd)

    def read(self) -> dict:
        if not self.path.exists():
            return {"version": STATE_VERSION, "prs": {}, "issues": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise Fatal(f"{tilde(self.path)} cannot be read ({exc}); move it aside "
                        "(see RUNBOOK.md, Recovery) and run again") from None
        if not isinstance(data, dict) or data.get("version") != STATE_VERSION \
                or not isinstance(data.get("prs"), dict) or not isinstance(data.get("issues"), dict):
            raise Fatal(f"{tilde(self.path)} is not a version-{STATE_VERSION} registry; move it "
                        "aside (see RUNBOOK.md, Recovery) and run again")
        return data

    def write(self, data: dict) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".registry-", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, sort_keys=True)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def log(self, rec: dict) -> None:
        with open(self.history, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        os.chmod(self.history, 0o600)


def youtrack_host() -> str:
    base = os.environ.get("YOUTRACK_BASE_URL") or DEFAULT_YOUTRACK
    return re.sub(r"^https?://", "", base).split("/")[0]


def state_key(key: str, pr: PR) -> str:
    return f"{youtrack_host()}/{key}|{pr.ident}"


# --- running the tools ------------------------------------------------------------


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise Fatal(f"{name} is not on PATH")
    return path


def call(argv):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=TOOL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"timed out after {TOOL_TIMEOUT}s")
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


def last_line(text: str) -> str:
    lines = [ln for ln in (text or "").strip().splitlines() if ln.strip()]
    return lines[-1] if lines else "no message"


def claim_output(stderr: str, prog: str, pattern: str, start: float, dest: Path) -> Path:
    """Move the file `prog: wrote <path> …` names into dest; it must be the tool's own."""
    m = None
    for ln in stderr.splitlines():
        m = re.fullmatch(rf"{prog}: wrote (\S+) \(.*\)", ln.strip()) or m
    if not m:
        raise ExportError(f"{prog} did not report the file it wrote")
    src = Path(m.group(1))
    if src.parent != out_dir() or not re.fullmatch(pattern, src.name):
        raise ExportError(f"{prog} reported an unexpected output {tilde(src)}")
    try:
        st = src.lstat()
    except OSError:
        raise ExportError(f"{prog}'s output {tilde(src)} is gone (another run may have claimed it)")
    if not src.is_file() or src.is_symlink():
        raise ExportError(f"{prog}'s output {tilde(src)} is not a regular file")
    if st.st_mtime < start - 2:
        raise ExportError(f"{prog}'s output {tilde(src)} predates this export")
    os.replace(src, dest)
    return dest


def git(cwd, *args, binary=False):
    return subprocess.run(["git", "--no-optional-locks", "-C", str(cwd), *args],
                          stdin=subprocess.DEVNULL, capture_output=True, text=not binary)


def gather_sections(text: str):
    """[(heading path, body)] from a gather bundle, and its title."""
    lines = text.split("\n")
    if not lines or not lines[0].startswith("# "):
        raise ExportError("not a gather bundle (no title line)")
    out, i = [], 1
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("## "):
            path = ln[3:]
            if i + 2 >= len(lines) or lines[i + 1] != "":
                raise ExportError(f"malformed section for {path}")
            fm = re.fullmatch(r"(`{3,})\S*", lines[i + 2])
            if not fm:
                raise ExportError(f"malformed fence for {path}")
            fence, j, body = fm.group(1), i + 3, []
            while j < len(lines) and lines[j] != fence:
                body.append(lines[j])
                j += 1
            if j >= len(lines):
                raise ExportError(f"unterminated section for {path}")
            out.append((path, "\n".join(body) + ("\n" if body else "")))
            i = j + 1
        else:
            i += 1
    return lines[0][2:], out


def verify_full(dest: Path, pr: PR, key: str, head: str, forge) -> int:
    """A prgather bundle holds this pull request's files exactly as they are at head."""
    title, sections = gather_sections(dest.read_text(encoding="utf-8"))
    if title != key:
        raise ExportError(f"bundle title {title!r} is not {key}")
    if not sections:
        raise ExportError("bundle holds no files")
    top = git(os.path.dirname(sections[0][0]) or "/", "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise ExportError(f"cannot find the worktree {sections[0][0]} came from")
    root = top.stdout.strip()
    if git(root, "cat-file", "-e", f"{head}^{{commit}}").returncode != 0:
        raise ExportError(f"head {head[:12]} is not in {tilde(root)}")
    try:
        files = forge.files(pr)
    except ForgeError as exc:
        raise ExportError(f"cannot list the pull request's files to verify the export: {exc}")
    expected = {f["filename"] for f in files if f.get("status") != "deleted" and f.get("filename")}
    bundled = set()
    for path, body in sections:
        rel = os.path.relpath(path, root)
        if rel.startswith("..") or os.path.isabs(rel):
            raise ExportError(f"{path} is outside the worktree {tilde(root)}")
        if rel not in expected:
            raise ExportError(f"{rel} is not one of the pull request's files")
        blob = git(root, "show", f"{head}:{rel}", binary=True)
        if blob.returncode != 0:
            raise ExportError(f"{rel} does not exist at head {head[:12]}")
        want = blob.stdout.decode("utf-8", errors="replace")
        if want and not want.endswith("\n"):
            want += "\n"
        if body != want:
            raise ExportError(f"{rel} in the bundle differs from its content at head {head[:12]} "
                              "(an uncommitted or stale file)")
        bundled.add(rel)
    for rel in sorted(expected - bundled):
        blob = git(root, "show", f"{head}:{rel}", binary=True)
        if blob.returncode == 0 and is_text(blob.stdout):
            raise ExportError(f"{rel} is a text file at head {head[:12]} but is not in the bundle")
    return len(bundled)


def verify_diff(dest: Path, pr: PR, key: str, base: str, head: str) -> int:
    data = dest.read_bytes()
    if not is_text(data):
        raise ExportError("the diff is not UTF-8 text, so gather cannot include it")
    lines = data.decode("utf-8").split("\n")
    want1 = f"# prdiff: {key} — {pr.owner}/{pr.repo} pull request {pr.number}"
    if len(lines) < 3 or lines[0] != want1 or lines[1] != f"# {pr.url}":
        raise ExportError("the diff header does not name this pull request")
    m = re.match(r"# ([0-9a-f]{7,40})\.\.([0-9a-f]{7,40}) — (\d+) commit", lines[2])
    if not m or not base.startswith(m.group(1)) or not head.startswith(m.group(2)):
        raise ExportError(f"the diff covers {lines[2][2:]!r}, not {base[:12]}..{head[:12]}")
    return int(m.group(3))


# --- the run ------------------------------------------------------------------------


def discover(session: str, includes, excludes):
    """(PR list in first-shown order, log found, notes)."""
    notes, seen, prs = [], set(), []
    log = hook_log(session)
    found = log.exists()
    values = []
    if found:
        for raw in log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("kind") == "pr" and isinstance(rec.get("value"), str):
                values.append(rec["value"])
    else:
        notes.append(f"PULL REQUEST DISCOVERY UNAVAILABLE: the presented-paths log {tilde(log)} "
                     "does not exist, so the session's pull requests were not found "
                     "automatically; only pull requests named with --include are included")
    excl = {p.ident for p in (PR.parse(u) for u in excludes) if p}
    for v in values + list(includes):
        pr = PR.parse(v)
        if pr is None:
            notes.append(f"not a supported pull request URL, ignored: {v}")
        elif pr.ident not in seen and pr.ident not in excl:
            seen.add(pr.ident)
            prs.append(pr)
    return prs, found, notes


def classify(forge, key, prs, includes):
    """Read and place every pull request: (entries, decisions, excluded)."""
    forced = {p.ident for p in (PR.parse(u) for u in includes) if p}
    entries, decisions, excluded = [], [], []
    for pr in prs:
        e = {"pr": pr, "url": pr.url, "repo": f"{pr.host}/{pr.owner}/{pr.repo}",
             "forge": pr.forge, "number": pr.number}
        try:
            meta = forge.pull(pr)
        except ForgeError as exc:
            e.update(status="inaccessible", outcome="failed",
                     note=f"cannot read the pull request: {exc}")
            entries.append(e)
            continue
        e.update(meta=meta, head=meta["head"],
                 status="merged" if meta["merged"] else (meta["state"] or "unknown"))
        if pr.ident in forced:
            e["association"] = "named with --include"
            entries.append(e)
            continue
        verdict, why = associate(forge, key, meta) if key else ("ask", "no issue key given")
        e["association"] = why
        if verdict == "yes":
            entries.append(e)
        elif verdict == "no":
            excluded.append({"url": pr.url, "reason": why})
        else:
            decisions.append({"url": pr.url, "reason": why, "title": meta["title"],
                              "branch": meta["branch"]})
    return entries, decisions, excluded


def export_full(pr, key, stage, forge, reason):
    prog = tool("prgather")
    pattern = rf"gather-{re.escape(key)}-{re.escape(pr.slug)}-\d{{4}}-\d\d-\d\d-\d\d-\d\d\.md"
    problems = []
    for attempt in range(1, ATTEMPTS + 1):
        try:
            before = forge.pull(pr)["head"]
        except ForgeError as exc:
            raise ExportError(f"cannot read the head before exporting: {exc}")
        dest = stage / f"20-{pr.stage_slug}-full-{before[:12]}.md"
        start = time.time()
        proc = call([prog, "--ticket", key, pr.url])
        if proc.returncode != 0:
            raise ExportError(f"prgather failed: {last_line(proc.stderr)}")
        try:
            claim_output(proc.stderr, "prgather", pattern, start, dest)
            after = forge.pull(pr)["head"]
            if after != before:
                raise ExportError(f"head moved from {before[:12]} to {after[:12]} during the export")
            n = verify_full(dest, pr, key, before, forge)
        except (ExportError, ForgeError) as exc:
            problems.append(f"attempt {attempt}: {exc}")
            if dest.exists():
                dest.unlink()
            continue
        return {"method": "prgather", "reason": reason, "head": before, "file": dest,
                "detail": f"{n} file{'s' if n != 1 else ''}", "attempts": attempt}
    raise ExportError("; ".join(problems))


def export_incremental(pr, key, stage, forge, base):
    prog = tool("prdiff")
    pattern = rf"gather-{re.escape(key)}-{re.escape(pr.slug)}-\d{{4}}-\d\d-\d\d-\d\d-\d\d\.diff"
    problems = []
    for attempt in range(1, ATTEMPTS + 1):
        try:
            before = forge.pull(pr)["head"]
        except ForgeError as exc:
            raise ExportError(f"cannot read the head before exporting: {exc}")
        dest = stage / f"30-{pr.stage_slug}-{base[:12]}..{before[:12]}.diff"
        start = time.time()
        proc = call([prog, "--ticket", key, "--since", base, pr.url])
        if proc.returncode != 0:
            raise ExportError(f"prdiff failed: {last_line(proc.stderr)}")
        try:
            claim_output(proc.stderr, "prdiff", pattern, start, dest)
            after = forge.pull(pr)["head"]
            if after != before:
                raise ExportError(f"head moved from {before[:12]} to {after[:12]} during the export")
            n = verify_diff(dest, pr, key, base, before)
        except (ExportError, ForgeError) as exc:
            problems.append(f"attempt {attempt}: {exc}")
            if dest.exists():
                dest.unlink()
            continue
        return {"method": "prdiff --since", "reason": "changed since the last export",
                "head": before, "file": dest, "detail": f"{n} new commit{'s' if n != 1 else ''}",
                "attempts": attempt}
    raise ExportError("; ".join(problems))


def export_one(e, key, stage, forge, reg, full, forced):
    pr = e["pr"]
    prev = reg["prs"].get(state_key(key, pr))
    base = prev.get("last_head") if isinstance(prev, dict) else None
    e["previous_head"] = base
    if e["status"] in ("merged", "closed") and pr.ident not in forced:
        if base and base == e["head"] and not full:
            e.update(outcome="unchanged", method="none", note=f"{e['status']}; unchanged since the last export")
        else:
            e.update(outcome="skipped", method="none",
                     note=f"{e['status']}: not exported (name it with --include to export it)")
        return
    if full:
        r = export_full(pr, key, stage, forge, "forced complete export (full)")
    elif not base:
        r = export_full(pr, key, stage, forge, "first export")
    elif base == e["head"]:
        e.update(outcome="unchanged", method="none", note="head unchanged since the last export")
        return
    else:
        try:
            shas = forge.commits(pr, e["meta"])
        except ForgeError as exc:
            raise ExportError(f"cannot list the pull request's commits: {exc}")
        if shas is not None and base not in shas:
            r = export_full(pr, key, stage, forge,
                            f"fallback: the last exported head {base[:12]} is no longer one of the "
                            "pull request's commits (rebase or force push)")
        else:
            r = export_incremental(pr, key, stage, forge, base)
    e.update(outcome="full" if r["method"] == "prgather" else "incremental",
             method=r["method"], note=r["reason"], head=r["head"], file=r["file"],
             detail=r["detail"], attempts=r["attempts"])


def review_type(entries, full):
    if full:
        return "forced full"
    kinds = {e["outcome"] for e in entries if e.get("outcome") in ("full", "incremental")}
    if kinds == {"full"}:
        return "initial"
    if kinds == {"incremental"}:
        return "incremental"
    if kinds:
        return "mixed"
    return "issue only (no pull request content exported)"


def manifest(ctx, entries, problems, complete) -> str:
    L = []
    status = "COMPLETE" if complete else "INCOMPLETE — do not treat as complete review material"
    if ctx.get("discovery_unavailable"):
        status += (" — WARNING: pull requests were NOT discovered automatically (no session log); "
                   "only explicitly named pull requests are included, so others may be missing")
    L += [f"# Review bundle manifest — {ctx['key']}", "",
          f"- Status: {status}",
          f"- Pull request discovery: {ctx['discovery']}",
          f"- Issue: {ctx['key']} — {ctx['issue_url']}",
          f"- Exported: {ctx['created']}",
          f"- Review type: {ctx['type']}",
          f"- Bundle: {ctx['bundle_id']}",
          f"- Previous bundle: {ctx['previous'] or 'none recorded for this issue'}",
          f"- Claude Code session: {ctx['session']}", "",
          "Exported heads are the last *exported* commits, not a record of what was reviewed "
          "or approved.", "", "## Pull requests", ""]
    if not entries:
        L += ["No pull request associated with this issue was found in this session.", ""]
    for e in entries:
        L += [f"### {e['url']}", "",
              f"- Repository: {e['repo']} ({e['forge']}), pull request {e['number']}",
              f"- Status: {e.get('status', 'unknown')}",
              f"- Associated by: {e.get('association', 'n/a')}",
              f"- Previous exported head: {e.get('previous_head') or 'none'}",
              f"- Current head: {e.get('head') or 'unknown'}",
              f"- Export method: {e.get('method', 'none')}",
              f"- Outcome: {e.get('outcome')}" + (f" ({e['detail']})" if e.get("detail") else ""),
              f"- Note: {e.get('note', '')}", ""]
    L += ["## Errors and limitations", ""]
    L += [f"- {p}" for p in problems] or ["- None."]
    return "\n".join(L) + "\n"


def summary(entries) -> str:
    L = ["# Pull requests not exported in this bundle", ""]
    rows = [e for e in entries if e.get("outcome") in ("unchanged", "skipped", "failed")]
    for e in rows:
        L.append(f"- {e['url']} — {e['outcome']}: {e.get('note', '')}")
    if not rows:
        L.append("- None: every associated pull request was exported.")
    return "\n".join(L) + "\n"


def output_name(key: str, stamp: str, complete: bool) -> str:
    suffix = "" if complete else "-INCOMPLETE"
    for n in range(1, 1000):
        extra = "" if n == 1 else f"-{n}"
        name = f"review-{key}-{stamp}{extra}{suffix}.md"
        if not (out_dir() / name).exists():
            return name
    raise Fatal("no free output name in ~/tmp")


def write_bundle(stage: Path, files, key, stamp, complete, title) -> Path:
    name = output_name(key, stamp, complete)
    argv = [tool("gather"), "--non-interactive", "--dir", str(stage), "--output", name,
            "--title", title]
    for f in files:
        argv += ["--file", f.name]
    proc = call(argv)
    if proc.returncode != 0:
        raise Fatal(f"gather failed (exit {proc.returncode}): {last_line(proc.stderr)}")
    out = Path(proc.stdout.strip())
    if out != out_dir() / name:
        raise Fatal(f"gather reports {proc.stdout.strip()!r}, not {tilde(out_dir() / name)}")
    return out


def verify_bundle(out: Path, files, title, bundle_id) -> None:
    if not out.is_file() or out.is_symlink():
        raise Fatal(f"{tilde(out)} was not written")
    text = out.read_text(encoding="utf-8")
    if not text.startswith(f"# {title}\n"):
        raise Fatal(f"{tilde(out)} does not start with its title")
    pos = 0
    for f in files:
        i = text.find(f"\n## {f}\n", pos)
        if i < 0:
            raise Fatal(f"{tilde(out)} is missing the section for {f.name}")
        pos = i + 1
    if bundle_id not in text:
        raise Fatal(f"{tilde(out)} does not carry its bundle id")


def commit_state(key, entries, snapshot, ctx, out):
    """Advance every exported baseline at once; refuse if another run moved one."""
    with Registry(state_dir()) as reg:
        data = reg.read()
        moved = [e["url"] for e in entries
                 if data["prs"].get(state_key(key, e["pr"])) != snapshot["prs"].get(state_key(key, e["pr"]))]
        if moved:
            return False, ("another run changed the exported baseline of " + ", ".join(moved) +
                           " while this one ran; no baseline was advanced")
        for e in entries:
            if e.get("outcome") not in ("full", "incremental"):
                continue
            data["prs"][state_key(key, e["pr"])] = {
                "youtrack": youtrack_host(), "issue": key, "forge": e["pr"].host,
                "repository": f"{e['pr'].owner}/{e['pr'].repo}", "number": e["pr"].number,
                "url": e["url"], "last_head": e["head"], "previous_head": e.get("previous_head"),
                "exported_at": ctx["created"], "bundle_id": ctx["bundle_id"], "method": e["method"]}
        data["issues"][f"{youtrack_host()}/{key}"] = {
            "last_bundle_id": ctx["bundle_id"], "last_bundle_at": ctx["created"]}
        reg.write(data)
    return True, ""


def run(args, forge_factory) -> tuple[int, dict]:
    key, session = args.key, args.session
    prs, log_found, notes = discover(session, args.include, args.exclude)
    if not log_found and not args.without_session_log:
        return 3, {"issue": key, "session": session, "log_found": False, "notes": notes,
                   "confirm": {"reason": "no_session_log", "log": tilde(hook_log(session)),
                               "included": [p.url for p in prs]},
                   "message": "the presented-paths log for this session does not exist, so its "
                   "pull requests cannot be found automatically; rerun with "
                   "--without-session-log (and --include URL for each pull request to bundle) "
                   "only after Kevin confirms"}
    forge = forge_factory() if prs else None
    entries, decisions, excluded = classify(forge, key, prs, args.include) if prs else ([], [], [])
    result = {"issue": key, "session": session, "log_found": log_found, "excluded": excluded,
              "notes": notes}
    if decisions:
        result.update(decisions=decisions, message="pull requests could not be associated with "
                      f"{key}; answer with --include URL or --exclude URL")
        return 3, result
    if args.action == "plan":
        result["prs"] = [{"url": e["url"], "status": e.get("status"),
                          "association": e.get("association"), "head": e.get("head")} for e in entries]
        return 0, result

    with Registry(state_dir()) as reg:
        snapshot = reg.read()
    created = now_local()
    stamp = created.strftime("%Y-%m-%d-%H-%M-%S")
    bundle_id = f"RB-{key}-{created.strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(3)}"
    prev = snapshot["issues"].get(f"{youtrack_host()}/{key}", {}).get("last_bundle_id")
    base_url = (os.environ.get("YOUTRACK_BASE_URL") or DEFAULT_YOUTRACK).rstrip("/")
    ctx = {"key": key, "issue_url": f"{base_url}/issue/{key}", "created": created.isoformat(
        timespec="seconds"), "bundle_id": bundle_id, "previous": prev, "session": session,
        "discovery_unavailable": not log_found,
        "discovery": ("from this session's presented-paths log" if log_found else
                      "UNAVAILABLE — no presented-paths log for this session; Kevin confirmed "
                      "proceeding with only the pull requests named explicitly")}
    stage_root = out_dir() / ".review-bundle"
    stage_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = Path(tempfile.mkdtemp(prefix=f"{bundle_id}-", dir=stage_root))
    try:
        issue_file = stage / f"10-issue-{key}.md"
        proc = call([tool("yt-export"), key, "-o", str(issue_file)])
        if proc.returncode != 0 or not issue_file.is_file() or issue_file.stat().st_size == 0:
            raise Fatal(f"yt-export {key} failed: {last_line(proc.stderr)}")
        if key not in issue_file.read_text(encoding="utf-8", errors="replace"):
            raise Fatal(f"yt-export's output does not name {key}")

        forced = {p.ident for p in (PR.parse(u) for u in args.include) if p}
        problems = list(notes)
        for e in entries:
            if e.get("outcome") == "failed":
                problems.append(f"{e['url']}: {e['note']}")
                continue
            try:
                export_one(e, key, stage, forge, snapshot, args.full, forced)
            except ExportError as exc:
                e.update(outcome="failed", note=str(exc))
                problems.append(f"{e['url']}: export failed — {exc}")
        complete = not any(e.get("outcome") == "failed" for e in entries)
        ctx["type"] = review_type(entries, args.full)
        man = stage / "00-manifest.md"
        man.write_text(manifest(ctx, entries, problems, complete), encoding="utf-8")
        summ = stage / "90-not-exported.md"
        summ.write_text(summary(entries), encoding="utf-8")
        exports = sorted((e["file"] for e in entries if e.get("file")), key=lambda p: p.name)
        files = [man, issue_file, *exports, summ]
        title = (f"Review bundle {key} ({bundle_id})" if complete
                 else f"INCOMPLETE review bundle {key} ({bundle_id})")
        if not log_found:
            title += " — PR discovery unavailable"
        out = write_bundle(stage, files, key, stamp, complete, title)
        verify_bundle(out, files, title, bundle_id)
    except Fatal as exc:
        if any(p.name.startswith(("20-", "30-")) for p in stage.iterdir()):
            raise Fatal(f"{exc}; the staged exports are kept in {tilde(stage)}") from None
        shutil.rmtree(stage, ignore_errors=True)
        raise
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise

    advanced, why = False, "the bundle is incomplete, so every previous baseline is kept"
    if complete:
        advanced, why = commit_state(key, entries, snapshot, ctx, out)
    with Registry(state_dir()) as reg:
        reg.log({"bundle_id": bundle_id, "issue": key, "created": ctx["created"], "session": session,
                 "output": tilde(out), "complete": complete, "state_advanced": advanced})
    shutil.rmtree(stage, ignore_errors=True)
    result.update(output=tilde(out), bundle_id=bundle_id, complete=complete,
                  pr_discovery="session log" if log_found else "unavailable (confirmed)",
                  review_type=ctx["type"], state_advanced=advanced,
                  state_note=why if not advanced else "",
                  prs=[{"url": e["url"], "status": e.get("status"), "outcome": e.get("outcome"),
                        "method": e.get("method", "none"), "previous_head": e.get("previous_head"),
                        "head": e.get("head"), "note": e.get("note", ""), "detail": e.get("detail", "")}
                       for e in entries],
                  problems=problems)
    return (0 if complete else 1), result


def main(argv=None, forge_factory=None) -> int:
    ap = argparse.ArgumentParser(description="Build a review bundle for /review-bundle (AI-213).")
    ap.add_argument("action", choices=("run", "plan"))
    ap.add_argument("--session", required=True)
    ap.add_argument("--key")
    ap.add_argument("--full", action="store_true", help="complete exports, ignoring baselines")
    ap.add_argument("--include", action="append", default=[], metavar="URL")
    ap.add_argument("--exclude", action="append", default=[], metavar="URL")
    ap.add_argument("--without-session-log", action="store_true",
                    help="proceed when this session has no presented-paths log (Kevin confirmed); "
                    "only --include pull requests are bundled, and the bundle says so")
    args = ap.parse_args(argv)
    if not SESSION_RE.fullmatch(args.session or ""):
        print(json.dumps({"error": "--session must be the session UUID"}))
        return 2
    if args.key is not None and not KEY_RE.fullmatch(args.key):
        print(json.dumps({"error": f"--key {args.key!r} is not an issue key such as AI-213"}))
        return 2
    if args.action == "run" and not args.key:
        print(json.dumps({"error": "run needs --key"}))
        return 2
    if forge_factory is None:
        def forge_factory():
            path = os.path.realpath(tool("prdiff"))
            try:
                return ToolsForge(path)
            except Exception as exc:  # a broken or incompatible install
                raise Fatal(f"cannot load the forge helpers from {tilde(path)}: {exc}") from None
    try:
        rc, result = run(args, forge_factory)
    except Fatal as exc:
        print(json.dumps({"error": str(exc), "issue": args.key}, indent=2))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return rc


if __name__ == "__main__":
    sys.exit(main())
