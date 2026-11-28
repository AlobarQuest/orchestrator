# Known Non-obvious Invariants, continued from the root `CLAUDE.md`: The rotation proposer lane (`src/rotation_proposer/`)

- `rotation_proposer` never approves a package revision. A pass that revises a standing rotation
  package to `ready_for_review` proposes nothing, and the first pass after the revision is approved
  proposes. A named person approves every rotation revision except a lane credential's revision 1
  that the standing approval's policy approved and the work carrier checked with
  `standing_approval.carry` (ADR-0055 amendment 22), which works only once intent-packages'
  schema-4 grant and the carrier's identity exist, and a reissue (revision 2 or later) of an
  `orchestrator` or `change-manager` bearer the policy approved and the carrier checked with
  `standing_approval.carry_reissue` (amendment 39, D-88 A), which works only once intent-packages'
  reissue grant exists. `standing-approval` runs `reissue` above revision 1: revision 1 approved
  by a name in `NAMED_APPROVERS`, revision N-1 approved, the tip equal to revision N-1 (read at
  its approval's commit) apart from `revision`, `status`, `occurrence` and `destinations`, and no
  written copy added; `last_rotated` is reported there, never a condition. At a reissue the
  carrier also requires the emitter's `earlier_approvals`, revision 1's and revision N-1's
  approval matched to verified chain events, N-1's by a name in `NAMED_APPROVERS`, and runs this
  module's `proposer_revised` and
  `no_new_copy` itself, on N-1's content the emitter read at that approval's commit, which must
  hash to the verified `approved_hash` (`work_carrier/standing.py`). The command's run of the
  two is advisory: the lineage approval it compares with is the lineage's word. The carrier imports
  `standing_approval` and no other module of this package. "Due" is infraops' rule, read from `security-drift-cli cred-findings` and never
  re-implemented here. The occurrence comes from that answer's structured fields and never
  contains today's date. It acts only on a credential its registry entry marks `rotated_by_sds`; a
  package without that flag is a finding and is never acted on. Each `--submit` pass also walks rotation records, due or not, through its own GET-only
  client on the observer bearer (`rotation_proposer/client.py`): an approved record of the current
  revision with a `failed` or `cancelled` unit reports `stalled`. Its one write to infraops is
  `security-drift-cli record-rotation --date <day>`, made only for a credential's newest record
  `resolved` by `work-watcher` when the trigger isn't an exposure and the UTC day its last unit
  completed (from unit history, since change-manager serves no record date) is later than
  infraops' `last_rotated`. That field is the age anchor, served for every handed-over row and
  `null` for one with no date, and the comparison alone stops a repeat moving an age clock, because
  infraops accepts an earlier date: a handed-over id missing from it is an `error`, and an absent
  field skips recording. The exposure test reads the occurrence from the record's `reasoning`, so
  that sentence's wording is a contract with `record_occurrence`. A due credential nothing will
  move is a finding (`record-wontfix`, `due-after-rotation`), never a quiet pass.
  A revision it writes carries the registry's destinations; an approved revision that
  differs from the registry is revised, never proposed, except a package it generated whose
  criteria describe no plan its row derives (for example, a destination change that adds a
  `distribute` step): `reissue_body` raises `StatedPlanError`, the pass reports that credential's
  `error` and writes nothing, and an operator hand-revises the package onto the derived plan
  (ADR-0055 amendment 20 decision 3); and a due, handed-over credential with no
  package gets revision 1 generated from its row and its `class`'s type (`generate.py`,
  `CLASS_TYPES`), validated and written by intent-packages' `create-rotation`. A revision of a
  package it generated re-renders the wording only when the plan its row derives isn't the plan
  its criteria state (`generate.reissue_body`, ADR-0055 amendment 20); a hand-authored one never.
  The work
  carrier carries a standing rotation package only when its credential's registry row sets
  `rotated_by_sds` and the member record grants `credential_rotation` on that registry's
  repository. The proposer reads the same grant before it observes, revises, generates or
  proposes, never to record a finished rotation or report, and an unread record is that
  credential's `error`; the decomposer reads it before proposing. Detail:
  `docs/operations/rotation-proposer.md`.
- A due credential the registry doesn't hand over is `legacy` (no finding, no alert) unless
  `ROTATION_PROPOSER_REPORT_NOT_HANDED_OVER` is exactly `1`, which only the launcher's container
  branch sets, unconditionally; its Mac branch unsets it, because there infra-drift's 03:00 scan
  still files those as change-manager items. Set, it is `manual-exposure`, `manual-request` or
  `manual-age` (one per credential, by `PRECEDENCE`), beside `not-handed-over` when a package
  exists. `manual-exposure` is the one `critical` alert, sent by a second `KeyedAlerts` with its own
  `alerts-critical.json` that runs only when it has something to fire or remember; both instances
  get the same holds. ADR-0059 Amendment 12 decision item 4; detail:
  `docs/operations/rotation-proposer.md`, "Credentials not handed over".
