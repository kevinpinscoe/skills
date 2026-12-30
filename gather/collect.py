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
Code transcript or tool result, and a credential file (KTA-149: see CREDENTIAL_* below), are
recognised from the path alone and never opened; a credential file is reported by path and
category only.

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
A full diff counts as collected only when git reads it as a whole patch and its files, additions
and deletions are the numbers the forge gives. gather, prgather and prdiff each write into a new
private directory, so no file already in ~/tmp is replaced or mistaken for their output.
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
import contextlib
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
# The blob of an empty file, in a SHA-1 and in a SHA-256 repository.
EMPTY_BLOBS = (b"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
               b"473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813")
COMPLETE, INCOMPLETE, FAILED = "COMPLETE", "INCOMPLETE", "FAILED"
EXIT = {COMPLETE: 0, INCOMPLETE: 3, FAILED: 1}


def home():
    return os.environ.get("HOME") or os.path.expanduser("~")


# --- credential files (KTA-149) ------------------------------------------------------------
# Decided from the path alone, before anything opens the file: the path as shown, made absolute,
# and what it resolves to, compared by path component without regard to case. A hard link to one of
# the known files in HOME is caught by its device and inode. CREDENTIAL_RULES is a copy of the one
# table in private-tools, gather-go/internal/gather/credential_paths.json, which gather, prr, prgather
# and prdiff read; test_collect.py checks that the two are equal and runs the same case file.
# Path rules are a preventative safeguard: they do not find secrets inside ordinary source files.
CREDENTIAL_RULES = {
 "dir_patterns": [
  [
   "^parzival-[a-z0-9]+$",
   "Parzival credential directory"
  ]
 ],
 "env_paths": {
  "NETRC": "netrc credentials (named by NETRC)"
 },
 "files": {
  ".config/git/credentials": "Git credential store",
  ".environment/.vault-token": "OpenBao token"
 },
 "known_in_home": [
  ".netrc",
  ".git-credentials",
  ".pgpass",
  ".vault-token",
  ".bao",
  ".environment/.vault-token",
  ".config/gh/hosts.yml",
  ".aws/credentials",
  ".docker/config.json",
  ".kube/config",
  ".npmrc",
  ".ssh/id_ed25519",
  ".ssh/id_rsa",
  ".ssh/id_ecdsa",
  ".authinfo",
  ".config/git/credentials"
 ],
 "name_patterns": [
  [
   "^\\.env\\..+$",
   "environment secrets file"
  ],
  [
   "^id_[a-z0-9]+$",
   "SSH private key"
  ]
 ],
 "names": {
  ".authinfo": "netrc credentials",
  ".authinfo.gpg": "netrc credentials (encrypted)",
  ".bao": "OpenBao token helper",
  ".boto": "boto credentials",
  ".curlrc": "curl configuration (may hold credentials or name a netrc file)",
  ".env": "environment secrets file",
  ".git-credentials": "Git credential store",
  ".my.cnf": "MySQL credentials",
  ".netrc": "netrc credentials",
  ".netrc.gpg": "netrc credentials (encrypted)",
  ".npmrc": "npm credentials",
  ".pgpass": "PostgreSQL credentials",
  ".pypirc": "PyPI credentials",
  ".s3cfg": "S3 credentials",
  ".vault-token": "OpenBao token",
  "_curlrc": "curl configuration (may hold credentials or name a netrc file)",
  "_netrc": "netrc credentials",
  "credentials.tfrc.json": "Terraform credentials"
 },
 "roots": {
  "/usr/local/etc/bao-breakglass": "break-glass SecretID",
  "/volumes/parzival": "Parzival credential directory"
 },
 "suffixes": {
  ".1pif": "1Password export",
  ".1pux": "1Password export",
  ".jks": "key store",
  ".kdbx": "password database",
  ".key": "private key",
  ".keychain": "macOS keychain",
  ".keychain-db": "macOS keychain",
  ".keystore": "key store",
  ".p12": "key store",
  ".pem": "key or certificate",
  ".pfx": "key store",
  ".ppk": "private key",
  ".secret": "secret file",
  ".secret-id": "AppRole SecretID",
  ".tfstate": "Terraform state",
  ".tfstate.backup": "Terraform state"
 },
 "template_suffixes": [
  ".example",
  ".sample",
  ".template",
  ".tmpl",
  ".dist",
  ".bak",
  ".orig",
  ".old"
 ],
 "trees": {
  ".aws": "AWS credentials",
  ".azure": "Azure credentials",
  ".config/gcloud": "gcloud credentials",
  ".config/gh": "GitHub CLI login",
  ".config/hub": "GitHub hub login",
  ".config/op": "1Password CLI",
  ".config/rclone": "rclone credentials",
  ".docker": "Docker credentials",
  ".gnupg": "GnuPG keyring",
  ".kube": "Kubernetes credentials",
  ".local/share/keyrings": "keyring",
  ".op": "1Password CLI",
  ".password-store": "pass store",
  ".secrets": "~/.secrets store",
  ".ssh": "SSH keys and configuration",
  ".terraform.d": "Terraform credentials",
  "library/keychains": "macOS keychains"
 }
}
_CRED_TREES = sorted(((tuple(k.split("/")), v) for k, v in CREDENTIAL_RULES["trees"].items()),
                     key=lambda t: -len(t[0]))
