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
