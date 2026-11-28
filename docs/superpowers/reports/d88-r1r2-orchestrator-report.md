Outcome: done

# Report: D-88 A reissue conditions in the orchestrator (ADR-0055 amendment 39, R1 and R2)

Worker W-346, handoff `d88-r1r2-orchestrator`.

- **PR:** AlobarQuest/orchestrator#839, open and not merged. HQ merges it.
- **Branch:** `hq/d88-r1r2-orchestrator`. W-346's code is at `c51d535fa8908bf6a0796df739cb7cc78d2b5fdf`.
  Fix round 1 (W-348) adds `d41a71b5` and `de3eb62e` (code) and report commits after them; see
  "Fix round 1".
- **Base:** `origin/main` `73b77ea761b9fc49abd40fb60c411b80b1bb4f95`, the base the handoff names.

At that base, amendment 39's text matched what the handoff cited: "What refuses a reissue today" at
line 7329, the readings at 7394, and "The plan" at 7453. No other ADR-0055 amendment PR was open.
I asked one question (`d88-r1r2-orchestrator-question.md`), and HQ answered (B), in this PR, failing
closed. That work is in the fifth commit.

## What I built

Six commits:

1. `844e434b`: R1's reissue conditions and the command's form.
2. `b0784e57`: R2's carrier and gate, plus the docs and the amendment correction.
3. `b6c9ddc1`: changes so the code passes the sibling-import and producer guards, plus two
   exclusion tests.
4. `3724916a`: fixes from the first code review. The gate checks the record's form, and the carrier
   matches the approval by revision.
5. `4fc556cc`: HQ's (B). Revision 1's approval and the last earlier approval are backed by
   verified chain events.
6. `c51d535f`: fixes from the second code review. `earlier_approvals` is scoped to rotation
   packages, and the observation records the events it relied on.

### The conditions as built (file:line at `c51d535f`)

The `standing-approval` command chooses the form by revision (`src/rotation_proposer/cli.py:975`,
`_conditions`). Revision 1 runs amendment 22's `evaluate`, unchanged. Revision 2 and later run
`reissue`, report the `rotated_before` fact, and read the package at the last approval's commit. The
command reads that package only when the commit is a full hash on intent-packages `main`.

| Condition | Where | What refuses |
| --- | --- | --- |
| `rotated_by_sds` | `standing_approval.py:324` | The row lacks `rotated_by_sds = true` (HQ change 1). |
| `reissue_type` | `:331` | The class isn't in `REISSUE_TYPES` (`:71`, `change-manager` and `orchestrator`), or the package doesn't name that provider. |
| `not_hand_rotated` | `:352` | The id is in `HAND_ROTATED_IDS` (`:74`), or a `coolify-env-hash` entry in the row or the package starts with one of `HAND_ROTATED_ENTRY_PREFIXES` (`:78`). |
| `machine_plan` | `:367` | The stated plan has a `HumanAct`, or isn't the rotation plan `plan_for` derives. |
| `reissue_lineage` | `:468` (helpers `:424`) | The rules are listed after this table. |
| `proposer_revised` | `:521` | No approval to compare with; the commit isn't on `main`; the package there doesn't hash to `approved_hash` or isn't that revision; or the tip differs outside `revision`, `status`, `occurrence` and `destinations`. |
| `no_new_copy` | `:568` | The tip lists a destination of any kind but `runtime-fetch` (`NO_COPY_KINDS`, `:88`) that the approved revision didn't list. Destinations are compared as whole strings, not by kind. |
| `destinations_equal` | `:586` | `same(entry.destinations, listed)` fails. |
| `standard_authority` | `:272`, with `first_issue=False` | The authority isn't `generate.authority` for the rotation plan. |
| `reach_unchanged` | `:595` | `reach` isn't `generate.reach` for the type and the row. |
| `rotated_before`, a fact | `:603` | Never refuses: it reports `last_rotated`, the day revision 1 was approved, and whether the first is on or after the second (HQ change 2). |

`reissue_lineage` refuses when any of the following hold:

- The revision isn't 2 or later.
- The lineage names another package, or doesn't list revisions 1 to N.
- An approval names a revision the lineage doesn't list, isn't on its listed hash, or is a repeat.
- An earlier approver is neither a named person nor the policy.
- Revision 1 is unapproved, or its approver isn't in `NAMED_APPROVERS` (`:85`, `devon`, HQ change 3).
- The tip is approved, or it or the lineage isn't `ready_for_review`.

`carry_reissue` (`:650`, `reissue` is `:627`) runs every condition except `proposer_revised` and
`no_new_copy`. It uses `policy_approved_reissue` (`:484`) in place of `reissue_lineage`. That
condition requires exactly one approval of the tip, by the policy, on the package's hash, equal to
the emitter's verified event in approver, hash, revision, commit and event id. It also checks the
same earlier-approval rules.

The carrier (`src/work_carrier/standing.py`) works in five steps:

1. `_check` (`:140`) runs `carry` at revision 1 and `carry_reissue` above it.
2. `_verified_approval` (`:189`) takes the lineage's one approval on the payload's revision,
   refuses an approval of a later revision, and compares the approval with the verified event.
