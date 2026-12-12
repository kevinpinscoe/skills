#!/usr/bin/env bash
# test-migrate-synced-untrack.sh — AI-189 harness v2 for scripts/migrate-synced-untrack.sh (AI-190).
#
# Builds throwaway Git repositories that model the skills repo, its forge and its hosts, then
# exercises the real workflow: PR1 (the migration script) and PR2 (the untrack change) are each
# made in an ai-wt/ worktree of the FLDW-model checkout and merged on the "forge" with a merge
# commit. Every live checkout, the FLDW included, is then a receiving checkout.
#
# S1–S11 keep the 46 checks of the v1 harness (S1 now runs in the PR worktree, S4b adds the FLDW
# as a receiver, S11 rollback runs last). S12–S21 add the coverage asked for in Kevin's review.
# Nothing outside the temporary directory is touched: global and system Git config and hooks are
# disabled for every git call, and "Claude Code" is a fake process name (AI189_CLAUDE_PROC).
#
# Usage: bash scripts/test-migrate-synced-untrack.sh [EVIDENCE_DIR]
# Exit status: 0 when every check passes, 1 when any fails; SKIP lines are not passes.

set -uo pipefail
umask 077
HERE=$(cd "$(dirname "$0")" && pwd)
MIG="$HERE/migrate-synced-untrack.sh"
EV=${1:-"$HOME/evidence/AI-189/$(date -u +%Y%m%dT%H%M%SZ)"}
mkdir -p "$EV"
exec > >(tee "$EV/harness.log") 2>&1

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=harness GIT_AUTHOR_EMAIL=harness@example.invalid
export GIT_COMMITTER_NAME=harness GIT_COMMITTER_EMAIL=harness@example.invalid
export AI189_CLAUDE_PROC=fakeclaude AI189_REAL_GIT
AI189_REAL_GIT=$(command -v git)
git() { command git -c core.hooksPath=/dev/null -c init.defaultBranch=main -c advice.detachedHead=false "$@"; }
export -f git

T=$(mktemp -d "${TMPDIR:-/tmp}/ai189-harness.XXXXXX"); trap '[ -n "${fc:-}" ] && kill "$fc" 2>/dev/null; rm -rf "$T"' EXIT
mkdir -p "$T/shim" "$T/bin"
# Sandbox HOME: any default path (backups, ~/.claude/skills) resolves inside $T, never the real home.
export HOME="$T/home"; mkdir -p "$HOME"
# Fault-injection shim: AI189_SHIM="<substring of the git arguments>|<fail|int|term|kill|write>"
cat > "$T/shim/git" <<'SHIM'
#!/usr/bin/env bash
if [ -n "${AI189_SHIM:-}" ]; then
  m=${AI189_SHIM%%|*}; a=${AI189_SHIM#*|}
  case " $* " in *"$m"*)
    case $a in
      fail) echo "shim: injected git failure: $*" >&2; exit 128 ;;
      kill) kill -KILL "$PPID"; exit 1 ;;
      int|term) kill -"${a^^}" "$PPID"; sleep 2; exit 1 ;;
      write) printf 'concurrent write\n' >> "$AI189_SHIM_FILE" ;;
    esac ;;
  esac
fi
exec "$AI189_REAL_GIT" "$@"
SHIM
chmod 0755 "$T/shim/git"; export PATH="$T/shim:$PATH"

pass=0; fail=0; skip=0
check() { # name expected observed
  if [ "$2" = "$3" ]; then echo "PASS  $1"; pass=$((pass+1))
  else echo "FAIL  $1 — expected [$2] observed [$3]"; fail=$((fail+1)); fi
}
skipc() { echo "SKIP  $1 — $2"; skip=$((skip+1)); }
ID=11111111-aaaa-4bbb-8ccc-000000000001_22222222-dddd-4eee-8fff-000000000002

