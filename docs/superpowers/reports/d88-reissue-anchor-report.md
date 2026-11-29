Outcome: done

# Build report: anchor a D-88 reissue's carry on the newest chain approval

Worker W-352, branch `hq/d88-reissue-anchor` from `origin/main` `8b35262f`. The handoff is
`sds-hq/state/handoffs/d88-reissue-anchor.md`, its revised text with the "at or above, excluding
the tip's own event" rule. One pull request, not merged.

## What I built

The anchor closes F1, the lowered N. The emitter states the highest revision that any other
verified `package.approved` event for the package names. The carrier refuses a reissue unless
the tip's revision is above it.

- **Emitter.** `src/orchestrator/package_sources.py:512` `_newest_other_approval` reads the same
  `_ChainRead` the tip and `earlier_approvals` use, so it adds no chain read.
  - It matches events by `source.ref == package_id`, as `_approval_event_to_verified` does, and
    skips the tip's own event by `approval_event_id`.
  - It takes the revisions of the event's evidence items and keeps the highest across events.
  - It states `{"revision", "event_id", "reason"}`.
  - An event of the package whose evidence has no item, or a revision that isn't exactly an `int`
    (`True`, `"4"`, `None`, `4.0`), is stated with `revision: None` and a reason. It is never
    skipped.
  - A chain read failure, or no other event, is stated with its reason. The emitter refuses
    nothing.
  - The key is set at `:882`, beside `earlier_approvals` and under the same condition: a policy
    rotation revision above 1. Every other payload is unchanged.
- **Carrier.** `src/work_carrier/standing.py:237` `_above_every_other_approval` is called at
  `:193`, on the reissue form, before `_earlier_backed`. It refuses in each of these cases:
  - The anchor is missing or isn't a mapping.
  - Its revision, or the tip's, isn't exactly an `int` (never a bool). The refusal repeats the
    emitter's reason.
  - Its event id is the tip's own.
  - Its revision is at or above the tip's.
  The module docstring states the anchor. The anchor isn't added to the observation's facts: a
  row already recorded would replay with different facts and become `observation_conflict`.
- **System-bearer CLI test** (amendment 39 exit check 2): `tests/rotation_proposer/test_reissue_approval.py:886`
  runs `cli.run(["standing-approval", "orchestrator-system-bearer"])` on a published fixture
  package.
  - As registered, the row sets no `rotated_by_sds`, so it exits 1 with `not_hand_rotated` among
    the refusals.
  - Flagged, it exits 1 with `not_hand_rotated` as the only refusal.
- **Docs.**
  - ADR-0055 amendment 39 gains "The anchor" paragraph (`:7708`).
  - Stale lines, read at `8b35262f` and fixed:
    - `:7575` said "every reissue after it is covered". It is false since fix round 2: a reissue
      over a policy-approved one goes to Devon.
    - `:7601`, the Consequences bullet, said "The carrier doesn't compare content". It is false
      since fix round 2.
    - `:7613`, the amendment 38 row, said "Superseded for the covered rows". That holds only for
      a reissue whose N-1 a named person approved.
  - `scripts/run-work-carrier.sh`, comments only:
    - Line 249 called the repository list "the only GitHub reads this pass makes". It conflated
      repositories with reads, so it now reads "the only repositories this pass reads on GitHub".
    - Line 273 listed the clone as the only `contents` read. It now also names the emitter's
      fetch of revision N-1's approval commit.
  - Root `CLAUDE.md:387` states the anchor in the carrier bullet.
  - `docs/operations/rotation-proposer.md:456` gains a paragraph with the detail.
  - I didn't change `src/rotation_proposer/CLAUDE.md`. Its bullet is about that module's
    conditions, and the anchor isn't one of them, so each rule stays stated once.

### Decisions the handoff asked for