_CRED_FILES = [(tuple(k.split("/")), v) for k, v in CREDENTIAL_RULES["files"].items()]
_CRED_NAME_RES = [(re.compile(p), why) for p, why in CREDENTIAL_RULES["name_patterns"]]
_CRED_DIR_RES = [(re.compile(p), why) for p, why in CREDENTIAL_RULES["dir_patterns"]]


def credential_homes():
    """HOME as the environment and as the user database give it."""
    homes = [home()]
    try:
        import pwd
        homes.append(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        pass
    return [h for h in dict.fromkeys(homes) if h and h != "/"]


def path_credential_category(path, is_dir=False):
    """The credential category of a path from its text alone (absolute, or relative to a repository
    or a home directory), or None. Never touches the file system."""
    low = path.replace(os.sep, "/").lower()
    for root, why in CREDENTIAL_RULES["roots"].items():
        if under(low, root) or (low.startswith(root) and "/" in low[len(root):]):
            return why
    parts = [c for c in low.split("/") if c not in ("", ".")]
    if not parts:
        return None
    for seq, why in _CRED_TREES:
        n = len(seq)
        for i in range(len(parts) - n + 1):
            if tuple(parts[i:i + n]) == seq and (is_dir or i + n < len(parts)):
                return why
    for c in (parts if is_dir else parts[:-1]):
        for rx, why in _CRED_DIR_RES:
            if rx.search(c):
                return why
    if is_dir:
        return None
    for seq, why in _CRED_FILES:
        if len(parts) >= len(seq) and tuple(parts[-len(seq):]) == seq:
            return why
    name = parts[-1]
    names = [name] + [name[:-len(t)] for t in CREDENTIAL_RULES["template_suffixes"]
                      if name.endswith(t) and len(name) > len(t)]
    for n in names:
        if n in CREDENTIAL_RULES["names"]:
            return CREDENTIAL_RULES["names"][n]
        for suffix, why in CREDENTIAL_RULES["suffixes"].items():
            if n.endswith(suffix) and n != suffix:
                return why
        for rx, why in _CRED_NAME_RES:
            if rx.search(n):
                return why
    return None


def credential_category(path):
    """The credential category of a local path, or None. Opens nothing; stat() at most."""
    shown = os.path.normpath(os.path.abspath(path))
    for p in (shown, os.path.realpath(shown)):
        why = path_credential_category(p)
        if why:
            return why
    for env, why in CREDENTIAL_RULES.get("env_paths", {}).items():   # the file NETRC names
        named = os.environ.get(env)
        if named:
            na = os.path.abspath(named)
            if {shown.lower(), os.path.realpath(shown).lower()} & {na.lower(), os.path.realpath(na).lower()}:
                return why
    try:
        st = os.stat(shown)
    except OSError:
        return None
    if st.st_nlink > 1:
        for rel in (os.path.join(h, r) for h in credential_homes() for r in CREDENTIAL_RULES["known_in_home"]):
            try:
                known = os.stat(rel)
            except OSError:
                continue
            if (known.st_dev, known.st_ino) == (st.st_dev, st.st_ino):
                return "hard link to a credential file"
    return None


class DiffParseError(Exception):
    """A diff whose paths cannot be read unambiguously: it is refused, never guessed at (KTA-149)."""


_ESCAPES = {b"n": b"\n", b"t": b"\t", b'"': b'"', b"\\": b"\\", b"a": b"\a", b"b": b"\b",
            b"f": b"\f", b"r": b"\r", b"v": b"\v"}


def _git_unquote(raw):
    """A path as git writes it in a diff header: plain, or one C-quoted string with octal escapes.
    Anything else (an unterminated quote, a bad escape, text after the closing quote) raises."""
    if not raw.startswith(b'"'):
        return raw.decode("utf-8", "surrogateescape")
    out, i = bytearray(), 1
    while i < len(raw):
        c = raw[i:i + 1]
        if c == b'"':
            if raw[i + 1:]:
                raise DiffParseError("text after a quoted path")
            return bytes(out).decode("utf-8", "surrogateescape")
        if c == b"\\":
            nxt = raw[i + 1:i + 2]
            if re.fullmatch(rb"[0-7]{3}", raw[i + 1:i + 4]):
                out.append(int(raw[i + 1:i + 4], 8)); i += 4; continue
            if nxt not in _ESCAPES:
                raise DiffParseError("a bad escape in a quoted path")
            out += _ESCAPES[nxt]; i += 2; continue
        out += c; i += 1
    raise DiffParseError("an unterminated quoted path")


def _split_quoted_pair(rest):
    """Two C-quoted (or one quoted, one plain) paths of a `diff --git` line."""
    paths, i = [], 0
    while i < len(rest):
        if rest[i:i + 1] == b'"':
            j = i + 1
            while j < len(rest) and rest[j:j + 1] != b'"':
                j += 2 if rest[j:j + 1] == b"\\" else 1
            if j >= len(rest):
                raise DiffParseError("an unterminated quoted path")
            paths.append(_git_unquote(rest[i:j + 1])); i = j + 1
            if rest[i:i + 1] not in (b" ", b""):
                raise DiffParseError("text after a quoted path")
        else:
            j = rest.find(b" ", i) if paths == [] else len(rest)
            j = len(rest) if j == -1 else j
            paths.append(_git_unquote(rest[i:j])); i = j
        if rest[i:i + 1] == b" ":
            i += 1
    if len(paths) != 2:
        raise DiffParseError("a diff --git line without exactly two paths")
    return paths


def _diff_git_candidates(rest):
    """Every path a `diff --git a/X b/Y` line can mean. Unquoted paths with spaces can be split in more
    than one place; all splits are returned so that each is checked (an ambiguous line is never
    narrowed to a guess)."""
    if b'"' in rest:
        return _split_quoted_pair(rest)
    if not rest.startswith(b"a/"):
        raise DiffParseError("a diff --git line that does not start with a/")
    cands = []
    for m in re.finditer(rb" b/", rest):
        left, right = rest[:m.start()], rest[m.start() + 1:]
        cands += [left.decode("utf-8", "surrogateescape"), right.decode("utf-8", "surrogateescape")]
    if not cands:
        raise DiffParseError("a diff --git line without a b/ path")
    return cands


_HEADER_PATH = re.compile(rb"^(?:(?:rename|copy) (?:from|to) (.*)|(?:---|\+\+\+) (.*))$")


def diff_paths(data):
    """Every path a Git diff names, from its `diff --git`, rename/copy and ---/+++ lines, with a/ and
    b/ prefixes removed. Raises DiffParseError when any of them cannot be read unambiguously."""
    names = []
    for line in data.split(b"\n"):
        if line.startswith(b"diff --git "):
            got = _diff_git_candidates(line[len(b"diff --git "):])
        elif line.startswith((b"rename ", b"copy ", b"--- ", b"+++ ")):
            m = _HEADER_PATH.match(line)
            if not m:
                continue  # "--- " inside a hunk is content, matched only at the header form below
            raw = (m.group(1) if m.group(1) is not None else m.group(2)).split(b"\t")[0]
            got = [_git_unquote(raw)]
        else:
            continue
        for n in got:
            if n == "/dev/null":
                continue
            names.append(n[2:] if n[:2] in ("a/", "b/") else n)
    return list(dict.fromkeys(names))


def diff_protected_paths(data):
    """Each protected credential path a Git diff names (either side of a change, rename or copy), with
    its category. Raises DiffParseError for a diff whose paths are malformed or ambiguous."""
    hits = []
    for name in diff_paths(data):
        why = path_credential_category(name)
        if why and name not in (p for p, _ in hits):
            hits.append((name, why))
    return hits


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
        cred = credential_category(path)
        if claude_private(path):  # before anything that opens the file
            why = "Claude Code session transcript or tool result"
        elif cred:  # likewise
            why = f"credential file ({cred}): never opened (KTA-149)"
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


def run_tool(cmd, env=None):
    """(stdout, stderr, "") on success, or (None, None, why it failed)."""
    try:
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env)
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

    def files(self, pr):
        """The pull request's complete changed-file list from the forge's files API (prr), before any
        raw diff is fetched. Refused when it is incomplete, cut off at the cap, or unverifiable (KTA-149)."""
        prr = self.prr
        try:
            ref = prr.PullRef(pr["host"], pr["owner"], pr["repo"], pr["number"])
            meta, files = prr.fetch_pull(prr.make_api(ref, "anonymous-first", no_input=True), ref)
        except Exception as exc:
            raise ForgeError(f"its changed-file list could not be read: {exc or type(exc).__name__}") from None
        want = meta.get("changed_files") if isinstance(meta, dict) else None
        if not isinstance(want, int) or isinstance(want, bool):
            raise ForgeError("its changed-file list cannot be verified: the forge gives no file count")
        if not isinstance(files, list) or len(files) != want:
            raise ForgeError(f"its changed-file list is incomplete ({len(files) if isinstance(files, list) else 0} "
                             f"of {want}), so it cannot be checked for credential files")
        if len(files) >= getattr(prr, "GITHUB_FILES_CAP", 3000):
            raise ForgeError("its changed-file list reaches the forge's limit and may be cut off")
        names = []
        for f in files:
            for k in ("filename", "previous_filename"):
                v = f.get(k) if isinstance(f, dict) else None
                if k == "filename" and not (isinstance(v, str) and v):
                    raise ForgeError("its changed-file list has an entry without a usable file name")
                if isinstance(v, str) and v:
                    names.append(v)
        return names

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
                      **{k: d.get(k) for k in ("changed_files", "additions", "deletions")})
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


