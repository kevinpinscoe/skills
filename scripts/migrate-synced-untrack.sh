#!/usr/bin/env bash
# migrate-synced-untrack.sh — per-host migration for AI-189 (v2, reviewed in AI-190; procedure in RUNBOOK.md).
#
# What it does: brings one skills checkout (Linux) past the merged pull request that stops Git
# tracking synced/, without Git ever deleting, moving or rewriting a file under synced/.
#
# Why it exists: an ordinary `git pull` of that merge deletes every tracked file under synced/
# on a clean receiving checkout (the FLDW is one: the untrack commit is made in a worktree and
# merged on the forge), and refuses on a checkout whose manifest.json Claude Code has modified.
#
# How (v2, "index-only transition"): synced/ is never moved. The script
#   A. fast-forwards to the commit just before the untrack merge, only if nothing in that range
#      touches synced/ (ordinary, safe);
#   B. makes the untrack transition in the index only: `git rm -r --cached synced`, writes the
#      new .gitignore from the merge, proves the index now equals the merge's tree, and moves
#      main with a compare-and-swap `git update-ref` (no checkout, no merge, no reset);
#   C. fast-forwards over anything merged after it, only if none of it touches synced/.
# Before that it takes a private, verified backup of synced/ and of the rest of the working
# tree; afterwards it verifies the whole working tree against the pre-migration baseline.
#
# Subcommands (all Linux only):
#   inspect  --repo DIR [--target REV] [--no-fetch]              read-only plan; 0 ready, 3 human, 4 nothing to do
#   guard    install|remove|status --repo DIR                    block ordinary pulls until migrated
#   backup   --repo DIR [--backup-root DIR]                      private, verified backup only
#   migrate  --repo DIR [--backup-root DIR] [--target REV] [--no-fetch] [--allow-running-claude]
#   recover  --repo DIR [--undo] [--allow-running-claude]        finish (default) or undo an interrupted run
#   restore  --backup DIR --repo DIR                             put back missing synced/ entries; never overwrites
#   snapshot DIR OUT | verify-snapshot DIR SNAP                    metadata + content snapshots
#
# Exit codes: 0 ok, 1 verification failed, 2 usage/precondition error, 3 stopped for a human
# (nothing unsafe was done; the message says what state the checkout is in), 4 nothing to do.
# It never resets the working tree, stashes, cleans, force-checks-out, moves synced/, deletes a
# file, or removes a Git lock file.

set -Eeuo pipefail
umask 077
export LC_ALL=C   # sort, comm and awk must agree on one collation on every host

# Run from a private copy: phases A and C can update this very file in the checkout, and bash
# reads scripts incrementally.
if [ -z "${AI189_REEXEC:-}" ]; then
  self=$(mktemp "${TMPDIR:-/tmp}/ai189-migrate.XXXXXX")
  cp -- "$0" "$self"
  AI189_REEXEC=$self exec bash "$self" "$@"
fi
trap 'rm -f -- "$AI189_REEXEC"' EXIT

CLAUDE_PROC=${AI189_CLAUDE_PROC:-claude}   # process name to treat as Claude Code (test seam)
GUARD_REF=refs/heads/AI-189-guard--run-scripts-migrate-synced-untrack-first

die()  { echo "ERROR: $*" >&2; exit 2; }
stop() { echo "STOP (needs Kevin): $*" >&2; exit 3; }
say()  { echo "== $*"; }

[ "$(uname -s)" = Linux ] || die "Linux only (the work Mac uses the procedure in the proposal)"

