Outcome: done

# Bump-proposer grouped update: build report

- **PR:** AlobarQuest/orchestrator#840, branch `hq/bump-proposer-grouped-update`. Code commits
  `5c7f91f8` and `7f78257b`; the report and a comment fix are the last commit. Not merged: HQ merges.
- **Base:** `origin/main` at `8b35262f96c7440636c5e22453656443c3f5e521`.
- **Stop points checked:** #172's metadata has the shape the handoff describes. No other open PR touches
  `src/bump_proposer/cli.py`, `src/landing_ledger/github.py` or `model.py`, checked with
  `gh pr list --limit 200` over open PRs' files. No change to what the landing gate, estate lander, or inert lander admits or lands.
  No new credential, grant, or scope.

## The cause, as confirmed

#172's single commit (`gh api repos/AlobarQuest/infraops-mcp-server/pulls/172/commits`) was
authored by Dependabot. Its subject is "build(deps): bump the minor-and-patch group across 1
directory with 9 updates". Its `updated-dependencies` block has **nine entries**, each with
`dependency-name`, `dependency-version`, `dependency-type`, `update-type`, and
`dependency-group: minor-and-patch`. The first entry is `"@anthropic-ai/sdk"`,
`version-update:semver-minor`. The block has a mix of `semver-minor` and `semver-patch` entries,
and the scoped names are YAML-quoted.

HQ's reading holds, step by step:

1. `update_metadata` (`src/landing_ledger/github.py:168`, before this change) took the first match
   of `DEPENDENCY_NAME` and `UPDATE_TYPE`. That gave `dependency='"@anthropic-ai/sdk"'` and
   `update_type='version-update:semver-minor'`.
2. In `_consider`, `bump_of(title)` is `None`, so the title declares no delta while the trailer
   declares `semver-minor`. The agreement check returned `ambiguous` before the code reached the
   `unclassifiable` skip.
3. `ambiguous` is in `FINDING_STATUSES`, so the pass exits 3 and the launcher pings `/fail`.

**The same cause reaches a one-entry group.** infraops-mcp-server#70 (merged 2026-08-09) has one
entry (`tsx`, `semver-patch`, `dependency-group: minor-and-patch`) and the title "bump tsx from
4.23.5 to 4.23.9 in the minor-and-patch group". `bump_of` returns `None` for that title, measured:
its pattern is end-anchored and refuses the group suffix on purpose. So a count of distinct names
alone would still have called #70 `ambiguous`. The code reads both of Dependabot's signals: more
than one distinct `dependency-name`, or a `dependency-group` field. community-atlas#12, a single
update with no group field and a plain `bump X from A to B` title, still routes as before.

## The change

- `src/landing_ledger/model.py:110-117`: `UpdateMetadata` gains `dependency_count: int = 1` (distinct
  dependencies in the block), `group: str | None = None` (the first `dependency-group`), and a
  `grouped` property: `dependency_count > 1 or group is not None`.
- `src/landing_ledger/github.py:51` adds `DEPENDENCY_GROUP`. In `update_metadata` (`:197-209`), the
  function collects every `dependency-name` with `findall`. `dependency`, `ecosystem`, and
  `update_type` are unchanged; for a group they remain the first entry's.
  - **Why the stored values didn't change.** `record.permitted_by` writes `dependency`,
    `ecosystem`, and `update_type` into content-addressed landing facts. Any change to them moves
    stored rows into `observation_conflict` (`src/landing_ledger/CLAUDE.md`).
  - **Why the new fields can't move a stored fact.** No record, observation, or `asdict` reads
    them. `permitted_by`, `what_changed`, and `bump_proposer.observation.bump_facts` all use
    explicit keys. The one `asdict` in `landing_ledger/cli.py:403` serialises `RepoAudit`
    (`audit.py:307`), whose fields are counts, a branch status, and findings, with no
    `PendingUpdate` or `UpdateMetadata`.
- `src/bump_proposer/cli.py:311-321`: a group (`update.grouped`) returns `Route("skip", "grouped:
  9 dependency update(s) in the minor-and-patch group, and the title states no single delta")`. The pass reports it as `skipped`, which isn't in `FINDING_STATUSES`.
  - The check runs after the no-tooling branch and before the title and trailer agreement check.
    That agreement check is byte-for-byte unchanged, so a single dependency still reaches it.
  - Both early checks moved into `_before_the_title` (`cli.py:286`), called at `cli.py:339`. This
    keeps `_consider` within ruff's C901 limit; adding the group check took it to 11.