seed_synced() { # DIR: write a Claude-like synced tree
  local d=$1/synced/$ID; mkdir -p "$d/docx/scripts" "$d/pdf"
  : > "$1/synced/.bucket-$ID"
  printf '{"lastUpdated": 1, "skills": [{"name": "docx", "updatedAt": "2026-12-01"}]}\n' > "$d/manifest.json"
  printf -- '---\nname: docx\n---\nbody v1\n' > "$d/docx/SKILL.md"
  printf '#!/usr/bin/env python3\nprint(1)\n' > "$d/docx/scripts/validate.py"; chmod 0755 "$d/docx/scripts/validate.py"
  printf 'pdf v1\n' > "$d/pdf/SKILL.md"; chmod 0644 "$d"/*/SKILL.md "$d/manifest.json" "$1/synced/.bucket-$ID"
  chmod 0755 "$1/synced" "$d" "$d/docx" "$d/docx/scripts" "$d/pdf"
}
claude_sync() { # DIR STAMP: what Claude Code does on every sync — rewrite metadata
  printf '{"lastUpdated": %s, "skills": [{"name": "docx", "updatedAt": "%s"}]}\n' "$2" "$2" \
    > "$1/synced/$ID/manifest.json"
  printf '%s\n' "$2" > "$1/synced/$ID/.last-complete-round"
}
clone() { git clone -q "$T/origin.git" "$1"; }
snapshot() { bash "$MIG" snapshot "$@"; }
vsnap() { bash "$MIG" verify-snapshot "$1" "$2" 2>/dev/null | tail -1; }
stamp() { grep -o '"lastUpdated": [0-9]*' "$1/synced/$ID/manifest.json" | grep -o '[0-9]*$'; }
mig() { bash "$MIG" "$@"; }
pr_merge() { # BRANCH TITLE: the forge merges a pull request with a merge commit, as Kevin does
  ( cd "$T/forge" && git fetch -q origin && git merge -q --no-ff "origin/$1" -m "Merge pull request: $2" \
      && git push -q origin main )
}

# ---------------------------------------------------------------- base: the repo as it is today
git init -q --bare "$T/origin.git"
clone "$T/seed"; cd "$T/seed"
mkdir -p daily-today; printf -- '---\nname: daily-today\n---\n' > daily-today/SKILL.md; printf 'readme\n' > README.md
printf '**/ai-wt/\nsynced/*/.last-complete-round\n' > .gitignore
seed_synced .; git add -A; git commit -qm "today: synced tracked"; git push -q origin main
OLD=$(git rev-parse HEAD)
clone "$T/forge"

HOSTS="fldw core offline ahead naive naive_dirty mac_repo mac_repo2 int_a int_bterm int_kill int_undo
       int_err int_c conc_lock conc_claude conc_write conc_nowarn st_unrel st_syn mod_unrel mod_clash
       mod_gi meta bkpath victim selfmod"
for h in $HOSTS; do clone "$T/$h"; done
for h in core offline naive_dirty int_a int_bterm int_kill int_undo int_err int_c conc_lock conc_claude \
         conc_write conc_nowarn st_unrel st_syn mod_unrel mod_clash mod_gi meta bkpath selfmod; do
  claude_sync "$T/$h" 2002          # dirty manifest, like the live hosts
done
claude_sync "$T/offline" 2003; claude_sync "$T/naive_dirty" 2004
claude_sync "$T/fldw" 2001; printf 'lane\n' > "$T/fldw/CHECKPOINT.md"   # FLDW: dirty + an unrelated untracked file
printf 'lane\n' > "$T/core/CHECKPOINT.md"                                 # core: KHC-134's untracked CHECKPOINT.md

echo; echo "### S12a PR1 (migration script) made in a worktree, merged on the forge, pulled normally"
cd "$T/fldw"; git worktree add -q ai-wt/AI-PR1 -b AI-PR1 origin/main
( cd ai-wt/AI-PR1 && mkdir -p scripts && cp "$MIG" scripts/migrate-synced-untrack.sh \
  && git add scripts && git commit -qm "scripts: add migrate-synced-untrack.sh" && git push -q origin AI-PR1 )
pr_merge AI-PR1 "AI-PR1"; PR1=$(git -C "$T/forge" rev-parse HEAD)
pr1_ok=0
for h in fldw core offline int_bterm int_kill int_undo int_err int_c conc_lock conc_claude conc_write \
         conc_nowarn st_unrel st_syn mod_unrel mod_clash mod_gi meta bkpath victim selfmod; do
  if ( cd "$T/$h" && git pull -q --ff-only ) > "$EV/S12-pull-$h.log" 2>&1; then pr1_ok=$((pr1_ok+1)); else echo "PR1 pull failed on $h"; fi
done
check "S12 PR1 fast-forwards on all 21 receiving checkouts with dirty manifests" 21 "$pr1_ok"
check "S12 PR1 pull kept core's dirty manifest" 2002 "$(stamp "$T/core")"
check "S12 migration script present on core before PR2 exists" 1 "$([ -f "$T/core/scripts/migrate-synced-untrack.sh" ] && echo 1 || echo 0)"
for h in fldw core offline; do mig guard install --repo "$T/$h" >/dev/null; done
check "S12 guard installed on fldw, core, offline" "installed installed installed" \
  "$(for h in fldw core offline; do mig guard status --repo "$T/$h"; done | tr '\n' ' ' | sed 's/ $//')"

echo; echo "### S1 PR2 (untrack) made in the FLDW's ai-wt worktree, not in the live checkout"
cd "$T/fldw"; git worktree add -q ai-wt/AI-PR2 -b AI-PR2 origin/main; cd ai-wt/AI-PR2
snapshot synced "$T/wt-pre"
sed -i '/^synced\/\*\/.last-complete-round$/d' .gitignore; printf '/synced/\n' >> .gitignore
git rm -r -q --cached synced; git add .gitignore; git commit -qm "untrack synced/"; git push -q origin AI-PR2
WTC=$(git rev-parse HEAD)
check "S1 nothing under synced/ tracked" "" "$(git ls-files synced)"
check "S1 working tree clean" "" "$(git status --porcelain=v1 -uall)"
check "S1 local synced/ byte-identical with same metadata" OK "$(vsnap synced "$T/wt-pre")"
mkdir -p "synced/$ID/new-skill"; echo x > "synced/$ID/new-skill/SKILL.md"
check "S1 a newly synced file is ignored" 0 "$(git check-ignore -q "synced/$ID/new-skill/SKILL.md"; echo $?)"
check "S1 root anchor: nested foo/synced/ is NOT ignored" 1 "$(git check-ignore -q foo/synced/x; echo $?)"
check "S1 the untrack commit touches only synced/ and .gitignore" ".gitignore synced" \
  "$(git diff --name-only "$PR1" "$WTC" | cut -d/ -f1 | sort -u | tr '\n' ' ' | sed 's/ $//')"
pr_merge AI-PR2 "AI-PR2"; UNTRACK=$(git -C "$T/forge" rev-parse HEAD)
check "S12 the untrack lands as a forge merge commit (2 parents)" 2 "$(git -C "$T/forge" rev-list --parents -n1 "$UNTRACK" | wc -w | awk '{print $1-1}')"
cd "$T/fldw"; git fetch -q
check "S12 the FLDW live checkout still tracks synced/ after the merge: it is a receiver" 1 \
  "$([ -n "$(git ls-files synced)" ] && echo 1 || echo 0)"

echo; echo "### S2 naive 'git pull --ff-only' on a clean receiving host deletes Claude's files"
cd "$T/naive"; git pull -q --ff-only origin main
check "S2 naive pull succeeded" "$UNTRACK" "$(git rev-parse HEAD)"
check "S2 naive pull DELETED the synced files (the failure the procedure prevents)" 0 \
  "$(find synced -type f 2>/dev/null | wc -l)"

echo; echo "### S3 naive pull on a host with a dirty manifest is refused"
cd "$T/naive_dirty"; git pull -q --ff-only origin main >/dev/null 2>&1; rc=$?
check "S3 naive pull refused (non-zero)" 1 "$([ $rc -ne 0 ] && echo 1 || echo 0)"
check "S3 HEAD unchanged after refusal" "$OLD" "$(git rev-parse HEAD)"

echo; echo "### S13 the pull guard stops ordinary pulls and /today before migration"
cd "$T/core"; snapshot synced "$T/core-pre"
git pull -q >/dev/null 2>&1; rc=$?
check "S13 plain 'git pull' refused" 1 "$([ $rc -ne 0 ] && echo 1 || echo 0)"
git pull -q --ff-only >/dev/null 2>&1; rc=$?
check "S13 'git pull --ff-only' refused" 1 "$([ $rc -ne 0 ] && echo 1 || echo 0)"
check "S13 HEAD unchanged" "$PR1" "$(git rev-parse HEAD)"
check "S13 synced/ intact after the refused pulls" OK "$(vsnap synced "$T/core-pre")"
# /today step 5, literally: fetch, resolve @{u}, skip when there is no upstream
today=$(git fetch --prune -q && { git rev-parse --abbrev-ref --symbolic-full-name '@{u}' >/dev/null 2>&1 \
          && git pull --ff-only -q && echo pulled || echo skipped; })
check "S13 /today step 5 reports the repo as skipped" skipped "$today"
check "S13 fetch still works (origin/main is the untrack tip)" "$UNTRACK" "$(git rev-parse origin/main)"

echo; echo "### S4 recommended procedure on core (dirty manifest, guard installed, KHC-134 CHECKPOINT.md)"
mig inspect --repo "$T/core" >/dev/null 2>&1; check "S4 inspect says ready" 0 $?
mig migrate --repo "$T/core" --backup-root "$T/bk-core" > "$EV/S4-migrate.log" 2>&1; rc=$?
check "S4 migrate exit 0" 0 "$rc"
check "S4 HEAD = origin/main" "$UNTRACK" "$(git rev-parse HEAD)"
check "S4 core's own (newer) manifest preserved, not reverted" 2002 "$(stamp .)"
check "S4 every synced file byte-identical, same mode/owner/mtime" OK "$(vsnap synced "$T/core-pre")"
check "S4 tree clean apart from the pre-existing untracked CHECKPOINT.md" "?? CHECKPOINT.md" "$(git status --porcelain=v1 -uall)"
check "S4 executable bit and mode unchanged" "$(grep -F "docx/scripts/validate.py" "$T/core-pre.meta" | cut -f2)" "$(stat -c %a "synced/$ID/docx/scripts/validate.py")"
check "S4 backup archive exists and lists the manifest" 1 \
  "$(tar -tf "$T"/bk-core/*/synced.tar | grep -c "synced/$ID/manifest.json")"