@contextlib.contextmanager
def private_out():
    """A new, empty directory for one tool's output, so it can neither replace nor pass off a file.

    It is <new directory>/tmp, because gather writes to $HOME/tmp; both go when the tool is done.
    """
    with tempfile.TemporaryDirectory(prefix=".gather-", dir=tmp_dir()) as home:
        out = os.path.join(home, "tmp")
        os.mkdir(out, 0o700)
        yield out


def take(out_dir):
    """The bytes of the one file a tool left in its private output directory."""
    names = os.listdir(out_dir)
    path = os.path.join(out_dir, names[0]) if len(names) == 1 else ""
    if not path or os.path.islink(path) or not os.path.isfile(path):
        raise ForgeError(f"the tool did not write exactly one new file (it left {len(names)})")
    data = Path(path).read_bytes()
    if not data:
        raise ForgeError("the tool wrote an empty file")
    return data


def session_bundle(stage, key, chosen):
    cmd = ["gather", "--non-interactive", "--dir", "/", "--output", f"{key}-session-bundle.md",
           "--title", f"{key} session bundle"]
    for f in chosen:
        cmd += ["--file", f]
    with private_out() as out_dir:
        out, _, why = run_tool(cmd, dict(os.environ, HOME=os.path.dirname(out_dir)))
        if out is None:
            raise ForgeError(why)
        data = take(out_dir)
    lines = set(data.decode("utf-8", "replace").splitlines())
    lost = [f for f in chosen if f"## {f}" not in lines]
    if lost:
        raise ForgeError(f"gather's bundle does not have {', '.join(lost)}")
    return data


