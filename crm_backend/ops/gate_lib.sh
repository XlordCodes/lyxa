#!/bin/bash
# What tree is this? The commit, or the commit plus whatever was left uncommitted.
#
# A gate verdict is a claim about a commit, and for a whole day it was not: a run
# built the working tree, which had uncommitted edits, and reported green against
# the sha in HEAD. The branch then carried a broken import that pytest never saw
# because the file it would have failed on was never the file that ran - the
# check measured what happened rather than what is true, which is the defect the
# gate exists to stop making.
#
# So the gate asks this first, and refuses to report anything about a tree that
# is not the commit it names. The harness records the same hash, so two checks
# that ran at different times can be compared instead of assumed equal.
#
# Usage:  source ops/gate_lib.sh; tree_state <repo>
# Prints: "<clean|dirty> <hash>" - the hash is over the contents of every tracked
# file, so it changes with a file's contents, not just its name.

tree_hash() {  # tree_hash <repo>
  local repo=$1
  ( cd "$repo" && git ls-files -z | sort -z | xargs -0 -r sha256sum 2>/dev/null | sha256sum | cut -d' ' -f1 )
}

tree_state() {  # tree_state <repo>
  local repo=$1 hash status
  hash=$(tree_hash "$repo")
  # Anything in the tree that is not in the commit makes the answer "dirty".
  # Untracked files used to be ignored here, on the reasoning that a scratch
  # driver in the tree is not a change to the commit. It is not a change - and
  # pytest collects it anyway, so a run went red on a test file the commit it
  # named did not contain, and the same hole would let a green rest on a file
  # nobody can check out. Ignored files stay invisible, which is what a
  # .gitignore is for.
  status=$( cd "$repo" && git status --porcelain )
  if [ -n "$status" ]; then
    echo "dirty $hash"
  else
    echo "clean $hash"
  fi
}

tree_dirty_files() {  # tree_dirty_files <repo> - the first few, for the verdict
  ( cd "$1" && git status --porcelain | head -5 | awk '{print $2}' | paste -sd ', ' - )
}

# Does this attempt continue an earlier one, or start clean?
#
# A killed attempt leaves two things behind: markers saying which slices passed,
# and a database named for the sha with the rows those slices wrote. Reusing
# both means a resumed run is not the same run as a fresh one - it reports the
# earlier slices' greens without re-checking them, and the slices that still run
# see rows from the attempt that died. Two tests failed that way in one day (a
# fixed message id already present, a table that was not empty), which is a
# verdict about the database rather than about the tree.
#
# So a resume is a restart: the caller drops the database and forgets the
# markers. It costs the full gate, and it is the only way the verdict is about
# the tree.
#
# The database is named for the sha; the state directory is named for the sha
# and the chunk count. Asking the state directory alone left a door open: a run
# killed at one chunk count left its markers in one directory and its rows in the
# database, and an attempt at another chunk count looked in a different directory,
# was told "fresh", and then found the database already there and reused it. That
# is the same failure this function exists to prevent, reached through a different
# door - the rows of an attempt that died, in a run that calls itself fresh.
#
# So the database counts as evidence too. If it is there, this is a restart,
# whatever the markers say, because a database with this sha's name can only have
# been created by an attempt at this sha.
#
# Usage:  resume_plan <state-dir> <db-name> [db-exists]
# Prints: "fresh <db>" or "restart <db>"

resume_plan() {  # resume_plan <state-dir> <db-name> [db-exists]
  local state=$1 db=$2 exists=${3:-no}
  if [ -d "$state" ] && [ -n "$(ls -A "$state" 2>/dev/null)" ]; then
    echo "restart $db"
  elif [ "$exists" = yes ]; then
    echo "restart $db"
  else
    echo "fresh $db"
  fi
}

# Should this gate database be swept away?
#
# A green run drops its own database and its state directory. A red run keeps
# both on purpose, because somebody is about to look at why it failed. A killed
# run keeps both because nothing got the chance to clean up - and unlike the red
# one, nobody is coming back for it. Sixty-four of those had piled up by the time
# anybody counted, each a full migrated schema with customer-shaped rows in it,
# which is a retention question and not only housekeeping.
#
# So the rule: a gate database whose sha has no state directory is one nothing
# will ever resume, and it can go. Four conditions keep that rule from eating
# something a person still wants:
#
#   * the run holding the lock is never touched, whatever its state directory says;
#   * a sha with any state directory at all is kept, because a run at any chunk
#     count could still resume it - and a red run always leaves its directory, so
#     "no directory" means "nobody wants this";
#   * nothing younger than the floor is dropped, which covers a run that has
#     created its database but not yet its state directory;
#   * an age that cannot be established is kept, not guessed at.
#
# There are two ways a gate database ends up with nobody coming back for it, and
# they carry different risk, so they get different floors.
#
# No state directory at all: no run can resume it and no run wrote a verdict
# beside it. There is no ambiguity, so the floor is a day - long enough that a run
# which created its database and has not yet written its state directory cannot be
# caught in the gap.
#
# A state directory with no verdict marker: the run that left it was killed, most
# likely. But a red run that was killed in the window between deciding it was red
# and writing its marker looks exactly the same, and that database is the one case
# where the sweep could destroy something a person meant to inspect. So this class
# gets a week: if nobody came back to a failed run's database in seven days, nobody
# was coming.
#
# Usage:  gate_database_decision <db-name> <current-sha> <db-age|unknown> \
#            <state-dir-age|none> <verdict-marker|yes|no>
# Prints: "drop" or "keep: <why>"

gate_database_decision() {  # gate_database_decision <db> <current-sha> <db-age> <state-age> <marker>
  local name=$1 current=$2 age=$3 state_age=$4 marker=$5 sha
  local day=${GATE_ORPHAN_MIN_AGE_SECONDS:-86400}
  local week=${GATE_ORPHAN_RED_STATE_MIN_AGE_SECONDS:-604800}
  case "$name" in
    crm_gate_*) ;;
    # A database the test suite provisions for one pytest process
    # (`<base>_r<pid>_<unix-ts>`). It is the same kind of artifact as a gate
    # database - a full migrated schema nobody will resume - and it is created once
    # per pytest process rather than once per sha, so the pile grows faster. The
    # rule is the same one: no state directory, so the only question is age, and the
    # age comes from the timestamp in its own name.
    *_r[0-9]*_[0-9]*) ;;
    *) echo "keep: not a gate database"; return ;;
  esac
  sha=${name#crm_gate_}
  if [ "$sha" = "$current" ]; then
    echo "keep: the run holding the lock"
    return
  fi
  if [ "$state_age" = "none" ]; then
    if ! [[ "$age" =~ ^[0-9]+$ ]]; then
      echo "keep: age unknown"
      return
    fi
    if [ "$age" -lt "$day" ]; then
      echo "keep: younger than the ${day}s floor"
      return
    fi
    echo "drop"
    return
  fi
  if [ "$marker" = "yes" ]; then
    echo "keep: a red run left its verdict here"
    return
  fi
  if ! [[ "$state_age" =~ ^[0-9]+$ ]]; then
    echo "keep: age unknown"
    return
  fi
  if [ "$state_age" -lt "$week" ]; then
    echo "keep: state directory younger than the ${week}s floor"
    return
  fi
  echo "drop"
}