# ------------------------------------------------------------------ snapshots
# OUT.meta : type mode uid gid mtime(ns) size link path   (dir size and symlink mode masked)
# OUT.sha  : sha256 of every regular file
# OUT.acl  : getfacl -R -P (when getfacl exists)   OUT.xattr : user.*/trusted.* xattrs (when getfattr exists)
# OUT.label: SELinux context (in-place comparisons only; labels follow location, so not for backups)
snapshot() { # DIR OUT [EXCLUDE_TOPLEVEL...]
  local dir=$1 out=$2; shift 2
  local prune=(-path ./.git)
  for x in "$@"; do prune+=(-o -path "./$x"); done
  ( cd "$dir" && find . \( "${prune[@]}" \) -prune -o -printf '%y\t%m\t%U\t%G\t%T@\t%s\t%l\t%p\n' \
      | awk -F'\t' 'BEGIN{OFS="\t"} $1=="d"{$6="-"} $1=="l"{$2="-"} {print}' | LC_ALL=C sort -t$'\t' -k8 ) > "$out.meta"
  ( cd "$dir" && find . \( "${prune[@]}" \) -prune -o -type f -print0 | LC_ALL=C sort -z \
      | xargs -0 -r sha256sum ) > "$out.sha"
  : > "$out.acl"; : > "$out.xattr"; : > "$out.label"
  if command -v getfacl >/dev/null; then
    ( cd "$dir" && find . \( "${prune[@]}" \) -prune -o ! -type l -print0 | LC_ALL=C sort -z \
        | xargs -0 -r getfacl -P -n -E 2>/dev/null ) > "$out.acl" || true
  fi
  if command -v getfattr >/dev/null; then
    ( cd "$dir" && find . \( "${prune[@]}" \) -prune -o -print0 | LC_ALL=C sort -z \
        | xargs -0 -r getfattr -h -d -m '^(user|trusted)\.' 2>/dev/null ) > "$out.xattr" || true
  fi
  if [ -e /sys/fs/selinux/enforce ]; then
    ( cd "$dir" && find . \( "${prune[@]}" \) -prune -o -printf '%Z\t%p\n' | LC_ALL=C sort -t$'\t' -k2 ) > "$out.label"
  fi
}
# Compare two snapshots. MODE: full | nodirmtime | nolabel. Prints differing paths.
compare_snapshots() { # A B MODE
  local a=$1 b=$2 mode=$3 rc=0 f
  local mask='{print}'
  case $mode in nodirmtime) mask='BEGIN{FS=OFS="\t"} $1=="d"{$5="-"} {print}' ;; esac
  diff <(awk "$mask" "$a.meta") <(awk "$mask" "$b.meta") >/dev/null || rc=1
  for f in sha acl xattr; do cmp -s "$a.$f" "$b.$f" || rc=1; done
  if [ "$mode" != nolabel ]; then cmp -s "$a.label" "$b.label" || rc=1; fi
  return $rc
}
diff_paths() { # A B MODE -> list of differing paths
  local a=$1 b=$2 mode=$3 mask='{print}'
  case $mode in nodirmtime) mask='BEGIN{FS=OFS="\t"} $1=="d"{$5="-"} {print}' ;; esac
  { diff <(awk "$mask" "$a.meta") <(awk "$mask" "$b.meta") | grep -E '^[<>]' | awk -F'\t' '{print $8}'
    diff "$a.sha" "$b.sha" | grep -E '^[<>]' | sed -E 's/^[<>] [0-9a-f]+  //'
  } | LC_ALL=C sort -u
}

# ------------------------------------------------------------------ helpers
ancestors() { local p=$$; while [ "${p:-1}" -gt 1 ]; do printf ' %s ' "$p"; p=$(ps -o ppid= -p "$p" | tr -d ' '); done; }
claude_check() { # refuse while another Claude Code process could sync into synced/
  [ "${ALLOW_CLAUDE:-0}" = 1 ] && { echo "note: --allow-running-claude given; concurrent changes will be reported"; return 0; }
  local anc others=""; anc=$(ancestors)
  for p in $(pgrep -u "$(id -u)" -x "$CLAUDE_PROC" || true); do
    case "$anc" in *" $p "*) ;; *) others+=" $p" ;; esac
  done
  [ -z "$others" ] || stop "Claude Code is running (pids:$others) and could sync into synced/ during the
