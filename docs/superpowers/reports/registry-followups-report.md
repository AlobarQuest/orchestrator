Outcome: done

# Registry and ADR follow-ups after the D-48 B rotation pass: build report

- PR: #845 (`hq/registry-followups`), against `main`. Not merged. Code commit `57ed69e2`; the branch head adds this report only.
- Base: `131ac9cb` (`origin/main` when the worktree was made). The handoff names `101e7f1f`. The
  two commits between them (#842 and #844) are dependency bumps that touch only `uv.lock`, so none
  of the four items differs between the two bases.
- Worker: W-353. Test database: `orchestrator_test_hq_w_353`.

## What I built

### Item 1: the `ovh-backup-check.sh` consumer row

`.cred-consumers.toml` 530 (before: the `hetzner-snapshot.sh` row was the credential's last
consumer), after: 531-538, a new `[[credential.consumer]]` under
`orchestrator-drift-reporter-bearer`:

```toml
  [[credential.consumer]]
  kind = "runtime-fetch"
  repo = "vps-backup"
  ref = "ovh-backup-check.sh"
  observation_source = "recovery_floor"
  observation_subject = "snapshot:ovh-vps"
  note = "through observe-run.sh; launchd com.devon.ovh-backup-check daily 09:00; the bearer fetched from BWS by UUID at run time; Keychain Claude/BWS_ACCESS_TOKEN_VPS_BACKUP (broad account); Healthchecks check ovh-backup-check, which pings success whether or not the post lands"
```

I confirmed the facts in vps-backup at its working copy, reading only:

- `ovh-backup-check.sh:39` sources `bws-token.sh`, and `:41` sources `observe-run.sh`.
- `ovh-backup-check.sh:113` is `observe_init "snapshot:ovh-vps" backup production`, the subject.
- `ovh-backup-check.sh:10-11` names the subject `snapshot:ovh-vps` as the successor to
  `hetzner-snapshot.sh`'s signal and says the name is permanent.
- `ovh-backup-check.sh:50` sets `HC_CHECK_NAME="ovh-backup-check"`, and `:13-14` says the ping and
  the observation are both best-effort and outside the result code.
- `observe-run.sh:56-59`: `OBSERVE_SOURCE_SYSTEM="recovery_floor"`,
  `OBSERVE_CREDENTIAL_KEY_ID` defaults to `orchestrator-drift-reporter`, and
  `BWS_OBSERVE_SECRET_ID` defaults to `8998c4ea-453c-4ae1-9b5c-b49500b8dacc`, the row's `bws_uuid`.
- Neither the script nor `com.devon.ovh-backup-check.plist` overrides any `OBSERVE_*` or
  `BWS_OBSERVE_*` default. The plist's `EnvironmentVariables` holds only `PATH` and `HOME`, and its
  `StartCalendarInterval` is Hour 9, Minute 0 with no weekday, which is daily.

- `~/Library/Logs/vps-backup-launchd.log` lines 13650, 13738 and 13828: the orchestrator recorded
  the script's `recovery_floor` / `snapshot:ovh-vps` observation at 09:00 New York on 2026-11-26,
  2026-11-27 and 2026-11-28 (`observation recorded: id=…`), not a WARN.

So the script posts under this credential with this source and subject: no stop point applies.

What the row changes, read in the code:

- `rotation_worker/readers.py` `scheduled_reads` now waits on a `recovery_floor` /
  `snapshot:ovh-vps` observation after the keeper's revision before retire, and
  `checks._check_runtime_fetch_verifiable` accepts the row because it names its read.
- The next rotation package for this credential lists one more destination, through the existing
  `destinations_equal` comparison. The standing-approval carry form admits it:
  `rotation_proposer/standing_approval.py:90` puts `runtime-fetch` in `NO_COPY_KINDS`, so
  `no_new_copy` doesn't count it as a written copy, and `destinations` is in
  `REVISED_PROFILE_FIELDS`, so `proposer_revised` allows the change.
- Registry drift alone writes nothing. `rotation_proposer/cli.py` `_decide` acts only on a due
  credential: then an approved revision whose destinations differ from the registry is revised
  (`_ADVANCE`), and one a rotation record already names is never revised from under it. So the
  row reaches the next due rotation's revision, and the plan it derives doesn't change, because the
  row already has eight `runtime-fetch` readers (`test_adapter_class.py` decomposes this row and
  passes).
- No live unit is affected: the D-48 B pass for this credential finished at unit-verifier
  iteration 372, per the handoff.

That's retire gating and the destination list that carries it, nothing more.

### Item 2: ADR-0059 line 665

`docs/decisions/0059-scheduled-lanes-run-as-pinned-containers-off-the-mac.md` 664-665, before:

> hand-rotated set, as the `alobar-sds-rotation` App's key did (Q4 and Q9, decided): Devon rotates
> each on its App's settings page, and no executor handles either. Each is registered as class

After (664-666):

> hand-rotated set, as the `alobar-sds-rotation` App's key did (Q4 and Q9, decided): the keys rotate
> through the executor's `github-app-private-key` adapter (ADR-0055 Amendment 35), and their rows
> stay `rotated_by_sds = false` until that amendment's exit checks pass. Each is registered as class

I changed that one sentence only. Sources: ADR-0055 Amendment 35's "Stale until the code pull
request" (line 6219-6220) names "ADR-0059's statement that no executor handles either key"; the
adapter merged as `13cc544d` (#826); Open item 13 was answered A for both keys (D-84: "A, A, A, A",
sds-hq `state/decisions.md`); both rows are `rotated_by_sds = false` (`.cred-consumers.toml` 1212
and 1315 before my edit); and Amendment 35's exit checks (6189-6197) come "each before a row's
`rotated_by_sds = true`". I edited no ADR-0055 text. No exit manifest or test pins ADR-0059's text
(grepped `wave-exit-manifest.toml`, `exit-criteria-claims.toml` and `tests/` for the ADR's file name; the green `make check`, which
runs the manifest and claims tests, is the evidence).

### Item 3: the `coolify-change-window-token` comment

`.cred-consumers.toml` 1474-1476 before (in the comment at 1469-1477):

```text
# `lane-secrets-broker`. No fingerprint: no session has read the value. The coolify-api-token
# adapter (ADR-0055 amendment 33) types this class, but the row is not rotated_by_sds until the dev
# Coolify measurement (D-82 item 14) and the canary application (item 13 C) exist, so it falls to
# the manual checklist.
```

After (1482-1486, in the comment at 1477-1487):

```text
# `lane-secrets-broker`. No fingerprint: no session has read the value. The coolify-api-token
# adapter (ADR-0055 amendment 33) types this class, and both of its proofs exist: HQ gate G-107
# measured it on dev Coolify (D-82 item 14, yes), and G-108 created the canary application
# `ei6uef5tawqxw9hteagcdt0t` (item 13 C). The row is still not rotated_by_sds, so it falls to the
# manual checklist: each rotation needs Devon's mint and revoke (D-82 item 12 A), which D-86 left
# for Phase 2.
```

The row's fields (1488-1495) are unchanged. The reason the row stays manual comes from D-82 (12) A
and D-86 ("Everything that needs Devon (P2) … goes to Phase 2"), both in sds-hq
`state/decisions.md`, and matches HQ's `state/progress.md` entry on these hand-overs.

### Item 4: `scripts/sds-cred-registries.sh`

The count is right and the comparison isn't. The script lists four registries
(`SDS_CRED_REGISTRIES`, line 29), but the Mac's hand-kept `~/.config/infra-drift/cred-consumers.list`
names seven: these four plus localops, security-standards and sds-hq. So "the same four as the
Mac's" is stale.

Lines 15-16 before:

```text
# THE LIST NAMES FOUR REGISTRIES, the same four as the Mac's: the `.cred-consumers.toml` of
# infraops-mcp-server, change-manager, factory-runner and orchestrator, each at `main`. infraops'
```

Lines 15-17 after:

```text
# THE LIST NAMES FOUR REGISTRIES: the `.cred-consumers.toml` of infraops-mcp-server,
# change-manager, factory-runner and orchestrator, each at `main`. The Mac's hand-kept list names
# these four and others besides (registries outside the executor's four, D-86 item 3). infraops'
```

I didn't put the Mac's count in the comment, because a person edits that list by hand. I didn't
change `SDS_CRED_REGISTRIES`. No test pins the comment's text (`tests/scripts/test_sds_cred_registries.py`
asserts the clones and the written list, not the header).

