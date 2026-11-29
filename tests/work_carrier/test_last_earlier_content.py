"""The carrier pins a reissue's tip to the verified revision N-1 (fix round 2 on #839).

The command's `proposer_revised` read the lineage's last approval with no chain check, so a writer
of intent-packages `main` without the append password could swap revision N-1's approval for one of
forged content, let a cycle approve a tip equal to it, and restore the real approval: the carrier
then verified every approval and carried a tip no approved revision holds. The emitter now reads
revision N-1's package at its verified approval's commit, and the carrier refuses unless that
content hashes to the verified `approved_hash` and the tip differs from it only as a proposer
revision may (`proposer_revised`, `no_new_copy`, the command's own conditions).

The swap and the missing commit run through a real git origin, a `--depth 1` clone as the
launcher makes it, the real emitter and a JSON round trip into `standing.check`; the content's own
refusals are driven from the passing payload `test_standing` builds.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from orchestrator import package_sources
from orchestrator.package_sources import VerifiedApproval, load_package_intake_payload
from rotation_worker.canonical import CanonicalError, package_hash
from rotation_worker.registry import RegistryEntry
from tests.rotation_proposer import test_reissue_approval as reissue_fixtures
from tests.work_carrier import test_standing as carrier
from work_carrier import standing

OPERATOR = reissue_fixtures.OPERATOR
POLICY = reissue_fixtures.POLICY
PACKAGE_ID = f"rotation-{OPERATOR}"
TIP_EVENT = "evt-tip"
TIP_APPROVED_AT = "2026-11-28T18:00:00+00:00"
GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
}
CONTENT_REFUSAL = "the content of the revision before the tip wasn't read at its approval's commit"


@pytest.fixture(autouse=True)
def _devon_is_a_person(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(package_sources, "_is_human_operator", lambda agent_id: agent_id == "devon")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, env=GIT_ENV
    ).stdout.strip()


def _commit(repo: Path, name: str, document: dict[str, Any]) -> str:
    path = repo / "packages" / PACKAGE_ID / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    _git(repo, "add", "-A")
    _git(repo, "commit", "--quiet", "-m", f"{name} revision {document.get('revision')}")
    return _git(repo, "rev-parse", "HEAD")


def _forged(base: dict[str, Any]) -> dict[str, Any]:
    forged = copy.deepcopy(base)
    forged["constraints"] = [*forged["constraints"], "A wording no person approved."]
    return forged


def _through_the_emitter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    tip_revision: int,
    forge: bool = False,
    last_earlier_approver: str = "devon",
    last_earlier_commit: str | None = None,
    last_earlier_at_root: bool = False,
    forged_n_1: bool = False,
    unlisted_events: tuple[dict[str, Any], ...] = (),
) -> tuple[dict[str, Any], Path, RegistryEntry, list[str]]:
    """An origin holding each earlier revision's commit, then the tip and the restored lineage at
    `main`; a `--depth 1` clone of it; and the emitter's payload for the tip after a JSON round
    trip, as the carrier parses it. With `forge`, the tip is the swap's: equal, apart from what a
    proposer revision changes, to content X committed on `main` that no approval holds.
    `unlisted_events` are verified chain events the lineage doesn't list, such as an approval a
    writer deleted from it."""
    row = reissue_fixtures._real_row(OPERATOR)
    earlier = [reissue_fixtures._approved(row)]
    if tip_revision == 3:
        second = {**reissue_fixtures._tip(earlier[0]), "status": "approved"}
        earlier.append(_forged(second) if forged_n_1 else second)
    base = _forged(earlier[-1]) if forge else earlier[-1]
    tip = {**reissue_fixtures._tip(base, revision=tip_revision), "status": "approved"}

    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "--quiet", "-b", "main")
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    (origin / "README.md").write_text("intent packages\n")
    _git(origin, "add", "-A")
    _git(origin, "commit", "--quiet", "-m", "root")
    root = _git(origin, "rev-parse", "HEAD")
    commits = [_commit(origin, "package.yaml", content) for content in earlier]
    if forge:
        _commit(origin, "package.yaml", base)
    tip_commit = _commit(origin, "package.yaml", tip)
    if last_earlier_commit is not None:
        commits[-1] = last_earlier_commit
    if last_earlier_at_root:
        commits[-1] = root
    approvals = [
        {
            "revision": number,
            "approved_hash": package_hash(content),
            "approver": last_earlier_approver if number == tip_revision - 1 > 1 else "devon",
            "approved_at": f"2026-10-{14 + number:02d}T16:00:00+00:00",
            "commit": commits[number - 1],
            "event_id": f"evt-{number}",
        }
        for number, content in enumerate(earlier, start=1)
    ]
    approvals.append(
        {
            "revision": tip_revision,
            "approved_hash": package_hash(tip),
            "approver": POLICY,
            "approved_at": TIP_APPROVED_AT,
            "commit": tip_commit,
            "event_id": TIP_EVENT,
        }
    )
    lineage = {
        "package_id": PACKAGE_ID,
        "current_state": "approved",
        "revisions": [{"revision": a["revision"], "hash": a["approved_hash"]} for a in approvals],
        "approvals": approvals,
    }
    _commit(origin, "lineage.yaml", lineage)

    clone = tmp_path / "clone"
    _git(
        tmp_path,
        "clone",
        "--quiet",
        "--depth",
        "1",
        "--single-branch",
        "--branch",
        "main",
        f"file://{origin}",
        str(clone),
    )
    directory = clone / "packages" / PACKAGE_ID
    chain = [
        {
            "event_id": a["event_id"],
            "timestamp": a["approved_at"],
            "source": {"ref": PACKAGE_ID},
            "evidence": [{k: a[k] for k in ("approved_hash", "revision", "approver", "commit")}],
        }
        for a in approvals
    ]
    chain.extend(unlisted_events)

    def verify(
        path: Path,
        package_id: str,
        approved_hash: str,
        revision: object,
        stated: Any,
        read: Callable[[], Any],
    ) -> VerifiedApproval:
        read()
        return VerifiedApproval(POLICY, TIP_APPROVED_AT, TIP_EVENT, tip_commit)

    monkeypatch.setattr(package_sources, "_verify_current_approval", verify)
    monkeypatch.setattr(package_sources, "_verified_package_approval_events", lambda: chain)
    emitted = load_package_intake_payload(
        directory, source_repository="AlobarQuest/intent-packages"
    )
    payload = json.loads(json.dumps(emitted))
    return (
        payload,
        directory,
        RegistryEntry(carrier.REGISTRY, carrier.REGISTRY_COMMIT, row),
        commits,
    )


def _last_earlier(payload: dict[str, Any]) -> dict[str, Any]:
    (entry,) = [e for e in payload["earlier_approvals"] if e["role"] == "last_earlier"]
    return entry


# ---- through a real clone and the real emitter ----------------------------------------------


@pytest.mark.parametrize("tip_revision", [2, 3])
def test_an_honest_reissue_passes_with_n_1_fetched_into_the_shallow_clone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tip_revision: int
) -> None:
    """The control: the clone lacks N-1's commit, the emitter fetches it, and the carrier passes."""
    payload, directory, found, commits = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=tip_revision
    )
    entry = _last_earlier(payload)
    assert entry["revision"] == tip_revision - 1
    assert package_hash(entry["content"]) == entry["approved_hash"]
    # The anchor is the approval before the tip: the tip's own event is never counted.
    assert payload["newest_other_approval"] == {
        "revision": tip_revision - 1,
        "event_id": f"evt-{tip_revision - 1}",
        "reason": None,
    }
    checked = standing.check(payload, directory, lambda credential_id: found)
    assert isinstance(checked, standing.Checked), checked
    # The observation names the events relied on, never the content read.
    assert all("content" not in e for e in checked.observation["facts"]["earlier_approvals"])