mig migrate --repo "$T/core" --backup-root "$T/bk-core" >/dev/null 2>&1; rc=$?
check "S4 re-run is a no-op (exit 4, nothing to do)" 4 "$rc"
check "S13 guard removed by the successful migration" absent "$(mig guard status --repo "$T/core")"

echo; echo "### S4b the FLDW live checkout receives PR2 like any other host"
cd "$T/fldw"; snapshot synced "$T/fldw-pre"; snapshot ai-wt/AI-PR1 "$T/fldw-wt1-pre"
mig migrate --repo "$T/fldw" --backup-root "$T/bk-fldw" > "$EV/S4b-migrate.log" 2>&1; rc=$?
check "S4b FLDW migrate exit 0" 0 "$rc"
check "S4b FLDW HEAD = origin/main" "$UNTRACK" "$(git rev-parse HEAD)"
check "S4b FLDW synced/ byte-identical with metadata, dirty manifest kept" "OK 2001" "$(vsnap synced "$T/fldw-pre") $(stamp .)"
check "S4b FLDW unrelated untracked CHECKPOINT.md kept" "?? CHECKPOINT.md" "$(git status --porcelain=v1 -uall)"
check "S4b the PR1 worktree under ai-wt/ untouched" OK "$(vsnap ai-wt/AI-PR1 "$T/fldw-wt1-pre")"
git worktree remove ai-wt/AI-PR2; rc=$?
check "S12 PR2 worktree cleanup (git worktree remove) exit 0" 0 "$rc"
check "S12 live synced/ unaffected by the worktree cleanup" OK "$(vsnap synced "$T/fldw-pre")"