## Tests and checks

- Tests that read the registry. The handoff's grep (`.cred-consumers.toml` or
  `observation_subject` in `tests/`) names 40 Python files. I ran all 40 on the edited tree:
  **1262 passed**, none failed or skipped. Most of the 40 build their own fixture registries; the
  ones that load the repository's real file mostly use the `REGISTRY_PATH` constant, so I also
  grepped for that. 30 files load the real file (two of them, `test_lane_token_project_reach.py`
  and `test_retired_lane_token_rows.py`, outside the handoff's grep; `make check` ran them). No
  expected count needed to change, and I edited no test. What the real-file tests assert:
  - **Over every row**, so they read the new row:
    `tests/rotation_worker/test_registry_array_strings.py`
    (`test_no_array_string_in_the_registry_holds_a_comma`) and
    `tests/rotation_worker/test_adapter_class.py` (every `rotated_by_sds = true` row, which
    includes `orchestrator-drift-reporter-bearer`, decomposes for each of its type's variants and
    its envelopes hold).
  - **Over one named row each**, so they don't read the new row: the other 28 files
    (the `tests/rotation_worker/test_*_rows.py` files, `test_github_app_key*.py`,
    `test_anthropic_key.py`, `test_lane_token_*.py`, `tests/rotation_proposer/test_generate.py`,
    `test_standing_approval.py`, `test_reissue_approval.py` and `tests/scripts/test_deploy_lanes.py`). Each asserts its own
    row's fields, read and envelope against its launcher, compose or adapter. The change window's
    and the App keys' rows are among them, and they still pass beside the item 2 and item 3 edits.
  - The read fields' parsing is held by fixtures in `tests/rotation_worker/test_readers.py`
    (`test_a_check_row_and_an_observation_row_each_name_their_read`,
    `test_a_malformed_read_is_refused`), the same parser the new row goes through.
- `make check` (with `TEST_DATABASE_URL`, `ORCHESTRATOR_DATABASE_URL` at the worker database,
  `SECURITY_STANDARDS_DIR` at the fixture and `PGTZ=UTC`): ruff and ruff format clean, pyright 0
  errors, pytest **15413 passed, 1 skipped (15414 collected)**, exit 0.
- `code-standards risk --repo .`: `normal`, so no vendor review is required.
- `/code-review` (low) on `origin/main...HEAD`: no findings. A first run named `main...HEAD`, and
  local `main` was behind `origin/main`, so it reviewed other merged work too; I reran it on the
  right range.
- `make check` started before the report file existed. The PR's CI covers the full tree,
  including the layer manifest for the new report: on PR #845, `Quality` (15m7s), `Rollout
  transcription currency` and `Runner consumer compatibility` all pass.

## Files changed

- `.cred-consumers.toml`: the new consumer row (item 1) and the change-window comment (item 3).
- `docs/decisions/0059-scheduled-lanes-run-as-pinned-containers-off-the-mac.md`: one sentence
  (item 2).
- `scripts/sds-cred-registries.sh`: header comment (item 4).
- `docs/superpowers/reports/registry-followups-report.md`: this report.

## Self-review

- No `rotated_by_sds`, `rotate_requested`, class, keeper or ADR-0055 text changed:
  `git diff origin/main...HEAD` touches only the lines listed in the preceding sections.
- The new row matches its siblings' shape, field for field, and its read names an observation the
  script has posted (the 2026-11-28 14:00 UTC post, per the handoff).
- Open-PR check: no open pull request edits `.cred-consumers.toml`, ADR-0059 or
  `scripts/sds-cred-registries.sh` (checked at the start and again before opening the PR).

## Concerns

1. **The same stale claim appears in two other places I didn't edit**, because the handoff names
   only the script: `docs/operations/deploy.md:848` ("The list names four registries, the Mac
   list's four") and ADR-0059 line 798-799 (the Mac's list "names four registries by absolute
   path"). The ADR line was true when written; the deploy page states it as current.
2. **The container pass reads fewer registries than the Mac.** The script's own comment says a
   shorter list hides every exposure declared in a registry it drops. The VPS pass doesn't read
   localops', security-standards' or sds-hq's registries, so an exposure declared only there is
   seen only by the Mac's list. D-86 item 3 kept registries outside the executor's four out of the
   D-48 B pass, so this is HQ's to weigh, not a defect I fixed. Adding localops or sds-hq would
   need a credential (both are private); security-standards is public.
3. The row's read depends on `observe-run.sh`'s posts, which are best-effort. A failed post leaves
   the retire waiting for a later one. If the subject posts nothing for 15 days (`readers.py`
   `LOOKBACK`), the read is a `ReadError`, and the executor refuses the unit before its claim
   (`readers.py` 387-390): a backup-check outage of that length holds this bearer's rotation. The
   same holds for the row's seven other `recovery_floor` readers.
4. **ADR-0059's paragraph still says the keys join the hand-rotated set** (lines 663-664, "Both
   App keys join ADR-0055's hand-rotated set") and that Devon rotates both "in the same sitting"
   (667-668), beside the corrected sentence. Amendment 35's "Passages it governs" table says under
   Open item 13 A (answered, D-84) the keys leave the hand-rotated set. The handoff scoped the edit
   to one sentence, so I left the rest; it needs its own correction.

## Standards followed

- **Rule 3 (structured JSON logs to stdout, not files):** I added no code and no log line.
- **Rule 4 (never silently swallow an exception):** I touched no code path; the script change is a
  comment.
- **Rule 5 (never log secrets, credentials, auth headers, tokens, or full bodies):** the new row
  names the BWS UUID already in the credential's `bws_uuid`, never a value. I read no secret and
  printed none. Nothing token-shaped is in any file, fixture or commit.
- **BWS standards:** no token in any tracked file; the row references the secret by stable UUID.
- No `get_road` applied (registry data and ADR text), and no infrastructure changed, as the handoff
  states. The handoff's Standards section covers everything this change touches.