- `src/bump_proposer/cli.py:182-187`: the `FINDING_STATUSES` comment names `grouped` beside
  `unclassifiable` as a deliberate non-finding.

After this change #172 reads as `skipped` and the lane's pass no longer exits 3 on it. That holds
only if nothing else in the population is a finding. This session didn't run the lane: the
handoff forbids it.

## Other readers of `update_metadata` and `update-type`, and what each does with #172's shape

None of the following readers makes a wrong landing. None writes a wrong record that this change
could correct without moving stored facts. I changed none of them.

- **`landing_ledger.github.read_landing` → `record.permitted_by`** (`record.py:442-452`):
  - **What it does with a group.** Writes the first entry's name and update type, and only on the
    `auto_merge_rule` basis.
  - **Where groups actually landed (read with `gh api .../pulls/<n>`, `merged_by`).** #95, #99,
    #101, #102, #105, #114, #121, #141 and #160 (2026-09-06 to 2026-11-01) were merged by
    `alobar-sds-dispatch[bot]`. Those are the orchestrator's landings, which carry a change-record or
    inert-policy trailer, and those bases write no update keys. #62, #70, #77, #84 and #87
    (2026-08-07 to 2026-08-30) were merged by `github-actions[bot]`, the repository's own gate.
    If the ledger recorded them on the `auto_merge_rule` basis (`basis_of` decides it from the gate's
    arming, `record.py:276`), **their stored rows hold the first entry's name and update type**.
    I didn't read the stored rows. They're immutable either way, and this change derives the same
    three values, so it moves none of them.
  - **Why the audit verdict stands.** Under the rule six repositories carry (`3457db3c`,
    `permits_any_update_type`), the audit reads the ecosystem only, so its verdict is right.
  - Follow-up only.
- **`landing_ledger.audit.audit_landing`** (`audit.py:445-477`): re-reads the recorded
  `update_type` with `rule.permits`.
  - Under `3457db3c` the type is ignored, so the verdict is unaffected.
  - Under an older cascade revision (patch/minor only), a group whose first entry is minor and
    another entry is major reads as permitted. This reader only reports and lands nothing. It's a
    possible false negative in the drift report for a pre-`3457db3c` repository.
  - Follow-up.
- **`landing_ledger.audit.audit_pending`** (`audit.py:825-840`): the same `rule.permits` on the
  first entry's type. Under `3457db3c` it asks the ecosystem only. Its `STALL_ELIGIBLE_NOT_ARMED`
  line names the first dependency only, which is cosmetic. Follow-up.
- **`bump_proposer.observation`** (`observation.py:72-108`): never reached for a group, because the
  skip returns before any observation is composed.
- **`bump_proposer._consider`, the no-tooling branch** (`cli.py:296-309`): this runs before the
  group check.
  - A grouped `github_actions` or `docker` update that the cascade won't land raises one alert
    keyed on the **first** dependency only.
  - I kept that order on purpose. Moving the group skip ahead of it would silence an alert that
    tells a person a failing group exists, and it would change the alert population, because
    `alerts.sync` resolves keys a route no longer names.
  - Follow-up: decide whether a grouped no-tooling alert is keyed on the group.
- **`estate_landing_admission.update_type_of`** (`:257`): reads the title, not the trailer. A group
  title is `None` → `landing_update_type_unparseable`, which `estate_lander` lists as an exception.
  That applies only under a pre-v5 policy; from v5 the outcome rule decides by ecosystem exclusion
  (`:784-787`). The function's docstring already names a grouped bump. No change.
- **`estate_lander/cli.py`**: reaches update metadata only through the admission's title read and
  the holds below. No change.
- **`sds_members.holds.dependencies_of` / `services/membership/holds.py`**: already read every
  entry and strip quotes, so a hold on any member of a group is honoured. No change.

### A second defect found on the way (pre-existing, follow-up)

`DEPENDENCY_NAME` is `(\S+)`, so it keeps YAML quotes: #172's first entry reads as
`"@anthropic-ai/sdk"` with the quotes.

- **Where it bites.** For a **single** scoped npm dependency, `bump_proposer` passes the quoted name
  to `_held` and to the standing-package lookup.
- **What follows.** A hold on `@scope/pkg` doesn't match, and the lookup misses an existing package.
- **What still covers it.** The factory merge's hold term reads `sds_members.holds`, which unquotes,
  so the landing is still refused (`tests/architecture/test_hold_paths.py` covers the proposer by
  the merge).
