Outcome: done

# Report: fix round 1 on orchestrator #839 (D-88 A reissue conditions, R1 and R2)

Worker W-348, handoff `d88-r1r2-orchestrator-fix-1`, round 1 of at most 2. I pushed the round to
#839's branch `hq/d88-r1r2-orchestrator` as a fast-forward from `3f189381`. I opened no new PR and
merged nothing. The full account is in #839's report, `d88-r1r2-orchestrator-report.md`, in a
new section, "Fix round 1". This file summarizes it.

## Setup

The fetched head of `hq/d88-r1r2-orchestrator` was `3f189381d90d61892bbffcae66c149c3831d5fc6`,
the commit the handoff names. The permission layer denied `git reset --hard`. My branch was clean
at `73b77ea7`, an ancestor of that head, so I ran `git merge --ff-only 3f189381`, which reaches the
same commit with no history change.

## What I built

- **The blocking finding.**
  - Reproduced first: on the unfixed code, the carrier returned `Checked`.
  - Fix: the last earlier approval must be revision N-1's (N the tip's revision). That holds in
    the command's `reissue_lineage` and in the carry form's `policy_approved_reissue` (both through
    `_approval_problems`, `src/rotation_proposer/standing_approval.py:454`). It also holds in the
    carrier's `_earlier_backed` (`src/work_carrier/standing.py:249`, `:252`) and the emitter's
    `last_earlier` role (`src/orchestrator/package_sources.py:483`).
  - A lineage whose N-1 is unapproved refuses.
- **The id check.** The carrier refuses a package whose `profile_fields.credential_id` isn't the
  one `rotation-<credential_id>` names (`src/work_carrier/standing.py:160`).
- **Revision types.**
  - `_listed_revisions` (`:402`) and `_earlier_problems` (`:412`) require `type(n) is int`. That
    refuses a bool, as asked, and a float such as `1.0`, from a code-review nit.
  - The carrier and the emitter pick each earlier role by an integer revision, never a bool.
- **Amendment 39's two false statements, corrected in place.**
  - "Closes one more path" is restated. A new paragraph describes the delete step and states the
    rule as built.
  - Residual (b) no longer claims to be D-34's position. It states the real difference: D-34's
    carrier pins the whole content, and the reissue carrier pins only the plan, destinations,
    authority, reach and package id.
- **Docs.** `docs/operations/rotation-proposer.md`, root `CLAUDE.md`, and
  `src/rotation_proposer/CLAUDE.md` now state the N-1 rule.

I left the exit 2 on a missing infraops `last_rotated` key unchanged, as instructed.

## Tests and checks

- **`make check`** at `de3eb62e`, on a clean tree: **15,358 passed, 1 skipped**, lint and
  type-check green, exit 0, on database `orchestrator_test_hq_w_348`. The previous head had
  15,347, and this round adds 11 tests net.
- **Mutation.** I used W-346's script, run against this worktree.
  - Result: **71 mutants, 71 killed, 0 survivors**.
  - New mutants:
    - proposer N-1
    - carrier N-1 selection and refusal
    - emitter N-1 selection
    - package id
    - the two proposer type checks
    - the two role filters
  - The first pass showed the two "before the tip" bound mutants surviving. Once each role is
    picked by exact revision, the bound decides nothing, so I removed it in the carrier and the
    emitter rather than keep a check no test can fail.
- **Real data.** At the pushed head `8dca41f1`, I ran `reissue` over the seven covered packages
  with the production `load_package`: intent-packages `origin/main` `133943af` and change-manager
  `703d1a7e`, read through git only. All seven refuse nothing, each has its last approval on N-1,
  and each package's id is `rotation-<its credential_id>`, so the stop condition didn't fire.
- **`code-standards risk`:** `normal`.
- **`/code-review` (high):** five nits.
  - Changed: the comment on the id check, the emitter list's name, and float revisions.
  - Kept, with a clarifying comment: the guard ahead of the per-role loop, as defense in depth.
  - Declined: a shared N-1 helper, because the carrier's import boundary lets it import only
    `standing_approval`.
  - Kept: the N-1 narrowing, because it's the handoff's rule.

## Files changed

- `src/rotation_proposer/standing_approval.py`
- `src/work_carrier/standing.py`
- `src/orchestrator/package_sources.py`
- `tests/rotation_proposer/test_reissue_approval.py`
- `tests/work_carrier/test_standing.py`
- `tests/cli/test_earlier_approvals.py`
- `docs/decisions/0055-credential-rotation-runs-in-a-pull-based-executor.md`
- `docs/operations/rotation-proposer.md`
- `CLAUDE.md`
- `src/rotation_proposer/CLAUDE.md`
- `docs/superpowers/reports/d88-r1r2-orchestrator-report.md`
- This report.

## Self-review

- Each refusal added this round has a test that its no-op mutant fails.
- Every test was red on the unfixed code before I changed the source. That includes the reviewer's
  exact case through `standing.check`.
- The N-1 rule sits in four places that can't share code, because the carrier imports only
  `standing_approval` and the emitter is in the orchestrator package. Tests pin each place
  separately, and `test_the_emitter_s_entries_are_what_the_carrier_reads` still wires the
  emitter's real output into the carrier.

## Concerns

1. **The N-1 rule narrows the route on purpose.** A lineage whose intermediate revision was
   superseded unapproved, such as revision 3 over an approved revision 1, refuses at the carrier.
   That record isn't carried, so a person decides it. No covered lineage has that shape at
   `133943af`. A future proposer revision on top of an unapproved one would.
2. **Residual (b) stays.** A tip the command never saw, which differs from revision N-1 in a field
   the carrier doesn't pin, is carried. The amendment states this.
3. **Setup deviation.** I used a fast-forward merge in place of `git reset --hard`, which was
   denied. The resulting commit is the same.
4. **Reads outside the worktree.** I ran `git fetch` (refs only) in the local intent-packages and
   change-manager clones, to read lineages and registry rows for the real-data run. My only GitHub
   call was `git push`.
5. **Teardown.** I've left the test database `orchestrator_test_hq_w_348` and this worktree for HQ
   to remove. The scratch scripts are in `/tmp/w348`.

## Standards followed

- **Code Brain rule 3 (structured JSON logs to stdout).** This round adds no log line.
- **Code Brain rule 4 (never silently swallow an exception).** Each new check is a named refusal:
  an unapproved N-1, a package id that isn't its credential's, or a revision that isn't an int. The
  emitter states an unbacked N-1 role as `verified: false`. No new path turns a check that wasn't
  made into a pass.
- **Code Brain rule 5 (never log secrets, credentials, auth headers, tokens or full bodies).** New
  refusal strings name revision numbers and the `rotation-<credential_id>` shape only.
- **Infra Brain 591, 592 and 593 (no BWS token in tracked files, history or inline).** No fixture,
  file or commit holds anything token-shaped.
- **Infra Brain 1032 (`cred.exposure-rotate`).** No exposure is opened or closed. This round reads
  and writes no exposure state.
- **Infra Brain 212 (HTTPS for public FQDNs).** No endpoint was added, so it doesn't apply.