3. After the carry form, `_earlier_backed` (`:216`) requires the payload's `earlier_approvals` to
   hold one entry for each role, `revision_1` and `last_earlier`. Each entry must be `verified` and
   equal the lineage's approval for that role, field for field. A refusal names the role.
4. The observation (`:283`) adds `form`, which is also part of the reference and the key.
5. At a reissue, the observation also adds the event id and commit for each earlier role.

The emitter (`src/orchestrator/package_sources.py`) works in three steps:

1. `_ChainRead` (`:449`) reads the chain once per payload. `_verify_current_approval` (`:414`)
   takes it as an optional reader, defaulting to the real one, resolved at call time.
2. `_earlier_approvals` (`:462`) and `_earlier_entry` (`:489`) match revision 1's approval and the
   last earlier approval by the tip's rules, using `_verified_approval_from_events` (`:389`).
3. The payload carries the result as `earlier_approvals` (`:759`). It does so only for a
   `non-software-operational` package's later revision that a policy approved, and refuses nothing
   itself.

The gate (`src/orchestrator/services/intake/standing_approval.py:78`) keeps the lane check at
revision 1. Above revision 1 it refuses three ways:

- `not_a_reissue_type`: the snapshot doesn't name exactly one of `REISSUE_PROVIDERS` (`_names_one`, `:124`).
- `no_credential_id`: the snapshot has no string `credential_id` (`:133`).
- `hand_rotated_identity`: the id is in `HAND_ROTATED_IDS` (`:63`).

`_binds` also requires the record's `form` to fit the revision (`_form_fits`, `:157`): `reissue`
above revision 1, and `issue` or no form at revision 1.

On real data, I ran `reissue` offline against the seven covered packages. I used intent-packages
and change-manager `origin/main` from local clones, through git only. All seven refuse nothing:
operator, observer, drift-reporter, full, read, propose and observe.

## Tests and checks

### `make check`

- At `c51d535f`, W-346's last code commit: **15,347 passed, 1 skipped**, lint and type-check green, exit 0.
- Database: `orchestrator_test_hq_w_346`. Environment: `SECURITY_STANDARDS_DIR` set to the
  fixture, and `PGTZ=UTC`.
- At `3724916a`, before HQ's (B): 15,301 passed, 1 skipped.

### Tests per exclusion

I proved each exclusion's test discriminates with a mutation script (`/tmp/w346/mutate.py`). For
each check, the script:

1. Replaces the check in the source with a no-op, asserting the site matches exactly once.
2. Clears `__pycache__`.
3. Runs the named test files with `-x`.
4. Restores the file by rewriting its original text.

**64 mutants, 64 killed, 0 survivors.** The tree was clean after each run (`git status` empty).

| Group | Mutants | Killing tests |
| --- | --- | --- |
| R1 conditions | 35: `rotated_by_sds`; both `reissue_type` checks; hand-rotated id and prefix; person's act; stated is derived; revision ≥ 2; lineage package id; revisions 1 to N; unlisted, wrongly hashed and repeated approvals; earlier approver named or policy; revision 1 approved; revision 1 named approver; tip unapproved; tip and lineage in review; the four carry-lineage checks; the five `proposer_revised` checks; the four `no_new_copy` checks; `destinations_equal`; `standard_authority`; `reach_unchanged` | `tests/rotation_proposer/test_reissue_approval.py` |
| Command | 3: approval commit on `main`, full-hash commit, revision chooses the form | `test_reissue_approval.py` (rig tests through the real mirror) |
| Carrier | 13: verified approval, one approval of the revision, later approval, form choice, the earlier-approval check and its entries, roles, `verified` flag, field equality, the "before the tip" bound, the observation's earlier events | `tests/work_carrier/test_standing.py` |
| Gate | 5: one reissue provider, credential id present, hand-rotated id, reissue form, issue form | `tests/services/test_standing_approval_gate.py` |
| Emitter | 11: one approval per role, approver recognised, hash, commit and event id present, event must match, one chain read, "before the tip" bound, policy only, rotation profile only | `tests/cli/test_earlier_approvals.py` |

The handoff asked for specific tests. They exist as follows:

- **R1's list.** Every exclusion has a test that asserts its named condition refuses, usually
  alone. Where two conditions refuse together, the test asserts the named condition and its
  reason; for example, a lane token also fails `machine_plan`, because its mint is a person's act.
  The test list's two `last_rotated` refusals became passes that report the fact (HQ change 2).
- **R2's list.** These are in the gate and carrier tests.
- **D-84 condition 2, on the tip.**
  - In `carry_reissue`: `test_a_tip_approval_the_verified_chain_event_doesn_t_back_refuses`, one
    case per field.
  - In the carrier: `test_a_reissue_approval_the_emitter_didn_t_verify_refuses`.
- **HQ's (B), at the emitter.** `test_a_forged_approval_with_no_event_is_unbacked` and
  `test_an_event_naming_another_approval_doesn_t_back_it` cover hash, revision, approver and
  commit, for both roles. Also: `test_an_event_with_another_id_or_package_doesn_t_back_it` and
  `test_a_forged_revision_1_reaches_the_payload_unbacked`.
