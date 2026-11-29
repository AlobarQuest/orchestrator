#!/usr/bin/env bash
# One pass over the work lane's approved queue, in TWO phases (ADR-0026/0027, and ADR-0029).
#
# RETIREMENT FIRST, then the carry. A record whose work the delivery system has already built is
# retired (`work-watcher`); every record still waiting becomes an orchestrator package intake
# (`work-carrier`). The order is load-bearing and the reason is at the invocation below.
#
# WHAT A PASS DOES DEPENDS ON ONE FLAG. Without `--register` it reads change-manager's approved
# work proposals, runs `orchestrator emit-intake-payload` against the package each names, prints
# the payloads, and writes NOTHING to either system. With `--register` it also registers each
# prepared intake. The scheduled job passes `--register`; the bare form is how a person inspects
# what would be registered without anything being.
#
# WHY THE LAST STEP IS NO LONGER A HUMAN PASTE. Intake registration used to require an
# `ActorRole.HUMAN` actor. ADR-0027 removed that, having found the gate was protecting a
# transcription rather than a judgment: every intake in production was authored by an AI and
# typed into a form by a person. What replaced it is attribution -- a machine-registered intake
# must name the approved change record that caused it, which this pass has and a paste did not.
# ADR-0006 is narrowed, not overturned: the breakdown approval and the authority approval are
# decisions and are still a person in a browser, so this pass ends at a queue for a human rather
# than at a running change.
#
# WHY IT IS NOT IN THE CHANGE WINDOW. A registered intake changes nothing that is running: it
# creates a package revision that cannot become work until a human approves a breakdown and then
# an authority envelope. The window bounds acts on live services, and this is not one. It runs in
# the morning so the queue a person approved yesterday is carried before they look at it.
#
# TWO BWS PROJECTS, read through the lane's socket or token (see the container note below):
#   - the change-manager project: the READ-scoped bearer, which enumerates approved records and can
#     do nothing else. It must NOT reach for the full bearer, which can approve a record -- a carry
#     that could approve the proposal it is carrying would be a system asking itself for permission.
#   - the `SDS Operator` project: the orchestrator SYSTEM bearer. ADR-0027 admits SYSTEM and HUMAN
#     to intake registration and nothing else. The carry holds it ONLY when the arguments carry
#     --register: it is a canonical-mutation credential, and a pass that cannot use it should not
#     hold it. The same gate fetches the carrier's own observation bearer (ADR-0055 amendment 22),
#     below.
#
# THE VENV'S BIN GOES ON PATH, and that is a requirement rather than tidiness: the carry resolves
# `orchestrator` from PATH to build each payload, and without it every record refuses with
# `emitter_not_on_path` -- a clean refusal, but a whole pass of them.
#
# EXIT CODES, the whole interface a scheduled run has. BOTH phases report on this scale and
# the WORST outcome is what the pass exits with -- see the ranking at the invocation below, which
# deliberately does not use the `for rc in 1 3 2` fold that lets a 127 read as success.
#   0  nothing needed doing, or everything that did was done.
#   1  a tool itself failed (an unreadable credential, change-manager unreachable, a workability
#      judgment that raised).
#   2  a tool ran but could not use its inputs (no checkout root, no credential configured, a
#      workability constraint that could not be answered).
#   3  something was found -- a record that could not be prepared, one the orchestrator refused
#      to register, one whose retirement change-manager refused, one a workability constraint
#      answered NO for, or (ruling B1, 2026-09-27) a STALE record: pending or approved while a
#      newer revision's record superseded it, or while its Dependabot pull request was closed or
#      merged by hand. Each needs a person, and a stale record needs a person to RETIRE it --
#      the watcher reports it and holds no write that could.
# On a `--register` run, 1, 2 and 3 all ping `/fail` with the report as the body, and 0 pings
# success. The worst code of the two phases is this script's code.
#
# IT DECIDES WHETHER SDS SHOULD WORK ON EACH TARGET REPOSITORY AT ALL, AND HOLDS WHAT IT CANNOT
# ANSWER YES FOR. A repository is workable when the SDS member record grants it the service for the
# record's change class, the conformance kit says it is capable, and the permissions are sufficient; a record whose repository fails any
# of the three is NOT registered, with the reason printed. The check shipped reporting only so the
# estate could see what it would refuse before anything refused on it -- it refused nothing, across
# an empty approved queue and a hand assessment of all eight factory repositories, and this is the
# flip.
#
# THE TWO WAYS TO BE HELD EXIT DIFFERENTLY, and the difference is what a reader is being told. A
# definite NO is a FINDING (3): an approved record that can never be carried while the repository
# says what it says, waiting on a person. An UNKNOWN is unusable input (2): nothing is wrong with
# the record and a later pass may carry it. **2 OUTRANKS 3 in the ranking below**: a lane that
# cannot tell whether a repository is granted is a lane that has stopped being able to do its job.
#
# A CARRIED RECORD IS NOT A FINDING, and neither is one merely prepared on a pass that was not
# asked to register, nor one the carry finds it has ALREADY carried. Making any of them one
# would leave this control permanently red for doing its job -- which this estate has now
# recorded itself doing five times. The same rule governs the retirement phase: a record
# retired, a retirement replayed, a record whose work is merely incomplete, and a record with
# no work at all are all ordinary and none is a finding.
#
# THE CARRY ASKS BEFORE IT REGISTERS. Nothing marks a change record carried -- this lane holds
# no write to change-manager -- so an approved record stays in the approved queue from the
# moment it is carried until the watcher or a person retires it. The carry therefore asks the
# orchestrator what the record has already caused (ADR-0029's route, the same one the watcher
# reads) and skips a record that has caused anything. Only a `--register` pass asks: the read
# exists to prevent this program's own write, and requiring the orchestrator credential for a
# reporting pass would break the read-only invocation this header promises works anywhere.
#
# THE LANE'S CONTAINER ONLY (ADR-0059 increment 4, step 3f-2). `sds_in_lane_container` means the
# lane's container: `lane-run` names the secrets broker's mounted socket in `SDS_SECRETS_SOCKET`
# (ADR-0055 amendment 30), or passes a lane's own token as its one secret. Every secret is read with
# `sds_bws_value` and one argument, through the socket or with that token in the environment, never
# as a process argument; the broker serves this lane only the UUIDs its entry in
# `lanes/secrets-broker/allowlist.toml` lists. Without a socket or a token the launcher refuses with
# exit 1, before the outcome alarm begins. It reads:
#   - every pass: the change-manager READ bearer (`314f276d-…`), the orchestrator SYSTEM bearer
#     (`221a48d5-…`, the watcher's read; the carry holds it only on `--register`),
#     the orchestrator OBSERVER bearer (`f793576f-…`), the factory-events read password
#     (`2f708d08-…`, for the carry and the chain verify alone) and the read-only App's key
#     (`314a966c-…`, piped straight into the mint);
#   - `--register` only: the carrier's own OBSERVER bearer (`a9843d17-…`), the `sds-bridge` alert
#     sender (`b415d03b-…`) and the change-manager PROPOSE bearer (`acccb346-…`).
# It mints the pass's GitHub read token from the read-only App for exactly the repositories
# `work-watcher repositories` prints (ADR-0059 decision 2), clones intent-packages through
# `scripts/sds-git.sh` into the image's scratch directory, which `/intent-packages` links to, takes
# the chain's three settings from the compose (a missing one fails the pass; there is no file
# mode), verifies the whole VPS chain before the carry (D-52 A), and removes `BWS_ACCESS_TOKEN` and
# `SDS_SECRETS_SOCKET` from every child and unsets both before any program runs; the socket itself
# stays reachable, as the design accepts.
#
# Usage:
#   scripts/run-work-carrier.sh                # reports both phases; writes nothing
#   scripts/run-work-carrier.sh --register     # retires what is built, registers what is not
set -uo pipefail