def cut_short(section):
    """What is missing from one file's part of a diff that git apply does not notice, or None."""
    head = re.split(rb"^(?:@@ |GIT binary patch$|Binary files )", section, maxsplit=1, flags=re.M)
    body, head = len(head) > 1, head[0]

    def has(start):
        return re.search(rb"^" + start, head, re.M)
    if has(rb"old mode ") and not has(rb"new mode "):
        return "its new mode"
    index = re.search(rb"^index ([0-9a-f]+)\.\.([0-9a-f]+)", head, re.M)
    similar = re.search(rb"^similarity index (\d+)%", head, re.M)
    if not index:
        if has(rb"(?:new|deleted) file mode ") or (similar and similar[1] != b"100"):
            return "its index line"
    elif not body and index[1] != index[2]:
        # Only adding or deleting an empty file changes the blob and has no body.
        zero = [i for i in index.groups() if not i.strip(b"0")]
        empty = [i for i in index.groups() if any(e.startswith(i) for e in EMPTY_BLOBS)]
        if not (zero and empty):
            return "its content"
    if re.search(rb"^GIT binary patch$", section, re.M) and len(
            re.findall(rb"^(?:literal|delta) \d+$", section, re.M)) != 2:
        return "part of its binary patch"
    return None


def check_diff(data, pr):
    """Raise ForgeError unless data is a whole patch that agrees with the forge's own counts."""
    want = [pr.get(k) for k in ("changed_files", "additions", "deletions")]
    if any(isinstance(n, bool) or not isinstance(n, int) for n in want):
        raise ForgeError("the diff cannot be verified: the forge did not count its files, additions "
                         "and deletions")
    if not data and want == [0, 0, 0]:
        return  # the pull request changes nothing
    if data and not data.startswith(b"diff --git "):
        raise ForgeError("not a Git diff: " + " ".join(data[:200].decode("utf-8", "replace").split()))
    if not data.endswith(b"\n"):
        raise ForgeError("the diff is empty" if not data else "the diff is cut off in its last line")
    # --numstat reads the whole patch and changes nothing. No repository or configuration is used.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, LC_ALL="C")
    try:
        proc = subprocess.run(["git", "apply", "--numstat", "-z"], input=data, capture_output=True,
                              cwd="/", env=env, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ForgeError(f"the diff cannot be verified: git apply: {type(exc).__name__}") from None
    if proc.returncode != 0:
        why = " ".join(proc.stderr[:200].decode("utf-8", "replace").split())
        raise ForgeError(f"the diff is not a whole patch: {why or 'git apply refused it'}")
    counts = [rec.split(b"\t", 2) for rec in proc.stdout.split(b"\0") if rec]
    # git gives "-" for a binary file, which the forges count as no lines.
    got = [len(counts)] + [sum(int(c[i]) for c in counts if c[i] != b"-") for i in (0, 1)]
    sections = re.split(rb"^(?=diff --git )", data, flags=re.M)[1:]
    for what, n, m in zip(("files", "additions", "deletions"), got, want):
        if n != m:
            raise ForgeError(f"the diff has {n} {what} and the pull request has {m}")
    if len(sections) != got[0]:
        raise ForgeError(f"the diff names {len(sections)} files and git reads {got[0]}")
    for section in sections:
        lost = cut_short(section)
        if lost:
            name = section.split(b"\n", 1)[0].decode("utf-8", "replace")
            raise ForgeError(f"the diff is cut off: \"{name}\" lacks {lost}")


def _refuse_protected(hits):
    raise ForgeError("refused: the pull request touches protected credential file(s), so its diff "
                     "is not collected (KTA-149): " + "; ".join(f"{p} ({why})" for p, why in hits))


def full_diff(forge, pr):
    """The forge's full diff, only after a complete changed-file preflight found no protected path, and
    only if the diff itself names no protected path and no file the preflight did not list (KTA-149).
    A refused diff is dropped in memory: it is never written, bundled or passed on."""
    names = forge.files(pr)
    hits = [(n, w) for n in dict.fromkeys(names) for w in [path_credential_category(n)] if w]
    if hits:
        _refuse_protected(hits)
    data = forge.diff(pr)
    try:
        hits = diff_protected_paths(data)
        unlisted = [n for n in diff_paths(data) if n not in set(names)]
    except DiffParseError as exc:
        del data
        raise ForgeError(f"refused: its diff cannot be read unambiguously ({exc}), so it is not collected "
                         "(KTA-149)") from None
    if hits:
        del data
        _refuse_protected(hits)
    if unlisted:
        del data
        raise ForgeError(f"refused: its diff names {len(unlisted)} file(s) the forge's file list does not, "
                         "so it is not collected (KTA-149)")
    check_diff(data, pr)
    return data


# prgather and prdiff have no output option: they write to their OUT_DIR, ~/tmp, under a name that
# repeats within a minute, and replace what is there. This runs one with OUT_DIR set elsewhere.
RUN_IN = """
import importlib.machinery, importlib.util, os, sys
path, out = sys.argv[1:3]
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("gather_tool", path)
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("gather_tool", loader))
sys.modules["gather_tool"] = tool
loader.exec_module(tool)
if getattr(tool, "OUT_DIR", None) != os.path.join(os.path.expanduser("~"), "tmp"):
    sys.exit("its output directory cannot be set, so it was not run")
tool.OUT_DIR = out
sys.argv = [path] + sys.argv[3:]
sys.exit(tool.main())
"""


def extra(tool, pr):
    """The output of prgather or prdiff for one open pull request."""
    if not pr or not pr["eligible"] or pr["state"] != "open":
        raise ForgeError("only for an open pull request this run includes")
    path = shutil.which(tool)
    if not path:
        raise ForgeError(f"{tool} is not on PATH")
    with private_out() as out_dir:
        out, _, why = run_tool([sys.executable, "-I", "-c", RUN_IN, os.path.realpath(path), out_dir,
                                "--no-input", pr["url"]])
        if out is None:
            raise ForgeError(f"{tool}: {why}")
        return take(out_dir)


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
