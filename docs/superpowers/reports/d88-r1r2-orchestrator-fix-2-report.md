Outcome: done

# Report: fix round 2 on orchestrator #839 (D-88 A reissue conditions, R1 and R2)

Worker W-349, handoff `d88-r1r2-orchestrator-fix-2`, round 2 of 2.

- **Setup.** The fetched head of `hq/d88-r1r2-orchestrator` was `18c68728`, as the handoff
  names. I fast-forwarded to it.
- **Push.** I pushed to #839's branch as a fast-forward. I opened no new PR and merged nothing.
- **Detail.** The full account, with file:line references, the field enumeration and the test
  table, is in #839's report, `d88-r1r2-orchestrator-report.md`, section "Fix round 2". This file
  summarizes it.

## What I built

The carry now pins a reissue's tip to the chain-verified revision N-1, so the swap refuses.

- **Emitter** (`src/orchestrator/package_sources.py`):
  - For a verified `last_earlier` entry, the emitter reads revision N-1's `package.yaml` at the
    approval's commit (`git show`) and states it as `content`. When the read fails, it states
    `content_reason` instead.
  - A commit the shallow clone lacks is fetched by sha (`git fetch --depth 1 origin <sha>`). The
    fetch runs only when the clone is already shallow.
  - Only a 40-hex commit reaches git, and every failure is a fixed reason.
- **Carrier** (`src/work_carrier/standing.py` `_pinned_to_last_earlier`):
  - Refuses unless revision N-1's verified approver is a named person (`NAMED_APPROVERS`). The
    policy's chain event comes before a revision's carry and stands when that carry refuses. So a
    swap refused at revision N would otherwise seed revision N+1. A test reproduced that
    (`Checked`) before the fix.
  - Refuses unless the content is a mapping that hashes to the verified `approved_hash`.
  - Then runs the proposer's own `proposer_revised`, against the verified entry, and
    `no_new_copy`, and refuses on either.
- **Command:** unchanged. Its check is advisory, and amendment 39 says so.
- **Launcher:** unchanged. The emitter's fetch inherits the launcher's git credential environment
  and the clone's `origin`, so it adds no credential, network path or read the carrier lacks today.
  Amendment 39's reading 8 is rewritten to match.
- **Guard:** `test_intent_edges` names the four git reads and the two YAML parsers exactly, with
  controls.
- **Docs:**
  - Amendment 39: reading 8, the corrected "As built" sentence, a fix-round-2 paragraph, and a
    restated residual (b).
  - `docs/operations/rotation-proposer.md`, root `CLAUDE.md`, `src/rotation_proposer/CLAUDE.md`,
    and the two module docstrings.

## Tests and checks

- **`make check`.** At the code head `8362f96a`, on a clean tree: **15,388 passed, 1 skipped**,
  lint and type-check green, exit 0. The database was `orchestrator_test_hq_w_349`.
- **Tests 1 to 9.** All are written and pass. Test 6, N-1 approved by the policy, refuses. The
  test table is in the PR report.
- **Mutation.** **87 mutants, 87 killed, 0 survivors**, 16 of them new this round. The first run
  showed two survivors, and I added tests to kill them. Two stale sites were repointed.
- **Real data.** I ran the full carry path with content over the seven covered packages. It read
  intent-packages `origin/main` `fbc5f2b0` and change-manager `703d1a7e` through git reads, from a
  `--depth 1` clone of a scratch mirror with the real N-1 commits fetched by sha. **All seven
  pass** at `8362f96a`, and each N-1 content hashes to its `approved_hash` and was approved by
  `devon`.
- **GitHub fetch.** I proved fetch-by-sha once against `github.com/AlobarQuest/intent-packages`,
  from a scratch clone.
- **`code-standards risk`:** `normal`.
- **`/code-review` (high)** on `18c68728..5f414fbc`: five nits and no correctness bug. I fixed
  three and declined two, with reasons in the PR report. It didn't cover the later commits. The
  advisor's review found the policy-approved N-1 path, which the named-person check closes.

## Files changed

