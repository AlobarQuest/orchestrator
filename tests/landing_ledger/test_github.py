"""Reading GitHub: which commits count as landings, and what may be read about each.

Payload shapes are copied from live responses for `AlobarQuest/intent-packages` on 2026-08-07 --
pull request #50 (the gate landed it), #62 (a person landed it) and commit a0563643 (pushed
straight at the branch).
"""

import httpx
import pytest

from landing_ledger.github import (
    ForbiddenMethodError,
    GitHubReader,
    LedgerError,
    factory_claim,
    first_parent_chain,
    inert_landing_permission,
    landing_shas,
    policy_permission,
    read_landing,
    update_metadata,
)
from landing_ledger.rules import REGISTRY

REPO = "AlobarQuest/intent-packages"
GATE = ".github/workflows/dependabot-auto-merge.yml"
MERGED_AT = "2026-08-07T12:42:04Z"
# The gate revision this fixture pins, and the name that revision gives its arming step. Read
# from the registry rather than restated, so a fixture cannot claim a step no revision declares
# -- `test_rules.py` holds the registry's side of that to the bytes.
REVISION = "77ab867d1080d18baea3a2b230655c2729716970"
ARM_STEP = REGISTRY[REVISION].arm_step

TRAILER = """chore(deps-dev): bump ruff from 0.15.22 to 0.16.1 (#50)

---
updated-dependencies:
- dependency-name: ruff
  dependency-version: 0.16.0
  dependency-type: direct:development
  update-type: version-update:semver-minor
...
"""


def _commit(sha: str, parents: list[str]) -> dict[str, object]:
    return {"sha": sha, "parents": [{"sha": parent} for parent in parents]}


def _run(
    run_id: int, path: str, event: str, updated: str, conclusion: str, attempt: int = 1
) -> dict[str, object]:
    return {
        "id": run_id,
        "path": path,
        "event": event,
        "updated_at": updated,
        "conclusion": conclusion,
        "run_attempt": attempt,
    }


# Before every completion in these fixtures. A job's row can be CREATED after its own
# `completed_at` (a skipped job, measured on claude-octopus run 39798192207), so creation is a
# separate fact and the tests that need a late one say so.
CREATED = "2026-08-07T12:00:00Z"


def _job(
    name: str,
    conclusion: str | None,
    completed: str | None,
    attempt: int = 1,
    created: str = CREATED,
    **extra: object,
) -> dict[str, object]:
    return {
        "name": name,
        "conclusion": conclusion,
        "created_at": created,
        "completed_at": completed,
        "run_attempt": attempt,
        **extra,
    }