# BWS UUIDs (values fetched at runtime; never stored in this repo).
# The READ-scoped change-manager bearer. Probed against production 2026-08-12 by the landing
# lane, which holds the same secret: 200 on the listing, 403 on approve and on the observation.
CHANGE_MANAGER_UUID="314f276d-55ca-4ddc-a24d-b4a3013508cd"
# The orchestrator SYSTEM bearer, in the `SDS Operator` project.
ORCHESTRATOR_SYSTEM_UUID="221a48d5-3f29-4898-b300-b4820140c880"
# The carrier's own OBSERVER bearer (key id `work-carrier-observer`, registry agent `work-carrier`),
# in the `SDS Operator` project, ADR-0055 amendment 22. It records the standing-approval check the
# decomposition gate requires beside a policy-approved rotation revision; the SYSTEM bearer can't
# stand in for it, because any SYSTEM caller can record an observation. `--register` only.
WORK_CARRIER_OBSERVATION_UUID="a9843d17-e599-4e80-ab1b-b4ff0164d8e2"
# The orchestrator OBSERVER bearer, which reads the member record (`GET /api/v1/members`) the carry
# judges every record by. Fetched on EVERY run, a bare one included: the grant is the scope
# authority, so a pass that cannot read it carries nothing and exits 2.
OBSERVER_UUID="f793576f-e9aa-4f9d-8089-b4a000b9e2d5"
# ADR-0029. The PROPOSE-scoped change-manager bearer the retirement writes with, in the same
# BWS project as the read bearer above and read by the same broad identity. The scope reaches
# more than the retirement route; `work_watcher/change_manager.py` allowlists exactly one path,
# which is where that bound is asserted and tested.
CHANGE_MANAGER_PROPOSE_UUID="acccb346-4baa-43ec-a1d4-b4a400c048ee"
# The `sds-bridge` sender's alert-hub token (bridge Part 3), BWS `ALERT_HUB_SENDER_TOKEN_SDS_BRIDGE`
# in `SDS Operator`, listed in `.bws-secrets.toml`. Only the watcher uses it, to hold one alert open
# for a record whose work has a failed unit; the carry never does.
SDS_BRIDGE_ALERT_UUID="b415d03b-f92d-46b1-8a9d-b4f10103df49"
# The read-only lane App's private key and id (ADR-0059 increment 3), `alobar-sds-lanes-read`, in
# `SDS / Lane Apps`. Read in the container only, piped straight into `sds-github-mint`.
READ_APP_KEY_UUID="314a966c-5654-4e3c-8358-b4fd01268775"
READ_APP_ID="5684758"
# The factory-events read password (`factory-events-read-password`), for the carry alone.
FACTORY_EVENTS_READ_UUID="2f708d08-ea5d-4d11-bde0-b50200c9a60b"
# The packages repository the container clones each pass, as a bare `https://github.com/` URL.
PACKAGES_REMOTE="https://github.com/AlobarQuest/intent-packages.git"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# The shared BWS reader (`sds-bws.sh`), which carries the colour guard: `--color no` and an
# environment with the forcing variables removed, since FORCE_COLOR / CLICOLOR_FORCE make
# `bws secret get` wrap its JSON in ANSI escapes even when stdout is a pipe. Sourced first: the host
# test below is its `sds_in_lane_container`.
# shellcheck disable=SC1091
source "$REPO_ROOT/scripts/sds-bws.sh"

