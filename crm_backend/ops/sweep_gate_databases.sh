#!/bin/bash
# Sweep the gate databases nothing will ever resume, and say what went.
#
# The decision and its four conditions live in ops/gate_lib.sh, beside the resume
# decision they depend on; this script is the part that reads the cluster, prints
# what it found, and drops only what the decision allows. The gate calls it on
# every run, right after it takes the lock, so the pile cannot grow unattended.
#
# Usage:  sweep_gate_databases.sh <current-sha> [apply]
#   with no "apply" it is a dry run: it prints what it would drop and changes
#   nothing. The gate passes apply; anybody reading it by hand should not.
#
# Everything is overridable for the box: PGHOST PGPORT PGUSER GATE_STATE_DIR
# GATE_ORPHAN_MIN_AGE_SECONDS.
set -u -o pipefail

BACKEND=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=ops/gate_lib.sh
source "$BACKEND/ops/gate_lib.sh"

CURRENT_SHA=${1:-}
MODE=${2:-dry-run}
STATE_ROOT=${GATE_STATE_DIR:-/tmp/gate-state}
PGHOST=${PGHOST:-/tmp}
PGPORT=${PGPORT:-5432}
PGUSER=${PGUSER:-postgres}

psql_admin() { psql "postgresql://$PGUSER@/$1?host=$PGHOST&port=$PGPORT" "${@:2}"; }

# The age of a database is not recorded anywhere, so it is read from the
# modification time of the database's own directory. A cluster that will not
# answer that question (pg_stat_file is superuser-only) gets no sweep at all:
# an age nobody can establish is not an age, and guessing is how a sweep takes
# something a person still wanted.
names=$(psql_admin postgres -tAc "select datname from pg_database where datname like 'crm_gate_%' or datname ~ '_r[0-9]+_[0-9]+$' order by datname") || {
  echo "sweep: cannot list the gate databases, so nothing was dropped"
  exit 0
}
[ -z "$names" ] && { echo "sweep: no gate databases to look at"; exit 0; }

now=$(date +%s)
dropped=0
kept=0
rows_gone=0
while read -r name; do
  [ -z "$name" ] && continue
  if [[ "$name" =~ _r[0-9]+_([0-9]+)$ ]]; then
    # A test database names its own birth: `<base>_r<pid>_<unix-ts>`. No cluster
    # question, and no guessing - a name without a timestamp falls through to the
    # unreadable-age path below, which keeps it.
    age=$(( now - ${BASH_REMATCH[1]} ))
    [ "$age" -lt 0 ] && age=unknown
  else
    age=$(psql_admin postgres -tAc \
      "select extract(epoch from (pg_stat_file('base/'||oid||'/PG_VERSION')).modification)::bigint from pg_database where datname = '$name'" 2>/dev/null) || age=""
    age=${age:-unknown}
    [ "$age" != "unknown" ] && age=$(( now - age ))
  fi

  # Does a state directory claim it, and did a run leave a verdict there? The
  # youngest directory speaks for the claim, and one verdict anywhere is enough:
  # a red run's database is the one somebody meant to inspect.
  sha=${name#crm_gate_}
  state_age=none
  marker=no
  for dir in "$STATE_ROOT/$sha-c"*; do
    [ -d "$dir" ] || continue
    [ -f "$dir/red" ] && marker=yes
    mtime=$(stat -c %Y "$dir" 2>/dev/null || true)
    if [ -z "$mtime" ]; then
      [ "$state_age" = "none" ] && state_age=unknown
      continue
    fi
    candidate=$(( now - mtime ))
    if [ "$state_age" = "none" ] || [ "$state_age" = "unknown" ] || [ "$candidate" -lt "$state_age" ]; then
      state_age=$candidate
    fi
  done

  decision=$(gate_database_decision "$name" "$CURRENT_SHA" "$age" "$state_age" "$marker")
  if [ "$decision" != "drop" ]; then
    echo "sweep: keeping $name (${decision#keep: })"
    kept=$((kept + 1))
    continue
  fi

  # What is being destroyed, in rows: a sweep that says only "dropped 9 databases"
  # cannot be audited afterwards, and these hold customer-shaped rows.
  counts=$(psql_admin "$name" -tAc \
    "select coalesce(sum(n_live_tup),0) || ' rows in ' || count(*) || ' tables' from pg_stat_user_tables" 2>/dev/null)
  counts=${counts:-row counts unreadable}
  rows=$(psql_admin "$name" -tAc "select coalesce(sum(n_live_tup),0) from pg_stat_user_tables" 2>/dev/null)
  rows_gone=$((rows_gone + ${rows:-0}))

  if [ "$MODE" = "apply" ]; then
    if psql_admin postgres -q -c "DROP DATABASE IF EXISTS \"$name\" WITH (FORCE)" >/dev/null 2>&1; then
      echo "sweep: dropped $name (age ${age}s, ~$counts)"
      dropped=$((dropped + 1))
    else
      echo "sweep: could not drop $name (age ${age}s, ~$counts)"
      kept=$((kept + 1))
    fi
  else
    echo "sweep: would drop $name (age ${age}s, ~$counts)"
    dropped=$((dropped + 1))
  fi
done <<< "$names"

if [ "$MODE" = "apply" ]; then
  echo "sweep: dropped $dropped orphaned gate databases, kept $kept, ~$rows_gone rows gone"
else
  echo "sweep: dry run, would drop $dropped, keep $kept, ~$rows_gone rows would go"
fi