def test_the_emitter_fetches_n_1_s_commit_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What makes the fetch necessary: a `--depth 1` clone holds only `main`'s commit. The emitter
    fetches revision N-1's approval commit by sha, and nothing else: revision 1's isn't read."""
    _, directory, _, commits = _through_the_emitter(tmp_path, monkeypatch, tip_revision=3)
    first, previous = commits
    fresh = tmp_path / "fresh"
    _git(tmp_path, "clone", "--quiet", "--depth", "1", f"file://{tmp_path / 'origin'}", str(fresh))
    assert not _has(fresh, first) and not _has(fresh, previous)
    assert _has(directory, previous) and not _has(directory, first)


def _has(checkout: Path, commit: str) -> bool:
    found = subprocess.run(
        ["git", "-C", str(checkout), "cat-file", "-e", f"{commit}^{{commit}}"],
        capture_output=True,
        env=GIT_ENV,
        check=False,
    )
    return found.returncode == 0


@pytest.mark.parametrize("tip_revision", [2, 3])
def test_the_swap_refuses_at_the_content_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tip_revision: int
) -> None:
    """The Opus review of 18c68728, steps 1 to 6: every approval is the real one and verified,
    and the tip equals forged content X apart from the allowed fields. The verified N-1 content
    differs from the tip in `constraints`, so `proposer_revised` refuses."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=tip_revision, forge=True
    )
    assert all(entry["verified"] is True for entry in payload["earlier_approvals"])
    refused = standing.check(payload, directory, lambda credential_id: found)
    assert refused == (
        "the carry form refused: proposer_revised "
        "(the tip differs from the approved revision in constraints)"
    )


N_1_NOT_A_PERSON = (
    "the revision before the tip wasn't approved by a named person, so there is no "
    "person-approved content to compare the tip with"
)


def test_n_1_approved_by_the_policy_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reissue over an earlier policy-approved reissue refuses, so it goes to a person. The
    policy's chain event is appended before its carry and stands when that carry refuses, so its
    content isn't known to be one any carry passed (the following test)."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=3, last_earlier_approver=POLICY
    )
    assert _last_earlier(payload)["approver"] == POLICY
    assert _last_earlier(payload)["verified"] is True
    assert standing.check(payload, directory, lambda c: found) == N_1_NOT_A_PERSON


def test_a_policy_approved_forgery_doesn_t_seed_the_next_reissue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The swap at revision 2 refuses at the carry, but the cycle has already appended the
    policy's chain event for forged content. Revision 3, equal to that content apart from the
    allowed fields, must not carry by building on it."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=3, last_earlier_approver=POLICY, forged_n_1=True
    )
    assert _last_earlier(payload)["verified"] is True
    assert standing.check(payload, directory, lambda c: found) == N_1_NOT_A_PERSON


def test_a_commit_missing_from_the_clone_and_origin_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The verified approval names a commit nothing holds: the emitter states why it read no
    content, and the carrier refuses with that reason, never passes."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=3, last_earlier_commit="f" * 40
    )
    entry = _last_earlier(payload)
    assert entry["verified"] is True and "content" not in entry
    refused = standing.check(payload, directory, lambda credential_id: found)
    assert refused == (
        f"{CONTENT_REFUSAL} (the approval's commit isn't in the checkout and wasn't fetched)"
    )


def test_a_commit_without_the_package_file_refuses_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The verified approval names a real commit that holds no `package.yaml` for the package."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=3, last_earlier_at_root=True
    )
    assert "content" not in _last_earlier(payload)
    assert standing.check(payload, directory, lambda credential_id: found) == (
        f"{CONTENT_REFUSAL} (the package file isn't at the approval's commit)"
    )


def test_a_full_clone_is_never_made_shallow(tmp_path: Path) -> None:
    """A person's full clone lacking the commit is refused by name and stays a full clone, even
    though its origin would serve the commit by sha."""
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(origin, "init", "--quiet", "-b", "main")
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    _git(origin, "commit", "--quiet", "--allow-empty", "-m", "root")
    full = tmp_path / "full"
    _git(tmp_path, "clone", "--quiet", f"file://{origin}", str(full))
    _git(origin, "checkout", "--quiet", "-b", "later")
    _git(origin, "commit", "--quiet", "--allow-empty", "-m", "later")
    later = _git(origin, "rev-parse", "HEAD")
    with pytest.raises(package_sources.PackageSourceError) as refused:
        package_sources._content_at(full, later)
    assert str(refused.value) == "the approval's commit isn't in the checkout and wasn't fetched"
    assert _git(full, "rev-parse", "--is-shallow-repository") == "false"


def test_a_package_file_that_doesn_t_parse_refuses_with_a_fixed_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parser's message quotes the file, so the reason is fixed, never the parser's text."""
    payload, directory, _, commits = _through_the_emitter(tmp_path, monkeypatch, tip_revision=2)
    monkeypatch.setattr(
        package_sources,
        "_git_read",
        lambda checkout, *args: "key: [unclosed quoted-file-text\n" if args[0] == "show" else "",
    )
    with pytest.raises(package_sources.PackageSourceError) as refused:
        package_sources._content_at(directory, commits[-1])
    assert str(refused.value) == "the package file at the approval's commit isn't one YAML mapping"