# Outside the lane's container this refuses before the outcome alarm begins or anything is read:
# begun here, the alarm would ping the production check.
if ! sds_in_lane_container; then
  echo "FATAL: no secrets-broker socket or BWS_ACCESS_TOKEN: the work-carrier lane runs only in its container, through lane-run" >&2
  exit 1
fi

# THIS CHECK IS AN OUTCOME ALARM (ADR-0021 amendment 2), as `sds-membership-check`'s is. This script's
# exit code reaches a person only through Healthchecks:
# `/start` before the pass, then success on 0 or `/fail` on anything else, with both phases' report
# as the body, which alert-hub delivers. A finding pages; a pass that stops pinging goes down after
# the grace. Only a `--register` run pings: the bare form is a person looking, and must neither
# page nor reset the timer of a schedule that may have stopped. An unresolved check logs one line
# and never stops the pass.
CHECK_NAME="sds-work-carrier"
_wants_register=0
for _arg in "$@"; do
  if [ "$_arg" = "--register" ]; then _wants_register=1; fi
done
# shellcheck disable=SC1091
source "$REPO_ROOT/scripts/sds-deadman.sh"
sds_outcome_begin "$CHECK_NAME" work-carrier "$_wants_register"

unset CHAIN_DB_HOST CHAIN_DB_PORT CHAIN_DB_NAME CHAIN_PASSWORD PACKAGES_CLONE
# ---- THE LANE'S CONTAINER (ADR-0059 increment 4, step 3f-2) ---------------------------------
# Every read goes through the lane's socket, or takes the lane's one token from the environment
# (`sds_bws_value` with one argument), so no credential appears in a process argument. Each secret
# is always read, never taken from the environment, which `lane-run` passes nothing else through.
FROM=" (the lane's socket or token)"