echo; echo "### S5 offline host catches up later, several commits behind (phase C non-empty)"
cd "$T/forge"; echo more >> daily-today/SKILL.md; git commit -qam "later skill change 1"
echo "# later revision" >> scripts/migrate-synced-untrack.sh; git commit -qam "later change to the migration script"
git push -q origin main; TIP=$(git rev-parse HEAD)
cd "$T/offline"; snapshot synced "$T/off-pre"
mig migrate --repo "$T/offline" --backup-root "$T/bk-off" > "$EV/S5-migrate.log" 2>&1; rc=$?
check "S5 migrate exit 0" 0 "$rc"
check "S5 HEAD = latest origin/main" "$(git rev-parse origin/main)" "$(git rev-parse HEAD)"
check "S5 synced preserved" OK "$(vsnap synced "$T/off-pre")"

echo; echo "### S6 host with an unpushed local synced/ commit stops for a human"
cd "$T/ahead"; claude_sync . 2006; git commit -qam "daily sync: synced update (unpushed)"
mig migrate --repo "$T/ahead" --backup-root "$T/bk-ahead" > "$EV/S6-migrate.log" 2>&1; rc=$?
check "S6 stops with exit 3" 3 "$rc"
check "S6 nothing changed (HEAD still the local commit)" "$(git rev-parse main)" "$(git rev-parse HEAD)"
local_only=$(git diff --name-only "$(git merge-base HEAD origin/main)" HEAD | grep -v '^synced/' | wc -l)
check "S6 local-only commits touch synced/ alone" 0 "$local_only"
snapshot synced "$T/ahead-pre"; git branch -q pre-AI-189-backup
# Documented manual option: move the branch back (files untouched), unstage synced/ (index only).
git reset -q --soft "$(git merge-base HEAD origin/main)"; git restore --staged -- synced
mig migrate --repo "$T/ahead" --backup-root "$T/bk-ahead" > "$EV/S6-migrate2.log" 2>&1; rc=$?
check "S6 after the documented option, migrate exit 0" 0 "$rc"
check "S6 synced (incl. the unpushed version) preserved" OK "$(vsnap synced "$T/ahead-pre")"
check "S6 the dropped local commit is still reachable from the backup branch" 1 \
  "$(git log --oneline pre-AI-189-backup | grep -c 'unpushed')"

echo; echo "### S7 work Mac layout: Claude's synced/ lives outside the checkout"
mkdir -p "$T/mac-claude-skills"; seed_synced "$T/mac-claude-skills"; claude_sync "$T/mac-claude-skills" 2007
snapshot "$T/mac-claude-skills/synced" "$T/mac-live-pre"
cd "$T/mac_repo"; mig migrate --repo "$T/mac_repo" --backup-root "$T/bk-mac" > "$EV/S7-migrate.log" 2>&1; rc=$?
check "S7 checkout migrate exit 0" 0 "$rc"
check "S7 the checkout's unused copy is kept (ignored), not deleted" 1 "$([ -f "synced/$ID/manifest.json" ] && echo 1 || echo 0)"
check "S7 Claude's live synced/ outside the repo untouched" OK "$(vsnap "$T/mac-claude-skills/synced" "$T/mac-live-pre")"