migration. Quit those sessions (including remote-control) and re-run, or pass --allow-running-claude."
}
git_busy() {
  local g=$1
  for f in index.lock MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply BISECT_LOG; do
    [ -e "$g/$f" ] && { echo "$f"; return 0; }
  done; return 1
}
open_repo() {
  git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1 || die "$REPO is not a git repository"
  cd "$REPO"; TOP=$(git rev-parse --show-toplevel); cd "$TOP"
  GITDIR=$(git rev-parse --absolute-git-dir)
  [ "$GITDIR" = "$(cd "$(git rev-parse --git-common-dir)" && pwd -P)" ] \
    || die "run this in the primary checkout, not in a linked worktree"
  JOURNAL=$GITDIR/ai-189-migrate.journal
}
take_lock() {
  command -v flock >/dev/null || die "flock is required"
  exec 9>"$GITDIR/ai-189-migrate.lock"
  # wait briefly: Git children of a run that was just killed may still hold the lock
  flock -w 5 9 || stop "another migration (or recover) is running against $TOP"
}
private_unique_dir() { # ROOT -> creates ROOT/<ts>-<host>-<pid>, refuses inside the checkout
  local root=$1 real d
  real=$(realpath -m -- "$root")
  case "$real/" in "$(cd "$TOP" && pwd -P)/"*|"$GITDIR/"*) die "backup root $real is inside the checkout" ;; esac
  mkdir -p -- "$real"; real=$(cd "$real" && pwd -P)
  d="$real/$(date -u +%Y%m%dT%H%M%SZ)-$(hostname -s)-$$"
  mkdir -m 0700 -- "$d" || die "backup directory $d already exists or cannot be created"
  echo "$d"
}
journal_set() { # KEY VALUE (atomic rewrite)
  local tmp="$JOURNAL.tmp"
  { [ -f "$JOURNAL" ] && grep -v "^$1=" "$JOURNAL" || true; echo "$1=$2"; } > "$tmp"
  sync -- "$tmp" 2>/dev/null || true; mv -f -- "$tmp" "$JOURNAL"
}
journal_get() { [ -f "$JOURNAL" ] && sed -n "s/^$1=//p" "$JOURNAL" | tail -1; }