# THE CHAIN'S SETTINGS COME FROM THE COMPOSE, and a missing one fails the pass before anything is
# read. There is no file mode to fall back to: a carry that
# couldn't reach the database chain would refuse every record (ADR-0055 amendment 26 item 5).
for _setting in FACTORY_EVENTS_DB_HOST FACTORY_EVENTS_DB_PORT FACTORY_EVENTS_DB_NAME; do
  [ -n "${!_setting:-}" ] || sds_outcome_fail \
    "FATAL: $_setting is not set in the lane's container: the factory-events chain can't be read"
done
CHAIN_DB_HOST="$FACTORY_EVENTS_DB_HOST"
CHAIN_DB_PORT="$FACTORY_EVENTS_DB_PORT"
CHAIN_DB_NAME="$FACTORY_EVENTS_DB_NAME"
# Passed to the carry and the verify alone, as an assignment prefix, never to `work-watcher`.
unset FACTORY_EVENTS_APPEND_PASSWORD FACTORY_EVENTS_READ_PASSWORD \
  FACTORY_EVENTS_DB_HOST FACTORY_EVENTS_DB_PORT FACTORY_EVENTS_DB_NAME

CHANGE_MANAGER_TOKEN="$(sds_bws_value "$CHANGE_MANAGER_UUID")"
[ -n "$CHANGE_MANAGER_TOKEN" ] || sds_outcome_fail \
  "FATAL: could not read the change-manager credential from BWS$FROM"
export CHANGE_MANAGER_TOKEN
# The SYSTEM bearer, every pass: the watcher reads what each record caused with it on a bare pass
# too. It reaches the carry's own
# variable only on `--register`, below: a reporting carry is not entitled to the
# right to register. (The watcher's exported copy is in every later child's
# environment; the carry never reads that name.)
WORK_CARRIER_ORCHESTRATOR_TOKEN="$(sds_bws_value "$ORCHESTRATOR_SYSTEM_UUID")"
[ -n "$WORK_CARRIER_ORCHESTRATOR_TOKEN" ] || sds_outcome_fail \
  "FATAL: could not read the orchestrator system credential from BWS$FROM"
SDS_MEMBERS_OBSERVER_TOKEN="$(sds_bws_value "$OBSERVER_UUID")"
[ -n "$SDS_MEMBERS_OBSERVER_TOKEN" ] || sds_outcome_fail \
  "FATAL: could not read the orchestrator observer credential from BWS$FROM"
export SDS_MEMBERS_OBSERVER_TOKEN
CHAIN_PASSWORD="$(sds_bws_value "$FACTORY_EVENTS_READ_UUID")"
[ -n "$CHAIN_PASSWORD" ] || sds_outcome_fail \
  "FATAL: could not read the factory-events read password from BWS$FROM"

if [ "$_wants_register" -eq 1 ]; then
  export WORK_CARRIER_ORCHESTRATOR_TOKEN
  export WORK_CARRIER_OBSERVATION_KEY_ID="work-carrier-observer"
  WORK_CARRIER_OBSERVATION_TOKEN="$(sds_bws_value "$WORK_CARRIER_OBSERVATION_UUID")"
  [ -n "$WORK_CARRIER_OBSERVATION_TOKEN" ] || sds_outcome_fail \
    "FATAL: could not read the work carrier's own observation bearer from BWS$FROM"
  export WORK_CARRIER_OBSERVATION_TOKEN
  SDS_BRIDGE_ALERT_TOKEN="$(sds_bws_value "$SDS_BRIDGE_ALERT_UUID")"
  [ -n "$SDS_BRIDGE_ALERT_TOKEN" ] || sds_outcome_fail \
    "FATAL: could not read the sds-bridge alert sender token from BWS$FROM"
  export SDS_BRIDGE_ALERT_TOKEN
  # The compose sets it to the lane's volume (decision 1, "Lane state").
  [ -n "${WORK_WATCHER_STATE_DIR:-}" ] || sds_outcome_fail \
    "FATAL: WORK_WATCHER_STATE_DIR is not set in the lane's container"
  export WORK_WATCHER_STATE_DIR
  mkdir -p "$WORK_WATCHER_STATE_DIR" || sds_outcome_fail \
    "FATAL: could not create the alert state directory $WORK_WATCHER_STATE_DIR"
  WORK_WATCHER_CHANGE_MANAGER_TOKEN="$(sds_bws_value "$CHANGE_MANAGER_PROPOSE_UUID")"
  [ -n "$WORK_WATCHER_CHANGE_MANAGER_TOKEN" ] || sds_outcome_fail \
    "FATAL: could not read the change-manager propose credential from BWS$FROM"
  export WORK_WATCHER_CHANGE_MANAGER_TOKEN
