# The rotation proposer

ADR-0054 amendment 1. `src/rotation_proposer/` turns a credential that infraops reports due for
rotation into a revision of that credential's standing package and, after Devon approves the
revision by name, into a `work` change record. Launcher: `scripts/run-rotation-proposer.sh`.
Its container's crontab (`lanes/rotation-proposer/crontab`) runs `lane-run rotation-proposer
--submit` daily at 06:31 New York time, and its dead-man check is `sds-rotation-proposer`, with
exit 3 as its finding code. Whether the check is pinging is read from the Healthchecks listing, not
from this page.

## What it reads

- **What is due: infraops, not this repository.** It runs
  `node <infraops checkout>/dist/cli/security-drift-cli.js cred-findings` and reads JSON. That
  subcommand applies infraops' own due rule (`credFindings`) to the registries listed in
  `cred-consumers.list` (in `INFRADRIFT_CONFIG_DIR`) and to `cred-rotation-state.json` (in
  `SECURITY_DRIFT_STATE_DIR`). On the Mac both default to `~/.config/infra-drift`. In the lane's
  container the compose names both, and the state file lives on the lane's volume (ADR-0059
  Amendment 12 decision item 1); the launcher refuses a pass with exit 2 when either is unset or
  the state file is missing, and writes the list each pass from its clones of the four registries
  (`docs/operations/deploy.md`). This program opens neither file. The JSON shape is pinned by `tests/fixtures/rotation_findings.json`, a
  byte-identical copy of infraops' file. A change to either side starts there.
- **Each handed-over credential's anchor: the same answer.** `last_rotated` serves the date
  infraops measures that credential's age from (its recorded rotation, else the registry's
  `last_rotated`, else `created`), due or not. It's `null` for a row with none of these.
- **Rotation records and their units: on a `--submit` pass.** It reads every `work` record through
  `bump_proposer`'s client, and each record's work and each unit's history through its own GET-only
  client (`rotation_proposer/client.py`), on the observer bearer.
- **The packages: the intent-packages checkout** that `bump-proposer` uses, from the same variable
  (`BUMP_PROPOSER_PACKAGES_CHECKOUT`).

An infraops checkout without the `cred-findings` subcommand (infraops-mcp-server #109) answers
`unknown command`. The pass then exits 2. Land #109 and pull that checkout before any pass is
expected to work.

## Which rotation, and its name

Each credential yields one rotation per pass. When infraops reports several triggers for one
credential, the precedence is exposure, then request, then age. The trigger decides the
`occurrence` the package revision carries:

| Trigger | infraops check | occurrence |
| --- | --- | --- |
| exposure | `cred.exposure-rotate` | `<exposure id>-exposure` |
| request | `cred.rotation-requested` | `<rotate_requested date>-requested` |
| age | `cred.rotation-age` | `<date it last rotated>-age` |

The occurrence never contains today's date. If it did, every daily pass would see a new rotation
and revise the package again. `cred.unknown-class` is skipped. Any other check this program does
not know is reported `unrecognised`, which is a finding.

## The order of acts, across passes

For a due credential whose package is `rotation-<credential_id>`:

1. **First pass.** File the observation (`rotation_proposer` / `rotation_due` / subject
   `credential`). Then `revise` the package, write the quoted `occurrence:` line and the
   registry's destination list, `transition --to ready_for_review`, re-pin the hash fixture,
   commit, and publish. The publish goes through `bump_proposer.standing.publish`, which is the
   one publishing act. Nothing is proposed. The line reads `revised`. A package the proposer
   generated is re-rendered in that revision when its derived plan changed (see "A revision
   re-renders a generated package"). A credential with no
   package gets one generated instead (see "A package generated from the registry"), and the
   line reads `generated`.
2. **Passes while it waits.** The pass writes nothing and reports `awaiting-approval`.
3. **Devon approves the revision by name**, in the packages checkout, and publishes that commit.
   This program never runs `approve`. There are two exceptions, each approved by the standing
   approval's policy and checked by the work carrier before it registers the intake: a lane
   credential's revision 1 on the issue plan (see "Check a lane credential's revision 1 for the
   standing approval"), and a reissue of an orchestrator or change-manager bearer (see "Check a
   reissue for the standing approval"). Each works only once intent-packages' grant for it and
   the carrier's identity exist; until then Devon approves that revision by name too. The approval
   does not move the hash fixture (`package_hash` drops `status`), so the commit holds the
   package and its lineage only. The checkout must be clean and level with `origin/main` again
   before the next pass, or the pass exits 2. Before approving, Devon does two reads of
   `profile_fields.destinations` (ADR-0055 amendment 2):
   - **Read its change against the last approved revision**, not the proposer's latest commit:
     the baseline is the `commit` of the latest entry under `approvals:` in the package's
     `lineage.yaml` (`git diff <that commit> -- packages/rotation-<credential_id>/package.yaml`).
     The proposer writes the registry's list, so a change in it is a change to the registry since
     that approval: read it as a change to what the rotation will write.
   - **Compare it with the registry.** Run
     `.venv/bin/rotation-worker compare-destinations <credential_id>`. It fetches intent-packages
     and the registry repositories (`REGISTRY_REPOSITORIES`) into its own mirrors (`~/.cache/rotation-worker/mirrors`),
     and prints the registry's destinations as a package lists them, then compares them with the
     package's, both at `main`: `both`, `registry` (missing from the package) or `package` (not in
     the registry) on each line, then the verdict. Exit 0 means equal; 1 means the registry
     changed after the revision was written, and the next pass acts as step 4 describes; 2 means
     it couldn't read one of them. The command is the executor's own comparison
     (`src/rotation_worker/compare.py`).
4. **The next pass.** If the registry's destinations changed since the approved revision was
   written, the pass revises it again instead of proposing (step 1), because the executor would
   refuse the first unit of a package that differs from the registry. One case is refused instead:
   a package the proposer generated whose criteria describe no plan its row derives, for example
   because the destination change adds a `distribute` step. `reissue_body` raises
   `StatedPlanError`, the pass reports that credential's `error` and writes nothing, neither a
   revision nor a proposal, and an operator hand-revises the package onto the derived plan
   (ADR-0055 amendment 20 decision 3). Otherwise it files the observation again. It replays and
   returns the same id. Then it proposes the `work` record with the propose-scoped bearer. The
   record names the approved revision and that observation, with `bump_proposer`'s asserted fields
   (`WORK_RECORD_FIELDS`). Later passes replay it. Once Devon approves the record, the work carrier
   registers its intake, and the rotation decomposer proposes its decomposition for a person to
   approve on `/review` (see "The rotation decomposer" in `rotation-executor.md`).
5. **The pass after the rotation completes.** The work watcher retires the record once every unit
   it caused has completed: `resolved`, decided by `work-watcher`. A due credential whose carrying
   revision has such a record reports `retired` and nothing is proposed again. The record walk
   below does the recording. These cases record nothing and are findings while the credential is
   due:
   - **`resolved-by-person`:** the record was resolved by anyone but `work-watcher`, which says
     nothing about whether the work completed. A person decides what happened.
   - **`exposure-open`:** the rotation completed, but `record-rotation` doesn't close an exposure.
     Once the old value is confirmed dead, a person runs `security-drift-cli resolve-exposure` and
     `record-rotation` for the credential.
   - **`due-after-rotation`:** the rotation is no later than `last_rotated`, and infraops still
     reports the credential due. A person reads why.
   - **`record-wontfix`:** the carrying revision's record is `wontfix`, so proposing it again would
     only replay. See "After a cancelled rotation" in `rotation-executor.md`.

## The record walk

After the due walk, a `--submit` pass reads the rotation records themselves, whether or not their
credentials are due. A dry run reads no records.

- **`stalled`:** an approved record of the package's current revision has a `failed` or `cancelled`
  unit. The detail names the units. A unit replaced by superseding its approval isn't counted. The
  finding and its alert stay until a person acts: requeue or retry the unit, or follow "After a
  cancelled rotation" in `rotation-executor.md`. A record of an earlier revision never stalls.
- **`recorded`:** for each credential, the pass takes the highest-revision record retired by
  `work-watcher`. It runs `security-drift-cli record-rotation --cred <credential_id> --date
  <YYYY-MM-DD>` when the rotation's date is later than `last_rotated`, compared by day. The next
  `cred-findings` then stops reporting a requested or aged credential due.

The date is the UTC day the record's last unit completed, read from the units' history.
change-manager serves no date on a record. The work watcher retires a record only after its units
complete, so this date can be earlier than the retirement and never later.

The comparison is all that makes a repeat pass safe, because infraops accepts an earlier date. So
the walk records nothing in these cases:

- The record was resolved by a person, or the rotation answers an exposure: one open now, or the
  occurrence in the record's own `reasoning`.
- The registry doesn't hand the credential to the SDS.
- The rotation isn't later than `last_rotated`, which includes a date written in the registry. A
  `null` anchor has no date, so any rotation is later than it.
- infraops predates the field, so `last_rotated` is absent from its answer. The walk skips
  recording, and a due credential whose rotation finished reports `error`.

These are that credential's `error`, which holds its alerts, and the next pass tries again:

- A record with no usable id or revision, or whose `reasoning` names no occurrence.
- A record or unit history that can't be read, or shows no completion.
- A handed-over credential missing from `last_rotated`, which is a malformed answer.
- A `record-rotation` that fails.

Compared with `bump_proposer`, the order is observe, revise, publish, propose, with the approval
moved out of the pass and given to a person. `bump_proposer` approves by policy and proposes in the
same pass.

## Alerts

After a `--submit` pass the proposer syncs alert-hub alerts as sender `sds-bridge`
(`rotation_proposer/alerts.py`). Every one is kind `alert`, never a notice. The state directory is
`ROTATION_PROPOSER_STATE_DIR`, default `~/Library/Application Support/sds/rotation-proposer`; it
holds `alerts.json`, the `warning` alerts the pass fired, `alerts-critical.json`, the `critical`
ones, and `approval-since.json`, when each approval wait was first seen.

- `rotation-finding:<credential>:<status>` fires on the pass that reports a finding status, and
  resolves on the first pass that doesn't. It's `warning`, except `manual-exposure`, which is
  `critical` (see "Credentials not handed over").
- `rotation-approval:<credential>` fires once a credential has stayed `awaiting-approval` or
  `declined` for 48 hours, at `warning`. Waiting on a named person is the lane working, but not for
  days.

`KeyedAlerts` sends one severity, and a state file has one `sync` caller, so the `critical` alerts
have their own instance and file. That instance runs only when it has an alert to fire or one to
remember, so a pass that never reports `manual-exposure` creates no file.

A pass that couldn't use its inputs (exit 2) syncs nothing, so every remembered key holds. A
credential reporting `error` holds its remembered keys in both files, and its approval clock: that status may only
say a fetch failed, which says nothing about its other findings, and the code can't tell it from a
genuine error on one credential. The sightings are written before alert-hub is asked and kept when
it refuses, so an outage never restarts a clock. A failed sync is printed to stderr and never
changes the exit code.

## States it reports and does not touch

- **`stalled`** (a finding): see "The record walk".
- **`stacked`** (a finding): the tip awaits review for one occurrence while infraops reports
  another. The pass does not replace a revision Devon is reviewing.
- **`declined`**: Devon rejected the revision that carries this occurrence.
- **`unexpected-state`** (a finding): any lifecycle state this lane never writes.
- **`legacy`** (on the Mac only): the registry has not marked the credential `rotated_by_sds`, and
  no package exists. A person rotates it, and infraops' 03:00 scan reports it to change-manager as
  a manual item; this lane does nothing. In the lane's container the same credential reports a
  `manual-*` finding instead (see "Credentials not handed over").
- **`not-handed-over`** (a finding): a standing package exists, but the registry has not marked the
  credential `rotated_by_sds`. The pass never acts on it, because a person may be rotating it.
  Set the flag in the credential's `.cred-consumers.toml`, and only when no such rotation is in
  flight.
- **`ungranted`** (a finding): the registry hands the credential to the SDS, but the member record
  does not grant `credential_rotation` on its repository. The pass observes, revises, generates
  and proposes nothing for it; a finished rotation still records, and stranded records are still
  reported. Grant it with a member proposal (`docs/operations/membership.md`), or clear the flag.
- **`unlaned`** (a finding): the registry hands the credential to the SDS, but no plan can be
  derived for it, so no package is generated and a generated one isn't revised: its registry
  `class` names no type the SDS rotates (`rotation_worker.types.CLASS_TYPES`), or its type has an
  issue plan and a rotation plan and infraops serves no `last_rotated` for it, or its type has only
  an issue plan and infraops records it issued. The pass writes nothing for it.

## Credentials not handed over

In the lane's container, a due credential the registry doesn't mark `rotated_by_sds` is a finding,
and the pass alerts on it (ADR-0059 Amendment 12 decision item 4). The state file lives on the
lane's volume, and once infraops' Mac scan stops reading it, this pass is the only signal a person
gets. The launcher's container branch sets `ROTATION_PROPOSER_REPORT_NOT_HANDED_OVER=1` on every
pass, and its Mac branch unsets it. Unset, or set to anything but `1`, the pass reports `legacy`.

| infraops check | Status | Severity |
| --- | --- | --- |
| `cred.exposure-rotate` | `manual-exposure` | `critical` |
| `cred.rotation-requested` | `manual-request` | `warning` |
| `cred.rotation-age` | `manual-age` | `warning` |

Each credential reports one of them, by the precedence in "Which rotation, and its name". infraops
reports no age or request beside an open exposure, so the one combination the precedence decides
is a request with an age: the pass reports `manual-request`, whose detail says that the same
rotation answers the age. A credential with a standing package also reports `not-handed-over`. The
pass never acts on either: it observes, revises and proposes nothing.

A `manual-exposure` alert stays firing until infraops stops reporting the exposure, which is when
`resolve-exposure` records it (Infra Brain rule 1032). Each alert's detail carries the manual
checklist that infraops' change-manager item carried. Before the steps, read the credential's
`.cred-consumers.toml` row. It names the class's landmines, the open preconditions, the provider,
the replacement scope, the keeper and the consumers, none of which the alert carries.

1. **Create:** mint the replacement at the provider, and name it distinctly.
2. **Store and deploy:** update the keeper in BWS in place, then every mapped consumer.
3. **Revoke:** revoke the old credential at the provider once the consumers verify.
4. **Record:** run infraops' `security-drift-cli record-rotation --cred <credential> --date now`.
   For an exposure, then run `security-drift-cli resolve-exposure --cred <credential> --exposure
   <id>`. The next pass resolves the alert.

A row whose disposition is `revoke-no-replacement` has no replacement: revoke the credential, retire
the BWS copy, close any exposure with `resolve-exposure`, and delete the row. `record-rotation`
refuses that row.

Both commands write `cred-rotation-state.json` on the lane's volume, so they run inside the lane's
container, as its user, from an interactive session (ADR-0059 Amendment 12 decision item 2). A write
on the Mac never reaches the volume. Where the infraops CLI and the registry files are between
passes is settled by the rotation proposer's cut-over.

Every finding carries `rotated_by_sds` from infraops' `cred-findings`. A finding without it (an
infraops older than the handover) stops the whole pass with exit 2.

## A package generated from the registry

A due credential whose registry row sets `rotated_by_sds`, with no standing package, gets revision
1 generated (`src/rotation_proposer/generate.py`, ADR-0055 amendment 15, increment 4). Its type is
its registry `class`, through `CLASS_TYPES`; everything the executor reads follows from that
type's capabilities and the row:

- **Criteria:** one per machine step of the derived plan (`plans.derive`), numbered as the plan
  numbers them, with the evidence text the executor's `select_plan` and the verifier read.
- **Issue or rotation:** a type that declares an issue plan (`bws-lane-token`,
  `healthchecks-ping-url`; ADR-0055 amendment 19) gets it when infraops' `last_rotated` for the
  credential is null, and its rotation plan when it holds a date. `_record_retired` writes that
  date once `work-watcher` retires the issue's record. Every other type gets its rotation plan
  whatever `last_rotated` says. An issue package states no retire and allows no
  `credential_revoke`.
- **Reach:** `external_system`, plus `operator_machine` for a credential the Mac keeps and
  `live_estate` for a hosted service.
- **Authority:** reading and writing secrets, minting and revoking where the provider does them
  by machine, and changing infrastructure for a hosted service; the rest is prohibited.
- **Destinations and occurrence:** the row's destinations and the due occurrence.

intent-packages' `create-rotation` validates it and writes it with its first lineage entry; the
proposer then takes it to `ready_for_review` and publishes it like any revision, and Devon
approves it by name. The proposer sees only due credentials, so a newly flagged credential gets
its package when it first comes due. Onboarding a credential is therefore its registry row: a
`class` the SDS rotates and `rotated_by_sds = true`, in a registry repository the member record
grants `credential_rotation`. The grant is read on every `--submit` pass that would write, not at
onboarding: a due credential whose repository lacks it is reported `ungranted` (a finding) before
any observation, revision, generation or proposal. Recording a finished rotation and reporting ask
no grant, so a rotation that resolved records even with its grant withdrawn. A dry run reads no
record and says so. An empty record or one that can't be read is an `error` for each credential
that needed it, which holds that credential's other alerts; the rest of the pass, its report and
its alerts go on. `membership_check` reports a `rotated_by_sds` row of a type the SDS rotates in a
repository without the grant, and the reverse.

### A revision re-renders a generated package

A revision of a package the proposer generated (`created_by: rotation-proposer`) re-renders its
criteria, prose and authority only when the plan its row derives (`plan_for`, with the
`last_rotated` signal) isn't the plan its criteria state (`select_plan`'s match). The check is
`generate.reissue_body`, run in `cli._act` before anything is written, and `standing.write_body`
writes the result over every top-level block except the package's identity, lifecycle and
`created_at` (ADR-0055 amendment 20, HQ D-32). One case changes plan: a lane token's issue
package once infraops dates its `last_rotated`, so its first reissue states the full plan. Devon
approves the new criteria in that revision's one click, and the `revised` line says
"re-rendered for its derived plan".

- A generated package whose plan is unchanged keeps its approved wording; the revision writes
  only its occurrence and destinations.
- A hand-authored package, including the four on pinned pre-derivation plans, is never
  re-rendered.
- A type with two plans and no `last_rotated` for the credential is `unlaned`, and a generated
  package whose criteria describe no plan its row derives is an `error`. Neither writes anything.

## Check a lane credential's revision 1 for the standing approval

`rotation-proposer standing-approval <credential_id>` checks ADR-0055 amendment 22's decision item
2 on a lane credential's standing package and reports each condition. It approves nothing, writes
nothing and needs no credential. HQ runs it only after amendment 22's increment 1
(intent-packages' schema-4 grant) lands; until then every rotation revision still needs Devon's
named approval.

It reads the following sources:

- **The registry row:** at each registry repository's `main`, through the command's own mirror
  (`~/.cache/rotation-proposer-standing-approval/mirrors`), so it never shares refs with the
  scheduled pass, as `rotation-worker compare-destinations` reads it.
- **The package and its lineage:** `packages/rotation-<credential_id>/package.yaml` and
  `lineage.yaml` at one intent-packages `main` commit, through the same mirror. It doesn't read the
  local packages checkout.
- **`last_rotated`:** infraops' `cred-findings`, as a pass reads it. An infraops that serves no
  `last_rotated`, or none for the credential, is an unreadable read, never a null.

It checks the following conditions, in `src/rotation_proposer/standing_approval.py`, one function
each:

| Condition | Refuses unless |
| --- | --- |
| `proposer_generated` | `generate.render` from the row, with the package's own occurrence and `created_at` and the plan `last_rotated` implies, equals the package in every field apart from `status`, and `created_by` is `rotation-proposer`. |
| `unapproved_revision_1` | The package is revision 1, and its lineage names it, lists one revision (revision 1), records no approval and is `ready_for_review`. |
| `issue_plan` | `last_rotated` is null, and the plan `plan_for` chooses and the plan the package's criteria state are both the issue plan. |
| `lane_type` | The row's `class` is `bws-lane-token` or `healthchecks-ping-url`, and the package lists `provider name="<class>"`. |
| `destinations` | The package lists the row's destinations (`destinations.same`), and they're the type's kinds: a lane token's one `bws-secret`, one `coolify-env` with `redeploy=false` and its `provider`; a ping URL's one `bws-secret` and its `provider`. |
| `standard_authority` | The package's `authority` equals `generate.authority` for the type, the row's destinations and the plan, compared whole. |

Unequal destinations, a changed authority and a package revision other than 1 also fail the
re-render, so `proposer_generated` refuses beside them. Generator drift fails the same way: a
package rendered before a change to `generate.py` refuses `proposer_generated`, or exits 2 when its
criteria match no plan its type derives any more. That leaves the revision for Devon.

It logs one JSON line on stdout per event: `standing_approval.read` names the registry commit and
the package commit, `standing_approval.condition` gives each condition's result and reason, and
`standing_approval.verdict` lists every refused condition. A reason names fields and ids, never a
value. Its exit codes are the following:

- **0:** no condition refused.
- **1:** at least one condition refused; the verdict lists all of them.
- **2:** a read failed or something raised, logged as `standing_approval.unreadable`. A ping URL
  that infraops dates exits 2, because its type has no rotation plan for `plan_for` to choose.

### What the carrier checks before it registers an approved revision 1

The work carrier runs the carry form (`standing_approval.carry`) on any rotation revision, keyed on
the package's `profile`, whose approver is a `policy:` string (`src/work_carrier/standing.py`). It
differs from the command in three ways:

- **One policy approval, not none.** `policy_approved_revision_1` replaces
  `unapproved_revision_1`: the lineage records exactly one approval, on revision 1, by
  `policy:non-software-operational@<version>`, whose hash is the package's.
- **The registry at `main`,** through the carrier's own mirror (`~/.cache/work-carrier/mirrors`).
  A registry that moved since the approval makes the re-render differ, so the carrier refuses.
- **No infraops read.** It accepts only the issue-plan re-render. A credential issued since the
  approval is the executor's to catch: `checks._check_issue_fact` refuses before the claim, and
  the issue's store step writes the keeper only after reading the marker there.

It also binds what it read to what the emitter verified: the package must hash to the payload's
`content_hash`, and the lineage's approval must be the one the emitter matched to a verified
`package.approved` chain event (approver, hash, revision, commit and event id). A missing chain
event refuses at the emitter (`package_not_intakeable`); anything else refuses
`standing_approval_refused`, and the record waits for a person.

On a pass, a `--register` pass records an observation (`work_carrier` / `standing_approval_check`,
subject `<package_id>@r<revision>`) before it posts the intake, under the carrier's own identity:
`WORK_CARRIER_OBSERVATION_KEY_ID` and `WORK_CARRIER_OBSERVATION_TOKEN`. With either unset, or the
key id `orchestrator-system`, every such record refuses `standing_approval_refused`, in both modes.
`scripts/run-work-carrier.sh` sets both on a `--register` pass: the key id `work-carrier-observer`,
and the token read from BWS (`a9843d17-…`, `SDS Operator`) through the narrow `sds-operator`
identity. An unreadable token fails that pass (exit 1, `/fail`). A bare pass sets neither, so it
reports each such record refused although the scheduled pass would carry it.
The decomposition gate admits the policy approver only beside that record, `recorded_by` the agent
id `ORCHESTRATOR_WORK_CARRIER_AGENT_ID` names; unset, it refuses every standing approval.

## Check a reissue for the standing approval

At revision 2 or later, `rotation-proposer standing-approval <credential_id>` checks ADR-0055
amendment 39's reissue conditions (D-88 A) instead of amendment 22's. Revision 1 always runs
amendment 22's conditions, so a reissue type's revision 1, a first hand-over, refuses `lane_type`
and stays Devon's. Besides the row, the package and its lineage, the command reads the package at
the last approval's `commit`, through the same mirror, when that commit is on intent-packages'
`main`.

| Condition | Refuses unless |
| --- | --- |
| `rotated_by_sds` | The registry row sets `rotated_by_sds = true`. |
| `reissue_type` | The row's `class` maps to `orchestrator` or `change-manager` (`REISSUE_TYPES`), and the package lists that `provider`. |
| `not_hand_rotated` | The id isn't in `HAND_ROTATED_IDS`, and no `coolify-env-hash` entry, in the row or the package, starts with one of `HAND_ROTATED_ENTRY_PREFIXES`. |
| `machine_plan` | The plan the criteria state has no person's act and is the rotation plan `plan_for` derives. |
| `reissue_lineage` | The lineage lists revisions 1 to N, the tip is unapproved and `ready_for_review`, revision 1 is approved by a name in `NAMED_APPROVERS`, and every other approval is on its revision's listed hash, by a named person or the policy, a bool revision refusing by type. Revision N-1 is approved, so the last approval is N-1's; a lineage whose N-1 is unapproved goes to a person. |
| `proposer_revised` | The package at the last approval's commit hashes to its `approved_hash`, and the tip equals it apart from `revision`, `status` and `profile_fields.occurrence` and `destinations`. |
| `no_new_copy` | The tip lists no destination absent from the approved revision except a `runtime-fetch` reader. |
| `destinations_equal` | The package lists the row's destinations (`destinations.same`). |
| `standard_authority` | The package's `authority` equals `generate.authority` for the rotation plan. |
| `reach_unchanged` | The package's `reach` equals `generate.reach` for the type and the row's destinations. |

infraops' `last_rotated` is a reported fact here, never a condition: a `standing_approval.fact`
line (`fact: rotated_before`) gives it, the day revision 1 was approved, and whether the first is
on or after the second. An infraops read that fails still exits 2.

The carrier runs `carry_reissue` on a policy-approved revision above 1: every condition but
`proposer_revised` and `no_new_copy`, with `policy_approved_reissue` in place of
`reissue_lineage`, and then those two itself on revision N-1's verified content (the following
paragraphs). That requires the tip's one approval to be the policy's, on the package's hash,
and to equal the approval the emitter matched to a verified chain event field for field. The
carrier also refuses a package whose `profile_fields.credential_id` isn't the one its id names
(`rotation-<credential_id>`). Its
observation's facts carry `form: "reissue"` (`"issue"` at revision 1), and the form is part of
the observation's reference and key.

A reissue also builds on revision 1's approval and on revision N-1's, the last before the tip,
which `intent-packages verify-approval` doesn't check. The `last_earlier` role is N-1's by
revision, never the last approval listed, so deleting N-1's approval after the tip is approved
refuses rather than leaving revision 1's in its place. For a rotation package's later revision a policy
approved, `orchestrator emit-intake-payload` matches each of the two to a verified `package.approved`
event, by the tip's rules (approver, hash, revision, commit and event id) and in the tip's one
chain read, and states them in the payload's `earlier_approvals`, each with `verified` and a
`reason`. The emitter refuses nothing for them. The carrier refuses the reissue unless both
entries are verified and equal the lineage's approvals field for field, and the refusal names
which approval is unbacked; it runs after the carry form, so a reissue of the wrong shape is
reported by its own condition. The observation's facts then name each earlier role's event id and
commit (`earlier_approvals`), never the content. Every other payload, a policy-approved bump's
among them, has no `earlier_approvals`, and both intake routes ignore the key: the request model
drops it, so nothing stores or returns it.

The `last_earlier` entry, once verified, also carries `content`: revision N-1's `package.yaml` as
it stood at the verified approval's commit, which the emitter reads with `git show` from the
package's checkout. The carrier's clone is `--depth 1`, so a commit it lacks is fetched by sha
from the clone's `origin` (`git fetch --depth 1`), with the remote and credential the clone
already used. Only a 40-character lowercase hash reaches git. When the read fails the entry
carries `content_reason` instead, and the carrier refuses by that reason. The carrier refuses
unless N-1's verified approver is a named person (`NAMED_APPROVERS`): the policy's chain event is
appended before a revision's carry and stands when that carry refuses, so policy-approved content
isn't known to be content a carry passed, and a reissue over a policy reissue goes to a person.
It then refuses unless the content hashes to the verified approval's `approved_hash`; that hash is the binding,
and the commit is only where to look. It then runs `proposer_revised` (against the verified entry,
never the lineage's last approval) and `no_new_copy` on it and refuses on either. The command's
own run of those two compares with the lineage's last approval, which is the lineage's word, so it
is advisory.

The carrier matches the lineage's one approval on the payload's revision, wherever the lineage
lists it, and refuses a lineage that records an approval of a later revision.

A lineage can also drop a later approval, so the chain anchors a reissue (ADR-0055 amendment 39,
"The anchor"). From the same chain read, the emitter states `newest_other_approval`: the highest
revision any verified `package.approved` event for the package (by `source.ref`) names, other than
the tip's own event, its event id, and a `reason` when it has no revision to state. An event whose
revision isn't an integer is stated with none, never skipped. The carrier refuses a reissue
unless that revision is an integer below the tip's and its event isn't the tip's own, before it
checks the earlier approvals. A retry of the same approval passes, since its own event is
excluded. A second event for the tip's revision refuses, and the revision goes to a person. The
key is stated only beside `earlier_approvals`, and both intake routes ignore it. Revision 1's
carry doesn't read it: `proposer_generated` pins that revision to the registry row.

The decomposition gate admits the policy approver on a revision above 1 only when the snapshot
names exactly one of the two reissue providers, its `credential_id` isn't a hand-rotated id, and
the carrier's record is present and states `form: "reissue"`. At revision 1 the record states
`issue`, or no form (a row recorded before the carrier stated one).

## Authoring a standing rotation package by hand

Generation covers every type in `CLASS_TYPES`. To author one by hand instead, use the
`non-software-operational` profile, name the package `rotation-<credential_id>`, and set
these `profile_fields`: `standing: true`, `credential_id: <registry id>`, `occurrence`
(quoted), and `destinations`, the credential's full destination list. Copy the list from
`rotation-worker compare-destinations <credential_id>`, which prints each registry destination in
the one format the package, the unit envelope and the executor share
(`src/rotation_worker/destinations.py`): the credential's `provider name="…"`, then one string per
consumer, its kind and its identity fields as `name=<JSON value>`, sorted. To have Devon approve the first
rotation at authoring time, set `occurrence` to that rotation's occurrence from the preceding
table (for example `'2026-10-07-requested'`); the first pass then proposes rev 1 without revising
it. `'unassigned'` instead makes the first pass
revise. A package whose name and `credential_id` disagree stops the pass with exit 2. Then mark
the credential `rotated_by_sds = true` in its registry entry, or the pass reports
`not-handed-over` and does nothing.

## Before the first `--submit`

The intent-packages checkout must be on `main` and its own `.venv` synced. Each `--submit` pass
first fast-forwards a checkout that is behind `origin/main`, and syncs its `.venv` when the pull
moves `pyproject.toml` or `uv.lock` (ADR-0031 amendment 1); a checkout off `main`, or one carrying
an unpublished commit, is left as it is, and the pass refuses it as before. A dry run leaves the
checkout alone. The lifecycle commands run that checkout's interpreter, and an `intent_packages` older
than intent-packages #113 does not know `standing`, `credential_id` or `occurrence` on this
profile, so it refuses the package. The checkout is the bump lane's too, so bring it current
between passes, never during one.

The observation vocabulary (migration `0041_rotation_proposer_obs`) must be applied in
production; without it every pass reports `unobserved` and exits 3. An approved rotation record is
carried by the work carrier's operational branch, which registers an intake with no target
repository, worked by HQ rather than dispatched to a runner.
