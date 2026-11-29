"""Reading GitHub. This half is READ-ONLY -- the client refuses any method but GET.

Two things here are less obvious than they look.

**A landing is a FIRST-PARENT commit.** `GET /commits?sha=main` returns everything reachable from
the branch, so a true merge commit drags its whole side branch into the listing -- intent-packages
carries 12 such commits in its last 100. Those side commits did not land on their own; the merge
did. So the chain is walked through `parents[0]`, from the branch tip, using the `parents` the
listing already carries.

**A landing's route is read from the commit, not guessed.** A commit is a pull-request landing only
if some pull request lists it as its own landing commit; anything else was pushed straight at the
branch. That distinction is the ledger's whole subject, so it is established from GitHub rather
than inferred from a message shape.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx

from estate_clients.confined import ConfinedClient, TransportFailure, get_through_gateway_errors
from landing_ledger.model import (
    WORK_UNIT_ID,
    Check,
    FactoryClaim,
    InertLandingPermission,
    Landing,
    PendingUpdate,
    PolicyPermission,
    RuleApplication,
    UpdateMetadata,
    WorkflowRun,
)
from landing_ledger.rules import GATE_PATH, rule_for

API = "https://api.github.com"

# The pull-request author the gate's own job-level condition names.
UPSTREAM_AUTHOR = "dependabot[bot]"

# The `updated-dependencies` block Dependabot writes into its commit message. This is the same
# text `dependabot/fetch-metadata` parses, so reading it here reads what the gate read.
DEPENDENCY_NAME = re.compile(r"^\s*-?\s*dependency-name:\s*(\S+)\s*$", re.MULTILINE)
UPDATE_TYPE = re.compile(r"^\s*update-type:\s*(\S+)\s*$", re.MULTILINE)
DEPENDENCY_GROUP = re.compile(r"^\s*dependency-group:\s*(\S+)\s*$", re.MULTILINE)

# The trailers factory-runner writes into its COMMIT MESSAGE (`factory_runner/cli.py`). The pull
# request's BODY carries the same two values plus the authority fingerprint -- and a body is
# editable after the landing, so reading it would let an unchanged reality re-encode to different
# facts on a later pass and conflict. The commit message cannot change. Same source, and the same
# reasoning, as the Dependabot trailers above.
SDS_UNIT = re.compile(rf"^\s*SDS-Unit:\s*({WORK_UNIT_ID})\s*$", re.MULTILINE)
SDS_PACKAGE_REVISION = re.compile(r"^\s*SDS-Package-Rev:\s*(\d+)\s*$", re.MULTILINE)

# ADR-0019 increment 5b. The trailers the orchestrator writes when it lands a pull request that has
# no work unit -- a change the estate routed through its change record. Spelled here as literals
# rather than imported from the writer, deliberately: this program imports nothing from the
# orchestrator (its isolation test says so), and a shared constant would be an import that does
# not exist. Both sides carry a test naming the literal, so a rename on one side is a red test
# rather than a landing silently recorded with no basis.
SDS_CHANGE_RECORD = re.compile(r"^\s*SDS-Change-Record:\s*(\d+)\s*$", re.MULTILINE)
SDS_POLICY_VERSION = re.compile(r"^\s*SDS-Policy-Version:\s*(\d+)\s*$", re.MULTILINE)

# ADR-0038. The single trailer the orchestrator writes when it lands an update-bot pull request in
# a repository where landing on the default branch changes nothing already serving. Spelled here
# as a literal for the same reason as the two above, and pinned by a test on each side.
#
# THE NAME IS NOT A SUPERSTRING OR SUBSTRING OF ANY TRAILER ABOVE, and that was checked rather
# than eyeballed: `SDS-Policy-Version` is the closest neighbour and neither pattern matches the
# other's line, because every one of these is anchored on a whole line and on its full key.
SDS_INERT_LANDING_POLICY = re.compile(r"^\s*SDS-Inert-Landing-Policy:\s*(\d+)\s*$", re.MULTILINE)


class LedgerError(RuntimeError):
    pass


class ForbiddenMethodError(LedgerError):
    """The reader attempted something other than a read."""


def _permits(method: str, path: str) -> bool:
    return method == "GET" and path.startswith("/")


def _refuse(_method: str, path: str) -> ForbiddenMethodError:
    return ForbiddenMethodError(f"the reader may not fetch {path}")


class GitHubReader:
    def __init__(
        self,
        *,
        token: str,
        base_url: str = API,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        try:
            self._client = ConfinedClient(
                base_url=base_url,
                user_agent="landing-ledger/1 (+AlobarQuest/orchestrator)",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                timeout=30.0,
                transport=transport,
                permits=_permits,
                refuse=_refuse,
            )
        except TransportFailure as failure:
            # Construction is guarded as well as the request (ADR-0050).
            raise LedgerError(f"the github base URL is unusable: {failure.error_type}") from None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> GitHubReader:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def get(self, path: str, **params: Any) -> Any:
        return self._request(path, **params)

    def _request(self, path: str, **params: Any) -> Any:
        try:
            response = get_through_gateway_errors(
                self._client, path, params=params or None, sleep=self._sleep
            )
        except TransportFailure as failure:
            raise LedgerError(
                f"github is unreachable for GET {path}: {failure.error_type}"
            ) from None
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise LedgerError(f"github rejected GET {path}: {response.status_code}")
        return response.json()


def first_parent_chain(commits: list[dict[str, Any]], tip: str) -> list[dict[str, Any]]:
    """The branch's own commits, in order, dropping everything a merge brought with it.

    Walks `parents[0]` from the tip through whatever the listing contains and stops when the next
    link is absent -- which is the page boundary, not the end of history.
    """
    by_sha = {commit["sha"]: commit for commit in commits}
    chain: list[dict[str, Any]] = []
    cursor: str | None = tip
    while cursor is not None and cursor in by_sha:
        commit = by_sha[cursor]
        chain.append(commit)
        parents = commit.get("parents") or []
        cursor = parents[0]["sha"] if parents else None
    return chain


def update_metadata(message: str, head_ref: str | None) -> UpdateMetadata | None:
    """Dependabot's own metadata, or nothing. Never derived from a title.

    The ecosystem is the second segment of the branch name because that is where fetch-metadata
    takes it from -- which is why it reads `github_actions` with an underscore while
    `dependabot.yml` spells it with a hyphen.

    AN ABSENT `update-type` NO LONGER DISCARDS THE REST, and that is the substantive half of this
    function. The gate reads three outputs independently; a requirement range omits one of them
    and carries the other two, so returning None for the whole structure lost an ecosystem the
    gate itself had. Present-with-`None` and absent are therefore two different answers now, and
    consumers must read them as two: `None` means the update bot declared no delta, while no
    metadata at all means nothing here could be read.

    `None` IS WHAT DEPENDABOT DECLARED, NOT NECESSARILY WHAT THE GATE SAW. From `fetch-metadata`
    v3.1.0 -- the revision blob 3457db3c pins -- the action DERIVES an update type when the
    trailer states none, by scraping a version pair out of `update <name> requirement from A to B`
    and passing it to `calculateUpdateType`. v2 had no such regex. So on a requirement range the
    gate may report `semver-patch` while this reader honestly reports nothing, because it reads
    the commit the bot wrote rather than a title. That divergence is INERT under 3457db3c, whose
    condition reads no update type at all -- and it is exactly what a future revision keyed on
    update types would be transcribed against wrongly. Read the pinned action before writing such
    a transcription.

    A GROUPED UPDATE KEEPS THE FIRST ENTRY'S VALUES, because landing records already store them
    and a record's facts are frozen. `dependency_count` and `group` (the first `dependency-group`)
    let a reader tell a group from one dependency without parsing the title.
    """
    names = DEPENDENCY_NAME.findall(message)
    if not names:
        return None
    kind = UPDATE_TYPE.search(message)
    group = DEPENDENCY_GROUP.search(message)
    segments = (head_ref or "").split("/")
    ecosystem = segments[1] if len(segments) > 2 and segments[0] == "dependabot" else None
    return UpdateMetadata(
        dependency=names[0],
        ecosystem=ecosystem,
        update_type=kind.group(1) if kind is not None else None,
        dependency_count=len(set(names)),
        group=group.group(1) if group is not None else None,
    )


def factory_claim(message: str) -> FactoryClaim | None:
    """The work unit a landing commit says it implements, or nothing.

    Read from the landing commit, falling back to the pull request's own head -- the same
    arrangement, and the same reason, as `update_metadata` twelve lines up. A first draft had no
    fall-back, on the grounds that the orchestrator lands with `merge_method: "squash"` and a squash
    carries the branch's messages through. **That premise stopped being unconditional on 2026-09-14
    (orchestrator #264): the inert lane now decides its method per pull request, and a wholesale
    upstream sync lands as a merge commit.** It remains true of every repository THIS module reads
    -- the ledger's eight name `dependabot[bot]` as their only permitted author -- so nothing here
    changes. Widening the ledger's population to a repository whose
    policy names a `non_ecosystem_authors` account is what would make the sentence false in
    practice, and the fall-back below is already what absorbs it. The squash BODY is not the
    orchestrator's to decide: it sends no `commit_message`, so what the landing commit contains is
    governed by the repository's own `squash_merge_commit_message` setting, which anyone can change
    in a web form. All eight repositories the ledger covers are `COMMIT_MESSAGES` today, measured --
    but a setting is not a literal in a merge call, and the failure it would cause is silent: no
    trailer, no claim, no basis, and a factory landing recorded as `unattributed`, which no detector
    reads.

    The revision is optional and the unit id is not: the unit id is what the audit resolves, and
    a claim without one selects nothing to check.
    """
    unit = SDS_UNIT.search(message)
    if unit is None:
        return None
    revision = SDS_PACKAGE_REVISION.search(message)
    return FactoryClaim(
        work_unit=unit.group(1),
        package_revision=int(revision.group(1)) if revision else None,
    )


def policy_permission(message: str) -> PolicyPermission | None:
    """The change record a landing commit says permitted it, or nothing.

    Read from the landing commit, falling back to the pull request's head exactly as the factory
    claim is -- and here the fall-back is less likely to be needed, because the orchestrator sends
    an explicit body rather than letting the repository's own setting compose one. Less likely is
    not never: a landing performed by any other route would have whatever body that route wrote.

    BOTH trailers or nothing. A half-read claim would name a record with no version to re-evaluate
    it under, which is a basis that cannot be checked wearing the name of one that can.
    """
    record = SDS_CHANGE_RECORD.search(message)
    version = SDS_POLICY_VERSION.search(message)
    if record is None or version is None:
        return None
    return PolicyPermission(
        change_record=int(record.group(1)), policy_version=int(version.group(1))
    )


def inert_landing_permission(message: str) -> InertLandingPermission | None:
    """The policy version a landing commit says permitted it into the inert population, or nothing.

    Read from the landing commit, falling back to the pull request's head exactly as the two
    claims above are, and for the same reason: the squash body is a REPOSITORY SETTING rather than
    something the merge call decides, so a repository reconfigured to compose a different body
    would silently drop the trailer, and a dropped trailer is a landing recorded with no basis at
    all -- which no detector reads.

    ONE TRAILER, SO NO HALF-READ CASE EXISTS. The sibling refuses a record without its version
    because a record that cannot be re-evaluated wears the name of one that can; here the version
    IS the whole claim, so absent means absent and there is nothing to be half of.
    """
    version = SDS_INERT_LANDING_POLICY.search(message)
    if version is None:
        return None
    return InertLandingPermission(policy_version=int(version.group(1)))


def _landed_pull(reader: GitHubReader, repository: str, sha: str) -> dict[str, Any] | None:
    associated = reader.get(f"/repos/{repository}/commits/{sha}/pulls") or []
    for pull in associated:
        if pull.get("merge_commit_sha") == sha and pull.get("merged_at"):
            return pull
    return None


def _at_or_before(value: str | None, landed_at: datetime) -> bool:
    return value is not None and datetime.fromisoformat(value) <= landed_at


def _completed_by(job: dict[str, Any], landed_at: datetime) -> bool:
    """Whether this job attempt had concluded by the landing, by its own times, not its run's.

    `created_at` as well as `completed_at`: a skipped job's row can be created AFTER its own
    completion time (claude-octopus run 39798192207: `notify` skipped, completed 14:43:52Z,
    created 14:50:00Z), so a read between the two would not see it and a later one would -- the
    same moving facts this rule exists to stop. A job whose row did not exist at the landing
    cannot have informed it.
    """
    return (
        job.get("conclusion") is not None
        and _at_or_before(job.get("created_at"), landed_at)
        and _at_or_before(job.get("completed_at"), landed_at)
    )


def _attempt(job: dict[str, Any]) -> int:
    return int(job.get("run_attempt") or 1)


# GitHub's ceiling for one page. A full page means there may be another.
PAGE = 100
# How many pages of one run's jobs are read before the read REFUSES rather than truncates: a
# thousand jobs across every attempt is far beyond any workflow here, and a list cut short would
# be a different set of facts, so running past it fails the landing for a person to look at.
MAX_JOB_PAGES = 10


def _all_attempts_jobs(reader: GitHubReader, repository: str, run_id: int) -> list[dict[str, Any]]:
    """Every attempt's jobs for one run, every page of them, or a failed read.

    `filter=all` because the default is the latest attempt only, so a re-run after the landing
    would REPLACE the attempt that informed it. Paginated because `filter=all` multiplies the job
    count by the attempts, and a silently truncated list is a different set of facts.
    """
    jobs: list[dict[str, Any]] = []
    for page in range(1, MAX_JOB_PAGES + 1):
        payload = reader.get(
            f"/repos/{repository}/actions/runs/{run_id}/jobs",
            per_page=PAGE,
            filter="all",
            page=page,
        )
        batch = list((payload or {}).get("jobs", []))
        jobs.extend(batch)
        if len(batch) < PAGE:
            return jobs
    raise LedgerError(
        f"run {repository}#{run_id} has more than {MAX_JOB_PAGES * PAGE} jobs; refusing to truncate"
    )


def _qualifying_gate(
    reader: GitHubReader, repository: str, run: dict[str, Any], landed_at: datetime
) -> dict[str, Any] | None:
    """The gate run as of its latest attempt that had wholly concluded by the landing, or None.

    Returned as the run with its `conclusion` and `jobs` taken from THAT attempt. The run object
    carries only its latest attempt's conclusion, so an earlier attempt's is read from that
    attempt's own record -- exact GitHub data, one call, and only when a re-run followed.

    A MISSING CONCLUSION IS A FAILED READ, NEVER A RECORDED `unknown`. GitHub sets a run's
    conclusion seconds after its last job completes, so inside that gap a qualifying attempt has
    none yet; and an attempt the jobs list just named cannot honestly be absent (404). Either,
    recorded, would be `unknown` forever while a later read says otherwise -- so both raise, the
    pass counts the landing skipped, and the next pass retries it. The conclusion is not derived
    from the jobs instead: that would re-implement GitHub's own aggregation (a run whose jobs were
    all skipped concludes `success`), which is a reconstruction this reader does not make.
    """
    by_attempt: dict[int, list[dict[str, Any]]] = {}
    for job in _all_attempts_jobs(reader, repository, run["id"]):
        by_attempt.setdefault(_attempt(job), []).append(job)
    for number in sorted(by_attempt, reverse=True):
        jobs = by_attempt[number]
        if not all(_completed_by(job, landed_at) for job in jobs):
            continue
        if number == int(run.get("run_attempt") or 1):
            conclusion = run.get("conclusion")
        else:
            record = reader.get(f"/repos/{repository}/actions/runs/{run['id']}/attempts/{number}")
            conclusion = (record or {}).get("conclusion")
        if conclusion is None:
            raise LedgerError(
                f"gate run {repository}#{run['id']} attempt {number} has no readable conclusion yet"
            )
        return {**run, "conclusion": conclusion, "jobs": jobs}
    return None


def _checks_and_gate(
    reader: GitHubReader,
    repository: str,
    head_sha: str,
    landed_at: datetime,
) -> tuple[tuple[Check, ...], dict[str, Any] | None]:
    """Every job that had CONCLUDED at the head before the landing, plus the gate's own run.

    Only `pull_request` runs count: the same head also carries `push` runs of the same workflows,
    and counting both would double every name.

    ONLY JOBS THAT HAD CONCLUDED BY THE LANDING COUNT, AND THAT IS READ FROM EACH JOB'S OWN
    `completed_at`, NEVER FROM THE RUN'S `updated_at`. GitHub moves a completed run's `updated_at`
    after the fact with no re-run (change-manager #141: job completed 14:29:29Z, merged 14:29:37Z,
    run `updated_at` later 14:41:30Z), so keying on it made a landing's facts depend on when it
    was read -- a permanent `observation_conflict` for a row recorded before the bump, and
    silently missing checks for one recorded after it. Per job name, the HIGHEST attempt that had
    concluded by the landing is kept, so a re-run after the landing never replaces the attempt
    that informed it. The gate counts by the same rule, as of the same kind of attempt.

    Job names, not workflow names -- branch protection matches jobs, and in intent-packages the
    workflow is `Quality` while the job is `Lint, type-check, and test`.
    """
    payload = reader.get(f"/repos/{repository}/actions/runs", head_sha=head_sha, per_page=100)
    runs = (payload or {}).get("workflow_runs", []) if payload else []
    checks: list[Check] = []
    gate: dict[str, Any] | None = None
    for run in runs:
        if run.get("event") != "pull_request":
            continue
        if run.get("path") == GATE_PATH:
            # THE NEWEST QUALIFYING GATE RUN, by run id rather than listing order: a run that does
            # not qualify must never displace one that does, and of two that do, the newer is the
            # latest gate verdict the landing could have been informed by.
            candidate = _qualifying_gate(reader, repository, run, landed_at)
            if candidate is not None and (gate is None or candidate["id"] > gate["id"]):
                gate = candidate
            continue
        kept: dict[str, dict[str, Any]] = {}
        for job in _all_attempts_jobs(reader, repository, run["id"]):
            if not _completed_by(job, landed_at):
                continue
            held = kept.get(job["name"])
            if held is None or _attempt(job) > _attempt(held):
                kept[job["name"]] = job
        checks.extend(
            Check(name=job["name"], conclusion=job["conclusion"], run=run["id"])
            for job in kept.values()
        )
    return tuple(sorted(checks, key=lambda c: (c.name, c.run))), gate


def _gate_revision(reader: GitHubReader, repository: str, sha: str) -> str | None:
    blob = reader.get(f"/repos/{repository}/contents/{GATE_PATH}", ref=sha)
    return blob.get("sha") if isinstance(blob, dict) else None


def _arm_outcome(jobs: list[dict[str, Any]], revision: str) -> str | None:
    """What the gate's arming step concluded in the qualifying attempt, or None if not found.

    Read from the jobs `_checks_and_gate` already fetched for the attempt that informed the
    landing -- so no second request, and never a later re-run's steps. That fetch is made for every
    gate run at the head, whatever its outcome, because whether the gate counts at all is decided
    by when its job completed, which only the jobs say.

    NO NAME, NO ANSWER, WHEN THE REVISION IS NOT TRANSCRIBED. The step has no `id:`, so the only
    handle on it is the name the registry holds for these exact bytes -- with no entry there is
    nothing to recognise. `basis_of` treats that case as "the question could not be asked" rather
    than as "the gate did not arm", which is what keeps an untranscribed revision reaching the
    audit.
    """
    rule = rule_for(revision)
    if rule is None:
        return None
    for job in jobs:
        for step in job.get("steps") or ():
            if step.get("name") == rule.arm_step:
                # `or "unknown"` mirrors the run's own conclusion above, and reserves None for
                # the genuinely different answer: no step of this name ran here.
                return step.get("conclusion") or "unknown"
    return None


def read_landing(reader: GitHubReader, repository: str, base_ref: str, sha: str) -> Landing:
    """Assemble one landing. Every value comes from GitHub; nothing is reconstructed."""
    commit = reader.get(f"/repos/{repository}/commits/{sha}")
    if commit is None:
        raise LedgerError(f"github has no commit {repository}@{sha}")
    message = commit["commit"]["message"]
    # The landing's title is the landing's own subject line, fixed here before the dependency
    # metadata below may reach for a different commit's message. Read it from the API's `sha`
    # rather than the caller's argument: an abbreviated argument would otherwise become the
    # record's identity, and two spellings of one landing are two rows.
    landing_sha = str(commit["sha"])
    title = message.split("\n")[0]
    files = tuple(sorted(entry["filename"] for entry in commit.get("files") or ()))
    pull = _landed_pull(reader, repository, landing_sha)
    if pull is None:
        # A direct push. `committer` date, not `author` date: a rebase or squash leaves the
        # author date at whenever the work was written, which is not when it landed.
        return Landing(
            repository=repository,
            base_ref=base_ref,
            commit=landing_sha,
            landed_at=datetime.fromisoformat(commit["commit"]["committer"]["date"]),
            title=title,
            files=files,
            files_changed=len(files),
        )
    detail = reader.get(f"/repos/{repository}/pulls/{pull['number']}") or pull
    landed_at = datetime.fromisoformat(detail["merged_at"])
    head_sha = detail["head"]["sha"]
    checks, gate = _checks_and_gate(reader, repository, head_sha, landed_at)
    rule = None
    if gate is not None:
        revision = _gate_revision(reader, repository, landing_sha)
        if revision is not None:
            outcome = gate.get("conclusion") or "unknown"
            rule = RuleApplication(
                path=GATE_PATH,
                revision=revision,
                run=gate["id"],
                outcome=outcome,
                # ONLY WHEN THE RUN CONCLUDED CLEANLY, because nothing downstream can use the
                # answer otherwise: the rule basis requires this same `success` first, and a
                # step outcome beside a refused run would be a fact nothing reads.
                arm_outcome=(
                    _arm_outcome(gate["jobs"], revision) if outcome == "success" else None
                ),
            )
    # A squash carries both sets of trailers through verbatim, so the landing commit almost always
    # has them. A true merge commit does not, and neither does a squash in a repository configured
    # to write a different body -- and the fallback in both cases is the pull request's own head,
    # where the runner wrote its own trailers. For Dependabot's block the gate read the FIRST
    # commit (`_gate_message`); after a branch update the head is a merge commit naming nothing,
    # so that commit is asked last, below. Fetched ONCE for all four, and only when something is
    # actually missing.
    #
    # EACH ARM ASKS ITS OWN QUESTION, AND THE UPDATE ARM'S USED TO ASK A DIFFERENT ONE. It was
    # keyed on an absent `update-type`, which spells "no version delta stated" and was being read
    # as "the trailer block is not here". Those coincide for a `bump X from A to B` and diverge for
    # a requirement range, where Dependabot states a `dependency-name` and no `update-type` at all
    # -- so every range landing discarded a message that DID yield metadata in favour of a head
    # that yielded less. On orchestrator#174 that head is a 60-byte branch-update merge commit our
    # own freshness lane created, carrying no trailers, and all three update keys were dropped.
    # `update_metadata` returning None IS the question this arm means: it is None exactly when no
    # `dependency-name` could be read. A message that already answers is never replaced.
    #
    # THE INNER GUARD IS THE ONE THAT CARRIES THE CORRECTNESS; the outer condition only decides
    # whether the head is worth FETCHING. Measured by mutation: keying the outer disjunct on an
    # absent `update-type` again is behaviourally inert, because the inner guard then declines the
    # replacement anyway -- it costs one wasted request and nothing else. Deleting or widening the
    # inner guard reds a test. Both are kept: the outer one avoids a request nobody needs and
    # states the same question the other two arms state, and the inner one is the rule.
    head_ref = detail["head"].get("ref")
    claim = factory_claim(message)
    policy = policy_permission(message)
    inert_policy = inert_landing_permission(message)
    update = update_metadata(message, head_ref)
    if claim is None or policy is None or inert_policy is None or update is None:
        head = reader.get(f"/repos/{repository}/commits/{head_sha}")
        head_message = head["commit"]["message"] if head else ""
        claim = claim or factory_claim(head_message)
        policy = policy or policy_permission(head_message)
        inert_policy = inert_policy or inert_landing_permission(head_message)
        if update is None:
            update = update_metadata(head_message, head_ref)
    if update is None and (detail.get("user") or {}).get("login") == UPSTREAM_AUTHOR:
        # The last resort, and only for the update bot's pull requests: after a branch update the
        # head is a merge commit naming nothing, while the gate read `commits[0]`. It can move only
        # a row stored with `update` absent, and on 2026-10-29 none did: re-deriving all 541
        # stored landings in the 30-day window across the 13 ledger repositories under this rule
        # reproduced every row except the four `KNOWN_UNDERCOUNTED_CHECK_LANDINGS`, which differ
        # by their checks and are already declined. Landings recorded since carry this rule.
        update = update_metadata(_gate_message(reader, repository, detail["number"]), head_ref)
    return Landing(
        repository=repository,
        base_ref=base_ref,
        commit=landing_sha,
        landed_at=landed_at,
        title=title,
        files=files,
        files_changed=len(files),
        pull_request=detail["number"],
        head_commit=head_sha,
        # `merged_by` is populated ONLY on the single-pull-request GET; the list endpoint returns
        # it as null for every row, which reads as "nobody landed this".
        landed_by=(detail.get("merged_by") or {}).get("login"),
        checks=checks,
        rule=rule,
        update=update,
        claim=claim,
        policy=policy,
        inert_policy=inert_policy,
    )


def branch_tip(reader: GitHubReader, repository: str, base_ref: str) -> str:
    """The branch's own head, asked for directly.

    Not `commits[0]`: that is the newest commit by committer date among everything reachable, and
    the walk needs the branch's actual tip to start from.
    """
    branch = reader.get(f"/repos/{repository}/branches/{base_ref}")
    if branch is None:
        raise LedgerError(f"github has no branch {repository}@{base_ref}")
    return str(branch["commit"]["sha"])


def landing_shas(
    reader: GitHubReader, repository: str, base_ref: str, since: str, pages: int
) -> list[str]:
    """The first-parent chain of the default branch, newest first, back to `since`."""
    collected: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        batch = reader.get(
            f"/repos/{repository}/commits", sha=base_ref, since=since, per_page=100, page=page
        )
        if not batch:
            break
        collected.extend(batch)
        if len(batch) < 100:
            break
    if not collected:
        return []
    return [
        commit["sha"]
        for commit in first_parent_chain(collected, branch_tip(reader, repository, base_ref))
    ]


def default_branch(reader: GitHubReader, repository: str) -> str:
    repo = reader.get(f"/repos/{repository}")
    if repo is None:
        raise LedgerError(f"github has no repository {repository}")
    return str(repo["default_branch"])


def current_rule_revision(reader: GitHubReader, repository: str, base_ref: str) -> str | None:
    """The blob sha of the gate at the branch tip, or None when the repository has no gate.

    None is a real answer, not an error: two repositories in this estate deliberately have no
    gate, both of them ones where landing redeploys something already serving, so they belong on
    the routed lane instead.

    Until 2026-08-15 this said THREE, and that the third could not have a gate at all -- its own
    architecture guards forbade the command the gate runs. That repository was this one, and the
    guards now carry a named exemption for the lane rather than a prohibition on it.
    """
    blob = reader.get(f"/repos/{repository}/contents/{GATE_PATH}", ref=base_ref)
    return blob.get("sha") if isinstance(blob, dict) else None


def _concluded_checks(
    reader: GitHubReader, repository: str, head_sha: str
) -> tuple[tuple[Check, ...], datetime | None]:
    """Every pull-request job that has concluded at this head, and when the last one did.

    Only `pull_request` runs, for the reason `_checks_and_gate` gives: the same head also carries
    `push` runs of the same workflows, and counting both doubles every name. The gate's own run is
    excluded too -- it reports whether the gate EXECUTED, never whether the change is sound, so
    counting it as evidence of health would let a repository look green on the strength of the
    very workflow under audit.
    """
    payload = reader.get(f"/repos/{repository}/actions/runs", head_sha=head_sha, per_page=100)
    runs = (payload or {}).get("workflow_runs", []) if payload else []
    checks: list[Check] = []
    latest: datetime | None = None
    for run in runs:
        if run.get("event") != "pull_request" or run.get("path") == GATE_PATH:
            continue
        jobs = reader.get(f"/repos/{repository}/actions/runs/{run['id']}/jobs", per_page=100)
        for job in (jobs or {}).get("jobs", []):
            if job.get("conclusion") is None:
                continue
            checks.append(Check(name=job["name"], conclusion=job["conclusion"], run=run["id"]))
            completed = job.get("completed_at")
            if completed is not None:
                finished = datetime.fromisoformat(completed)
                latest = finished if latest is None or finished > latest else latest
    return tuple(sorted(checks, key=lambda c: (c.name, c.run))), latest


def workflow_runs_at(reader: GitHubReader, repository: str, commit: str) -> tuple[WorkflowRun, ...]:
    """Every workflow run at one commit, verbatim. Judging them is `audit.branch_status`'s job.

    NOT THE CHECKS API. `GET /commits/{sha}/check-runs` answers 403 to this estate's GitHub App,
    which holds no `checks` permission -- `services/verifier/github_checks.py` reads Actions runs
    for exactly that reason and documents it. This reads the same surface.

    `pull_request` runs are excluded on the same reasoning `_concluded_checks` gives for excluding
    them: a pull-request run is a verdict about a PROPOSAL, not about the branch. In practice none
    appears here anyway, because a pull-request run's `head_sha` is the pull request's own head
    rather than the branch tip -- but relying on that staying true is a coincidence, not a design.

    The gate's own run is excluded for the reason it is excluded everywhere else in this program:
    it reports that the gate EXECUTED, never that the change is sound, so counting it as evidence
    of health would let a repository look green on the strength of the very workflow under audit.
    """
    payload = reader.get(f"/repos/{repository}/actions/runs", head_sha=commit, per_page=100)
    runs = (payload or {}).get("workflow_runs", []) if payload else []
    collected: list[WorkflowRun] = []
    for run in runs:
        path = run.get("path")
        if run.get("event") == "pull_request" or path == GATE_PATH or not path:
            continue
        updated = run.get("updated_at")
        if updated is None:
            continue
        collected.append(
            WorkflowRun(
                path=str(path),
                run=int(run["id"]),
                status=str(run.get("status") or ""),
                conclusion=run.get("conclusion"),
                updated_at=datetime.fromisoformat(updated),
            )
        )
    return tuple(sorted(collected, key=lambda entry: (entry.path, entry.run)))


def _gate_message(reader: GitHubReader, repository: str, number: int) -> str:
    """The commit message the gate's `fetch-metadata` reads, or "" where it would read none.

    `fetch-metadata` (v3.1.0, `verified_commits.ts::getMessage`) takes the pull request's FIRST
    commit, `commits[0]` of `GET /pulls/{n}/commits` (oldest first, so `per_page=1` is that row),
    and refuses it unless its author is the update bot and its signature is verified. That is its
    default; every gate revision in `rules.py` leaves both `skip-*` inputs unset. Not the head: a
    branch update puts a merge commit with no trailer on top, and reading the head lost metadata
    the gate still had. The hold term (`terms.py::_update_bot_message`) applies this same rule, held
    equal by `tests/contract/test_update_bot_commit_agreement.py`.
    """
    commits = reader.get(f"/repos/{repository}/pulls/{number}/commits", per_page=1) or []
    if not commits:
        return ""
    first = commits[0]
    commit = first.get("commit") or {}
    if (first.get("author") or {}).get("login") != UPSTREAM_AUTHOR:
        return ""
    if (commit.get("verification") or {}).get("verified") is not True:
        return ""
    return str(commit.get("message") or "")


def read_pending_updates(
    reader: GitHubReader, repository: str, base_ref: str
) -> tuple[PendingUpdate, ...]:
    """Every open pull request the update bot has raised against the default branch.

    `auto_merge` is populated ONLY on the single-pull-request GET, exactly as `merged_by` is on
    the landing path -- the list endpoint returns it as null for every row, which would read as
    "nothing is armed" and turn every repository into a finding.
    """
    listing = (
        reader.get(
            f"/repos/{repository}/pulls",
            state="open",
            base=base_ref,
            per_page=100,
        )
        or []
    )
    pending: list[PendingUpdate] = []
    for row in listing:
        if (row.get("user") or {}).get("login") != UPSTREAM_AUTHOR:
            continue
        detail = reader.get(f"/repos/{repository}/pulls/{row['number']}")
        if detail is None:
            raise LedgerError(f"github has no pull request {repository}#{row['number']}")
        head_sha = detail["head"]["sha"]
        message = _gate_message(reader, repository, detail["number"])
        checks, last_concluded = _concluded_checks(reader, repository, head_sha)
        pending.append(
            PendingUpdate(
                repository=repository,
                number=detail["number"],
                head_commit=head_sha,
                opened_at=datetime.fromisoformat(detail["created_at"]),
                armed=detail.get("auto_merge") is not None,
                title=str(detail.get("title") or "").split("\n")[0],
                checks=checks,
                update=update_metadata(message, detail["head"].get("ref")),
                last_concluded_at=last_concluded,
            )
        )
    return tuple(pending)