else
  # A reporting pass lists with the READ bearer it already has.
  export WORK_WATCHER_CHANGE_MANAGER_TOKEN="$CHANGE_MANAGER_TOKEN"
fi
export WORK_WATCHER_ORCHESTRATOR_TOKEN="$WORK_CARRIER_ORCHESTRATOR_TOKEN"

# THE REPOSITORIES ARE THE WATCHER'S, NOT LISTED HERE: `work-watcher repositories` prints the
# packages repository and each repository whose pull request a live record names, the only
# repositories this pass reads on GitHub (ADR-0059 decision 2: the mint names only the lane's
# repositories). AN UNDERIVABLE LIST MINTS NOTHING, AND SAYS SO, on this launcher's scale: the
# subcommand exits 1 for an unreadable listing and 2 for a missing credential, as the watcher's
# pass would, and that code is the pass's; any other non-zero code is passed through verbatim.
REPOSITORIES="$(env -u BWS_ACCESS_TOKEN -u SDS_SECRETS_SOCKET \
  "$REPO_ROOT/.venv/bin/work-watcher" repositories)"
derive_rc=$?
if [ "$derive_rc" -ne 0 ]; then
  sds_outcome_fail \
    "the work lane's repositories could not be derived: work-watcher repositories exited $derive_rc; nothing was minted or carried" \
    "$derive_rc"
fi
TARGETS=()
while IFS= read -r repository; do
  [ -n "$repository" ] && TARGETS+=(--repository "$repository")
done <<< "$REPOSITORIES"
[ "${#TARGETS[@]}" -gt 0 ] || sds_outcome_fail \
  "the work lane's repositories could not be derived (an empty list); nothing was minted or carried" 2

# THE GITHUB TOKEN IS MINTED EACH PASS, bare or not, after the derivation, because the mint names
# its repositories. The App's key goes from the BWS read straight to the mint's stdin in its
# stored form, base64 of the PEM; it is never in a variable, an argument or a file, and the mint
# runs without the lane's token or the socket's marker. The three permissions are what the pass's
# reads use: the clone and, for a policy-approved reissue, the emitter's fetch of revision N-1's
# approval commit into it (`contents`, ADR-0055 amendment 39), the watcher's one GET of a pull
# request (`pull_requests`), and `metadata`, which GitHub grants with every token.
WORK_CARRIER_GITHUB_TOKEN="$(sds_bws_value "$READ_APP_KEY_UUID" \
  | env -u BWS_ACCESS_TOKEN -u SDS_SECRETS_SOCKET "$REPO_ROOT/.venv/bin/sds-github-mint" \
      --app-id "$READ_APP_ID" "${TARGETS[@]}" \
      --permission metadata=read --permission contents=read --permission pull_requests=read)"
mint_rc=$?
if [ "$mint_rc" -ne 0 ] || [ -z "$WORK_CARRIER_GITHUB_TOKEN" ]; then
  sds_outcome_fail "FATAL: could not mint the work lane's GitHub token from the read-only App (sds-github-mint exited $mint_rc)"
fi
export WORK_CARRIER_GITHUB_TOKEN

# EVERY BWS READ IS DONE, and nothing after this needs a BWS identity, git and the programs
# included, so neither the lane's token nor the socket's marker reaches any of them.
unset BWS_ACCESS_TOKEN SDS_SECRETS_SOCKET

