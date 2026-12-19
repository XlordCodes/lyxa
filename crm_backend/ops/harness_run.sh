#!/bin/bash
# The five harness phases, detached, so no run has to sit inside a call waiting
# for one of them.
#
# A phase takes two to four minutes and a call is capped at about two, so running
# them in the foreground meant a full pass never fitted in a run that also gated
# - and five commits sat unmerged for a day because of it. This starts the work,
# writes a pidfile, and returns at once. Any later run reads the verdict:
#
#   /tmp/harness-verdict.txt
#     running <phase>    a phase is in progress
#     green              all five phases passed
#     red <phases>       these phases failed; each log is /tmp/harness-<phase>.log
#
# Usage:
#   ops/harness_run.sh start            start the five phases in order
#   ops/harness_run.sh status           print the verdict file, and whether the pid is alive
#   ops/harness_run.sh stop             kill the run
#
# Environment: HARNESS_REPO (default the repository this script is in),
# PHASES (default "sweep flows screens invoices leads"), REUSE=1 to reuse a build.
set -u

VERDICT=${HARNESS_VERDICT:-/tmp/harness-verdict.txt}
PIDFILE=${HARNESS_PIDFILE:-/tmp/harness-run.pid}
LOG=${HARNESS_LOG:-/tmp/harness-all.log}
REPO=${HARNESS_REPO:-$(cd "$(dirname "$0")/../.." && pwd)}
PHASES=${PHASES:-"sweep flows screens invoices leads"}
# shellcheck source=ops/gate_lib.sh
source "$(cd "$(dirname "$0")" && pwd)/gate_lib.sh"

#: Is the process that wrote this pidfile still there?
#
# `kill -0` is not the answer on its own: a process that has exited but has not
# been reaped still answers it, with state Z. A runner that died with a paused
# machine leaves exactly that behind, and `start` then refuses to start with
# "already running" while the verdict file says whatever the dead run last wrote.
# Both callers below ask this instead.
runner_is_alive() {
  local pid state
  pid="$1"
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  state=$(ps -o stat= -p "$pid" 2>/dev/null | tr -d '[:space:]')
  case "$state" in
    ""|Z*) return 1 ;;
  esac
  return 0
}

start() {
  if [ -f "$PIDFILE" ] && runner_is_alive "$(cat "$PIDFILE")"; then
    echo "already running: pid $(cat "$PIDFILE"), verdict $(cat "$VERDICT" 2>/dev/null)"
    return 0
  fi
  # The same rule the gate keeps: a verdict is a claim about a commit, and a
  # tree with uncommitted edits is a different tree. Two checks that ran against
  # different trees are two answers to two questions.
  read -r tree_kind tree_hash <<< "$(tree_state "$REPO")"
  sha=$(cd "$REPO" && git rev-parse --short HEAD)
  if [ "$tree_kind" != clean ]; then
    echo "red dirty-tree $sha $tree_hash" > "$VERDICT"
    echo "the working tree is not $sha - uncommitted changes to $(tree_dirty_files "$REPO"). Commit or stash first."
    return 1
  fi
  : > "$LOG"
  echo "running start $sha $tree_hash" > "$VERDICT"
  # A subshell of a detached shell: the caller returns and the phases keep going.
  setsid nohup bash -c '
    verdict="'"$VERDICT"'"; log="'"$LOG"'"; repo="'"$REPO"'"; phases="'"$PHASES"'"; sha="'"$sha"'"; tree="'"$tree_hash"'"
    echo $$ > "'"$PIDFILE"'"
    # The phases need the same environment the tests do: without it every phase
    # fails in ten seconds for want of ENCRYPTION_KEY and the rest, which looks
    # exactly like five red phases and is not.
    [ -f /tmp/testenv.sh ] && . /tmp/testenv.sh
    unset PYTHONPATH; export PYTHONPATH=/tmp/piltarget
    export PYTHON=${PYTHON:-/tmp/venv311/bin/python}
    failed=""
    reuse="${REUSE:-0}"
    for phase in $phases; do
      echo "running $phase" > "$verdict"
      echo "=== phase $phase $(date +%H:%M:%S)" >> "$log"
      HARNESS_REPO="$repo" REUSE="$reuse" HARNESS_PHASE="$phase" bash "$repo/crm_backend/ops/harness/run_harness.sh" >> "$log" 2>&1
      code=$?
      echo "=== phase $phase exit $code" >> "$log"
      [ "$code" -ne 0 ] && failed="$failed $phase"
      reuse=1
    done
    # The verdict names the commit and the tree it built, so a green harness and
    # a green gate can be compared instead of assumed to be about the same thing.
    if [ -n "$failed" ]; then echo "red$failed $sha $tree" > "$verdict"; else echo "green $sha $tree" > "$verdict"; fi
    echo "done $(date +%H:%M:%S)" >> "$log"
  ' > /dev/null 2>&1 &
  echo "started: verdict $VERDICT, log $LOG"
}

status() {
  # The verdict file is the record; the pid only says whether it can still
  # change. A killed runner leaves "running <phase>" behind, so a state without
  # a time is not evidence of anything - every state carries one now.
  verdict="$(cat "$VERDICT" 2>/dev/null || echo "none")"
  echo "verdict: $verdict"
  if [ -f "$PIDFILE" ] && runner_is_alive "$(cat "$PIDFILE")"; then
    echo "live: pid $(cat "$PIDFILE") - the verdict can still change"
  else
    echo "live: no runner - this verdict is final for the phases it names"
  fi
}

stop() {
  if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null && echo "stopped $(cat "$PIDFILE")" || echo "nothing to stop"
    rm -f "$PIDFILE"
  else
    echo "no pidfile"
  fi
}

case "${1:-status}" in
  start) start ;;
  status) status ;;
  stop) stop ;;
  *) echo "usage: $0 start|status|stop" >&2; exit 2 ;;
esac