- **HQ's (B), at the carrier.** `test_a_forged_earlier_approval_the_chain_doesn_t_back_refuses`
  covers both roles, and the refusal names which approval. `test_an_earlier_approval_other_than_the_one_verified_refuses`
  covers each field and role. `test_the_emitter_s_entries_are_what_the_carrier_reads` wires the
  emitter's real output into the carrier.

### Other checks

- **`code-standards risk`:** `normal` at the final head, so `vendor-review` wasn't required.
- **`/code-review`, two passes at high effort.**
  - First pass, on the original branch: one important finding and five nits. I fixed four nits.
    I kept exit 2 on a failed infraops read (concern 4). The important finding was the
    reading-8 gap, now recorded as residual (b).
  - Second pass, on HQ's (B) commit: seven findings, all fixed. They covered the scope to rotation
    packages, a pinning test for the shared roles and fields, carry form first, earlier events in
    the observation, the `None` default for the chain reader, layer order, and the nested
    CLAUDE.md clause.

## Files changed

- **Source:**
  - `src/rotation_proposer/standing_approval.py`
  - `src/rotation_proposer/cli.py`
  - `src/work_carrier/standing.py`
  - `src/orchestrator/services/intake/standing_approval.py`
  - `src/orchestrator/services/intake/decomposition.py` (docstring only)
  - `src/orchestrator/package_sources.py`