# THE PACKAGES CLONE, shallow, at `main`, into a directory the pass discards (decision 1). The
# image links `/intent-packages` to `$PACKAGES_CLONE`, so `package_sources` finds its `src`
# beside `/app` (`_intent_packages_src`), and the carry and the watcher read the same checkout.
# `WORK_CARRIER_CLONE_ROOT` is a test seam: `lane-run` never passes it.
# shellcheck disable=SC1091
source "$REPO_ROOT/scripts/sds-git.sh"
sds_git_credential WORK_CARRIER_GITHUB_TOKEN || sds_outcome_fail \
  "FATAL: could not give git the work lane's GitHub credential"
_CLONE_ROOT="${WORK_CARRIER_CLONE_ROOT:-/var/tmp/sds-work-carrier}"
PACKAGES_CLONE="$_CLONE_ROOT/intent-packages"
rm -rf -- "$PACKAGES_CLONE" || sds_outcome_fail \
  "FATAL: could not discard the previous pass's packages clone at $PACKAGES_CLONE"
# git's own message is kept for the report; it never holds the header (no trace is on).
_clone_out="$(git clone --quiet --depth 1 --single-branch --branch main \
  "$PACKAGES_REMOTE" "$PACKAGES_CLONE" 2>&1)" || sds_outcome_fail \
  "FATAL: could not clone $PACKAGES_REMOTE into $PACKAGES_CLONE: $_clone_out"
export WORK_CARRIER_CHECKOUT_ROOT="$_CLONE_ROOT"
export WORK_WATCHER_PACKAGES_CHECKOUT="$PACKAGES_CLONE"
# The image's security-standards (its `src` and registry, at the pin), which `package_sources`
# and intent-packages' `verify-approval` read. `lane-run` passes no `SECURITY_STANDARDS_DIR`.
export SECURITY_STANDARDS_DIR="$REPO_ROOT/security-standards"

export PATH="$REPO_ROOT/.venv/bin:$PATH"

# THE WORST OUTCOME WINS, and an UNRECOGNISED code is the worst of all.
#
# The `for rc in 1 3 2` fold these launchers have used elsewhere lets any code outside {0,1,2,3}
# -- 127 for a missing binary is the one that actually happens -- fall through to `exit 0`, so a
# scheduled job that never ran reports a clean pass. Ranking instead means an unknown code is
# both preserved and dominant.
_rank() {
  case "$1" in
    0) echo 0 ;;
    3) echo 1 ;;
    1) echo 2 ;;
    2) echo 3 ;;
    *) echo 4 ;;
  esac
}

WORST_CODE=0
WORST_RANK=0
_record_outcome() {
  local rank
  rank="$(_rank "$1")"
  if [ "$rank" -gt "$WORST_RANK" ]; then
    WORST_RANK="$rank"
    WORST_CODE="$1"
  fi
}

# THE WATCHER RUNS FIRST, and the order is load-bearing rather than cosmetic. The carry selects
# on `status=approved`; a record whose work is already built is still in that queue until the
# watcher retires it, so a carry that read the listing first would re-register a finished
# revision and draw the very refusal ADR-0029 exists to remove -- then watch the record be
# retired a second later, having reported a finding on the morning the defect was fixed.
if [ "$_wants_register" -eq 1 ]; then
  "$REPO_ROOT/.venv/bin/work-watcher" --retire >> "$SDS_OUTCOME_REPORT" 2>&1
  _record_outcome "$?"
else
  "$REPO_ROOT/.venv/bin/work-watcher" >> "$SDS_OUTCOME_REPORT" 2>&1
  _record_outcome "$?"
fi

_carry=1
# THE CHAIN VERIFY, EVERY CONTAINER PASS, AFTER THE RETIREMENT AND BEFORE THE CARRY (D-52 A:
# "the carrier's first VPS pass carries the VPS verify"; ADR-0059 amendment 7, item 4 act 5). The carry reads the chain only for a
# queued record, so on an empty queue nothing else would prove the container reaches and verifies
# it. `orchestrator.factory_chain_read` walks every row under the read role in one read-only
# snapshot and prints one JSON record. A verified record also carries every `package.approved`
# event, which `package_sources` matches against and which grows with the chain, so only its
# summary fields (outcome, seq, head prefix, event count, a break's message, an error's type)
# reach the report; never the password, which the module never prints. Its stderr is discarded
# deliberately, as `package_sources` discards it: a driver's text can repeat connection details (ADR-0055 amendment 24 item 13), and
# the outcome isn't lost, because anything but a verified walk is a tool failure (1) with the
# record in the report, and the carry doesn't run. The retirement runs first because it reads no
# chain: a database outage mustn't stop built work being retired or its alerts resolving.
_verify_out="$(FACTORY_EVENTS_READ_PASSWORD="$CHAIN_PASSWORD" \
  FACTORY_EVENTS_DB_HOST="$CHAIN_DB_HOST" \
  FACTORY_EVENTS_DB_PORT="$CHAIN_DB_PORT" \
  FACTORY_EVENTS_DB_NAME="$CHAIN_DB_NAME" \
  PYTHONPATH="$SECURITY_STANDARDS_DIR/src" \
  "$REPO_ROOT/.venv/bin/python" -m orchestrator.factory_chain_read 2>/dev/null)"