def test_a_verified_entry_without_content_or_reason_still_names_a_cause(tmp_path: Path) -> None:
    built = carrier._reissue()
    _last_earlier(built[2]).pop("content")
    assert _carry(tmp_path, built) == f"{CONTENT_REFUSAL} (the emitter stated no reason)"


@pytest.mark.parametrize(
    "commit", ["--upload-pack=touch pwned", "F" * 40, "a" * 39, "HEAD"], ids=str
)
def test_only_a_full_hash_reaches_git(tmp_path: Path, commit: str) -> None:
    """A lineage commit is the writer's word: anything but 40 lowercase hex is refused unread."""
    with pytest.raises(package_sources.PackageSourceError) as refused:
        package_sources._content_at(tmp_path, commit)
    assert str(refused.value) == "the approval's commit isn't a full commit hash"
    assert not (tmp_path / "pwned").exists()


# ---- the content's own refusals, from the passing payload -----------------------------------


def _over(
    approved: dict[str, Any], tip: dict[str, Any], row: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], RegistryEntry]:
    """A policy-approved tip over revision 1 `approved` (Devon's, verified), with `approved` as
    the content the emitter read at its commit."""
    lineage = reissue_fixtures._lineage(approved, tip)
    carried, _ = reissue_fixtures._carried(tip, lineage)
    package = {**tip, "status": "approved"}
    approval = carried["approvals"][-1]
    payload = {
        **carrier._payload(package, carrier._record()),
        "approved_by": approval["approver"],
        "approved_at": approval["approved_at"],
        "approval_event_id": approval["event_id"],
        "approval_ledger_commit": approval["commit"],
        "earlier_approvals": carrier._earlier_entries(carried, package["revision"], approved),
        "newest_other_approval": carrier._newest_other(carried, approval["event_id"]),
    }
    return package, carried, payload, RegistryEntry(carrier.REGISTRY, carrier.REGISTRY_COMMIT, row)