- **The issue form doesn't take the anchor.** Two things in the code make it unnecessary:
  - `proposer_generated` pins revision 1 whole to the registry row's re-render, so no superseded
    content can be carried.
  - `register_revision` (`services/intake/packages.py:242-320`) compares the whole candidate,
    `source_commit` included. Re-carrying a registered revision 1 from a later `main` is a
    `revision_conflict`, and an identical one replays.

  The residual is a policy-approved revision 1 that was never registered, because its carry
  refused, followed by a person-approved revision 2. A writer who reverts to revision 1 gets an
  issue-plan carry, but only if the current row re-renders to exactly that content. Adding the
  anchor here would change every lane revision 1 payload. It would also need an explicit "no
  other event" value that the reissue form must refuse.
- **The honest retry.** The two cases behave differently:
  - A retry of the same approval passes, because its own event id is excluded. The honest N = 2
    and N = 3 tests cover this.
  - A second event at the tip's revision refuses for good. Three reads show that an ordinary
    retry can't append one:
    - intent-packages `do_approve` (`operations.py` at `c2de7e7`) is idempotent on the
      lineage's matching hash and never re-emits.
    - sds-hq `standing-approve` runs `check_chain` (`src/sds_hq/standing_approve.py:673-690`)
      before it approves. That check refuses `approval_event_without_lineage` when the chain
      already holds an event approving the revision that the lineage lacks, for example after a
      closed PR, so a rerun goes to a person's repair instead of emitting again.
    - `gh pr list --state closed` in intent-packages shows no closed, unmerged pull request in
      the last 100.

    So a second event arises only in the crash window between intent-packages' emit and its
    lineage write. The way out is a new revision, and that one is a reissue over a policy approval, so
    the named-person N-1 rule sends it to Devon. It fails closed, which is not a design fork, so
    I asked no question. The `POLICY` case of
    `test_another_approval_of_the_tip_s_own_revision_refuses_at_the_anchor` covers it.
- **Occurrence (follow-up 3): no carry-time check is needed.** Four things in the code show why:
  - The proposer's own forms make no value check. `reissue` and `carry_reissue` exempt
    `occurrence` in `proposer_revised` (`REVISED_PROFILE_FIELDS`). `proposer_generated` at
    revision 1 only requires a string to re-render with.
  - The value check is `package.carries(due.occurrence)` (`rotation_proposer/cli.py:196`). It
    needs infraops' due answer, which the carrier deliberately doesn't read (D-34). Adding that
    read would add a network path.
  - The proposer proposes the change-manager record that the carrier carries only when the
    approved tip carries infraops' due occurrence (`_decide`, `cli.py:196-206`). A tip with any
    other occurrence gets no record, so it is never carried. The proposer advances it to a new
    revision over a policy approval instead, and that revision goes to Devon.
  - The executor refuses an empty occurrence (`rotation_worker/checks.py:151-153`).