_verify_rc=$?
# The record is the last line. The summary parse exits 0 only for `"outcome": "verified"`.
# THE SCAN FEED (ADR-0059 amendment 11, decision item 3). A verified record's `portfolio_scan`,
# the newest usable `portfolio.scanned` event or the reason there is none, is written to a file
# this pass owns and removes, and handed to the carry as `--portfolio-scan`: the container reads
# no host file and `lane-run` passes nothing new. Only a verified walk writes it, so the carry
# never sees an event from a chain that didn't verify; the report still gets only the summary.
_FEED_FILE="$(mktemp "${TMPDIR:-/tmp}/sds-work-carrier-feed.XXXXXX")" \
  || sds_outcome_fail "FATAL: could not create the pass's scan feed file"
_verify_summary="$(printf '%s\n' "$_verify_out" | tail -n 1 | "$REPO_ROOT/.venv/bin/python" -c '
import json, sys
try:
  record = json.loads(sys.stdin.read())
except ValueError:
  record = None
if not isinstance(record, dict):
  print("outcome=unreadable")
  sys.exit(1)
fields = ("outcome", "seq", "head", "events", "error", "error_type")
print(" ".join(f"{name}={record[name]}" for name in fields if name in record))
if record.get("outcome") != "verified":
  sys.exit(1)
with open(sys.argv[1], "w", encoding="utf-8") as feed:
  json.dump(record.get("portfolio_scan"), feed)
' "$_FEED_FILE")"
_verified_rc=$?
if [ "$_verify_rc" -ne 0 ] || [ "$_verified_rc" -ne 0 ]; then
  echo "[chain] FATAL: the factory-events chain did not verify (exit $_verify_rc):" \
    "${_verify_summary:-no record}; nothing was carried" >> "$SDS_OUTCOME_REPORT"
  _record_outcome 1
  _carry=0
else
  echo "[chain] ${_verify_summary}" >> "$SDS_OUTCOME_REPORT"
fi

# A chain that didn't verify carries nothing: the report says so and the pass exits 1.
if [ "$_carry" -eq 1 ]; then
  FACTORY_EVENTS_READ_PASSWORD="$CHAIN_PASSWORD" \
    FACTORY_EVENTS_DB_HOST="$CHAIN_DB_HOST" \
    FACTORY_EVENTS_DB_PORT="$CHAIN_DB_PORT" \
    FACTORY_EVENTS_DB_NAME="$CHAIN_DB_NAME" \
    "$REPO_ROOT/.venv/bin/work-carrier" "$@" ${_FEED_FILE:+--portfolio-scan "$_FEED_FILE"} \
    >> "$SDS_OUTCOME_REPORT" 2>&1
  _record_outcome "$?"
fi
unset CHAIN_PASSWORD
if [ -n "${_FEED_FILE:-}" ]; then
  rm -f -- "$_FEED_FILE" \
    || echo "[feed] could not remove $_FEED_FILE; it holds repository names and statuses only" \
      >> "$SDS_OUTCOME_REPORT"
fi
# The container's clone is removed here, at the end of a pass that reaches it, and before every
# clone. A pass that stops earlier (a failed `sds_outcome_fail`) leaves it for the next pass to
# remove; a clone left behind holds no credential (the header lives only in the environment), so a
# failed removal is logged and doesn't change the pass's code.
if [ -n "${PACKAGES_CLONE:-}" ]; then
  rm -rf -- "$PACKAGES_CLONE" \
    || echo "[clone] could not discard $PACKAGES_CLONE; the next pass removes it" >> "$SDS_OUTCOME_REPORT"
fi

sds_outcome_end "$WORST_CODE"