echo; echo "### S20 work Mac, simpler procedure: an ordinary pull removes the redundant tracked copy"
cd "$T/mac_repo2"; git pull -q --ff-only; rc=$?
check "S20 ordinary pull exit 0" 0 "$rc"
check "S20 redundant tracked copy removed by Git" 0 "$(find synced -type f 2>/dev/null | wc -l)"
check "S20 Claude's live synced/ outside the checkout untouched" OK "$(vsnap "$T/mac-claude-skills/synced" "$T/mac-live-pre")"
check "S20 checkout clean" "" "$(git status --porcelain=v1 -uall)"

echo; echo "### S8 a host cloned after the change gets no synced/ from Git"
clone "$T/newhost"; cd "$T/newhost"
check "S8 fresh clone has no synced/ directory" 0 "$([ -e synced ] && echo 1 || echo 0)"

echo; echo "### S9 two hosts sync independently: no drift, no conflicts"
claude_sync "$T/fldw" 3001; claude_sync "$T/core" 3002
check "S9 FLDW tree clean after its own sync" "?? CHECKPOINT.md" "$(git -C "$T/fldw" status --porcelain=v1 -uall)"
check "S9 core tree clean after its own sync" "?? CHECKPOINT.md" "$(git -C "$T/core" status --porcelain=v1 -uall)"
cd "$T/core"; git pull -q --ff-only origin main; echo c >> daily-today/SKILL.md; git commit -qam "core edit"; git push -q origin main
cd "$T/fldw"; claude_sync . 3003; git pull -q --ff-only origin main; rc=$?
check "S9 FLDW fast-forwards over core's commit with its own different manifest" 0 "$rc"
check "S9 FLDW manifest is still FLDW's own" 3003 "$(stamp .)"
TIP=$(git -C "$T/fldw" rev-parse HEAD)

echo; echo "### S10 regression guard: re-tracking is detected"
cd "$T/fldw"
check "S10 plain 'git add synced/...' is refused (ignored)" 1 "$(git add "synced/$ID/manifest.json" >/dev/null 2>&1; echo $?)"
git add -f "synced/$ID/manifest.json"
check "S10 forced add makes synced/ tracked — the check must catch it" 1 "$(git ls-files synced | wc -l)"
check "S10 guard query 'git ls-files synced' is non-empty -> validator fails" fail \
  "$([ -n "$(git ls-files synced)" ] && echo fail || echo ok)"
git rm -q --cached "synced/$ID/manifest.json"

B=$(git -C "$T/forge" rev-parse "$UNTRACK^1")
interrupt_case() { # NAME SHIM EXPECTED_RC LABEL
  local h=$1; cd "$T/$h"; snapshot synced "$T/$h-pre"
  AI189_SHIM=$2 mig migrate --repo "$T/$h" --backup-root "$T/bk-$h" > "$EV/S14-$h.log" 2>&1; local rc=$?
  check "S14 $4: migrate stops ($3)" "$3" "$rc"
  check "S14 $4: journal records the interrupted run" 1 "$([ -f .git/ai-189-migrate.journal ] && echo 1 || echo 0)"
  check "S14 $4: synced/ intact while interrupted" OK "$(vsnap synced "$T/$h-pre")"
  mig migrate --repo "$T/$h" --backup-root "$T/bk-$h" >/dev/null 2>&1
  check "S14 $4: a second migrate refuses and points to recover (3)" 3 "$?"
  mig recover --repo "$T/$h" > "$EV/S14-$h-recover.log" 2>&1
  check "S14 $4: recover finishes (0)" 0 "$?"
  check "S14 $4: HEAD = tip, synced untracked, manifest kept" "$TIP 0 2002" \
    "$(git rev-parse HEAD) $(git ls-files synced | wc -l) $(stamp .)"
  check "S14 $4: synced/ byte-identical with metadata after recovery" OK "$(vsnap synced "$T/$h-pre")"
}
echo; echo "### S14 interruption and failure in every phase, then recovery"
interrupt_case int_a     "merge --ff-only -q $B|int"     3   "SIGINT in phase A (fast-forward to the pre-untrack commit)"
interrupt_case int_bterm "rm -r -q --cached|term"        3   "SIGTERM in phase B before the index change"
interrupt_case int_kill  "update-ref|kill"               137 "SIGKILL in phase B after the index change (abrupt termination)"
interrupt_case int_err   "update-ref|fail"               3   "git failure in phase B (update-ref)"
interrupt_case int_c     "merge --ff-only -q $TIP|term"  3   "SIGTERM in phase C (fast-forward past the merge)"
echo "-- undo after an abrupt kill in phase B"
cd "$T/int_undo"; snapshot synced "$T/int_undo-pre"; git status --porcelain=v1 -uall > "$T/int_undo-status"
AI189_SHIM="update-ref|kill" mig migrate --repo "$T/int_undo" --backup-root "$T/bk-int_undo" >/dev/null 2>&1
mig recover --undo --repo "$T/int_undo" > "$EV/S14-undo.log" 2>&1
check "S14 undo exit 0" 0 "$?"
check "S14 undo: HEAD at the pre-untrack commit, synced/ tracked again in the index" "$B 1" \
  "$(git rev-parse HEAD) $([ -n "$(git ls-files synced)" ] && echo 1 || echo 0)"