- `src/orchestrator/package_sources.py`
- `src/work_carrier/standing.py`
- `src/rotation_proposer/standing_approval.py` (docstrings only)
- `tests/work_carrier/test_last_earlier_content.py` (new)
- `tests/work_carrier/test_standing.py`
- `tests/cli/test_earlier_approvals.py`
- `tests/api/test_package_intake_api.py`
- `tests/architecture/test_intent_edges.py`
- `docs/decisions/0055-credential-rotation-runs-in-a-pull-based-executor.md`
- `docs/operations/rotation-proposer.md`
- `CLAUDE.md`
- `src/rotation_proposer/CLAUDE.md`
- `docs/superpowers/reports/d88-r1r2-orchestrator-report.md`
- This report

## Self-review

- **The invariant holds.** Every input to the carry-time comparison is either the tip's own
  hash-bound content or content bound by hash to a chain-verified event. The commit is only where
  to look.
- **No hand copy.** The carrier calls the proposer's `proposer_revised` and `no_new_copy` and
  copies no comparison.
- **The swap is reproduced, not simulated.** It runs through a real git origin, a `--depth 1`
  clone, the real emitter and a JSON round trip.
- **Field enumeration.** I derived it by grepping every `lineage.get` and `approval.get` read in
  the command, the carry form, the carrier and the emitter.

## Concerns

1. **The named-person N-1 rule narrows D-88 A on purpose.** A reissue directly over a policy
   reissue goes to Devon. Without the rule, a carry that refused would still leave a chain event
   the next reissue builds on. HQ has a wider option, which changes its design: pin the tip to the
   last person-approved revision. That would let a chain of policy reissues carry. No covered
   package has a policy-approved N-1 today.
2. **Two launcher comments no longer list every read.** The comment on the pass's GitHub reads
   and the comment on the mint's `contents` permission (`scripts/run-work-carrier.sh` around
   lines 249 and 271) don't mention the emitter's fetch. The fetch is a `contents: read` git read
   of the same repository. I left the launcher unchanged as the handoff asks.
3. **The emitter mutates its checkout's object store** when it fetches a missing commit. The
   carrier's clone is discarded each pass. A person's full clone is never fetched into, and a
   missing commit there refuses by name.
4. **A fetch failure and a missing commit share one reason**, by design: reasons are fixed
   strings. An operator who sees "isn't in the checkout and wasn't fetched" on a commit that exists
   checks the lane's GitHub credential first.
5. **Residual (b) is narrower but not gone.** The tip may still differ from verified N-1 in
   `occurrence` and `destinations`. The destinations are held by `destinations_equal` and
   `no_new_copy`. Residual (a), the rotation root appending its own event, is unchanged.
6. **The standards section covers the change.** It touches no concern the handoff's `## Standards`
   leaves out.
7. **Reads and writes outside the worktree.**
   - I ran `git fetch` (refs only) in the local intent-packages and change-manager clones.
   - I made scratch clones under `/tmp/w349`, including one from GitHub.
   - My only GitHub write was `git push`.
8. **Teardown.** I've left the test database `orchestrator_test_hq_w_349` and this worktree for
   HQ. The scratch scripts and logs are in `/tmp/w349`.

## Standards followed

- **Code Brain rule 3 (structured JSON logs to stdout).** The round adds no log line.
- **Code Brain rule 4 (never silently swallow an exception).** Every read that can't be made is a
  named refusal, never a pass. That covers a bad commit shape, a missing or unfetched commit, a
  missing file, YAML that doesn't parse, missing content, a hash mismatch, and either comparison.
  `_git_read` turns `OSError` and `TimeoutExpired` into `None`, which each caller refuses on.
- **Code Brain rule 5 (never log secrets, credentials, auth headers, tokens or full bodies).**
  Reasons are fixed strings or condition names. git's stderr and the parser's text are never
  relayed. The content is kept out of the observation and out of every intake table and response.
- **Infra Brain 591, 592 and 593 (no BWS token in tracked files, history or inline).** Nothing in
  any file, fixture or commit is token-shaped. The fetch uses the launcher's existing environment
  credential.
- **Infra Brain 1032 (`cred.exposure-rotate`).** A scheduled reissue isn't an exposure. The round
  opens and closes none.
- **Infra Brain 212 (HTTPS for public FQDNs).** No endpoint was added. The fetch goes to the
  clone's existing `https://github.com` origin.