def _carry(tmp_path: Path, built: tuple[Any, ...]) -> standing.Checked | str:
    package, lineage, payload, found = built
    return carrier._check_reissue(tmp_path, package, lineage, payload, found)


def test_the_passing_payload_passes(tmp_path: Path) -> None:
    assert isinstance(_carry(tmp_path, carrier._reissue()), standing.Checked)


@pytest.mark.parametrize(
    "change",
    [
        lambda entry: entry.pop("content"),
        lambda entry: entry.update(content=None),
        lambda entry: entry.update(content=[]),
        lambda entry: entry.update(content="package.yaml"),
    ],
    ids=["missing", "null", "list", "string"],
)
def test_content_that_isn_t_a_mapping_refuses(
    tmp_path: Path, change: Callable[[dict[str, Any]], None]
) -> None:
    built = carrier._reissue()
    change(_last_earlier(built[2]))
    refused = _carry(tmp_path, built)
    assert isinstance(refused, str) and refused.startswith(CONTENT_REFUSAL)


def test_content_edited_by_one_field_after_the_emitter_read_it_refuses(tmp_path: Path) -> None:
    built = carrier._reissue()
    _last_earlier(built[2])["content"]["title"] += " (edited)"
    assert _carry(tmp_path, built) == (
        "the content stated for the revision before the tip doesn't hash to its verified approval"
    )