check "S14 undo: git status identical to before the attempt" "" "$(git status --porcelain=v1 -uall | diff - "$T/int_undo-status")"
check "S14 undo: synced/ untouched" OK "$(vsnap synced "$T/int_undo-pre")"
mig migrate --repo "$T/int_undo" --backup-root "$T/bk-int_undo" >/dev/null 2>&1
check "S14 undo: a fresh migrate then succeeds" 0 "$?"

echo; echo "### S15 concurrency: another migration, a running Claude Code, a concurrent sync"
cd "$T/conc_lock"; ( flock .git/ai-189-migrate.lock sleep 20 ) & lk=$!; sleep 1
mig migrate --repo "$T/conc_lock" --backup-root "$T/bk-cl" > "$EV/S15-lock.log" 2>&1
check "S15 concurrent migration refused (3)" 3 "$?"
check "S15 nothing changed" "$PR1" "$(git rev-parse HEAD)"
kill $lk 2>/dev/null; wait $lk 2>/dev/null
cp "$(command -v sleep)" "$T/bin/fakeclaude"; "$T/bin/fakeclaude" 60 & fc=$!; sleep 0.5
cd "$T/conc_claude"; mig migrate --repo "$T/conc_claude" --backup-root "$T/bk-cc" > "$EV/S15-claude.log" 2>&1
check "S15 running Claude Code process refused (3)" 3 "$?"
check "S15 nothing changed, no journal" "$PR1 0" "$(git rev-parse HEAD) $([ -f .git/ai-189-migrate.journal ] && echo 1 || echo 0)"
cd "$T/conc_write"; snapshot synced "$T/cw-pre"
AI189_SHIM="update-ref|write" AI189_SHIM_FILE="$T/conc_write/synced/$ID/manifest.json" \
  mig migrate --allow-running-claude --repo "$T/conc_write" --backup-root "$T/bk-cw" > "$EV/S15-write.log" 2>&1
check "S15 --allow-running-claude with a sync during phase B: exit 0" 0 "$?"
check "S15 the concurrent write is kept and reported" "1 1" \
  "$(grep -c 'concurrent write' "synced/$ID/manifest.json") $(grep -c 'NOTE synced/ changed' "$EV/S15-write.log")"
kill $fc 2>/dev/null; wait $fc 2>/dev/null
cd "$T/conc_nowarn"
AI189_SHIM="update-ref|write" AI189_SHIM_FILE="$T/conc_nowarn/synced/$ID/manifest.json" \
  mig migrate --repo "$T/conc_nowarn" --backup-root "$T/bk-cn" > "$EV/S15-nowarn.log" 2>&1
check "S15 an undetected concurrent sync fails verification (1), content kept" "1 1" \
  "$? $(grep -c 'concurrent write' "synced/$ID/manifest.json")"

echo; echo "### S16 staged changes, local modifications, unrelated files"
cd "$T/st_unrel"; echo n > notes.txt; git add notes.txt
mig migrate --repo "$T/st_unrel" --backup-root "$T/bk-su" >/dev/null 2>&1
check "S16 staged unrelated file: stop (3), HEAD unchanged" "3 $PR1" "$? $(git rev-parse HEAD)"
cd "$T/st_syn"; git add "synced/$ID/manifest.json"
mig migrate --repo "$T/st_syn" --backup-root "$T/bk-ss" >/dev/null 2>&1
check "S16 staged synced/ change: stop (3)" 3 "$?"
cd "$T/mod_unrel"; mkdir -p unrelated-skill; echo wip > unrelated-skill/SKILL.md; echo edit > unrelated.md
echo 'local edit' >> README.md
mig migrate --repo "$T/mod_unrel" --backup-root "$T/bk-mu" > "$EV/S16-unrel.log" 2>&1
check "S16 untracked unrelated files and dirs: migrate exit 0" 0 "$?"
check "S16 unrelated files and the unrelated tracked edit preserved" "wip edit 1" \
  "$(cat unrelated-skill/SKILL.md) $(cat unrelated.md) $(grep -c 'local edit' README.md)"