do_backup() { # -> sets BK; backs up synced/ and the rest of the working tree, verified by extraction
  BK=$(private_unique_dir "$BACKUP_ROOT")
  say "backup -> $BK"
  snapshot . "$BK/baseline" ai-wt
  git status --porcelain=v1 -uall > "$BK/status-before"
  git rev-parse HEAD > "$BK/head-before"; git for-each-ref > "$BK/refs-before"
  local tarflags=(--format=posix --numeric-owner --preserve-permissions --acls --xattrs)
  if [ -d synced ]; then
    snapshot synced "$BK/synced"
    tar --create --file "$BK/synced.tar" "${tarflags[@]}" synced
  fi
  tar --create --file "$BK/worktree.tar" "${tarflags[@]}" --exclude=./.git --exclude=./ai-wt --exclude=./synced .
  chmod 0600 "$BK"/*
  # the content must not have changed while it was archived
  if [ -d synced ]; then
    snapshot synced "$BK/synced-after"
    compare_snapshots "$BK/synced" "$BK/synced-after" full \
      || stop "synced/ changed while it was being backed up (a Claude Code sync?). Nothing was
migrated. Re-run when it is quiet. Backup kept at $BK"
  fi
  local v; v=$(mktemp -d "${TMPDIR:-/tmp}/ai189-verify.XXXXXX")
  if [ -d synced ]; then
    tar -xf "$BK/synced.tar" -C "$v" --preserve-permissions --acls --xattrs
    snapshot "$v/synced" "$BK/synced-extracted"
    compare_snapshots "$BK/synced" "$BK/synced-extracted" nolabel || { rm -rf "$v"; die "synced backup does not verify: $BK"; }
  fi
  mkdir "$v/wt"; tar -xf "$BK/worktree.tar" -C "$v/wt" --preserve-permissions --acls --xattrs
  snapshot "$v/wt" "$BK/wt-extracted"
  snapshot . "$BK/wt-live" ai-wt synced
  compare_snapshots "$BK/wt-live" "$BK/wt-extracted" nolabel || { rm -rf "$v"; die "worktree backup does not verify: $BK"; }
  rm -rf "$v"; chmod 0600 "$BK"/*
  local what="content, type, mode, owner, ns mtime, symlink targets"
  command -v getfacl >/dev/null && what+=", POSIX ACLs" || what+=" (ACLs NOT checked: no getfacl)"
  command -v getfattr >/dev/null && what+=", user xattrs" || what+=" (xattrs NOT checked: no getfattr)"
  echo "backup verified: $what"
}

# ------------------------------------------------------------------ plan
plan() { # sets HEAD0 T M B; exits 4/3 when there is nothing to do or a human is needed
  [ "$(git symbolic-ref --short -q HEAD || true)" = main ] || stop "checkout is not on main"
  local busy; busy=$(git_busy "$GITDIR") && stop "a Git operation is in progress or was interrupted ($busy). Inspect it; this script never removes Git lock files."
  [ "${NO_FETCH:-0}" = 1 ] || git fetch -q origin || die "git fetch failed"
  T=$(git rev-parse --verify -q "${TARGET:-origin/main}^{commit}") || die "target ${TARGET:-origin/main} not found"
  HEAD0=$(git rev-parse HEAD)
  if [ -n "$(git ls-tree --name-only "$T" -- synced)" ] || ! git show "$T:.gitignore" 2>/dev/null | grep -qx '/synced/'; then
    echo "the target still tracks synced/ (the untrack merge is not published yet)"; exit 4
  fi
  if [ -z "$(git ls-files -- synced)" ]; then
    echo "already migrated: synced/ is not tracked here. An ordinary 'git pull --ff-only' is safe."
    [ "$(git config --get branch.main.merge || true)" = "$GUARD_REF" ] && echo "the pull guard is still installed: run 'guard remove'"
    exit 4
  fi
  git merge-base --is-ancestor HEAD "$T" || stop "local commits not on the target: $(git log --oneline "$T..HEAD" | tr '\n' ';')"
  M=""; local c
  for c in $(git rev-list --first-parent --reverse "HEAD..$T"); do
    if [ -z "$(git ls-tree --name-only "$c" -- synced)" ]; then M=$c; break; fi
  done
  [ -n "$M" ] || die "could not find the untrack commit between HEAD and the target"
  B=$(git rev-parse "$M^1")
  git merge-base --is-ancestor HEAD "$B" || stop "HEAD is not an ancestor of the untrack merge's first parent"
  [ -z "$(git diff --name-only HEAD "$B" -- synced)" ] \
    || stop "commits before the untrack merge change synced/; a human decides: $(git log --oneline "HEAD..$B" -- synced | tr '\n' ';')"
  local bad
  bad=$(git diff --name-status "$B" "$M" | awk -F'\t' '!($2==".gitignore" && $1=="M") && !($2 ~ /^synced\// && $1=="D")')
  [ -z "$bad" ] || stop "the untrack merge changes more than .gitignore and synced/ deletions:
$bad"
  [ -z "$(git diff --name-only "$M" "$T" -- synced)" ] || stop "commits after the untrack merge touch synced/"
  # working tree: staged changes stop; modified tracked files outside synced/ are kept unless an
  # incoming commit touches them; untracked files are always kept.
  git diff --cached --quiet || stop "staged changes present: $(git diff --cached --name-only | tr '\n' ' ')"
  local incoming modified clash
  incoming=$(git diff --name-only HEAD "$T" -- . ':(exclude)synced')
  modified=$(git diff --name-only -- . ':(exclude)synced')
  clash=$(comm -12 <(echo "$incoming" | LC_ALL=C sort -u) <(echo "$modified" | LC_ALL=C sort -u) | sed '/^$/d')
  [ -z "$clash" ] || stop "locally modified files that incoming commits also change: $clash"
  echo "$modified" | grep -qx '.gitignore' && stop ".gitignore is modified locally"
  INCOMING=$incoming
  say "plan: HEAD $(git rev-parse --short HEAD) -> A: ff to $(git rev-parse --short "$B") -> B: untrack (index only) at $(git rev-parse --short "$M") -> C: ff to $(git rev-parse --short "$T")"
  say "local synced/ differences (kept, never discarded)"; git status --porcelain=v1 -- synced | head -20
  [ -n "$modified" ] && { say "unrelated local modifications (kept)"; echo "$modified"; }
  return 0
}

# ------------------------------------------------------------------ phases
on_signal() { trap - INT TERM HUP ERR
  echo "INTERRUPTED in phase $(journal_get phase). synced/ was never moved. State is recorded in $JOURNAL." >&2
  echo "Next: re-run with 'recover' to finish, or 'recover --undo' to return to the pre-migration index." >&2
  exit 3; }
on_error() { trap - INT TERM HUP ERR
  echo "A command failed in phase $(journal_get phase) (line $1). synced/ was never moved. State: $JOURNAL" >&2
  echo "Next: read the error above, then 'recover' to finish or 'recover --undo'." >&2
  exit 3; }

phase_a() { journal_set phase A
  [ "$(git rev-parse HEAD)" = "$B" ] || git merge --ff-only -q "$B"; }
phase_b() { journal_set phase B
  if [ "$(git rev-parse HEAD)" = "$B" ]; then
    git rm -r -q --cached --ignore-unmatch -- synced
    git restore --source="$M" --staged --worktree -- .gitignore
    [ "$(git write-tree)" = "$(git rev-parse "$M^{tree}")" ] || { journal_set note index-mismatch
      stop "index does not equal the untrack merge's tree; nothing committed to main. Use 'recover --undo'."; }
    git update-ref -m "AI-189: untrack synced/ (index-only transition)" refs/heads/main "$M" "$B"
  fi; }
phase_c() { journal_set phase C
  [ "$(git rev-parse HEAD)" = "$T" ] || git merge --ff-only -q "$T"; }

verify() { # compares against the baseline in $BK; returns 0/1
  local r=0 now
  journal_set phase VERIFY
  [ "$(git rev-parse HEAD)" = "$T" ] || { echo "FAIL HEAD is not the target" >&2; r=1; }
  [ -z "$(git ls-files -- synced)" ] || { echo "FAIL synced/ is tracked" >&2; r=1; }
  git diff --cached --quiet || { echo "FAIL index differs from HEAD" >&2; r=1; }
  local probe; probe=$(find synced -type f 2>/dev/null | head -1 || true)
  if [ -n "$probe" ]; then git check-ignore -q -- "$probe" || { echo "FAIL synced/ is not ignored" >&2; r=1; }; fi
  git status --porcelain=v1 -uall > "$BK/status-after"
  if ! diff <(grep -v -E '^.. synced/' "$BK/status-before") "$BK/status-after" > "$BK/status.diff"; then
    echo "FAIL git status differs from the baseline (other than synced/):" >&2; cat "$BK/status.diff" >&2; r=1
  fi
  if [ -d synced ] || [ -s "$BK/synced.meta" ]; then
    snapshot synced "$BK/synced-post"
    if ! compare_snapshots "$BK/synced" "$BK/synced-post" full; then
      local changed missing
      changed=$(diff_paths "$BK/synced" "$BK/synced-post" full)
      missing=$(comm -23 <(awk -F'\t' '{print $8}' "$BK/synced.meta" | LC_ALL=C sort) <(awk -F'\t' '{print $8}' "$BK/synced-post.meta" | LC_ALL=C sort))
      if [ -n "$missing" ]; then echo "FAIL entries missing from synced/: $missing" >&2; r=1
      elif [ "${ALLOW_CLAUDE:-0}" = 1 ]; then echo "NOTE synced/ changed during the migration by a concurrent writer (kept as is): $changed"
      else echo "FAIL synced/ differs from the baseline: $changed" >&2; r=1; fi
    fi
  fi
  snapshot . "$BK/wt-post" ai-wt synced
  local unexpected
  unexpected=$(comm -23 <(diff_paths "$BK/wt-live" "$BK/wt-post" nodirmtime | sed 's#^\./##' | sed '/^$/d') \
                        <( { echo .gitignore; echo "$INCOMING"
                             echo "$INCOMING" | while IFS= read -r p; do while [ "${p%/*}" != "$p" ]; do p=${p%/*}; echo "$p"; done; done
                           } | sed '/^$/d' | LC_ALL=C sort -u))
  [ -z "$unexpected" ] || { echo "FAIL unexpected working-tree changes: $unexpected" >&2; r=1; }
  return $r
}

finish() {
  if [ "$(git config --get branch.main.merge || true)" = "$GUARD_REF" ]; then
    git config branch.main.merge "$(git config --get ai189.guard.original || echo refs/heads/main)"
    git config --unset ai189.guard.original || true
    echo "pull guard removed: ordinary pulls work again"
  fi
  cp -- "$JOURNAL" "$BK/journal"; rm -f -- "$JOURNAL"
}

run_phases_and_verify() {
  trap on_signal INT TERM HUP; trap 'on_error $LINENO' ERR
  phase_a; phase_b; phase_c
  trap - INT TERM HUP ERR
  if verify; then finish; echo "MIGRATED OK (backup and evidence: $BK)"; exit 0
  else journal_set phase VERIFY-FAILED; echo "MIGRATION VERIFY FAILED: nothing was deleted; evidence $BK; journal kept" >&2; exit 1; fi
}

# ------------------------------------------------------------------ main
REPO=""; BACKUP_ROOT="$HOME/backups/skills-synced"; TARGET=""; NO_FETCH=0
ALLOW_CLAUDE=0; UNDO=0; BACKUP_DIR=""
cmd=${1:-}; shift || true
case "$cmd" in
  snapshot)        [ $# -ge 2 ] || die "snapshot DIR OUT"; snapshot "$@"; exit 0 ;;
  verify-snapshot) [ $# -ge 2 ] || die "verify-snapshot DIR SNAP [full|nodirmtime|nolabel]"
                   t=$(mktemp -d); snapshot "$1" "$t/now"; vm=${3:-full}
                   if compare_snapshots "$2" "$t/now" "$vm"; then echo OK; rm -rf "$t"; exit 0
                   else diff_paths "$2" "$t/now" "$vm" >&2; rm -rf "$t"; exit 1; fi ;;
  inspect|guard|backup|migrate|recover|restore) ;;
  *) die "usage: $0 {inspect|guard|backup|migrate|recover|restore|snapshot|verify-snapshot} ..." ;;
esac
sub=""
[ "$cmd" = guard ] && { sub=${1:-}; shift || true; }
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO=$2; shift 2 ;;            --backup-root) BACKUP_ROOT=$2; shift 2 ;;
    --target) TARGET=$2; shift 2 ;;        --no-fetch) NO_FETCH=1; shift ;;
    --allow-running-claude) ALLOW_CLAUDE=1; shift ;;
    --undo) UNDO=1; shift ;;               --backup) BACKUP_DIR=$2; shift 2 ;;
    *) die "unknown option $1" ;;
  esac
done
[ -n "$REPO" ] || die "--repo DIR is required (no default, so a test or typo can never act on a live checkout)"
open_repo

case "$cmd" in
  guard)
    cur=$(git config --get branch.main.merge || true)
    case "$sub" in
      status)  [ "$cur" = "$GUARD_REF" ] && echo installed || echo absent ;;
      install) [ "$cur" = "$GUARD_REF" ] && { echo "already installed"; exit 0; }
               [ -n "$(git ls-files -- synced)" ] || { echo "synced/ is not tracked: no guard needed"; exit 4; }
               git config ai189.guard.original "$cur"; git config branch.main.merge "$GUARD_REF"
               echo "installed: ordinary 'git pull' and /today now refuse this checkout until 'migrate' finishes" ;;
      remove)  [ "$cur" = "$GUARD_REF" ] || { echo "not installed"; exit 0; }
               git config branch.main.merge "$(git config --get ai189.guard.original || echo refs/heads/main)"
               git config --unset ai189.guard.original || true; echo removed ;;
      *) die "guard install|remove|status" ;;
    esac; exit 0 ;;
  inspect) [ -f "$JOURNAL" ] && stop "an interrupted migration is recorded in $JOURNAL; use 'recover'"
           plan; echo READY; exit 0 ;;
  backup)  take_lock; do_backup; echo "BACKUP OK $BK"; exit 0 ;;
  restore)
    take_lock; [ -n "$BACKUP_DIR" ] && [ -f "$BACKUP_DIR/synced.tar" ] || die "--backup DIR with synced.tar required"
    tar -xf "$BACKUP_DIR/synced.tar" --skip-old-files --preserve-permissions --acls --xattrs
    t=$(mktemp -d); snapshot synced "$t/now"
    # Directories that survived keep their current mtime (tar skips existing entries), so
    # directory mtimes are not part of the restore guarantee.
    if compare_snapshots "$BACKUP_DIR/synced" "$t/now" nodirmtime; then echo "RESTORED: synced/ matches the backup"; rm -rf "$t"; exit 0; fi
    echo "restored missing entries; these differ from the backup and were left as they are:" >&2
    diff_paths "$BACKUP_DIR/synced" "$t/now" nodirmtime >&2; rm -rf "$t"; exit 1 ;;
  migrate)
    take_lock
    [ -f "$JOURNAL" ] && stop "an interrupted migration is recorded in $JOURNAL; use 'recover'"
    claude_check; plan; do_backup
    git diff --name-only HEAD -- . ':(exclude)synced' > "$BK/modified-before"
    { echo "started=$(date -u +%FT%TZ)"; echo "head0=$HEAD0"; echo "B=$B"; echo "M=$M"; echo "T=$T"; echo "backup=$BK"
      echo "allow_claude=$ALLOW_CLAUDE"; } > "$JOURNAL.tmp"
    printf '%s\n' "$INCOMING" > "$BK/incoming"; mv -f "$JOURNAL.tmp" "$JOURNAL"
    run_phases_and_verify ;;
  recover)
    take_lock; [ -f "$JOURNAL" ] || { echo "no interrupted migration recorded"; exit 4; }
    busy=$(git_busy "$GITDIR") && stop "Git reports $busy. If no git process is running (pgrep -a git), a human removes it; this script never does."
    HEAD0=$(journal_get head0); B=$(journal_get B); M=$(journal_get M); T=$(journal_get T); BK=$(journal_get backup)
    INCOMING=$(cat "$BK/incoming"); [ "$ALLOW_CLAUDE" = 1 ] || ALLOW_CLAUDE=$(journal_get allow_claude)
    say "recorded: phase $(journal_get phase), HEAD $(git rev-parse --short HEAD), backup $BK"
    h=$(git rev-parse HEAD)
    if [ "$UNDO" = 1 ]; then
      git merge-base --is-ancestor "$h" "$B" || stop "main already moved past the untrack merge; undo would re-track synced/. Finish with 'recover' instead."
      git restore --staged --source=HEAD -- synced .gitignore
      git show "$M:.gitignore" | cmp -s - .gitignore && git restore --source=HEAD -- .gitignore
      cp -- "$JOURNAL" "$BK/journal-undone"; rm -f -- "$JOURNAL"
      echo "UNDONE: index back to HEAD $(git rev-parse --short HEAD); synced/ untouched; backup $BK"; exit 0
    fi
    claude_check
    git merge-base --is-ancestor "$HEAD0" "$h" && git merge-base --is-ancestor "$h" "$T" || stop "HEAD $h is outside the recorded migration range"
    run_phases_and_verify ;;
esac