def reader_for(routes: dict[str, object]) -> GitHubReader:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    return GitHubReader(token="fixture", transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------------------------------------
# A landing is a first-parent commit.
# ---------------------------------------------------------------------------------------------


def test_a_merge_commits_side_branch_did_not_land_on_its_own() -> None:
    """intent-packages carries 12 true merge commits in its last 100, and each drags its whole
    branch into `GET /commits?sha=main`. Those commits did not land; the merge did."""
    listing = [
        _commit("tip", ["merge"]),
        _commit("merge", ["base", "branch2"]),
        _commit("branch2", ["branch1"]),
        _commit("branch1", ["base"]),
        _commit("base", []),
    ]

    chain = [commit["sha"] for commit in first_parent_chain(listing, "tip")]

    assert chain == ["tip", "merge", "base"]
    assert {"branch1", "branch2"}.isdisjoint(chain)


def test_the_walk_starts_at_the_branchs_own_tip_not_the_newest_commit_listed() -> None:
    routes = {
        f"/repos/{REPO}": {"default_branch": "main"},
        f"/repos/{REPO}/branches/main": {"commit": {"sha": "tip"}},
        f"/repos/{REPO}/commits": [
            _commit("branch1", ["base"]),  # listed first, but not the branch tip
            _commit("tip", ["base"]),
            _commit("base", []),
        ],
    }

    assert landing_shas(reader_for(routes), REPO, "main", "2026-08-01T00:00:00+00:00", 1) == [
        "tip",
        "base",
    ]


def test_an_empty_window_is_empty_rather_than_an_error() -> None:
    routes: dict[str, object] = {f"/repos/{REPO}/commits": []}

    assert landing_shas(reader_for(routes), REPO, "main", "2027-01-01T00:00:00+00:00", 1) == []


# ---------------------------------------------------------------------------------------------
# The update metadata comes from the trailer the gate itself reads.
# ---------------------------------------------------------------------------------------------


def test_update_metadata_is_read_from_the_trailer_and_the_branch_name() -> None:
    metadata = update_metadata(TRAILER, "dependabot/uv/ruff-0.16.1")

    assert metadata is not None
    assert metadata.dependency == "ruff"
    assert metadata.update_type == "version-update:semver-minor"
    # The second segment of the BRANCH name, which is where fetch-metadata takes it from -- hence
    # `github_actions` with an underscore where dependabot.yml writes a hyphen.
    assert metadata.ecosystem == "uv"
    actions = update_metadata(TRAILER, "dependabot/github_actions/x-2")
    assert actions is not None
    assert actions.ecosystem == "github_actions"


def test_a_commit_with_no_trailer_yields_no_metadata_rather_than_a_guess() -> None:
    assert update_metadata("chore: bump ruff from 0.15.22 to 0.16.1", "feat/x") is None


def test_a_trailer_stating_no_update_type_keeps_the_two_values_it_does_state() -> None:
    """A REQUIREMENT RANGE IS THIS SHAPE, and it is the ordinary one rather than a half-written
    anything: Dependabot omits `update-type` whenever the bump states no single version delta.

    Until 2026-08-28 this returned None wholesale, discarding an ecosystem the trailer never
    carried in the first place -- the branch does -- and which the gate itself therefore always
    has. That was harmless only while every transcribed rule refused an absent update type at
    Q1. Revision 3457db3c reads the ecosystem and nothing else, so the conflation would have
    reported `python 3.12-slim -> 3.14-slim` as permitted by a rule that excludes `docker`.

    The update type is still never GUESSED. It is the value the gate's condition is written
    against, and deriving it from a title would let the ledger say the rule permitted something
    on a value the rule never saw -- Dependabot's own fields do not agree with each other either
    (intent-packages #50 carries `dependency-version: 0.16.0` in the message whose subject says
    0.16.1). `None` here asserts that the bot declared none, which is a fact, not a fallback.
    """
    ranged = (
        "chore(deps-dev): update setuptools requirement from >=83.0.0 to >=84.0.0\n\n"
        "updated-dependencies:\n- dependency-name: setuptools\n"
    )

    metadata = update_metadata(ranged, "dependabot/uv/setuptools-gte-84.0.0")

    assert metadata is not None
    assert metadata.dependency == "setuptools"
    assert metadata.ecosystem == "uv"
    assert metadata.update_type is None


def test_a_commit_with_no_dependency_name_yields_no_metadata_at_all() -> None:
    """The other side of the distinction the reader now draws. No `dependency-name` means
    nothing here could read the trailer, which `audit_landing` reports as a finding -- as
    against a trailer that states no delta, which several revisions permit deliberately."""
    assert update_metadata("chore: unrelated\n\nupdated-dependencies:\n", "dependabot/uv/x") is None


# infraops-mcp-server#172's first commit as Dependabot wrote it on 2026-11-18: the subject and the
# `updated-dependencies` block, names and versions only (the release-note links are dropped).
_GROUPED_ENTRIES = (
    ('"@anthropic-ai/sdk"', "1.8.0", "direct:production", "semver-minor"),
    ('"@porkbunllc/mcp-server"', "0.65.4", "direct:production", "semver-minor"),
    ("axios", "1.21.1", "direct:production", "semver-patch"),
    ("esbuild", "0.28.2", "direct:development", "semver-patch"),
    ("eslint", "10.15.0", "direct:development", "semver-minor"),
    ("fast-xml-parser", "5.12.1", "direct:production", "semver-minor"),
    ("prettier", "3.10.1", "direct:development", "semver-minor"),
    ("typescript-eslint", "8.72.2", "direct:development", "semver-patch"),
    ("vitest", "5.1.0", "direct:development", "semver-minor"),
)
GROUPED_TITLE = "build(deps): bump the minor-and-patch group across 1 directory with 9 updates"
GROUPED_REF = "dependabot/npm_and_yarn/minor-and-patch-9b7a1cb35f"
GROUPED_MESSAGE = (
    f"{GROUPED_TITLE}\n\n---\nupdated-dependencies:\n"
    + "".join(
        f"- dependency-name: {name}\n  dependency-version: {version}\n"
        f"  dependency-type: {kind}\n  update-type: version-update:{delta}\n"
        "  dependency-group: minor-and-patch\n"
        for name, version, kind, delta in _GROUPED_ENTRIES
    )
    + "...\n\nSigned-off-by: dependabot[bot] <support@github.com>\n"
)


def test_a_grouped_update_counts_its_dependencies_and_keeps_the_first_entrys_values() -> None:
    """The count is what tells a group from one dependency (bump_proposer reads it). The three
    stored values stay the first entry's, because `record.permitted_by` writes them into frozen
    landing facts and a row recorded before the count existed must re-derive unchanged."""
    metadata = update_metadata(GROUPED_MESSAGE, GROUPED_REF)

    assert metadata is not None
    assert metadata.dependency_count == 9
    assert metadata.group == "minor-and-patch"
    assert metadata.grouped
    assert (metadata.dependency, metadata.ecosystem, metadata.update_type) == (
        '"@anthropic-ai/sdk"',
        "npm_and_yarn",
        "version-update:semver-minor",
    )


def test_a_single_dependency_counts_one() -> None:
    """community-atlas#12's shape: one entry, no group, a single delta in the title."""
    single = (
        "chore(deps): bump rapidfuzz from 3.14.5 to 3.14.6\n\n---\nupdated-dependencies:\n"
        "- dependency-name: rapidfuzz\n  dependency-version: 3.14.6\n"
        "  dependency-type: direct:production\n  update-type: version-update:semver-patch\n...\n"
    )

    metadata = update_metadata(single, "dependabot/pip/rapidfuzz-3.14.6")

    assert metadata is not None
    assert metadata.dependency_count == 1
    assert metadata.group is None
    assert not metadata.grouped


# infraops-mcp-server#70 (merged 2026-08-09): a group with ONE entry. Its title carries the group
# suffix, so it states no single delta, and only the `dependency-group` field says it is a group.
ONE_ENTRY_GROUP_TITLE = (
    "build(deps-dev): bump tsx from 4.23.5 to 4.23.9 in the minor-and-patch group"
)
ONE_ENTRY_GROUP_MESSAGE = (
    f"{ONE_ENTRY_GROUP_TITLE}\n\n---\nupdated-dependencies:\n"
    "- dependency-name: tsx\n  dependency-version: 4.23.9\n"
    "  dependency-type: direct:development\n  update-type: version-update:semver-patch\n"
    "  dependency-group: minor-and-patch\n...\n"
)


def test_a_one_entry_group_is_grouped_by_its_group_field() -> None:
    """Kills: reading a group only from the count. One entry counts 1, so the group field is
    the only signal, and without it the title's missing delta reads as a disagreement."""
    metadata = update_metadata(ONE_ENTRY_GROUP_MESSAGE, "dependabot/npm_and_yarn/tsx-4.23.9")

    assert metadata is not None
    assert (metadata.dependency_count, metadata.group) == (1, "minor-and-patch")
    assert metadata.grouped


def test_one_dependency_named_for_two_directories_counts_one() -> None:
    """Kills: counting entries instead of distinct names. A multi-directory update lists the same
    dependency once per directory (the `directory` key `sds_members.holds` reads), and it is
    still one dependency with one delta in its title, so it must not read as a group."""
    two_directories = (
        "chore(deps): bump ruff from 0.17.4 to 0.17.5 in /a, /b\n\n---\nupdated-dependencies:\n"
        "- dependency-name: ruff\n  dependency-version: 0.17.5\n  directory: /a\n"
        "  update-type: version-update:semver-patch\n"
        "- dependency-name: ruff\n  dependency-version: 0.17.5\n  directory: /b\n"
        "  update-type: version-update:semver-patch\n...\n"
    )

    metadata = update_metadata(two_directories, "dependabot/uv/ruff-0.17.5")

    assert metadata is not None
    assert metadata.dependency_count == 1


# ---------------------------------------------------------------------------------------------
# The factory's claim comes from the same place, and for the same reason.
# ---------------------------------------------------------------------------------------------

FACTORY_MESSAGE = """feat: implement SDS unit 0c0002c6-9869-59bc-84c6-654e6fc57d9e (#66)

Factory-runner attempt 1.

SDS-Unit: 0c0002c6-9869-59bc-84c6-654e6fc57d9e
SDS-Package-Rev: 1

Co-authored-by: factory-runner <factory-runner@users.noreply.github.com>
"""


def test_the_claim_is_read_from_the_landing_commits_own_trailers() -> None:
    """Verbatim from intent-packages@b3f1522f, the first landing the factory made. The commit
    message is chosen over the pull-request body, which carries the same values and can be edited
    after the landing -- and a fact that can change is a conflicting row on every later pass."""
    claim = factory_claim(FACTORY_MESSAGE)

    assert claim is not None
    assert claim.work_unit == "0c0002c6-9869-59bc-84c6-654e6fc57d9e"
    assert claim.package_revision == 1


def test_an_ordinary_commit_carries_no_claim() -> None:
    assert factory_claim(TRAILER) is None
    assert factory_claim("feat: implement SDS unit 0c0002c6 by hand") is None


def test_a_trailer_that_is_not_a_unit_id_is_no_claim_rather_than_a_claim_of_nothing() -> None:
    """The unit id is what the audit resolves. A claim carrying something that cannot name a unit
    selects nothing to check, so it must not become a basis that promises a check."""
    assert factory_claim("SDS-Unit: not-a-uuid\nSDS-Package-Rev: 1\n") is None
    assert factory_claim("SDS-Unit: 0c0002c6\n") is None


def test_the_revision_is_optional_where_the_unit_is_not() -> None:
    claim = factory_claim("SDS-Unit: 0c0002c6-9869-59bc-84c6-654e6fc57d9e\n")

    assert claim is not None
    assert claim.package_revision is None


def test_a_landing_commit_without_the_trailer_falls_back_to_the_pull_requests_head() -> None:
    """What the landing commit contains is NOT the orchestrator's to decide. It sends no
    `commit_message` with its squash, so the body is governed by the repository's own
    `squash_merge_commit_message` setting -- a web form, not a literal in a merge call. All eight
    repositories the ledger covers write `COMMIT_MESSAGES` today, and a first draft used that to
    justify having no fall-back. Without one, flipping that setting makes every factory landing
    claimless, hence `unattributed`, hence read by no detector: silent, which is the one failure
    mode this basis exists to avoid.
    """
    routes = gate_routes()
    routes[f"/repos/{REPO}/commits/e931db8d"] = {
        "sha": "e931db8d31debfb08fd8f8410a4778f33c437fc1",
        "commit": {"message": "feat: implement SDS unit (#50)", "committer": {"date": MERGED_AT}},
        "files": [{"filename": "uv.lock"}],
    }
    routes[f"/repos/{REPO}/commits/4437bc98"] = {"commit": {"message": FACTORY_MESSAGE}}

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.claim is not None
    assert landing.claim.work_unit == "0c0002c6-9869-59bc-84c6-654e6fc57d9e"


# ---------------------------------------------------------------------------------------------
# Assembling one landing.
# ---------------------------------------------------------------------------------------------


def gate_routes(**overrides: object) -> dict[str, object]:
    routes: dict[str, object] = {
        f"/repos/{REPO}/commits/e931db8d": {
            "sha": "e931db8d31debfb08fd8f8410a4778f33c437fc1",
            "commit": {"message": TRAILER, "committer": {"date": MERGED_AT}},
            "files": [{"filename": "uv.lock"}, {"filename": "pyproject.toml"}],
        },
        f"/repos/{REPO}/commits/e931db8d31debfb08fd8f8410a4778f33c437fc1/pulls": [
            {
                "number": 50,
                "merge_commit_sha": "e931db8d31debfb08fd8f8410a4778f33c437fc1",
                "merged_at": MERGED_AT,
            }
        ],
        f"/repos/{REPO}/pulls/50": {
            "number": 50,
            "merged_at": MERGED_AT,
            # Populated ONLY here. The list endpoint returns it null for every row.
            "merged_by": {"login": "github-actions[bot]"},
            "head": {"sha": "4437bc98", "ref": "dependabot/uv/ruff-0.16.1"},
        },
        f"/repos/{REPO}/actions/runs": {
            "workflow_runs": [
                _run(31179223805, GATE, "pull_request", "2026-08-07T12:41:11Z", "success"),
                _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
                # Same head, `push` event: the identical workflow on the branch push. Counting it
                # would report every check twice.
                _run(31179220691, "q.yml", "push", "2026-08-07T12:41:49Z", "success"),
                # Concluded AFTER the landing, so it cannot have informed it.
                _run(99, "late.yml", "pull_request", "2026-08-07T13:00:00Z", "failure"),
            ]
        },
        f"/repos/{REPO}/actions/runs/31179223856/jobs": {
            "jobs": [
                _job("Lint, type-check, and test", "success", "2026-08-07T12:42:00Z"),
                _job("still running", None, None),
            ]
        },
        f"/repos/{REPO}/actions/runs/99/jobs": {
            "jobs": [_job("late", "failure", "2026-08-07T12:59:58Z")]
        },
        # Each of the three excluded runs is given a readable jobs list. Without one, a mutation
        # that stopped excluding it would produce no check anyway and the exclusion would be
        # untested -- the blind spot that let three mutants survive the first battery.
        f"/repos/{REPO}/actions/runs/31179220691/jobs": {
            "jobs": [_job("Lint, type-check, and test", "success", "2026-08-07T12:41:48Z")]
        },
        # The gate's OWN run. Its jobs decide whether it counts at all (by when they completed)
        # and, through the arming step, whether it armed this landing (ADR-0037).
        f"/repos/{REPO}/actions/runs/31179223805/jobs": {
            "jobs": [
                {
                    "name": "Dependabot auto-merge",
                    "conclusion": "success",
                    "created_at": CREATED,
                    "completed_at": "2026-08-07T12:41:10Z",
                    "run_attempt": 1,
                    "steps": [
                        {"name": "Set up job", "conclusion": "success", "number": 1},
                        {"name": "Read the update's metadata", "conclusion": "success"},
                        {"name": ARM_STEP, "conclusion": "success"},
                        {"name": "Complete job", "conclusion": "success"},
                    ],
                }
            ]
        },
        # The FULL blob sha. Abbreviating it makes the revision untranscribed, which sends every
        # case here down the unknown-revision fallback rather than through the rule the registry
        # holds -- so the fixture would be exercising the wrong branch of `basis_of`.
        f"/repos/{REPO}/contents/{GATE}": {"sha": REVISION},
    }
    routes.update(overrides)
    return routes


def test_a_gate_landing_is_read_whole() -> None:
    landing = read_landing(reader_for(gate_routes()), REPO, "main", "e931db8d")

    assert landing.commit == "e931db8d31debfb08fd8f8410a4778f33c437fc1"
    assert landing.pull_request == 50
    assert landing.landed_by == "github-actions[bot]"
    assert landing.landed_at.isoformat() == "2026-08-07T12:42:04+00:00"
    assert landing.files == ("pyproject.toml", "uv.lock")
    assert landing.rule is not None
    assert (landing.rule.run, landing.rule.revision) == (31179223805, REVISION)
    assert landing.rule.arm_outcome == "success"
    assert landing.update is not None
    assert landing.update.update_type == "version-update:semver-minor"


def test_only_pull_request_runs_that_concluded_before_the_landing_are_checks() -> None:
    landing = read_landing(reader_for(gate_routes()), REPO, "main", "e931db8d")

    # Job names, never workflow names: branch protection matches jobs, and here the workflow is
    # `q.yml` while the job is `Lint, type-check, and test`.
    assert [check.name for check in landing.checks] == ["Lint, type-check, and test"]
    # Exactly one, though the same job name also concluded on the `push` run at this head:
    # counting both would report every check twice.
    assert [check.run for check in landing.checks] == [31179223856]
    # The gate is recorded as the rule, never counted among the things that gated it.
    assert all(check.name != "Dependabot auto-merge" for check in landing.checks)
    # And the run that concluded after the landing is not there either.
    assert all(check.name != "late" for check in landing.checks)


def _gate_job(steps: list[dict[str, object]]) -> dict[str, object]:
    return {
        "jobs": [
            _job("Dependabot auto-merge", "success", "2026-08-07T12:41:10Z", steps=steps),
        ]
    }


def test_a_gate_that_DECLINED_reports_a_skipped_arming_step_rather_than_none() -> None:
    """The gate's `if:` excluding this update. Its run still concludes `success` -- the decline
    lives one level down, in the step -- which is exactly why the run's own conclusion cannot
    answer the question ADR-0037 asks."""
    routes = gate_routes(
        **{
            f"/repos/{REPO}/actions/runs/31179223805/jobs": _gate_job(
                [
                    {"name": "Read the update's metadata", "conclusion": "success"},
                    {"name": ARM_STEP, "conclusion": "skipped"},
                ]
            )
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert landing.rule.outcome == "success"
    assert landing.rule.arm_outcome == "skipped"


def test_a_run_with_no_step_of_that_name_answers_None_rather_than_a_conclusion() -> None:
    """Absent is not `skipped`, and the difference is a transcription that has drifted from the
    bytes versus a cascade declining. Both refuse the rule basis; only one is a defect."""
    routes = gate_routes(
        **{
            f"/repos/{REPO}/actions/runs/31179223805/jobs": _gate_job(
                [{"name": "Read the update's metadata", "conclusion": "success"}]
            )
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert landing.rule.arm_outcome is None


def test_a_step_that_never_concluded_is_unknown_rather_than_absent() -> None:
    """`None` is reserved for "no step of this name ran here", so a step that IS there and has no
    conclusion must not borrow it -- it mirrors the run's own `or "unknown"` instead."""
    routes = gate_routes(
        **{
            f"/repos/{REPO}/actions/runs/31179223805/jobs": _gate_job(
                [{"name": ARM_STEP, "conclusion": None}]
            )
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert landing.rule.arm_outcome == "unknown"


def test_an_untranscribed_revision_yields_no_arm_outcome_although_the_step_is_there() -> None:
    """With no registry entry there is no step name to look for, so nothing can be recognised.

    The gate's jobs ARE read now -- whether the gate run counts at all is decided by when its job
    completed, which only the jobs say -- so this no longer pins "no request". It pins the answer
    `arm_question_answered` depends on, and discriminates: the fixture's jobs carry the arming
    step with `success`, so a reader that looked it up by any name would report it.
    """
    routes = gate_routes(**{f"/repos/{REPO}/contents/{GATE}": {"sha": "0" * 40}})
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert landing.rule.revision == "0" * 40
    assert landing.rule.arm_outcome is None


def test_an_unreadable_gate_job_list_fails_the_landing_loudly() -> None:
    """The gate's jobs decide whether it counts and what it armed, so an unreadable answer is a
    failed read -- never a landing recorded as unarmed, or as ungated, on the strength of it."""
    gate_jobs = f"/repos/{REPO}/actions/runs/31179223805/jobs"
    routes = gate_routes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == gate_jobs:
            return httpx.Response(500, json=None)
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    reader = GitHubReader(token="fixture", transport=httpx.MockTransport(handler))

    with pytest.raises(LedgerError):
        read_landing(reader, REPO, "main", "e931db8d")


def test_a_gate_run_that_did_not_conclude_cleanly_reports_no_arm_outcome() -> None:
    """The rule basis requires the gate RUN to have concluded `success` before it looks at the
    step, so a run that did not is refused whatever its steps report. Discriminated: the jobs
    carry the arming step with `success`, so reading it here would report it."""
    routes = gate_routes(
        **{
            f"/repos/{REPO}/actions/runs": {
                "workflow_runs": [
                    _run(31179223805, GATE, "pull_request", "2026-08-07T12:41:11Z", "skipped"),
                    _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
                ]
            }
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert landing.rule.outcome == "skipped"
    assert landing.rule.arm_outcome is None


# ---------------------------------------------------------------------------------------------
# Which attempt informed the landing: the JOB's completion, never the run's `updated_at`.
#
# GitHub moves a completed run's `updated_at` after the fact with no re-run (change-manager #141:
# the job completed 14:29:29Z on attempt 1, the pull request merged 14:29:37Z, and the run's
# `updated_at` later read 14:41:30Z). Keyed on `updated_at`, the same landing derived different
# facts depending on when it was read.
# ---------------------------------------------------------------------------------------------

Q_JOBS = f"/repos/{REPO}/actions/runs/31179223856/jobs"
GATE_JOBS = f"/repos/{REPO}/actions/runs/31179223805/jobs"
LATE = "2026-08-07T12:55:00Z"


def _runs(*runs: dict[str, object]) -> dict[str, object]:
    return {f"/repos/{REPO}/actions/runs": {"workflow_runs": list(runs)}}


def test_a_run_updated_after_the_landing_still_counts_a_job_that_completed_before_it() -> None:
    """The change-manager #141 case: one attempt, job done before the merge, run bumped after."""
    routes = gate_routes(
        **_runs(
            _run(31179223805, GATE, "pull_request", "2026-08-07T12:41:11Z", "success"),
            _run(31179223856, "q.yml", "pull_request", LATE, "success"),
        )
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert [(c.name, c.conclusion, c.run) for c in landing.checks] == [
        ("Lint, type-check, and test", "success", 31179223856)
    ]


def test_a_job_that_completed_after_the_landing_is_excluded_whatever_the_run_says() -> None:
    """The converse, and the reason the job's own time is the key: here the RUN reads as done
    before the landing while its job finished after it."""
    routes = gate_routes(
        **{
            Q_JOBS: {"jobs": [_job("Lint, type-check, and test", "success", LATE)]},
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.checks == ()


def test_a_job_with_no_conclusion_is_excluded_even_with_a_completion_time() -> None:
    routes = gate_routes(
        **{Q_JOBS: {"jobs": [_job("Lint, type-check, and test", None, "2026-08-07T12:40:00Z")]}}
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.checks == ()


def test_a_re_run_after_the_landing_does_not_replace_the_attempt_that_informed_it() -> None:
    """Attempt 1 failed before the merge; attempt 2 passed after it. The landing was informed by
    the failure, and a reader of only the latest attempt would record a success it never saw."""
    routes = gate_routes(
        **_runs(
            _run(31179223805, GATE, "pull_request", "2026-08-07T12:41:11Z", "success"),
            _run(31179223856, "q.yml", "pull_request", LATE, "success", attempt=2),
        ),
        **{
            Q_JOBS: {
                "jobs": [
                    _job("Lint, type-check, and test", "failure", "2026-08-07T12:30:00Z", 1),
                    _job("Lint, type-check, and test", "success", LATE, 2),
                ]
            }
        },
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert [(c.name, c.conclusion) for c in landing.checks] == [
        ("Lint, type-check, and test", "failure")
    ]


def test_of_two_attempts_both_done_before_the_landing_the_later_one_is_kept() -> None:
    routes = gate_routes(
        **{
            Q_JOBS: {
                "jobs": [
                    _job("Lint, type-check, and test", "success", "2026-08-07T12:41:00Z", 2),
                    _job("Lint, type-check, and test", "failure", "2026-08-07T12:30:00Z", 1),
                ]
            }
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert [(c.name, c.conclusion) for c in landing.checks] == [
        ("Lint, type-check, and test", "success")
    ]


def test_every_jobs_read_asks_for_all_attempts() -> None:
    """The default returns only the latest attempt, so a re-run after landing would replace the
    attempt that informed it. MockTransport routes by path, so the parameter is asserted here."""
    filters: dict[str, str | None] = {}
    routes = gate_routes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/jobs"):
            filters[request.url.path] = request.url.params.get("filter")
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    reader = GitHubReader(token="fixture", transport=httpx.MockTransport(handler))
    read_landing(reader, REPO, "main", "e931db8d")

    assert filters[Q_JOBS] == "all"
    assert filters[GATE_JOBS] == "all"


def test_a_gate_run_updated_after_the_landing_counts_when_its_job_completed_before() -> None:
    routes = gate_routes(
        **_runs(
            _run(31179223805, GATE, "pull_request", LATE, "success"),
            _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
        )
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert (landing.rule.run, landing.rule.outcome, landing.rule.arm_outcome) == (
        31179223805,
        "success",
        "success",
    )


def test_a_gate_whose_only_attempt_completed_after_the_landing_does_not_count() -> None:
    """Whatever the run's own `updated_at` says -- here it reads as before the landing."""
    routes = gate_routes(
        **{
            GATE_JOBS: {
                "jobs": [
                    _job(
                        "Dependabot auto-merge",
                        "success",
                        LATE,
                        steps=[{"name": ARM_STEP, "conclusion": "success"}],
                    )
                ]
            }
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is None


def test_a_gate_re_run_after_the_landing_does_not_replace_the_attempt_that_armed_it() -> None:
    """Attempt 1 armed before the merge; attempt 2 ran after it and declined. The run object
    carries attempt 2's conclusion, so attempt 1's is read from its own attempt record, and the
    arm outcome from attempt 1's steps."""
    routes = gate_routes(
        **_runs(
            _run(31179223805, GATE, "pull_request", LATE, "failure", attempt=2),
            _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
        ),
        **{
            GATE_JOBS: {
                "jobs": [
                    _job(
                        "Dependabot auto-merge",
                        "failure",
                        LATE,
                        2,
                        steps=[{"name": ARM_STEP, "conclusion": "skipped"}],
                    ),
                    _job(
                        "Dependabot auto-merge",
                        "success",
                        "2026-08-07T12:41:10Z",
                        1,
                        steps=[{"name": ARM_STEP, "conclusion": "success"}],
                    ),
                ]
            },
            f"/repos/{REPO}/actions/runs/31179223805/attempts/1": {
                "id": 31179223805,
                "run_attempt": 1,
                "conclusion": "success",
            },
        },
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert (landing.rule.run, landing.rule.outcome, landing.rule.arm_outcome) == (
        31179223805,
        "success",
        "success",
    )


def test_a_job_completing_exactly_at_the_landing_counts() -> None:
    routes = gate_routes(
        **{Q_JOBS: {"jobs": [_job("Lint, type-check, and test", "success", MERGED_AT)]}}
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert [c.name for c in landing.checks] == ["Lint, type-check, and test"]


def test_a_skipped_job_whose_row_was_created_after_the_landing_is_excluded() -> None:
    """claude-octopus run 39798192207: `notify` skipped, `completed_at` 14:43:52Z, `created_at`
    14:50:00Z. A read between the two would not see the job and a later one would, so a job whose
    row did not exist at the landing cannot count, whatever its `completed_at` says."""
    routes = gate_routes(
        **{
            Q_JOBS: {
                "jobs": [
                    _job("Lint, type-check, and test", "success", "2026-08-07T12:42:00Z"),
                    _job("notify", "skipped", "2026-08-07T12:41:00Z", created=LATE),
                ]
            }
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert [c.name for c in landing.checks] == ["Lint, type-check, and test"]


def test_a_gate_job_created_after_the_landing_does_not_qualify_its_attempt() -> None:
    routes = gate_routes(
        **{
            GATE_JOBS: {
                "jobs": [
                    _job(
                        "Dependabot auto-merge",
                        "success",
                        "2026-08-07T12:41:10Z",
                        created=LATE,
                        steps=[{"name": ARM_STEP, "conclusion": "success"}],
                    )
                ]
            }
        }
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is None


def test_every_page_of_a_jobs_read_is_read() -> None:
    """A full page means there may be more: the read continues rather than truncating at 100."""
    page_one = [_job(f"job {n:03}", "success", "2026-08-07T12:40:00Z") for n in range(100)]
    page_two = [_job("job 100", "success", "2026-08-07T12:40:00Z")]
    routes = gate_routes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == Q_JOBS:
            page = request.url.params.get("page", "1")
            return httpx.Response(200, json={"jobs": page_one if page == "1" else page_two})
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    reader = GitHubReader(token="fixture", transport=httpx.MockTransport(handler))
    landing = read_landing(reader, REPO, "main", "e931db8d")

    assert len(landing.checks) == 101
    assert "job 100" in {c.name for c in landing.checks}


def test_a_job_list_longer_than_the_page_ceiling_fails_the_read_rather_than_truncating() -> None:
    full = [_job(f"job {n:03}", "success", "2026-08-07T12:40:00Z") for n in range(100)]
    routes = gate_routes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == Q_JOBS:
            return httpx.Response(200, json={"jobs": full})
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    reader = GitHubReader(token="fixture", transport=httpx.MockTransport(handler))

    with pytest.raises(LedgerError):
        read_landing(reader, REPO, "main", "e931db8d")


def _gate_run_jobs(completed: str) -> dict[str, object]:
    return {
        "jobs": [
            _job(
                "Dependabot auto-merge",
                "success",
                completed,
                steps=[{"name": ARM_STEP, "conclusion": "success"}],
            )
        ]
    }


@pytest.mark.parametrize(
    ("newer_completed", "older_completed", "expected"),
    [
        ("2026-08-07T12:41:10Z", LATE, 31179223899),
        (LATE, "2026-08-07T12:41:10Z", 31179223805),
        ("2026-08-07T12:41:30Z", "2026-08-07T12:41:10Z", 31179223899),
    ],
)
def test_of_two_gate_runs_at_one_head_the_newest_qualifying_one_counts(
    newer_completed: str, older_completed: str, expected: int
) -> None:
    """Runs list newest first. A gate run that does not qualify must never displace one that
    does, and of two that qualify the newer -- the higher run id, whatever the listing order --
    is the latest gate verdict the landing could have been informed by."""
    routes = gate_routes(
        **_runs(
            _run(31179223899, GATE, "pull_request", LATE, "success"),
            _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
            _run(31179223805, GATE, "pull_request", LATE, "success"),
        ),
        **{
            f"/repos/{REPO}/actions/runs/31179223899/jobs": _gate_run_jobs(newer_completed),
            GATE_JOBS: _gate_run_jobs(older_completed),
        },
    )
    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is not None
    assert landing.rule.run == expected


def test_a_qualifying_gate_run_not_yet_concluded_fails_the_read_rather_than_recording_unknown() -> (
    None
):
    """The run's conclusion is set seconds after its last job completes. Recorded inside that gap
    it would be `unknown` forever while a later read says `success`, so it is a failed read --
    a skipped landing the next pass retries -- never a fact."""
    routes = gate_routes(
        **_runs(
            {
                **_run(31179223805, GATE, "pull_request", "2026-08-07T12:41:11Z", "x"),
                "conclusion": None,
            },
            _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
        )
    )

    with pytest.raises(LedgerError):
        read_landing(reader_for(routes), REPO, "main", "e931db8d")


def _rerun_gate_routes(attempt_record: object) -> dict[str, object]:
    return gate_routes(
        **_runs(
            _run(31179223805, GATE, "pull_request", LATE, "failure", attempt=2),
            _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success"),
        ),
        **{
            GATE_JOBS: {
                "jobs": [
                    _job("Dependabot auto-merge", "failure", LATE, 2),
                    _job(
                        "Dependabot auto-merge",
                        "success",
                        "2026-08-07T12:41:10Z",
                        1,
                        steps=[{"name": ARM_STEP, "conclusion": "success"}],
                    ),
                ]
            },
            f"/repos/{REPO}/actions/runs/31179223805/attempts/1": attempt_record,
        },
    )


def test_an_unreadable_earlier_attempt_404_fails_the_read_rather_than_recording_unknown() -> None:
    """An attempt the jobs list just named cannot honestly be absent; a 404 is a failed read."""
    routes = _rerun_gate_routes({})
    del routes[f"/repos/{REPO}/actions/runs/31179223805/attempts/1"]

    with pytest.raises(LedgerError):
        read_landing(reader_for(routes), REPO, "main", "e931db8d")


def test_an_unreadable_earlier_attempt_5xx_fails_the_read() -> None:
    routes = _rerun_gate_routes({})
    attempt = f"/repos/{REPO}/actions/runs/31179223805/attempts/1"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == attempt:
            return httpx.Response(502, json=None)
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    reader = GitHubReader(
        token="fixture", transport=httpx.MockTransport(handler), sleep=lambda _: None
    )

    with pytest.raises(LedgerError):
        read_landing(reader, REPO, "main", "e931db8d")


def test_an_earlier_attempt_with_no_conclusion_fails_the_read() -> None:
    routes = _rerun_gate_routes({"id": 31179223805, "run_attempt": 1, "conclusion": None})

    with pytest.raises(LedgerError):
        read_landing(reader_for(routes), REPO, "main", "e931db8d")


def test_the_record_takes_the_full_sha_from_github_not_the_argument() -> None:
    """An abbreviated argument would otherwise become the landing's identity, and two spellings
    of one landing are two rows that never dedup."""
    landing = read_landing(reader_for(gate_routes()), REPO, "main", "e931db8d")

    assert landing.commit != "e931db8d"


def test_a_landing_with_no_gate_run_carries_no_rule() -> None:
    """Every merge before 2026-08-07 is this shape."""
    routes = gate_routes(
        **{
            f"/repos/{REPO}/actions/runs": {
                "workflow_runs": [
                    _run(31179223856, "q.yml", "pull_request", "2026-08-07T12:42:02Z", "success")
                ]
            },
            f"/repos/{REPO}/pulls/50": {
                "number": 50,
                "merged_at": MERGED_AT,
                "merged_by": {"login": "AlobarQuest"},
                "head": {"sha": "4437bc98", "ref": "dependabot/uv/ruff-0.16.1"},
            },
        }
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.rule is None
    assert landing.landed_by == "AlobarQuest"


def test_a_direct_push_has_no_pull_request_no_checks_and_no_rule() -> None:
    sha = "a0563643d1f92d9c9ce5f5806aaa11c53dca1437"
    routes = {
        f"/repos/{REPO}/commits/{sha}": {
            "sha": sha,
            "commit": {
                "message": "ci: auto-merge GitHub Actions majors, not just patch and minor",
                "committer": {"date": "2026-08-07T16:25:36Z"},
            },
            "files": [{"filename": GATE}],
        },
        # No pull request lists this commit as its own landing commit.
        f"/repos/{REPO}/commits/{sha}/pulls": [],
    }

    landing = read_landing(reader_for(routes), REPO, "main", sha)

    assert landing.pull_request is None
    assert landing.checks == ()
    assert landing.rule is None
    assert landing.landed_by is None


def test_an_open_pull_request_touching_the_commit_does_not_make_it_a_landing() -> None:
    """`commits/{sha}/pulls` answers "which pull requests touch this commit", which is a wider
    question than "which pull request landed it"."""
    sha = "a0563643d1f92d9c9ce5f5806aaa11c53dca1437"
    routes = {
        f"/repos/{REPO}/commits/{sha}": {
            "sha": sha,
            "commit": {"message": "ci: a change", "committer": {"date": "2026-08-07T16:25:36Z"}},
            "files": [],
        },
        f"/repos/{REPO}/commits/{sha}/pulls": [
            {"number": 71, "merge_commit_sha": "somethingelse", "merged_at": None},
            {"number": 72, "merge_commit_sha": sha, "merged_at": None},
        ],
    }

    assert read_landing(reader_for(routes), REPO, "main", sha).pull_request is None


# ---------------------------------------------------------------------------------------------
# A requirement range keeps the metadata its OWN message states (2026-08-29).
# ---------------------------------------------------------------------------------------------

# From `AlobarQuest/orchestrator` #174, landed 2026-08-28. The TRAILER is verbatim -- it is the
# part that is read -- and one prose line of the body is abridged to fit. It states a
# `dependency-name` and NO `update-type`, which is the ordinary shape of a requirement range.
RANGE_LANDING_MESSAGE = (
    "chore(deps-dev): update setuptools requirement from >=83.0.0 to >=84.0.0 (#174)\n"
    "\n"
    "Updates the requirements on setuptools to permit the latest version.\n"
    "\n"
    "---\n"
    "updated-dependencies:\n"
    "- dependency-name: setuptools\n"
    "  dependency-version: 84.0.0\n"
    "  dependency-type: direct:development\n"
    "...\n"
    "\n"
    "Signed-off-by: dependabot[bot] <support@github.com>\n"
)

# That pull request's own head, verbatim and entire: 60 bytes, no trailers of any kind. It is a
# branch-update merge commit -- created by this estate's OWN freshness lane calling `update-branch`
# -- so the defect was the interaction of two mechanisms, neither wrong alone.
RANGE_HEAD_MESSAGE = "Merge branch 'main' into dependabot/uv/setuptools-gte-84.0.0"

# The contrast case: `AlobarQuest/orchestrator` #190, whose trailer states an update type.
BUMP_LANDING_MESSAGE = """chore(deps): bump sqlalchemy from 2.0.51 to 2.0.52 (#190)

---
updated-dependencies:
- dependency-name: sqlalchemy
  dependency-version: 2.0.52
  dependency-type: direct:production
  update-type: version-update:semver-patch
...
"""


def range_routes(landing_message: str, head_message: str, head_ref: str) -> dict[str, object]:
    """One landing whose pull-request head carries a different message from the landing commit."""
    routes = gate_routes()
    routes[f"/repos/{REPO}/commits/e931db8d"] = {
        "sha": "e931db8d31debfb08fd8f8410a4778f33c437fc1",
        "commit": {"message": landing_message, "committer": {"date": MERGED_AT}},
        "files": [{"filename": "pyproject.toml"}],
    }
    routes[f"/repos/{REPO}/pulls/50"] = {
        "number": 50,
        "merged_at": MERGED_AT,
        "merged_by": {"login": "github-actions[bot]"},
        "head": {"sha": "4437bc98", "ref": head_ref},
    }
    routes[f"/repos/{REPO}/commits/4437bc98"] = {"commit": {"message": head_message}}
    return routes


def test_a_requirement_range_records_the_metadata_its_own_message_states() -> None:
    """PROOF, THROUGH `read_landing` RATHER THAN THE PARSER. `update_metadata` has answered this
    correctly since 2026-08-28; what was wrong was which message `read_landing` handed it.

    The fall-back used to be keyed on an absent `update-type`, which is spelled "no version delta
    stated" and was being read as "the trailer block is not here". Those coincide for a
    `bump X from A to B` and diverge for exactly this shape -- so the reader discarded a message
    carrying `dependency-name` in favour of a 60-byte merge commit carrying nothing, and all three
    update keys went missing. Which is the class ADR-0034 exists to land.
    """
    routes = range_routes(
        RANGE_LANDING_MESSAGE, RANGE_HEAD_MESSAGE, "dependabot/uv/setuptools-gte-84.0.0"
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.update is not None
    assert landing.update.dependency == "setuptools"
    assert landing.update.ecosystem == "uv"
    # Present and None: the bot declared no delta, which is a fact rather than a failure to read.
    assert landing.update.update_type is None


def test_a_bump_landing_is_unchanged_by_the_range_fix() -> None:
    """THE CONTRAST CASE. `bump X from A to B` states an update type, records all three keys today
    and must still -- a fix that widened the fall-back rather than re-keying it could have taken
    the head's message here too."""
    routes = range_routes(
        BUMP_LANDING_MESSAGE, RANGE_HEAD_MESSAGE, "dependabot/uv/sqlalchemy-2.0.52"
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.update is not None
    assert landing.update.dependency == "sqlalchemy"
    assert landing.update.ecosystem == "uv"
    assert landing.update.update_type == "version-update:semver-patch"


def test_a_landing_commit_with_no_trailer_at_all_still_falls_back_to_the_head() -> None:
    """The fall-back is re-keyed, not removed. A squash in a repository whose
    `squash_merge_commit_message` writes a different body carries no trailer block, and the
    authority is then the pull request's own head -- which is what `fetch-metadata` read."""
    routes = range_routes(
        "chore(deps): a body this repository composed itself (#50)",
        RANGE_LANDING_MESSAGE,
        "dependabot/uv/setuptools-gte-84.0.0",
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.update is not None
    assert landing.update.dependency == "setuptools"


def _opened_by(routes: dict[str, object], login: str) -> None:
    pull = routes[f"/repos/{REPO}/pulls/50"]
    assert isinstance(pull, dict)
    pull["user"] = {"login": login}


def _gate_commits(message: str, *, author: str = "dependabot[bot]") -> list[dict[str, object]]:
    return [
        {
            "author": {"login": author},
            "commit": {"message": message, "verification": {"verified": True}},
        },
        {"author": {"login": "sds-app[bot]"}, "commit": {"message": RANGE_HEAD_MESSAGE}},
    ]


def test_a_branch_updated_landing_reads_the_gates_first_commit_when_both_messages_are_silent() -> (
    None
):
    """A landing with a composed body and a branch-update merge head names nothing, yet the gate
    read the trailer from `commits[0]`. The landing records what the gate read."""
    routes = range_routes(
        "chore(deps): a body this repository composed itself (#50)",
        RANGE_HEAD_MESSAGE,
        "dependabot/uv/setuptools-gte-84.0.0",
    )
    _opened_by(routes, "dependabot[bot]")
    routes[f"/repos/{REPO}/pulls/50/commits"] = _gate_commits(RANGE_LANDING_MESSAGE)

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.update is not None
    assert landing.update.dependency == "setuptools"


def test_a_pull_request_the_update_bot_did_not_open_never_reads_the_gates_commit() -> None:
    """Only Dependabot's pull requests have a gate commit to read; anyone else's landing keeps
    `update=None` and costs no request."""
    routes = range_routes(
        "chore(deps): a body this repository composed itself (#50)",
        RANGE_HEAD_MESSAGE,
        "feature/x",
    )
    _opened_by(routes, "AlobarQuest")
    routes[f"/repos/{REPO}/pulls/50/commits"] = _gate_commits(RANGE_LANDING_MESSAGE)
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path not in routes:
            return httpx.Response(404, json=None)
        return httpx.Response(200, json=routes[request.url.path])

    reader = GitHubReader(token="fixture", transport=httpx.MockTransport(handler))
    landing = read_landing(reader, REPO, "main", "e931db8d")

    assert landing.update is None
    assert f"/repos/{REPO}/pulls/50/commits" not in asked


@pytest.mark.parametrize("verified", [False, True], ids=["unverified", "not-the-bot"])
def test_a_gate_commit_the_gate_would_refuse_records_no_update(verified: bool) -> None:
    """The landing records what the gate read, and the gate reads nothing from a first commit
    that is unverified or not the update bot's."""
    routes = range_routes(
        "chore(deps): a body this repository composed itself (#50)",
        RANGE_HEAD_MESSAGE,
        "dependabot/uv/setuptools-gte-84.0.0",
    )
    _opened_by(routes, "dependabot[bot]")
    commits = _gate_commits(
        RANGE_LANDING_MESSAGE, author="dependabot[bot]" if not verified else "x"
    )
    first = commits[0]["commit"]
    assert isinstance(first, dict)
    first["verification"] = {"verified": verified}
    routes[f"/repos/{REPO}/pulls/50/commits"] = commits

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.update is None


def test_the_update_arm_reaches_for_the_head_even_when_the_other_three_are_answered() -> None:
    """Each of the four arms asks its OWN question, and this is the case that proves it.

    The condition guarding the fetch is a disjunction, so an arm dropped from it is invisible
    whenever some other arm happens to be unanswered -- which every other fixture here is, because
    a Dependabot landing carries no SDS trailers. This one carries all three, so only dropping
    `update is None` from the disjunction changes the answer.

    **THE FIXTURE ANSWERS EVERY OTHER ARM, AND THAT IS THE WHOLE OF WHAT MAKES THIS A CONTROL --
    so it grew a trailer when ADR-0038 added a fourth arm.** Until then it carried two, which was
    all there was to satisfy; a fourth arm its fixture left unanswered would force the fetch on
    its own, and the mutant this test exists to kill would have stopped changing anything while
    the test stayed green. The general rule, which cost nothing to state and would have cost a
    control to discover: ADDING A TERM TO A DISJUNCTION DISARMS EVERY CONTROL THAT DISCRIMINATES
    ON IT, unless that control's fixture is extended in the same change.

    The shape is deliberately one no writer produces -- a work unit, a change record and an
    inert-landing permission on one landing. What is pinned here is a property of the disjunction
    rather than of any landing, and a realistic fixture cannot pin it.
    """
    landing_message = (
        "chore(deps-dev): update setuptools requirement (#50)\n\n"
        "SDS-Unit: 0c0002c6-9869-59bc-84c6-654e6fc57d9e\n"
        "SDS-Package-Rev: 1\n"
        "SDS-Change-Record: 61\n"
        "SDS-Policy-Version: 3\n"
        "SDS-Inert-Landing-Policy: 6\n"
    )
    routes = range_routes(
        landing_message, RANGE_LANDING_MESSAGE, "dependabot/uv/setuptools-gte-84.0.0"
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.claim is not None
    assert landing.policy is not None
    assert landing.inert_policy is not None
    assert landing.update is not None
    assert landing.update.dependency == "setuptools"


def test_the_inert_arm_reaches_for_the_head_even_when_the_other_three_are_answered() -> None:
    """The mirror of the test above, for the arm ADR-0038 added.

    A landing commit answering claim, policy and update but NOT the inert trailer: only dropping
    `inert_policy is None` from the disjunction leaves the head unfetched here, and the basis
    silently absent.
    """
    landing_message = (
        "chore(deps): bump sqlalchemy from 2.0.51 to 2.0.52 (#190)\n\n"
        "SDS-Unit: 0c0002c6-9869-59bc-84c6-654e6fc57d9e\n"
        "SDS-Package-Rev: 1\n"
        "SDS-Change-Record: 61\n"
        "SDS-Policy-Version: 3\n"
        "---\n"
        "updated-dependencies:\n"
        "- dependency-name: sqlalchemy\n"
        "  update-type: version-update:semver-patch\n"
        "...\n"
    )
    routes = range_routes(
        landing_message, "SDS-Inert-Landing-Policy: 6\n", "dependabot/uv/sqlalchemy-2.0.52"
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.claim is not None
    assert landing.policy is not None
    assert landing.update is not None
    assert landing.inert_policy is not None
    assert landing.inert_policy.policy_version == 6


def test_the_inert_trailer_reaches_the_landing_the_reader_assembles() -> None:
    """PROOF THROUGH `read_landing`, not through the parser alone.

    A trailer this program parses and then does not carry onto the `Landing` is a landing recorded
    as `unattributed` -- a class no detector reads -- and every parser test above would still
    pass. So the assembly is asserted rather than assumed.
    """
    routes = range_routes(
        "build(deps): bump actions/checkout from 4 to 5 (#28)\n\nSDS-Inert-Landing-Policy: 6\n",
        RANGE_HEAD_MESSAGE,
        "dependabot/github_actions/actions/checkout-5",
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.inert_policy is not None
    assert landing.inert_policy.policy_version == 6


def test_the_inert_trailer_is_taken_from_the_head_when_the_landing_commit_is_silent() -> None:
    """The fall-back, which exists for the reason its two siblings' do: the squash body is a
    REPOSITORY SETTING rather than something the merge call decides, so a repository reconfigured
    to compose its own body drops the trailer -- and the failure is silent."""
    routes = range_routes(
        "chore(deps): a body this repository composed itself (#28)",
        "build(deps): bump actions/checkout from 4 to 5\n\nSDS-Inert-Landing-Policy: 6\n",
        "dependabot/github_actions/actions/checkout-5",
    )

    landing = read_landing(reader_for(routes), REPO, "main", "e931db8d")

    assert landing.inert_policy is not None
    assert landing.inert_policy.policy_version == 6


def test_a_landing_neither_message_describes_records_no_metadata() -> None:
    """Fail-closed in the direction that matters: nothing is invented from a title."""
    routes = range_routes(
        "chore: an unrelated change (#50)", RANGE_HEAD_MESSAGE, "dependabot/uv/setuptools-gte-1"
    )

    assert read_landing(reader_for(routes), REPO, "main", "e931db8d").update is None


# ---------------------------------------------------------------------------------------------
# The reader reads.
# ---------------------------------------------------------------------------------------------


def test_the_reader_refuses_anything_that_is_not_a_path() -> None:
    with pytest.raises(ForbiddenMethodError):
        reader_for({}).get("https://elsewhere.invalid/repos")


def test_a_github_failure_is_a_named_error_carrying_no_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "boom"})

    reader = GitHubReader(token="fixture", transport=httpx.MockTransport(handler))

    with pytest.raises(LedgerError) as raised:
        read_landing(reader, REPO, "main", "e931db8d")
    assert "boom" not in str(raised.value)


# ---------------------------------------------------------------------------
# ADR-0019 increment 5b: the change-record trailers.
# ---------------------------------------------------------------------------


def test_the_change_record_trailers_are_read_from_a_landing_commit() -> None:
    permission = policy_permission(
        "build(deps): bump alembic from 1.18.5 to 1.19.0 (#50)\n"
        "\n"
        "SDS-Change-Record: 52\n"
        "SDS-Policy-Version: 2\n"
    )

    assert permission is not None
    assert permission.change_record == 52
    assert permission.policy_version == 2


def test_the_spellings_match_the_only_writer_of_them() -> None:
    """A LITERAL on each side rather than a shared constant, because this program imports nothing
    from the orchestrator -- its isolation test says so. Naming the literal in both places is what
    turns a rename into a red test instead of a landing silently recorded with no basis.

    The writer is `orchestrator/services/landing/estate_pr_merge.py`, and its own test asserts the
    same two strings appear in the body it composes.
    """
    body = "SDS-Change-Record: 7\nSDS-Policy-Version: 3\n"
    permission = policy_permission(body)

    assert permission is not None and (permission.change_record, permission.policy_version) == (
        7,
        3,
    )


def test_half_a_claim_is_no_claim() -> None:
    """A record with no version names something that cannot be re-evaluated; a version with no
    record selects nothing to check."""
    assert policy_permission("SDS-Change-Record: 52\n") is None
    assert policy_permission("SDS-Policy-Version: 2\n") is None
    assert policy_permission("nothing here\n") is None


def test_a_non_numeric_trailer_is_no_claim() -> None:
    assert policy_permission("SDS-Change-Record: fifty-two\nSDS-Policy-Version: 2\n") is None


# ---------------------------------------------------------------------------
# ADR-0038: the inert-landing trailer.
# ---------------------------------------------------------------------------


def test_the_inert_landing_trailer_is_read_from_a_landing_commit() -> None:
    permission = inert_landing_permission(
        "build(deps): bump actions/checkout from 4 to 5 (#28)\n\nSDS-Inert-Landing-Policy: 6\n"
    )

    assert permission is not None
    assert permission.policy_version == 6


def test_the_inert_spelling_matches_the_only_writer_of_it() -> None:
    """A LITERAL on each side, exactly as the change-record pair above.

    The writer is `orchestrator/services/landing/inert_pr_merge.py::INERT_LANDING_POLICY_TRAILER`,
    and its own test asserts the same string. A rename on either side is a red test rather than a
    landing silently recorded with no basis -- which no detector reads.
    """
    permission = inert_landing_permission("SDS-Inert-Landing-Policy: 6\n")

    assert permission is not None and permission.policy_version == 6


def test_a_non_numeric_inert_version_is_no_claim() -> None:
    assert inert_landing_permission("SDS-Inert-Landing-Policy: six\n") is None
    assert inert_landing_permission("nothing here\n") is None


def test_the_two_policy_trailers_do_not_read_each_other() -> None:
    """`SDS-Policy-Version` is the closest neighbour this key has, and the two lanes must stay
    tellable apart: a landing read as the wrong one is attributed to a permission it never had.

    Asserted in BOTH directions, because a pattern that is too loose in one is not necessarily
    too loose in the other -- and the failure is silent either way.
    """
    assert inert_landing_permission("SDS-Policy-Version: 6\n") is None
    assert policy_permission("SDS-Change-Record: 5\nSDS-Inert-Landing-Policy: 6\n") is None

    both = "SDS-Change-Record: 53\nSDS-Policy-Version: 4\nSDS-Inert-Landing-Policy: 6\n"
    inert = inert_landing_permission(both)
    deploying = policy_permission(both)

    assert inert is not None and inert.policy_version == 6
    assert deploying is not None and (deploying.change_record, deploying.policy_version) == (53, 4)


# ---------------------------------------------------------------------------
# A gateway error is retried, at most three attempts in all; nothing else is.
# ---------------------------------------------------------------------------

ANSWER = {"sha": "a" * 40}


def _scripted(statuses: list[int]) -> tuple[GitHubReader, list[int], list[float]]:
    """A reader whose GitHub answers each status in turn, then 200 with `ANSWER`."""
    requests: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(1)
        if len(requests) <= len(statuses):
            return httpx.Response(statuses[len(requests) - 1], json={"message": "x"})
        return httpx.Response(200, json=ANSWER)

    reader = GitHubReader(
        token="fixture", transport=httpx.MockTransport(handler), sleep=sleeps.append
    )
    return reader, requests, sleeps


@pytest.mark.parametrize("status", [502, 503, 504])
def test_a_gateway_error_then_an_answer_returns_the_answer(status: int) -> None:
    reader, requests, sleeps = _scripted([status])
    assert reader.get("/repos/o/r/commits/x") == ANSWER
    assert len(requests) == 2
    assert len(sleeps) == 1


def test_a_gateway_error_on_every_attempt_raises_the_last_status_after_three_requests() -> None:
    # The fourth answer would be a 200: a limit above three would return instead of raising.
    reader, requests, sleeps = _scripted([502, 503, 504])
    with pytest.raises(LedgerError, match=r"github rejected GET /repos/o/r/commits/x: 504"):
        reader.get("/repos/o/r/commits/x")
    assert len(requests) == 3
    assert len(sleeps) == 2


@pytest.mark.parametrize("status", [500, 429, 403])
def test_any_other_failure_raises_after_one_request(status: int) -> None:
    reader, requests, sleeps = _scripted([status])
    with pytest.raises(LedgerError, match=rf": {status}$"):
        reader.get("/repos/o/r/commits/x")
    assert len(requests) == 1
    assert sleeps == []


def test_a_301_is_read_as_today_after_one_request() -> None:
    """Pinned as it stands, not endorsed: this reader raises only from 400 up, so a 301's body is
    returned as the answer. The retry must not change that, nor repeat the request."""
    reader, requests, sleeps = _scripted([301])
    assert reader.get("/repos/o/r/commits/x") == {"message": "x"}
    assert len(requests) == 1
    assert sleeps == []


def test_a_404_still_returns_none_after_one_request() -> None:
    reader, requests, sleeps = _scripted([404])
    assert reader.get("/repos/o/r/commits/x") is None
    assert len(requests) == 1
    assert sleeps == []