def test_content_hashing_right_but_another_package_s_refuses(tmp_path: Path) -> None:
    """The verified approval is of another credential's revision 1 (its hash, at its commit), so
    the hash binds and only the comparison with the tip sees it."""
    row = reissue_fixtures._real_row(OPERATOR)
    other = reissue_fixtures._approved(reissue_fixtures._real_row("orchestrator-observer-bearer"))
    tip = reissue_fixtures._tip(reissue_fixtures._approved(row))
    refused = _carry(tmp_path, _over(other, tip, row))
    assert isinstance(refused, str)
    assert refused.startswith("the carry form refused: proposer_revised (")
    assert "package_id" in refused


def test_content_whose_revision_isn_t_n_1_refuses(tmp_path: Path) -> None:
    row = reissue_fixtures._real_row(OPERATOR)
    approved = {**reissue_fixtures._approved(row), "revision": 5}
    tip = reissue_fixtures._tip(reissue_fixtures._approved(row))
    assert _carry(tmp_path, _over(approved, tip, row)) == (
        "the carry form refused: proposer_revised "
        "(the package at the approval's commit isn't the approved revision)"
    )


def test_a_written_copy_the_verified_n_1_didn_t_list_refuses(tmp_path: Path) -> None:
    """The row and the tip both gain a copy, so only the comparison with N-1 can see it."""
    row = reissue_fixtures._real_row(OPERATOR)
    widened = copy.deepcopy(row)
    widened["consumer"].append(
        {"kind": "gh-actions-secret", "repo": "AlobarQuest/example", "name": "ORCH_TOKEN"}
    )
    approved = reissue_fixtures._approved(widened)
    approved["profile_fields"]["destinations"] = reissue_fixtures._approved(row)["profile_fields"][
        "destinations"
    ]
    tip = reissue_fixtures._tip(reissue_fixtures._approved(widened))
    assert _carry(tmp_path, _over(approved, tip, widened)) == (
        "the carry form refused: no_new_copy (the tip adds a written copy: gh-actions-secret)"
    )


# ---- the JSON round trip --------------------------------------------------------------------


def test_the_round_trip_keeps_the_emitter_s_hash() -> None:
    """The payload crosses a process as JSON: ints, `None`, bools and key order survive with the
    hash unchanged, and a float is refused by both hashers rather than rounded."""
    content = reissue_fixtures._approved(reissue_fixtures._real_row(OPERATOR))
    content = {
        **dict(reversed(list(content.items()))),
        "follow_up": None,
        "extra": {"n": 7, "flag": False, "items": [1, None, "x"]},
    }
    tripped = json.loads(json.dumps(content))
    assert package_hash(tripped) == package_sources.canonical_package_hash(content)
    with pytest.raises(CanonicalError):
        package_hash(json.loads(json.dumps({**content, "ratio": 0.5})))
    with pytest.raises(package_sources.PackageSourceError):
        package_sources.canonical_package_hash({**content, "ratio": 0.5})


# ---- the anchor: no other verified approval at or above the tip (ADR-0055 amendment 39) ------


def _event(revision: object, *, ref: str = PACKAGE_ID, approver: str = "devon") -> dict[str, Any]:
    """A verified `package.approved` event the lineage doesn't list."""
    return {
        "event_id": f"evt-unlisted-{ref}-{revision}-{approver}",
        "timestamp": "2026-11-20T16:00:00+00:00",
        "source": {"ref": ref},
        "evidence": [
            {
                "approved_hash": "e" * 64,
                "revision": revision,
                "approver": approver,
                "commit": "e" * 40,
            }
        ],
    }