- **Evidence shape.** A real event's `evidence` is exactly one item, built by security-standards
  `factory_events/cli.py:25` (`[json.loads(args.evidence_json)]`) from intent-packages
  `do_approve`'s dict, whose `revision` is the package's integer revision. So the anchor's strict
  rule (every evidence item of the package's events has an integer revision) matches every event
  intent-packages writes.

## Tests and checks run

| # | Test | Result |
|---|---|---|
| 1 | F1: chain holds Devon's revision 4, lineage lists 1, 2 and a policy tip at 3 (`test_last_earlier_content.py:525`) | passes; refuses "the chain holds an approval of revision 4 of the package, not below the tip's revision 3" |
| 1b | Same-revision swap: another event at revision 3 by `devon` or `POLICY` (`:542`) | passes; refuses at the anchor |
| 2 | Honest N = 2 and N = 3 through a real `--depth 1` clone and the real emitter (`:210`); anchor equals revision N-1 and its event, not the tip (the handoff's "equals the tip" line predates the exclusion rule) | passes |
| 3 | Anchor missing, `null`, a list, a string revision, `True`, `None` with a reason, the tip's own id (`:630`); an event of the package with revision `True`, `"4"`, `None`, `4.0` (`:572`); an unreadable chain states why (`:586`) | passes; each refuses or is stated as the test expects |
| 4 | Another package's event at revision 9 doesn't count (`:558`) | passes |
| 5 | System-bearer fixture through the real CLI, as registered and flagged (`test_reissue_approval.py:886`) | passes; exit 1, `not_hand_rotated` refused |
| 6 | Occurrence | no check added, as the preceding decision explains |
| 7a | The key is stated only for a policy-approved reissue: present beside `earlier_approvals`, absent for a person-approved revision and a policy-approved revision of another profile (`tests/cli/test_earlier_approvals.py`) | passes |
| 7 | Both intake routes neither store nor return `newest_other_approval` or `earlier_approvals`; every table scanned for sentinels (`test_package_intake_api.py:207`) | passes |

The hand-built reissue payloads in `test_standing.py` and `test_last_earlier_content.py` now
state the anchor through a new `_newest_other` helper.

- **Mutations** (`/tmp/w352/mutate.py`, `__pycache__` cleared around each): 10 of 10 killed, 0
  survivors. The ten were:
  - Carrier: the anchor call removed, `>=` changed to `>`, the tip-own check removed, the mapping
    check removed, and the int check removed.
  - Emitter: the tip exclusion removed, the `source.ref` filter removed, unorderable events
    skipped, and the key not stated.
  - Proposer: the system id passing `not_hand_rotated`.
  - A separate run moved the key outside its `if`, so every payload stated it. It was killed:
    2 tests of `test_earlier_approvals.py` failed. That makes 11 of 11.
- **`make check`**: green on `70bd8215` (exit 0), 15,406 passed and 1 skipped. An earlier run is discarded, because a mutation briefly edited a source file while it ran.
- **Code-standards risk**: `normal`, so no vendor review is needed.
- **`/code-review`** (medium) returned five findings. I made no change for any of them:
  - The same-revision refusal is HQ's design, stated in the ADR and pinned by test 1b.
  - Returning on the first unorderable event fails closed either way.
  - The tip-own guard is load-bearing (its mutation was killed). The tip's event id is non-empty
    whenever the tip was verified.
  - The event type is already filtered: `factory_chain_read` returns only `package.approved`
    events.
  - The anchor runs before the earlier-approval checks on purpose, and the operations page states
    that order.
- **CI**: PR #841 at `70bd8215`: all three checks pass. `Quality` (run 46220063766) collected 15,393 passed and 14 skipped; `Runner consumer compatibility` and `Rollout transcription currency` pass. This report-only commit triggers another run; HQ reads its count.

## Real data

intent-packages `origin/main` `c2de7e72` holds each of the seven tips as policy-approved. Registry
rows come from orchestrator `origin/main` `8b35262f` and change-manager `origin/main` `703d1a7`,
each fetched just before the second run. The reads are git only. The second run's output is
identical to the first's (`/tmp/w352/realdata2.log`). I ran the full carry path through the real emitter: git reads at the real N-1 commits,
fetched into a `--depth 1` clone, then `standing.check`. Script: `/tmp/w352/realdata.py`; log:
`/tmp/w352/realdata.log`. All seven pass.

| Package | Tip rev | Tip event (policy) | Newest other rev | Newest other event | Verdict |
|---|---|---|---|---|---|
| `orchestrator-operator-bearer` | 2 | `evt-19549abefd5743ecaead86f7d911ce52` | 1 | `evt-3033de5c9118479999b6423d157f7bd9` | pass |
| `orchestrator-observer-bearer` | 3 | `evt-28b5edb10ca743c3b9555c94bdaa08a5` | 2 | `evt-53087ea2883e4e0c96b22f9fb5f2d1b9` | pass |
| `orchestrator-drift-reporter-bearer` | 3 | `evt-68c2ca4e1f944f33914a7135f7148cde` | 2 | `evt-21e7e96d9fa142829723d5eaf38d16ba` | pass |
| `change-manager-full-bearer` | 3 | `evt-b7e88b1defae45878c235cfbd0fc9ae2` | 2 | `evt-dbd1aebb003e42249ea400bccdbf9204` | pass |
| `change-manager-read-bearer` | 4 | `evt-a835050a49f740d1a4eb154acd490b15` | 3 | `evt-1ed497acfee94125ad3ffc561dd0128f` | pass |
| `change-manager-propose-bearer` | 2 | `evt-74e91fc6f40b47e5b5e68ec2309afed5` | 1 | `evt-9d158107604642749b37394021c1511b` | pass |
| `change-manager-observe-bearer` | 2 | `evt-aefb71e5adae4f83be6b21e0d60de62e` | 1 | `evt-0a81b506d5694a2f860f1c4101e525a0` | pass |

The newest event for each package is the tip's own policy event. The anchor, which excludes that
event, is revision N-1's Devon event.

This run has a limit. The chain was built from each lineage's approvals, the way W-349's run
built it, because reading the real factory-events chain needs its read password and the stop
points rule out a new credential. So the run proves that no honest package refuses. It can't show
that the real chain holds no unlisted later event; tests 1 and 1b show the anchor catches one.

## What relaxing the named-person N-1 rule would need

The rule (`_pinned_to_last_earlier`) is unchanged, and so is its docstring. It exists because a
policy's chain event is appended before its carry and stands when the carry refuses. So
policy-approved N-1 content isn't known to be content that any carry passed. The anchor doesn't
change that: it orders events, and it doesn't say which carries passed. Relaxing the rule would
need two things:

- A verified record that revision N-1's carry passed. For example, the carrier's own
  `standing_approval_check` observation for N-1 (`recorded_by` the carrier identity, bound to N-1's
  `content_hash`), read by the carrier or the emitter at the reissue.
- Devon's decision. It widens what the policy approver may approve (a chain of policy reissues
  with no person between them), which is a stop point of this handoff.

## Files changed

- `src/orchestrator/package_sources.py`
- `src/work_carrier/standing.py`
- `tests/work_carrier/test_last_earlier_content.py`
- `tests/work_carrier/test_standing.py`
- `tests/api/test_package_intake_api.py`
- `tests/rotation_proposer/test_reissue_approval.py`
- `docs/decisions/0055-credential-rotation-runs-in-a-pull-based-executor.md`
- `docs/operations/rotation-proposer.md`
- `CLAUDE.md`
- `scripts/run-work-carrier.sh` (comments only)
- `docs/superpowers/reports/d88-reissue-anchor-report.md`

## Self-review

- The anchor refuses at or above the tip, so a dropped later approval and a same-revision swap
  both refuse, and the tip's own approval never blocks a retry.
- No new credential, network path or chain read. The emitter reuses `_ChainRead`, and the
  carrier reads only the payload.
- It doesn't widen what the policy approver may approve: it only adds refusals.
- `layers.toml`: no file was added. The test-7 extension and the full `make check` cover the
  architecture guards (`test_intent_edges`, `test_layering.py`, `test_layer_manifest.py`).
- I added no suppression comment. I replaced a `# type: ignore` I first wrote with a typed tuple.

## Concerns

- Test line 2 of the handoff ("`newest_approved` equals the tip") predates the revised rule. As
  built, an honest anchor equals revision N-1's event, and the test asserts that.
- I named the key `newest_other_approval`, not the handoff's example `newest_approved`, because it
  excludes the tip's own event.
- The issue-form residual described in the preceding decisions stays open by decision.
- Code Brain and Infra Brain weren't queried from this session. The handoff's Standards section
  is the source, and this change touches no concern outside it.

## Standards followed

- **Code Brain rule 3 (structured JSON logs to stdout)**: the change adds no log line. Refusals
  are returned strings that the carrier's existing structured logging reports.
- **Code Brain rule 4 (never silently swallow an exception)**: a chain read failure is stated as
  a reason, and the carrier refuses on it. An unorderable event refuses rather than being skipped.
  Each of these refusals is tested.
- **Code Brain rule 5 (never log secrets)**: refusals and payload keys name revisions, event ids
  and fixed reasons only. No credential value is read, and the real-data run named registry ids
  only.
- **Infra Brain 591, 592 and 593 (no BWS token in files, history or inline)**: nothing
  token-shaped was added to any file, fixture or commit. Fixture event ids are
  `evt-unlisted-…` strings.
- **Infra Brain 1032 (`cred.exposure-rotate`)**: a scheduled reissue isn't an exposure, and
  nothing here opens or closes one.
- **Infra Brain 212 (HTTPS for public FQDNs)**: no endpoint was added, so it doesn't apply.