- **Tests:**
  - `tests/rotation_proposer/test_reissue_approval.py` (new)
  - `tests/rotation_proposer/test_standing_approval.py`
  - `tests/work_carrier/test_standing.py`
  - `tests/services/test_standing_approval_gate.py`
  - `tests/cli/test_earlier_approvals.py` (new, in `layers.toml`'s `intent` layer)
  - `tests/cli/test_package_intake_cli.py` (one test double takes the chain reader)
  - `tests/architecture/test_rotation_edges.py` (the proposer borrows `canonical.package_hash` and
    `git_mirror.COMMIT_PATTERN`)
- **Docs:**
  - `docs/decisions/0055-credential-rotation-runs-in-a-pull-based-executor.md`
  - `docs/operations/rotation-proposer.md`
  - `CLAUDE.md`
  - `src/rotation_proposer/CLAUDE.md`
  - `src/orchestrator/services/intake/CLAUDE.md`
  - `layers.toml`

## The amendment correction

Amendment 39 ends with "Correction to R1 and exit check 2 (2026-11-28, HQ's call, Opus review of
#838)". Its first paragraph records HQ's three changes:

- `rotated_by_sds` is a condition.
- `rotated_before` is a reported fact. A failed infraops read still exits 2. R1's two `last_rotated`
  refusals become passes.
- Exit check 2's last sentence is rewritten.
- `NAMED_APPROVERS` is `devon`.

Its second paragraph records what building settled:

- Earlier approvals must be on their listed hash, at most one per revision, by a named person or
  the policy.
- The carry condition is named `policy_approved_reissue`, and it takes the verified event.
- `machine_plan` drops a redundant issue-plan check.
- `form` is in the observation's reference and key, so an old row is never replayed into
  `observation_conflict`.
- `REISSUE_TYPES` is sorted, because a tuple headed by `"orchestrator"` reads as an orchestrator
  CLI call to the producer guard.
- The carrier matches the approval by revision.
- The gate checks `form`.

Two more paragraphs record HQ's (B) and its two residuals in plain words:

- **(a)** The rotation root can still append a chain event, through the broker's token and the
  append password. This was accepted earlier, in W-328's #826 concern 1, D-84 (9) A and the D-83
  standing answer item 1.
- **(b)** Nothing ties the command's passing run to the tip's approval (reading 8). That's D-34's
  position for a lane revision 1, which #207's Opus review also raised.

## Self-review

- Every exclusion in R1's and R2's lists, and in HQ's additions, has a test that a mutant of that
  exclusion fails. A check that can't be made is exit 2 at the command, a refusal at the carrier,
  or a `PolicyRefusal` at the gate, never a pass.
- The emitter refuses nothing new. A payload other than a rotation package's policy-approved
  later revision is byte-identical to before. A policy-approved bump's payload is pinned by
  `test_a_policy_approved_later_revision_of_another_profile_states_none`. The intake route ignores
  the new key, because `CommandBase` doesn't forbid extra fields.
- The earlier approvals reuse the tip's chain read, which
  `test_a_policy_approved_reissue_s_payload_states_its_earlier_approvals` asserts as `reads == [1]`.
- No response model changed, and no credential, grant, type, adapter or route was added.

## Concerns

1. **The October approvals must be chain events.** If revision 1's `devon` approval for any of the
   seven packages isn't a `package.approved` event in the database chain, the carrier refuses that
   reissue, naming revision 1. HQ expects them to be there because of FE-5's import, but I couldn't
   read the chain. The first live carry (exit check 4) is where this shows.
2. **The two residuals stay.** Both are in the amendment: (a) the root can append a chain event,
   and (b) the carrier can't see the command's run.
3. **One new test file.** The reissue tests are in
   `tests/rotation_proposer/test_reissue_approval.py`, not in `test_standing_approval.py` as R1
   names, to keep that file's issue-form fixtures separate.
4. **A choice HQ can reverse.** A failed infraops read still exits 2 at a reissue, because
   Code Brain rule 4 says a read that fails is never a pass. The first code review suggested
   reporting it as a null fact instead. Reversing it is one `try` in `_conditions`.
5. **Reads outside the worktree.** I ran `git fetch` (refs only) in the local intent-packages,
   change-manager and orchestrator clones, to read lineages and registry rows for the offline run.
   I made one `gh pr list` call and one `gh pr create` call. The main tree's `git status` is clean.
6. **Teardown.** The worktree and the test database, `orchestrator_test_hq_w_346`, are left for
   HQ to remove after the merge.

## Fix round 1

Worker W-348, handoff `d88-r1r2-orchestrator-fix-1`, on #839's head `3f189381`. This round
answers the Opus whole-branch review of 2026-11-28. In that finding, a forged revision 2 approval,
deleted after the policy approved revision 3, left revision 1's real approval as the last earlier
one, and the carrier returned `Checked`. Before fixing it, I reproduced it from `_third_revision()`
with revision 2's approval dropped and `earlier_approvals` restated: on the unfixed code, the
carrier returned `Checked`.

### Changes

Line numbers are at the round's final commit.

- **The last earlier approval is revision N-1's, in all four places.**
  - Command and carry form: `_approval_problems` refuses with "revision N-1, the one before the
    tip, isn't approved" when N > 2 and N-1 has no approval
    (`src/rotation_proposer/standing_approval.py:454`). Both `reissue_lineage` and
    `policy_approved_reissue` run it. At N = 2, N-1 is revision 1, which the existing
    revision 1 check covers.
  - Carrier: `_earlier_backed` picks the `last_earlier` role by exact revision N-1, never the last
    approval listed (`src/work_carrier/standing.py:249`). A missing N-1 approval is a named refusal
    (`:252`). That guard is defense in depth, because the carry form refuses the lineage first.
  - Emitter: the `last_earlier` role is revision N-1's approval (`src/orchestrator/package_sources.py:483`).
  - Each role is picked by exact revision, so the old "before the tip" bound no longer decided
    anything: its two mutants survived the first pass. I removed the bound in the carrier (with its
    helper `_is_earlier`) and in the emitter, and kept only the integer filter (carrier `:240`,
    emitter `:477`).
- **The package id must be its credential's.** The carrier refuses a package whose
  `profile_fields.credential_id` isn't the one `rotation-<credential_id>` names
  (`src/work_carrier/standing.py:160`). The check runs at both forms. At revision 1,
  `proposer_generated` already refuses a renamed package, so the test is at the reissue form,
  where nothing else would refuse it: there, a renamed package returned `Checked` on the unfixed
  code.
- **Revisions are refused by exact type.** `_listed_revisions` (`standing_approval.py:402`) and
  `_earlier_problems` (`:412`) require `type(n) is int`. That refuses a bool, as the handoff
  asked, and a float such as `1.0`, which also equals 1 (a code-review nit). The carrier and the
  emitter don't let a bool fill an earlier role.
- **Amendment 39's correction paragraphs** (`docs/decisions/0055-…md`, from line 7644).
  - The (B) paragraph no longer says it "closes one more path". A new paragraph (line 7656)
    describes the delete step, then states the rule as built: the approval the command compared
    with is revision N-1's, and at the carry a verified chain event must back it. A writer without
    the append password can't forge that approval, and can't remove it without the reissue
    refusing.
  - Residual (b) (line 7675) no longer calls this "D-34's position". D-34's carrier pins the whole
    content, because `proposer_generated` re-renders it from the registry row. The reissue carrier
    pins only the plan, destinations, authority, reach and package id. So a tip that no command run
    saw, and that differs from revision N-1 in any other field, is carried.
- **Docs that stated the old rule:** `docs/operations/rotation-proposer.md` (the
  `reissue_lineage` row, the carrier paragraph and the earlier-approvals paragraph), root
  `CLAUDE.md`, and `src/rotation_proposer/CLAUDE.md`.

### Tests

New or changed tests, each red on the unfixed code:

| Test | What it pins |
| --- | --- |
| `test_a_tip_whose_previous_revision_is_unapproved_refuses` (`tests/rotation_proposer/test_reissue_approval.py:180`) | At the command, an unapproved N-1 refuses `reissue_lineage` alone. It replaces `test_a_revision_never_approved_between_doesn_t_refuse`, which pinned the old rule. |
| `test_the_carry_form_refuses_a_deleted_approval_of_the_previous_revision` (`:194`) | `policy_approved_reissue` refuses the lineage after the delete step. |
| `test_a_revision_that_isn_t_an_int_refuses` (`:210`) | A bool or float revision, in the revisions list or in an approval, refuses `reissue_lineage`. |
| `test_a_deleted_approval_of_the_revision_before_the_tip_refuses` (`tests/work_carrier/test_standing.py`) | The reviewer's case through `standing.check`, with an exact refusal string. |
| `test_the_carrier_s_earlier_check_requires_the_revision_before_the_tip` | `_earlier_backed` called directly, because the carry form refuses first through `check`. |
| `test_a_bool_revision_doesn_t_fill_an_earlier_role` (carrier) | A `revision: true` approval doesn't fill revision 1's role. |
| `test_a_reissue_whose_package_id_isn_t_its_credential_s_refuses` | A reissue whose package, lineage and payload are all renamed refuses. |
| `test_the_last_earlier_role_is_the_approval_of_the_revision_before_the_tip` (`tests/cli/test_earlier_approvals.py`) | At the emitter, with N-1's approval missing, `last_earlier` is unverified, even though revision 1's event exists. |
| `test_a_bool_revision_doesn_t_fill_an_earlier_role` (emitter) | The same at the emitter. |

### Mutation result

W-346's script, with ROOT moved to this worktree (`/tmp/w348/mutate.py`), ran the round's
changes:

- One stale site was repaired (the lineage package-id check).
- The two equivalent "before the tip" mutants were replaced with mutants of the integer filters.
- Nine new mutants were added: N-1 in the proposer, carrier selection and refusal, and emitter
  selection; package id; the proposer's two type checks; and the two role filters.

The emitter N-1 mutant restores the old rule: the last approval before the tip.

**71 mutants, 71 killed, 0 survivors**, run once more after the code-review nits. Each mutant is
a no-op of its check, with `__pycache__` cleared around it. The tree was clean after each pass.

### Real data

At the pushed head `8dca41f1`, I ran `reissue` (`/tmp/w348/smoke2.py`, loading with the
production `load_package`) against the seven covered packages, and checked that each package's id
is `rotation-<its credential_id>`. It read intent-packages `origin/main` `133943af` and change-manager `origin/main` `703d1a7e` through
git only, and the orchestrator registry at this repository's `origin/main`. All seven refuse
nothing: operator (revision 2), observer (3), drift-reporter (3), full (3), read (4), propose (2)
and observe (2). Every id matches its credential. Each lineage has its last approval on N-1, so the N-1 rule refuses none of them,
and I asked no question.

### Checks

- `make check` at `de3eb62e`, the round's last code commit, on a clean tree: **15,358 passed, 1
  skipped**, lint and type-check green, exit 0 (database `orchestrator_test_hq_w_348`,
  `SECURITY_STANDARDS_DIR` at the fixture, `PGTZ=UTC`). At `d41a71b5`, before the nits, the count
  was 15,356. The commit after `de3eb62e` changes only reports.
- `code-standards risk`: `normal`.
- `/code-review` (high) on `3f189381..d41a71b5`: five nits.
  - Changed: the comment on the id check, the emitter list's name, float revisions, and the
    guard's comment (the guard itself kept, as defense in depth).
  - Kept: the N-1 narrowing is the handoff's rule. Sharing one N-1 helper across emitter, carrier
    and command would break the carrier's import boundary, which lets it import only
    `standing_approval`.

## Fix round 2

Worker W-349, handoff `d88-r1r2-orchestrator-fix-2`, round 2 of 2. I started from
`18c68728` with `git merge --ff-only` (the handoff's command). The code is at `8362f96a`, pushed
to `hq/d88-r1r2-orchestrator` as a fast-forward.

### The finding

The Opus review of `18c68728` found a swap. A writer of intent-packages `main` without the append
password did the following:

1. Swapped revision N-1's lineage approval for a `devon` approval of forged content X.
2. Had the command and a cycle approve a tip equal to X.
3. Restored the real approval.

The carrier then verified every approval and carried a tip that no approved revision holds. The
command takes `last_approval(lineage)` with no chain check, so the fix is at carry time. Nothing the
carry compares with comes from the command's run any more.

### Changes

- **Emitter** (`src/orchestrator/package_sources.py`):
  - `_earlier_approvals` (`:470`) now takes the package's `checkout`. For a verified
    `last_earlier` entry only, it adds `content` (`:506`), or `content_reason` when the read fails.
    It still refuses nothing.
  - `_content_at` (`:512`) reads `package.yaml` at the approval's commit with
    `git show <sha>:./package.yaml`.
  - Only a 40-character lowercase hash reaches git (`_COMMIT_RE`, `:40`). A lineage commit is the
    writer's word, and one starting with `-` would be an option.
  - When the clone lacks the commit, `_content_at` fetches it by sha:
    `git fetch --quiet --depth 1 origin <sha>`. It does this only when the clone is already
    shallow (`:522`), so a person's full clone is never made shallow.
  - A YAML error becomes a fixed reason (`:534`), so the parser's quote of the file isn't relayed.
  - `_git_read` (`:538`) captures git's output, never relays its stderr, sets a 30-second timeout
    and `GIT_TERMINAL_PROMPT=0`, and turns any failure into `None`.
  - `_parse_yaml` (`:130`) is split out of `_read_yaml`, so `git show`'s text parses with the
    tip's loader (`_NoDatesLoader`).
- **Launcher:** unchanged. The fetch is in the emitter, which the carrier runs. It inherits the
  launcher's git environment (the `http.https://github.com/.extraheader` credential that
  `sds_git_credential` exports) and the clone's `origin`. So it adds no credential, network path or
  remote. The fetch needs `contents: read`, which the mint already grants for the clone.
- **Carrier** (`src/work_carrier/standing.py`):
  - `_earlier_backed` now also returns the verified `last_earlier` entry.
  - `_pinned_to_last_earlier` (`:296`, called at `:190` after the carry form and `_earlier_backed`)
    first refuses unless the verified N-1 approver is in `NAMED_APPROVERS` (`:309`). The next
    paragraph gives the reason.
  - It refuses unless `content` is a mapping (`:315`). The reason is the emitter's, or a fixed
    phrase when the emitter stated none (`:318`).
  - It then refuses unless `package_hash(content)` equals the verified entry's `approved_hash`
    (`:321`).
  - It then runs `proposer_revised(tip, content, <verified entry>)` (`:328`) and
    `no_new_copy(entry, tip, content)` (`:329`), imported from `rotation_proposer.standing_approval`,
    and refuses on either. `proposer_revised` runs first, because `no_new_copy` raises on another
    package's destinations.
  - The observation's facts name the events relied on, never the content.
- **Command:** unchanged. Its comparison is advisory, and the amendment says so.
- **Guard** (`tests/architecture/test_intent_edges.py`):
  - The module now states four subprocess commands, and exactly four `_git_read` reads:
    `cat-file -e`, `rev-parse --is-shallow-repository`, `fetch --quiet --depth 1 origin`, and
    `show`.
  - YAML is parsed only in `_read_yaml` and `_content_at`.
  - Controls show that a new git read or a new YAML parse is reported.
- **Docs:**
  - Amendment 39: reading 8 is rewritten (`:7446`), the false "As built … can't forge it" sentence
    is corrected (`:7666`), a fix-round-2 paragraph is added (`:7675`), and residual (b) is
    restated.
  - `docs/operations/rotation-proposer.md`: the carrier paragraph, and a new `last_earlier`
    content paragraph.
  - Root `CLAUDE.md`, `src/rotation_proposer/CLAUDE.md`, and the module docstrings of
    `standing_approval.py` and `standing.py`.

**N-1 approved by the policy (test 6): it refuses.** I first decided it passed, because amendment
39 asks for a named person only on revision 1. A test then showed that this reopens the swap one
revision later:

1. The swap at revision N refuses at the carry. The cycle has still appended the policy's chain
   event for the forged tip, because the event comes before the carry, and a refused carry
   doesn't remove it.
2. Revision N+1 equals that forged content apart from the allowed fields.
3. At the carry, N's policy approval is chain-verified, and its content hashes correctly, so
   `proposer_revised` passes.

`test_a_policy_approved_forgery_doesn_t_seed_the_next_reissue` returned `Checked`. So the carrier
fails closed: N-1's verified approver must be a named person. A reissue directly over a policy
reissue goes to Devon by name. All seven covered packages have `devon` on N-1. HQ has a wider
option, which changes its design: pin the tip to the last person-approved revision. That would let
a chain of policy reissues carry.

### Tests

| # | Test | Result |
| --- | --- | --- |
| 1 | `test_the_swap_refuses_at_the_content_check[2]` and `[3]` (`tests/work_carrier/test_last_earlier_content.py:244`). These use a real git origin with forged X committed on `main`, a `--depth 1` clone, the real emitter, a JSON round trip, and `standing.check`. | Refuses: `proposer_revised (the tip differs from the approved revision in constraints)`. The control `test_an_honest_reissue_passes_with_n_1_fetched_into_the_shallow_clone[2]` and `[3]` (`:204`) passes. |
| 2 | `test_content_hashing_right_but_another_package_s_refuses` (`:411`) | Refuses at `proposer_revised`, naming `package_id`. |
| 3 | `test_content_whose_revision_isn_t_n_1_refuses` (`:423`) | Refuses: "the package at the approval's commit isn't the approved revision". |
| 4 | `test_content_that_isn_t_a_mapping_refuses` (missing, null, list, string; `:394`), `test_content_edited_by_one_field_after_the_emitter_read_it_refuses` (`:403`), and `test_a_verified_entry_without_content_or_reason_still_names_a_cause` (`:335`) | Each refuses. |
| 5 | `test_the_round_trip_keeps_the_emitter_s_hash` (`:453`). It uses a real-shaped package with reversed key order, `None`, ints and bools. Every content-carrying test also round-trips the payload through JSON. | The carrier's `package_hash` equals the emitter's `canonical_package_hash`. A float is refused by both. |
| 6 | `test_n_1_approved_by_the_policy_refuses` (`:269`) and `test_a_policy_approved_forgery_doesn_t_seed_the_next_reissue` (`:283`) | Both refuse: "the revision before the tip wasn't approved by a named person, …". The second returned `Checked` before the fix. |
| 7 | `test_a_commit_missing_from_the_clone_and_origin_refuses_by_name` (`:272`), `test_a_commit_without_the_package_file_refuses_by_name` (`:288`), `test_a_package_file_that_doesn_t_parse_refuses_with_a_fixed_reason` (`:320`), `test_a_full_clone_is_never_made_shallow` (`:301`), `test_only_a_full_hash_reaches_git` (`:344`), and `test_the_emitter_fetches_n_1_s_commit_alone` (`:220`) | Each refuses by its fixed reason. A full clone stays full. An option-shaped commit never reaches git. Only N-1's commit is fetched. |
| 8 | `test_the_intake_routes_neither_store_nor_return_the_earlier_approvals` (`tests/api/test_package_intake_api.py:206`). It covers `POST /package-intakes` and `POST /staged-intakes`, with a real package as `content`. | Both return 201. Neither response, and no row of any table (a whole-database scan that is shown to see the staged row), holds the key or the content. The body is under 64 KiB. The app sets no body limit, and the real payloads measure 23 to 31 KB. |
| 9 | `tests/architecture/test_intent_edges.py` (`:223`, `:229`, `:233`, controls `:316`, `:323`), `test_layer_manifest.py`, and `test_layering.py` | Pass. The new test file is in the existing `tests/work_carrier/**` layer pattern. |

Existing fixtures changed so the passing controls carry content: `_earlier_entries` in
`tests/work_carrier/test_standing.py` takes the N-1 content. The emitter unit tests in
`tests/cli/test_earlier_approvals.py` now pass a checkout and assert that only a verified N-1
entry reads content (`:128`). `test_the_emitter_s_entries_are_what_the_carrier_reads` moved into
the git-backed tests, because it needs a real commit to read.

### Mutation result

The round-1 script, with this round's mutants added (`/tmp/w349/mutate.py`): **87 mutants, 87
killed, 0 survivors**, run in full at `8362f96a`.

- Sixteen mutants are new:
  - Carrier: the named-person N-1 check, the mapping check, the hash check, `proposer_revised` removed,
    `proposer_revised` against a lineage-derived approval, `no_new_copy` removed, the pin not
    called, and the cause fallback.
  - Emitter: content not attached, content read for an unverified entry, the hash-shape check, the
    fetch, the shallow guard, the `show` failure, and the fixed YAML reason.
  - Intake: `extra="allow"` on `PackageIntakeRegistration`.
- Two sites from earlier rounds were repointed because the code they matched moved: "earlier
  approvals checked" and the fetch. Both were then killed.
- The first run showed two of the new mutants surviving, the verified-only guard and the `show`
  failure. I added the tests that kill them. The shallow-guard mutant needed a test whose origin
  would serve the commit, which I also added.
- `__pycache__` was cleared around each mutant, and the tree was clean after the run.

### Lineage fields a `main` writer controls, and what refuses a forged value

| Field | Read by | What refuses a forged value |
| --- | --- | --- |
| Tip approval: `revision`, `approver`, `approved_hash`, `commit`, `event_id` | Emitter, carrier (`_verified_approval`), `policy_approved_reissue` | Field-for-field match to the chain-verified event the emitter matched. The approver must be `policy:non-software-operational@`. |
| Tip approval: `approved_at` | Emitter (presence only) | Not trusted. The payload's `approved_at` is the chain event's timestamp. |
| Revision 1 approval: five fields | Emitter (`revision_1` role), carrier (`_earlier_backed`), carry form | Field-for-field match to a verified event. The approver must be in `NAMED_APPROVERS`. |
| Revision N-1 approval: five fields | Emitter (`last_earlier`), carrier | Field-for-field match to a verified event. The approver must be in `NAMED_APPROVERS`. The content read at `commit` must hash to the verified `approved_hash` (the binding). `commit` is only where to look, and must be 40 hex. |
| Intermediate approvals (revisions 2 to N-2) | Carry form (`_earlier_problems`: on the listed hash, named or policy, at most once) | Not chain-verified, and nothing compares with them, so a forged one can only cause a refusal. |
| `approved_at` of earlier approvals | Command (`rotated_before`) | A reported fact, never a condition. |
| `revisions[].revision` | Carry form | Must be exactly 1 to N, typed `int`. N comes from the hash-bound tip. |
| `revisions[].hash` | Carry form | An earlier approval must be on its listed hash. For revision 1 and N-1 that hash is chain-bound, so a forged listed hash refuses. |
| `package_id` | Carry form | Must equal the tip's. The tip's is hash-bound, matched to the event's `source.ref`, and must be `rotation-<credential_id>`. |
| `current_state` | Emitter (`approved`), command (`ready_for_review`) | Refusal only. `status` isn't in the hash, and no pass depends on it. |
| The command's `last_approval(lineage)` and its content | Command only | Advisory. The carrier re-derives N-1 from verified events and doesn't read the command's result. |

### Real data

`/tmp/w349/realdata.py`, at `cb407c9d` and again at the code head `8362f96a`, ran the full carry path with content for the
seven covered packages. It read intent-packages `origin/main` `fbc5f2b0`, one dependency bump after
the reviewer's `133943af`, change-manager `origin/main` `703d1a7e`, and this repository's
`origin/main` registry, all through git reads. For each package it did the following:

1. Took a `--depth 1` clone of a scratch mirror.
2. Simulated the policy approval of the tip.
3. Ran the real emitter, which fetched the real N-1 commit by sha, then a JSON round trip, then
   `standing.check`.

All seven pass: operator (revision 2), observer (3), drift-reporter (3), full (3), read (4),
propose (2) and observe (2). Every N-1 approver is `devon`, and every N-1 content hashes to its
`approved_hash`. Six of the seven N-1 commits were absent from the shallow clone and were fetched.
The seventh was a commit an earlier package's fetch had already brought in. Payloads are 23 to 31
KB. The stop condition didn't fire.

Separately, I fetched one real N-1 commit by sha (change-manager read bearer, `272aa069`) into a
`--depth 1` clone of `github.com/AlobarQuest/intent-packages`. I ran the fetch from the package
subdirectory, as the emitter runs it, and `git show <sha>:./package.yaml` then read it. That proves
GitHub serves the fetch the emitter makes.

### Checks

- `make check` at `5f414fbc`: 15,384 passed, 1 skipped, lint and type-check green, exit 0.
- `make check` at `cb407c9d`: 15,387 passed. At the code head `8362f96a`, on a clean tree:
  **15,388 passed, 1 skipped**, lint and type-check green, exit 0. The database was `orchestrator_test_hq_w_349`, with
  `SECURITY_STANDARDS_DIR` at the fixture and `PGTZ=UTC`.
- `code-standards risk`: `normal`.
- `/code-review` (high) on `18c68728..5f414fbc` found five nits and no correctness bug. It didn't
  cover the three later commits: the nit fixes, the full-clone test, and the named-person N-1
  check. The advisor's whole-transcript review found the N-1 gap.
  - Fixed: the YAML text leak, fetching into a full clone, and the `(None)` reason.
  - Declined: `GIT_SSH_COMMAND` batch mode, because the carrier's remote is HTTPS with
    `GIT_TERMINAL_PROMPT=0`, and overriding a person's SSH command would break their setup.
  - Declined: deduplicating the rule's statements across docstrings and CLAUDE.md files, because
    each states the rule for its own reader, as earlier rounds did.

## Standards followed

- **Code Brain rule 3 (structured JSON logs to stdout).** The one line I added is the command's
  `standing_approval.fact` line. It goes through the existing `_log`, as one JSON object on
  stdout. Nothing writes to a file.
- **Code Brain rule 4 (never silently swallow an exception).**
  - The command's reads still raise to exit 2.
  - A missing or malformed approval commit is a named refusal.
  - The emitter catches only `PackageSourceError` for an earlier approval, and records it as
    `verified: false` with its reason. The carrier then refuses on that entry.
  - The carrier's `check` turns every exception into a refusal, and the gate returns
    `PolicyRefusal`.
  - No path turns an unread check into a pass. The mutation pass proves each refusal fires.
- **Code Brain rule 5 (never log secrets, credentials, auth headers, tokens or full bodies).**
  - Reasons name conditions, fields, registry ids and destination kinds only.
  - The fact line carries dates.
  - The emitter's entries carry approval metadata (hash, commit, event id): no value, no password.
  - The existing no-value test, `test_no_line_carries_a_value`, still passes.
- **Infra Brain 591, 592 and 593 (no BWS token in tracked files, history or inline).** Nothing in
  any file, fixture or commit is token-shaped. Fixture UUIDs are the registry's own UUIDs or
  placeholders, and the session-end scanner gate runs at exit.
- **Infra Brain 1032 (`cred.exposure-rotate`).** A scheduled reissue isn't an exposure. Nothing
  here opens or closes one, and no code reads or writes exposure state.
- **Infra Brain 212 (HTTPS for public FQDNs).** No endpoint was added, so it doesn't apply.

Fix round 1 keeps each standard:

- **Rule 4.** Each new check refuses:
  - An unapproved N-1, a mismatched package id, or a revision that isn't an int.
  - The emitter states an unbacked N-1 as `verified: false`, never as a pass.
- **Rule 5.** New refusal strings name revision numbers and the `rotation-<credential_id>` shape,
  never a value.
- **Rules 591 to 593.** No fixture or commit holds anything token-shaped.
- **Rule 3, 1032 and 212.** The round adds no log line, no exposure state and no endpoint.

Fix round 2 keeps each standard:

- **Rule 3.** The round adds no log line.
- **Rule 4.** Every new read that fails is a named refusal, never a pass:
  - A policy-approved N-1 refuses rather than passing on content no carry is known to have passed.
  - At the emitter: a commit that isn't a full hash, a commit that is missing or wasn't fetched, a
    missing file, or YAML that doesn't parse. Each is a fixed reason in `content_reason`.
  - At the carrier: missing or non-mapping content, a hash mismatch, `proposer_revised`, or
    `no_new_copy`.
  - `_git_read` catches only `OSError` and `TimeoutExpired`, and returns `None`. Each caller turns
    that into a refusal.
- **Rule 5.** Reasons are fixed strings or condition names. git's stderr and the YAML parser's text
  are never relayed. The content is a package (no secret values), and it is kept out of the
  observation and out of every intake table and response (test 8).
- **Rules 591 to 593.** No fixture or commit holds anything token-shaped. The fetch uses the
  launcher's existing environment credential, and no token is in an argument or a file.
- **Rule 1032.** The round touches no exposure state.
- **Rule 212.** The round adds no endpoint. The fetch goes to the clone's existing
  `https://github.com` origin.
