"""What one landing is, as this adapter reads it from GitHub.

A LANDING is a commit that reached a repository's default branch by any route. SIX routes exist
in this estate and their permission bases differ, which is the whole reason the ledger records a
basis rather than a boolean. The fourth arrived on 2026-08-10, when the factory landed its own
pull request for the first time (ADR-0020); the fifth with ADR-0019 increment 5b, when the
orchestrator began landing into repositories where landing changes something already serving; the
sixth with ADR-0038, when it became the merger for the update-bot pull requests where landing
changes nothing already serving.

**This count said FOUR until 2026-08-31 and had been wrong since the fifth arrived.** A count in
prose does not move when a branch is added, so read `record.BASES` for the vocabulary and
`record.basis_of` for the cascade; this paragraph is orientation and the code is the record.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

# What a work unit id looks like, defined ONCE. Three places need it and they would otherwise each
# spell it: the commit-trailer parser that reads a claim, the audit that validates one read back
# out of stored facts, and the client that builds the two per-unit read paths. Lowercase because
# the orchestrator stringifies a `UUID`, which is how the trailer is written and how the API path
# is matched -- an uppercase spelling is not a unit id this estate produces.
WORK_UNIT_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_WORK_UNIT_ID = re.compile(f"^{WORK_UNIT_ID}$")


def is_work_unit_id(value: object) -> bool:
    return isinstance(value, str) and _WORK_UNIT_ID.match(value) is not None


@dataclass(frozen=True)
class Check:
    """One workflow job that had concluded at the pull request's head before it landed.

    This is NOT a claim that the job was REQUIRED. GitHub keeps no history of a branch's
    required-status-check list, so which of these actually gated a past landing is unknowable
    after the fact, and a record asserting it would be a reconstruction of the kind ADR-0014
    names. `name` is the JOB name, never the workflow name -- branch protection matches job
    names, and the two differ (`Quality` the workflow, `Lint, type-check, and test` the job).
    """

    name: str
    conclusion: str
    run: int


@dataclass(frozen=True)
class RuleApplication:
    """The gate workflow that ran on the pull request, pinned to the exact bytes that applied.

    `revision` is the file's git blob sha AT THE LANDING COMMIT, not at the branch tip. The rule
    changes -- intent-packages' gate was 1530 bytes on 2026-08-07 at 12:42 and 3202 bytes four
    hours later -- so a record that does not pin the version cannot say which rule it was.

    `outcome` is the RUN's conclusion and `arm_outcome` is one STEP's, and the two answer different
    questions. The run says the gate executed; the step says the gate ACTED. A gate that ran
    perfectly and declined -- its `if:` excluding the ecosystem -- concludes `success` at the run
    and `skipped` at the step, and until ADR-0037 nothing here could tell those apart.

    THREE STATES, AND THE THIRD IS NOT A FOURTH SPELLING OF `skipped`. `arm_outcome` is whatever
    GitHub called the step, verbatim; `"unknown"` where a step of that name exists but had not
    concluded; and None where no step of that name was found in the gate's run AT ALL. That last
    is the case a reader must be able to tell from `skipped`: `skipped` is the cascade declining,
    which is the rule working, while None means this program looked for a step the registry named
    and the run did not contain it -- either an untranscribed revision it could not even name, or
    a transcription that has drifted from the bytes. One is routine and one is a defect, so they
    do not share a value.
    """

    path: str
    revision: str
    run: int
    outcome: str
    arm_outcome: str | None = None


@dataclass(frozen=True)
class UpdateMetadata:
    """The three values the gate's condition is written against.

    Read from the `updated-dependencies` trailer Dependabot writes into the commit message, which
    is what `dependabot/fetch-metadata` itself parses -- not from the pull request title. On a
    pending update that commit is the pull request's first (`github._gate_message`), which after a
    branch update is not `PendingUpdate.head_commit`; never attribute one to the other. The
    ecosystem is the second segment of the branch name, which is where fetch-metadata gets it and
    why it spells it `github_actions` with an underscore.

    `update_type` IS OPTIONAL AND THE OTHER TWO ARE NOT, because the gate reads three independent
    outputs and only one of them can be absent. Dependabot omits `update-type` for a requirement
    range and for a tag it cannot parse as semver; it never omits the branch, so the gate always
    has an ecosystem. Until 2026-08-28 this was one all-or-nothing structure -- no update type,
    no metadata at all -- which was harmless only while every rule refused an absent update type
    anyway. Under ADR-0034 the ecosystem is the ONLY thing the rule reads, so conflating the two
    threw away the answer exactly when it became load-bearing: `python 3.12-slim -> 3.14-slim`
    states no delta, and dropping its `docker` with it would read as permitted by a rule that
    excludes docker.
    """

    dependency: str
    ecosystem: str | None
    update_type: str | None
    # How many distinct dependencies the block names, and the `dependency-group` it names, if any.
    # A group's `dependency` and `update_type` are the FIRST entry's only. No record carries
    # either field, so adding them moves no stored fact; `bump_proposer` reads them to leave a
    # group alone.
    dependency_count: int = 1
    group: str | None = None

    @property
    def grouped(self) -> bool:
        """A grouped update: several dependencies, or one in a named group, whose title then
        states no single delta (`bump tsx from A to B in the minor-and-patch group`)."""
        return self.dependency_count > 1 or self.group is not None


@dataclass(frozen=True)
class FactoryClaim:
    """What a landing SAYS about the work unit behind it -- a hint, never evidence.

    Read from the `SDS-Unit:` / `SDS-Package-Rev:` trailers factory-runner writes into the COMMIT
    MESSAGE, which is the same place `UpdateMetadata` reads Dependabot's trailers from and is
    chosen for the same reason: a commit message is immutable, while a pull-request body -- which
    carries the identical values plus the authority fingerprint -- can be edited after the landing
    and would make an unchanged reality re-encode to different facts on every pass.

    It selects WHICH unit to ask the orchestrator about and nothing more. Everything it asserts is
    written by the runner, so the ledger records it as a claim and the audit checks it against the
    orchestrator's own durable record (ADR-0020; `audit.audit_factory_landing`).
    """

    work_unit: str
    package_revision: int | None = None


@dataclass(frozen=True)
class PolicyPermission:
    """What a landing SAYS the estate's change record and policy version were (ADR-0019 5b).

    Read from the `SDS-Change-Record:` / `SDS-Policy-Version:` trailers the orchestrator writes
    into the squash body it composes -- the same place, and for the same reason, as the factory
    claim above: a commit message cannot be edited afterwards, so an unchanged landing always
    encodes to the same facts.

    A CLAIM, like the factory's. It names the record to ask about and asserts nothing this module
    can verify: change-manager holds the record, and this program has no credential for it. What
    the claim buys today is that the landing is not recorded as having no accountable basis at
    all, which is a class no detector reads -- re-evaluating it against change-manager is named
    open work rather than done.

    Both values are required. A record number with no version cannot be re-evaluated (the policy
    it was approved under is what makes the approval mean something), and a version with no record
    selects nothing to check.
    """

    change_record: int
    policy_version: int


@dataclass(frozen=True)
class InertLandingPermission:
    """What a landing SAYS the estate's inert-landing policy version was (ADR-0038 part 3).

    Read from the `SDS-Inert-Landing-Policy:` trailer the orchestrator writes into the squash body
    it composes for a repository where landing on the default branch changes nothing already
    serving -- the same place, and for the same reason, as the two claims above: a commit message
    cannot be edited afterwards, so an unchanged landing always encodes to the same facts.

    ONE VALUE, WHERE THE SIBLING CARRIES TWO, AND THE ASYMMETRY IS THE POPULATION'S. A deploying
    landing rests on a change record AND the policy version that approved it; here there is no
    record, because the population is declared in the policy document itself. So the trailer names
    the population in its KEY and the version in its value, and the two lanes stay tellable apart
    without a second marker.

    THE VERSION IS THE DOCUMENT'S, NOT THE BLOCK'S. One `version` covers both populations, so a
    revision moving only the deploying half re-stamps what a landing here is attributed to. That
    follows from there being one holder of the rule and is recorded in ADR-0038 as a consequence
    rather than a defect -- a reader would otherwise assume the number tracks the rule it names.

    A CLAIM, like both of the others, and it names no record to look up. What it buys is that the
    landing is not recorded as having no accountable basis at all; what the audit can re-evaluate
    from it is bounded by what this program can read, which is the stored facts and GitHub. It
    holds no credential for the policy document, so the ecosystem exclusion and the permitted
    author -- both declared there -- are named open work rather than done, exactly as the
    change-record claim's re-evaluation is.
    """

    policy_version: int


@dataclass(frozen=True)
class PendingUpdate:
    """An OPEN pull request from the upstream update bot -- a landing that has not happened.

    The ledger records landings, so a pull request that never merges leaves no trace in it at
    all. That absence is the quiet failure this shape exists to make visible, and it is why it
    is read from GitHub rather than from the ledger.

    `armed` is whether the repository has been asked to land this pull request once its required
    checks pass. `checks` is every job that has CONCLUDED at the head -- the same standard the
    landing record uses, and the same disclaimer applies: it is not a claim that any of them was
    required. `last_concluded_at` is the newest of those conclusions, so a caller can tell a pull
    request that has been sitting green for a day from one whose checks finished a second ago.
    """

    repository: str
    number: int
    head_commit: str
    opened_at: datetime
    armed: bool
    title: str
    checks: tuple[Check, ...] = ()
    update: UpdateMetadata | None = None
    last_concluded_at: datetime | None = None


@dataclass(frozen=True)
class WorkflowRun:
    """One workflow run at one commit, as GitHub reports it and before anything judges it.

    RUN-LEVEL, NOT JOB-LEVEL, and this is the one place in this program where that is the right
    unit. `_checks_and_gate` reads jobs because it must record WHICH check concluded what beside a
    landing; the branch question is only whether anything failed, which is exactly what a run's own
    conclusion composes over its jobs. It also costs one request per repository rather than one per
    run, against an API budget the recording pass has already spent most of.

    THE RUN, NOT THE ATTEMPT. A re-run keeps the run id and rewrites the conclusion, so a workflow
    that failed and was re-run to green answers `success` here -- the correct answer to "is this
    commit green NOW" and the wrong answer to "did every attempt pass". This is the first question.

    `path` is the workflow FILE, which is what identifies a workflow across re-runs and across the
    `push` and `schedule` events that both exercise it. A name can be edited in the file, and two
    runs of one workflow must not read as two workflows.

    `conclusion` is `None` while `status` is not `completed`. Both are carried verbatim: which
    conclusions count as a verdict, and which as a failure, is a judgment and does not belong in
    the module that reads.
    """

    path: str
    run: int
    status: str
    conclusion: str | None
    updated_at: datetime


@dataclass(frozen=True)
class BranchStatus:
    """Whether a default branch is green AT ITS TIP, in the three states that are worth telling
    apart.

    `failing` is the subject: a workflow's newest decided run at the tip decided against it. That
    is the case ADR-0034 newly creates -- several updates each green on their own head, landing in
    one evening, breaking `main` in combination with nothing verifying the combination. It is the
    hazard `strict: true` would prevent and which this estate deliberately declined.

    `in_flight` and `unverified` ARE NOT FINDINGS, and keeping them apart from `failing` is the
    whole of this shape. Under the current arming identity a landing fires no `push` run at all
    (a `GITHUB_TOKEN`-armed auto-merge triggers none), so a tip with nothing concluded is the
    ORDINARY state for hours at a time. Reporting it would red the control permanently, which is
    the failure this estate has now paid for twice -- `mergeable_state: blocked` covering four
    causes, and the landing lane holding three clean bumps for four days on runs GitHub had
    cancelled. They are still recorded, because a reader wants to know WHICH quiet answer it is.

    `unverified` is also what a repository with no workflows at all answers, and that is honest:
    nothing measured this tip, so nothing can say it is green.
    """

    commit: str
    state: str
    failing: tuple[str, ...] = ()
    passing: tuple[str, ...] = ()
    in_flight: tuple[str, ...] = ()


# The tip's workflows decided against it. The only one of the four that is a finding.
BRANCH_FAILING = "failing"
# Every workflow that decided decided in favour, and at least one did.
BRANCH_PASSING = "passing"
# Nothing has decided yet and something is still running.
BRANCH_IN_FLIGHT = "in_flight"
# Nothing has decided and nothing is running: no workflow, or none that produced a verdict.
BRANCH_UNVERIFIED = "unverified"


@dataclass(frozen=True)
class Landing:
    """One commit on the default branch, with everything observable about how it got there.

    `pull_request is None` means it was pushed straight at the branch. That case has no
    permission basis at all, and surfacing it is the point.
    """

    repository: str
    base_ref: str
    commit: str
    landed_at: datetime
    title: str
    files: tuple[str, ...]
    files_changed: int
    pull_request: int | None = None
    head_commit: str | None = None
    landed_by: str | None = None
    checks: tuple[Check, ...] = ()
    rule: RuleApplication | None = None
    update: UpdateMetadata | None = None
    claim: FactoryClaim | None = None
    policy: PolicyPermission | None = None
    inert_policy: InertLandingPermission | None = None