- **Why I didn't fix it here.** Fixing it in `update_metadata` would move stored `dependency`
  facts. Fixing it in `bump_proposer` alone is a separate decision.
- My new `update_metadata` test pins the quoted value as the reader returns it today. The pin
  isn't an endorsement.

## Tests and how each was proved to fail

New tests:

- `tests/landing_ledger/test_github.py`:
  - `GROUPED_MESSAGE` (`:215`) is #172's subject and block, names and versions only.
  - `test_a_grouped_update_counts_its_dependencies_and_keeps_the_first_entrys_values` (`:227`).
  - `test_a_single_dependency_counts_one` (`:244`, community-atlas#12's shape: no group).
  - `test_a_one_entry_group_is_grouped_by_its_group_field` (`:273`, #70's block).
  - `test_one_dependency_named_for_two_directories_counts_one` (`:283`).
- `tests/bump_proposer/test_consider.py`:
  - `test_a_grouped_update_is_skipped_rather_than_ambiguous[failed|passed]` (`:491`) runs #172's
    message through `update_metadata` and `_consider` and asserts `skip`, `grouped`, the count
    and group name, and no alert key.
  - `test_a_one_entry_group_is_skipped_rather_than_ambiguous` (`:516`) does the same for #70.
- Unchanged and still green: `test_a_title_and_a_trailer_that_disagree_are_ambiguous`, the
  single-dependency disagreement test.

Mutation checks. I ran `tests/bump_proposer` and `tests/landing_ledger` and cleared `__pycache__`
around each mutation and restore.

| Mutation | Result |
| --- | --- |
| Grouped branch made a no-op (`if False and ...`) | 3 failed (the three consider cases) |
| `dependency_count=1` | 3 failed |
| `len(names)` instead of `len(set(names))` | Survived in the first round. I added the two-directory test, and it now fails (1 failed). |
| Boundary `dependency_count >= 1` | 64 failed, including the single-dependency disagreement test |
| `group=None` (group field ignored) | 5 failed |
| `or` → `and` in `grouped` | 2 failed |

Restored: 647 passed.

`make check`, with its own database `orchestrator_test_hq_w_351`:

- **Lint, format, and type check:** "All checks passed!", "1062 files already formatted", and
  "0 errors, 0 warnings".
- **Tests (final run, at `7f78257b`):** `10 workers [15396 items]`, then **15,395 passed,
  1 skipped**, exit 0. The comment-only edit in the last commit was checked with `ruff check` and
  `ruff format --check`.

CI on #840 at `080f1e8b` (run 46217685551): `Quality` passed (15,382 passed, 14 skipped, which is
15,396 in all), and `Rollout transcription currency` and `Runner consumer compatibility` passed.
The commit after it adds only this paragraph to the report.

`code-standards risk`: `normal`.

`/code-review` at medium raised three findings, none blocking:

- **A grouped PR with failed checks or a hold now skips without an alert.** (Raised on the first
  commit.) Not a regression.
  Before this change, a group carrying an update type always stopped at the agreement check as
  `ambiguous` and never reached hold or alert routing. A group in a no-tooling ecosystem still
  alerts, because that branch runs first.
- **Mixed quoting of one name across entries counts it twice.** Dependabot's YAML quoting is
  deterministic per name, so this isn't a shape it writes. Not acted on.
- **The landing rules judge a group by its first entry.** Pre-existing, and it's the audit
  follow-up already listed in the reader inventory. The audit only reports; the gate reads
  `fetch-metadata`'s own outputs, and the estate lander reads the title.

## The second question: `read-consumers` and a reader that exits on a finding (report only)

**How it works.** `HealthchecksChecks.last_run_start` (`src/rotation_worker/readers.py:159-176`)
returns a start time only when the check's status is in `SUCCEEDED = {"up", "grace"}`. ADR-0055
amendment 9, decision 5, says a scheduled consumer "counts as switched once its check shows a
successful run after the new value was stored". The code is that rule as written.

**Is it sound?** It's sound for safety but costs liveness.

- **Safety.** A `/fail` ping doesn't tell the executor why the run failed. Counting a failed run as
  switched would retire the old value under a reader that may have failed **because** it couldn't
  fetch or use the new one, and that's the outage retire-old exists to prevent. Refusing
  fail-closed is right.
- **Liveness.** A reader with a standing finding never counts, so retire-old waits until the
  backstop ends the overlap at `until`, seven days (`OVERLAP`). The bump-proposer lane is that
  case: the handoff reports it failing every pass while #172 (open since 2026-11-18) stood. The cost is that the overlap runs to
  the backstop and both values stay valid that long. Nothing breaks, and the backstop still closes
  the overlap.

**Options**, none built (each changes `rotation_worker` or the verification table, so each is an
ADR-0055 amendment):

1. **Exit-code pings.** The launcher pings `/<rc>` instead of `/fail`, and the executor reads the
   check's last ping's exit status.
   - The root `CLAUDE.md` says the launchers don't share exit codes 2 and 3. So the "fetched the
     value" set (for example `{0, 3}` for this lane, where 1 is a tool or credential failure) must
     be declared per consumer in the registry beside `healthchecks_check`, never assumed globally.
   - Unverified: I believe the check listing doesn't expose a ping's exit status, which would
     mean reading the pings endpoint. Verify that, and whether the `Rotation / Healthchecks`
     read-only key may read pings, before planning on it.
2. **Observation read**, the precedent amendment 9 set for the drift-reporter's readers. The lane
   posts an observation per run once it holds the value, and the executor reads it with
   `observation_source` and `observation_subject`. This adds no Healthchecks semantics, but it
   adds a post to every reader lane, and, as amendment 9 notes, it can't tell the old value from
   the new either.
3. **Keep the rule and accept the backstop**, the change-nothing option. A reader with a standing
   finding delays retire to `until`. Fixing the finding, as this PR does for the bump lane, is
   what clears it.
4. **A separate `fetched` signal.** For example, a second check, or a `/log` ping after the secret
   fetch succeeds. This is more Healthchecks machinery per lane, and it's a second answer to the
   question option 1 answers with the existing ping.

I recommend option 3 now and option 1 only if standing findings on reader lanes recur. Option 1
reuses the ping the lane already sends, but it needs a per-consumer declaration and a pings read
whose key scope is unproven.

## Files changed

- `src/landing_ledger/model.py`
- `src/landing_ledger/github.py`
- `src/bump_proposer/cli.py`
- `tests/landing_ledger/test_github.py`
- `tests/bump_proposer/test_consider.py`
- `docs/superpowers/reports/bump-proposer-grouped-update-report.md` (this report)

All are in layers that already cover them; I added no new file under `src/` or `tests/`.

## Self-review

- **What I left out on purpose.** I didn't change what any lander admits, or any stored fact. A
  defaulted dataclass field keeps every existing `UpdateMetadata(...)` call valid.
- **Is the discriminator right?** Either signal: distinct names or the group field. The first
  version used the count alone, and the review pass caught that #70's one-entry group would still
  be `ambiguous`. A single update with no group field still routes, and so does one dependency
  listed for two directories.
- **A cost of the group field.** A one-entry group carries a real single delta, which the factory
  could propose if the title parser read the group suffix. It's now `skipped`, not routed. That's
  the same outcome a group gets, and better than the `ambiguous` finding it had. Widening
  `landing_ledger.titles` is a separate decision, because the audit shares that parser.
- **One residual exposure.** A group whose first entry carries no `update-type` used to skip as
  `unclassifiable` and now skips as `grouped`. Both are `skipped`, so the pass result is the same.

## Concerns

- **The lane wasn't run**, as the handoff instructs. After merge and deploy, the next VPS pass
  shows whether any other finding remains in the population.
- **Follow-ups for HQ to place:**
  - The quoted-name defect for single scoped npm dependencies.
  - Group-aware keys for a grouped no-tooling alert.
  - The first-entry `update_type` in audit and records under pre-`3457db3c` revisions, including
    any rule-basis rows for #62, #70, #77, #84 and #87.
  - Whether a one-entry group is routed as its single dependency (a title-parser change).

## Standards followed

- **Rule 3 (structured JSON logs to stdout):** this change adds no log line. The skip's detail
  reaches the pass's existing report through `Outcome.detail`.
- **Rule 4 (never silently swallow an exception):** this change adds no `try` or `except`. A
  message with no `dependency-name` still returns `None`, which every reader already treats as
  unreadable or a finding. The group skip is a reported `skipped` outcome with a detail line, not a
  silent drop.
- **Rule 5 (never log secrets or full bodies):** the detail line carries a count and the group
  name only. Test
  fixtures carry dependency names, versions, and the subject line, with no tokens, URLs from the
  body, or bodies.
- **BWS standards:** nothing token-shaped in any file, fixture, or commit.
- **Not covered by the handoff's standards:** the landing ledger's content-addressing invariant
  (`src/landing_ledger/CLAUDE.md`). It decided the design: no stored value changes, and the new
  field reaches no facts.