check "S16 status lists exactly the pre-existing changes" " M README.md|?? unrelated-skill/SKILL.md|?? unrelated.md" \
  "$(git status --porcelain=v1 -uall | tr '\n' '|' | sed 's/|$//')"
cd "$T/mod_clash"; echo clash >> daily-today/SKILL.md
mig migrate --repo "$T/mod_clash" --backup-root "$T/bk-mc" > "$EV/S16-clash.log" 2>&1
check "S16 local edit to a file an incoming commit changes: stop (3), edit kept" "3 1" "$? $(grep -c clash daily-today/SKILL.md)"
cd "$T/mod_gi"; echo '# local' >> .gitignore
mig migrate --repo "$T/mod_gi" --backup-root "$T/bk-mg" >/dev/null 2>&1
check "S16 locally modified .gitignore: stop (3)" 3 "$?"

echo; echo "### S17 metadata preservation: symlinks, modes, ACLs, xattrs, mtimes"
cd "$T/meta"
ln -s docx/SKILL.md "synced/$ID/link-to-docx"; mkdir -p "synced/$ID/private"; chmod 0700 "synced/$ID/private"
touch -d '2020-01-02 03:04:05.123456789' "synced/$ID/pdf/SKILL.md"
acl=0; xat=0
setfacl -m u:nobody:r "synced/$ID/pdf/SKILL.md" 2>/dev/null && acl=1
setfattr -n user.ai189 -v kept "synced/$ID/pdf/SKILL.md" 2>/dev/null && xat=1
snapshot synced "$T/meta-pre"
mig migrate --repo "$T/meta" --backup-root "$T/bk-meta" > "$EV/S17-meta.log" 2>&1
check "S17 migrate exit 0" 0 "$?"
check "S17 symlink kept with its target" "docx/SKILL.md" "$(readlink "synced/$ID/link-to-docx")"
check "S17 0700 directory mode kept" 700 "$(stat -c %a "synced/$ID/private")"
check "S17 nanosecond mtime kept" "2020-01-02 03:04:05.123456789" "$(stat -c %y "synced/$ID/pdf/SKILL.md" | cut -c1-29)"
check "S17 whole synced/ snapshot (content, type, mode, owner, mtime, link, ACL, xattr, label) equal" OK "$(vsnap synced "$T/meta-pre")"
if [ $acl = 1 ]; then check "S17 ACL kept" 1 "$(getfacl -p "synced/$ID/pdf/SKILL.md" 2>/dev/null | grep -c '^user:nobody:r--')"
else skipc "S17 ACL kept" "setfacl not supported here"; fi
if [ $xat = 1 ]; then check "S17 xattr kept" kept "$(getfattr --only-values -n user.ai189 "synced/$ID/pdf/SKILL.md" 2>/dev/null)"
else skipc "S17 xattr kept" "setfattr/user xattrs not available here"; fi
bk=$(ls -d "$T"/bk-meta/*/)
x=$(mktemp -d); tar -xf "$bk/synced.tar" -C "$x" --preserve-permissions --acls --xattrs
bash "$MIG" snapshot "$x/synced" "$T/meta-x"
check "S17 backup archive restores symlink, mode, ns mtime, ACL, xattr" "same" \
  "$(d=$(for f in meta sha acl xattr; do cmp -s "$T/meta-pre.$f" "$T/meta-x.$f" || echo "$f-differs"; done); echo "${d:-same}")"

echo; echo "### S18 backup location: private, outside the checkout, unique, never overwritten"
cd "$T/bkpath"
mig backup --repo "$T/bkpath" --backup-root "$T/bkpath/inside" > "$EV/S18-inside.log" 2>&1
check "S18 backup root inside the checkout refused (2), nothing created" "2 0" "$? $([ -e inside ] && echo 1 || echo 0)"
mig backup --repo "$T/bkpath" --backup-root "$T/bkpath/.git/bk" >/dev/null 2>&1
check "S18 backup root inside .git refused (2)" 2 "$?"
ln -s "$T/bkpath/sub" "$T/linkroot"; mkdir -p "$T/bkpath/sub"
mig backup --repo "$T/bkpath" --backup-root "$T/linkroot" >/dev/null 2>&1
check "S18 a symlink that resolves into the checkout refused (2)" 2 "$?"
rmdir "$T/bkpath/sub"
mig backup --repo "$T/bkpath" --backup-root "$T/bk-p" >/dev/null 2>&1; r1=$?
first=$(ls -d "$T"/bk-p/*/); s1=$(sha256sum "$first"/* | sha256sum)
mig backup --repo "$T/bkpath" --backup-root "$T/bk-p" >/dev/null 2>&1; r2=$?
check "S18 two backups: both exit 0, two distinct directories" "0 0 2" "$r1 $r2 $(ls -d "$T"/bk-p/*/ | wc -l)"
check "S18 the first backup is unchanged by the second" "$s1" "$(sha256sum "$first"/* | sha256sum)"
check "S18 backup directory mode 700" 700 "$(stat -c %a "$first")"
check "S18 every backup file mode 600" "" "$(find "$T/bk-p" -type f ! -perm 0600)"