def test_a_tip_below_a_deleted_later_approval_refuses_at_the_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1, the lowered N: Devon approved revision 4, a writer deleted that approval from the
    lineage and built revision 3 on Devon's revision 2. The tip, revision 1 and revision 2 each
    match a real verified event, so only the chain's revision 4 refuses it."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=3, unlisted_events=(_event(4),)
    )
    assert all(entry["verified"] is True for entry in payload["earlier_approvals"])
    assert payload["newest_other_approval"]["revision"] == 4
    assert standing.check(payload, directory, lambda c: found) == (
        "the chain holds an approval of revision 4 of the package, not below the tip's revision 3"
    )


@pytest.mark.parametrize("approver", ["devon", POLICY])
def test_another_approval_of_the_tip_s_own_revision_refuses_at_the_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, approver: str
) -> None:
    """The same-revision swap: Devon approved revisions 1 to 3, a writer dropped revision 3's
    approval and built a new revision 3 on revision 2, which the policy approved. The policy's
    own event equals the tip, so the anchor is at or above, never only above. With `POLICY`,
    the same refusal holds when one revision's approval was emitted twice (the crash window
    between intent-packages' emit and its lineage write): it goes to a person."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=3, unlisted_events=(_event(3, approver=approver),)
    )
    assert standing.check(payload, directory, lambda c: found) == (
        "the chain holds an approval of revision 3 of the package, not below the tip's revision 3"
    )


def test_another_package_s_later_approval_doesn_t_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload, directory, found, _ = _through_the_emitter(
        tmp_path,
        monkeypatch,
        tip_revision=3,
        unlisted_events=(_event(9, ref="rotation-orchestrator-observer-bearer"),),
    )
    assert payload["newest_other_approval"]["revision"] == 2
    assert isinstance(standing.check(payload, directory, lambda c: found), standing.Checked)


@pytest.mark.parametrize("revision", [True, "4", None, 4.0], ids=repr)
def test_an_event_of_the_package_with_no_orderable_revision_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, revision: object
) -> None:
    """Never skipped: an event the emitter can't order could be a later approval."""
    payload, directory, found, _ = _through_the_emitter(
        tmp_path, monkeypatch, tip_revision=2, unlisted_events=(_event(revision),)
    )
    assert payload["newest_other_approval"]["revision"] is None
    assert standing.check(payload, directory, lambda c: found) == (
        "the chain's newest other approval of the package has no revision to order "
        "(an approval event for the package names no orderable revision)"
    )


def test_a_chain_that_can_t_be_read_states_why_and_refuses_nothing() -> None:
    def unread() -> list[dict[str, Any]]:
        raise package_sources.PackageSourceError("approval verification failed: no answer")

    assert package_sources._newest_other_approval(PACKAGE_ID, TIP_EVENT, unread) == {
        "revision": None,
        "event_id": None,
        "reason": "approval verification failed: no answer",
    }


ANCHOR_UNSTATED = "the payload states no newest other approval the emitter read"


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        (lambda p: p.pop("newest_other_approval"), ANCHOR_UNSTATED),
        (lambda p: p.update(newest_other_approval=None), ANCHOR_UNSTATED),
        (lambda p: p.update(newest_other_approval=[1, "evt-1"]), ANCHOR_UNSTATED),
        (
            lambda p: p["newest_other_approval"].update(revision="1"),
            "the chain's newest other approval of the package has no revision to order "
            "(the emitter stated no reason)",
        ),
        (
            lambda p: p["newest_other_approval"].update(revision=True),
            "the chain's newest other approval of the package has no revision to order "
            "(the emitter stated no reason)",
        ),
        (
            lambda p: p["newest_other_approval"].update(
                revision=None, reason="no other approval event names the package"
            ),
            "the chain's newest other approval of the package has no revision to order "
            "(no other approval event names the package)",
        ),
        (
            lambda p: p["newest_other_approval"].update(event_id=p["approval_event_id"]),
            "the newest other approval the emitter stated is the tip's own",
        ),
    ],
    ids=["missing", "null", "list", "string", "bool", "none-with-reason", "the-tip-s-own"],
)
def test_an_anchor_the_carrier_can_t_order_refuses(
    tmp_path: Path, change: Callable[[dict[str, Any]], None], refusal: str
) -> None:
    built = carrier._reissue()
    change(built[2])
    assert _carry(tmp_path, built) == refusal