echo; echo "### S19 restoration from a verified backup after a naive pull deleted synced/"
cd "$T/victim"; claude_sync . 2009; snapshot synced "$T/victim-pre"
mig backup --repo "$T/victim" --backup-root "$T/bk-v" > "$EV/S19-backup.log" 2>&1
check "S19 backup exit 0 (verified by extraction)" 0 "$?"
git restore -- synced; git pull -q --ff-only origin main   # the hazard: a clean checkout loses synced/
check "S19 naive pull deleted the tracked synced/ files" 0 "$(git ls-tree -r --name-only "$OLD" -- synced | while read -r f; do [ -e "$f" ] && echo "$f"; done | wc -l)"
mig restore --repo "$T/victim" --backup "$(ls -d "$T"/bk-v/*/)" > "$EV/S19-restore.log" 2>&1
check "S19 restore exit 0" 0 "$?"
check "S19 synced/ restored (content, mode, owner, file mtimes; dir mtimes excluded)" OK "$(bash "$MIG" verify-snapshot synced "$T/victim-pre" nodirmtime 2>/dev/null | tail -1)"
check "S19 restored synced/ is ignored, checkout clean" "" "$(git status --porcelain=v1 -uall)"
claude_sync . 2010; rm "synced/$ID/pdf/SKILL.md"
mig restore --repo "$T/victim" --backup "$(ls -d "$T"/bk-v/*/)" > "$EV/S19-restore2.log" 2>&1; rc=$?
check "S19 restore never overwrites newer content: manifest kept, missing file back, rc 1 lists it" "1 2010 1" \
  "$rc $(stamp .) $([ -f "synced/$ID/pdf/SKILL.md" ] && echo 1 || echo 0)"

echo; echo "### S21 the script updates itself during phase C and still completes"
cd "$T/selfmod"
bash scripts/migrate-synced-untrack.sh migrate --repo "$T/selfmod" --backup-root "$T/bk-sm" > "$EV/S21-selfmod.log" 2>&1
check "S21 run from the checkout's own scripts/ while phase C rewrites it: exit 0" 0 "$?"
check "S21 the script in the checkout is the later revision" 1 "$(grep -c '# later revision' scripts/migrate-synced-untrack.sh)"

echo; echo "### S11 rollback (revert) hazard — evidence only; a revert needs Kevin's separate approval"
clone "$T/rb"; cd "$T/rb"; git revert --no-edit -m 1 "$UNTRACK" >/dev/null; git push -q origin main; REVERT=$(git rev-parse HEAD)
check "S11 originator after revert tracks synced again" 1 "$([ -n "$(git ls-files synced)" ] && echo 1 || echo 0)"
cd "$T/core"; claude_sync . 4002; snapshot synced "$T/core-rb-pre"
cp -a "$T/core" "$T/core-naive-rb"
( cd "$T/core-naive-rb" && git pull -q --ff-only origin main >/dev/null 2>&1; echo $? > "$T/naive-rb.rc" )
check "S11 naive rollback pull exits 0 (no warning given)" 0 "$(cat "$T/naive-rb.rc")"
check "S11 HAZARD: naive rollback pull silently replaced the ignored local manifest" 1 "$(stamp "$T/core-naive-rb")"
# Local recovery that keeps Claude's content (shown for completeness; not authorized as a rollback):
mv synced "$T/core-live-synced"; git pull -q --ff-only origin main; rc=$?
check "S11 rollback fast-forward exit 0" 0 "$rc"
rm -rf synced; mv "$T/core-live-synced" synced
check "S11 core at the revert" "$REVERT" "$(git rev-parse HEAD)"
check "S11 Claude's live content restored exactly" OK "$(vsnap synced "$T/core-rb-pre")"
check "S11 tree is back to the pre-change drift (manifest modified)" " M synced/$ID/manifest.json" \
  "$(git status --porcelain=v1 -- synced | head -1)"

echo; echo "RESULT: $pass passed, $fail failed, $skip skipped ($(command git --version), $(uname -sm))"
cp "$MIG" "$EV/"; cp "$HERE/$(basename "$0")" "$EV/"; command git --version > "$EV/git-version.txt"
[ "$fail" -eq 0 ]
