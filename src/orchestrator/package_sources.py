from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import yaml

from orchestrator import factory_chain_read


class PackageSourceError(Exception):
    pass


_HUMAN_OPERATOR_PROFILE = "human-operator-v1"

# The approver a package revision carries when a standing policy approved it rather than
# a person (ADR-0028). Written by `intent_packages.approval_policy`, one repository over;
# the version it carries is the schema version of the artifact that decided.
_POLICY_APPROVER_RE: Final = re.compile(r"^policy:[a-z0-9][a-z0-9-]*@v[1-9][0-9]*$")
_CHAIN_VERIFY_TIMEOUT_SECONDS = 30
_EXECUTABLE_INTAKE_STATE = "approved"
_PROTOCOL_FIXTURE_STATE = "closed"
# An earlier approval's fields as the payload states them, the ones the tip's event is matched on,
# and the one profile whose later revisions state them. The work carrier's copies are held equal
# by `tests/work_carrier/test_standing.py`.
_APPROVAL_FIELDS: Final = ("revision", "approver", "approved_hash", "commit", "event_id")
_EARLIER_ROLES: Final = ("revision_1", "last_earlier")
_ROTATION_PROFILE: Final = "non-software-operational"
# A lineage approval's `commit` is the writer's word until git reads it, so only a full lowercase
# hash reaches a git argument: anything else (one starting `-` is an option) is refused unread.
_COMMIT_RE: Final = re.compile(r"^[0-9a-f]{40}$")
_GIT_READ_TIMEOUT_SECONDS: Final = 30


@dataclass(frozen=True)
class VerifiedApproval:
    approved_by: str
    approved_at: str
    approval_event_id: str
    approval_ledger_commit: str


class _NoDatesLoader(yaml.SafeLoader):
    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None,
                    None,
                    f"duplicate key {key!r} in mapping",
                    node.start_mark,
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


_NoDatesLoader.yaml_implicit_resolvers = {
    ch: [(tag, regexp) for (tag, regexp) in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def canonical_package_hash(package: Mapping[str, object]) -> str:
    core = dict(package)
    core.pop("status", None)
    return hashlib.sha256(_canon(core).encode("utf-8")).hexdigest()


def _canon(value: object) -> str:
    if value is None or value is True or value is False:
        return {None: "null", True: "true", False: "false"}[value]
    if isinstance(value, float):
        raise PackageSourceError("floats are not allowed in intent packages")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return _canon_str(value)
    if isinstance(value, list):
        return "[" + ",".join(_canon(item) for item in value) + "]"
    if isinstance(value, Mapping):
        items = sorted(value.items(), key=lambda item: item[0].encode("utf-16-be"))
        return "{" + ",".join(f"{_canon_str(key)}:{_canon(item)}" for key, item in items) + "}"
    raise PackageSourceError(f"unhashable type in package: {type(value).__name__}")


def _canon_str(value: str) -> str:
    out = ['"']
    for char in value:
        if char == '"':
            out.append('\\"')
        elif char == "\\":
            out.append("\\\\")
        elif char == "\b":
            out.append("\\b")
        elif char == "\f":
            out.append("\\f")
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 0x20:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PackageSourceError(f"could not read {path.name}: {exc}") from exc
    return _parse_yaml(text, path.name)


def _parse_yaml(text: str, name: str) -> dict[str, Any]:
    try:
        docs = list(yaml.load_all(text, Loader=_NoDatesLoader))
    except yaml.YAMLError as exc:
        raise PackageSourceError(f"invalid YAML in {name}: {exc}") from exc
    if len(docs) != 1:
        raise PackageSourceError(f"{name} must contain exactly one YAML document")
    value = docs[0]
    if not isinstance(value, dict):
        raise PackageSourceError(f"{name} must contain a mapping")
    return value


def _resolve_source_path(path: Path) -> Path:
    try:
        return path.resolve(strict=True)
    except OSError as exc:
        raise PackageSourceError(f"could not resolve source path {path}: {exc}") from exc


def _git_head(path: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "git rev-parse HEAD failed"
        raise PackageSourceError(f"could not read git provenance for {path}: {detail}")
    commit = result.stdout.strip()
    if not commit:
        raise PackageSourceError(f"could not read git provenance for {path}: empty git HEAD")
    return commit


def _intent_packages_src() -> Path | None:
    sibling = Path(__file__).resolve().parents[2].parent / "intent-packages" / "src"
    return sibling if sibling.is_dir() else None


def _verify_with_intent_packages_cli(path: Path) -> bool | None:
    sibling_src = _intent_packages_src()
    if sibling_src is None:
        return None
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        f"{sibling_src}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(sibling_src)
    )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "intent_packages", "verify-approval", str(path)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
    except OSError:
        return None
    return result.returncode == 0


def _security_registry_dir() -> Path | None:
    env_dir = os.environ.get("SECURITY_STANDARDS_DIR")
    if env_dir:
        candidate = Path(env_dir) / "registry"
        return candidate if candidate.is_dir() else None
    candidate = Path.home() / "Projects" / "security-standards" / "registry"
    return candidate if candidate.is_dir() else None


def _is_human_operator(agent_id: str) -> bool:
    registry_dir = _security_registry_dir()
    if registry_dir is None:
        return False
    agent_path = registry_dir / "agents" / f"{agent_id}.yaml"
    if not agent_path.is_file():
        return False
    data = _read_yaml(agent_path)
    return data.get("authority_profile") == _HUMAN_OPERATOR_PROFILE


def _is_recognised_approver(approver: str) -> bool:
    """A human operator, or a standing approval policy (ADR-0028).

    THE POLICY ARM RECOGNISES A SHAPE; IT PROVES NOTHING BY ITSELF. Everything that
    actually establishes the approval happened is unchanged and still required below: the
    sibling `intent_packages verify-approval` run against the checkout, the factory-events
    chain verifying, and a `package.approved` event carrying this exact hash and revision.
    A lineage entry naming a policy that never approved anything fails all three.

    The literal is spelled here rather than imported, for the reason every cross-repo
    literal in this repository is: the writer lives in `AlobarQuest/intent-packages`
    (`intent_packages.approval_policy`) and nothing here may import it. Both sides carry a
    test naming the shape, so a rename on one side reddens a test rather than silently
    refusing every policy-approved intake.
    """
    return _is_human_operator(approver) or _POLICY_APPROVER_RE.match(approver) is not None


def _security_standards_dir() -> Path | None:
    env_dir = os.environ.get("SECURITY_STANDARDS_DIR")
    if env_dir:
        candidate = Path(env_dir)
        return candidate if candidate.is_dir() else None
    candidate = Path.home() / "Projects" / "security-standards"
    return candidate if candidate.is_dir() else None


def _security_standards_env() -> dict[str, str]:
    sec_std_dir = _security_standards_dir()
    if sec_std_dir is None:
        raise _approval_refused("security-standards checkout is unavailable")
    src_dir = sec_std_dir / "src"
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        f"{src_dir}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else str(src_dir)
    )
    return env


def _matching_event_evidence(
    evidence: object,
    *,
    approved_hash: str,
    revision: int,
    approver: str,
    commit: str,
) -> bool:
    if not isinstance(evidence, list):
        return False
    return any(
        isinstance(item, dict)
        and item.get("approved_hash") == approved_hash
        and item.get("revision") == revision
        and item.get("approver") == approver
        and item.get("commit") == commit
        for item in evidence
    )


def _database_package_approval_events() -> list[dict[str, Any]]:
    """Verify the database chain and read its `package.approved` events in one snapshot.

    The walk runs in `orchestrator.factory_chain_read`, under this interpreter with
    security-standards' `src` on its path, so the verify and the events matched below come from
    one read-only repeatable-read transaction (ADR-0055 amendment 24 item 8). The read password
    and the three settings reach it through the environment, never argv. Its one JSON record is
    captured, never relayed to this process's stdout, which `emit-intake-payload` reserves for
    the payload the carrier parses.
    Anything but a verified walk refuses, and the child's stderr isn't relayed either.
    """
    env = _security_standards_env()
    try:
        result = subprocess.run(
            [sys.executable, "-m", "orchestrator.factory_chain_read"],
            capture_output=True,
            text=True,
            env=env,
            timeout=_CHAIN_VERIFY_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _approval_refused(
            f"factory event database chain could not be read ({type(exc).__name__})"
        ) from exc
    try:
        record = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise _approval_refused("factory event database chain read gave no answer") from exc
    if not isinstance(record, dict):
        raise _approval_refused("factory event database chain read gave no answer")
    if (
        result.returncode != factory_chain_read.VERIFIED
        or record.get("outcome") != factory_chain_read.VERIFIED_OUTCOME
    ):
        raise _approval_refused(_database_refusal_cause(record))
    events = record.get("package_approved")
    if not isinstance(events, list):
        raise _approval_refused("factory event database chain read gave no answer")
    return [event for event in events if isinstance(event, dict)]


def _database_refusal_cause(record: Mapping[str, Any]) -> str:
    if record.get("outcome") == "broken":
        return f"factory event database chain did not verify past seq {record.get('seq')}"
    error_type = record.get("error_type")
    if isinstance(error_type, str) and error_type.isidentifier():
        return f"factory event database chain could not be read ({error_type})"
    return "factory event database chain could not be read"


def _verified_package_approval_events() -> list[dict[str, Any]]:
    """The verified database chain's `package.approved` events.

    The chain of record is the factory-events database (ADR-0059 amendment 7 act 5), read only
    under the read password, and any error refuses (ADR-0055 amendment 24 items 8 and 10). The
    append role can't read the chain, so the append password alone refuses. A set retired
    whole-DSN variable refuses by name (amendment 26 item 5). With no read password, the read
    refuses by name: there is no file chain to fall back to.
    """
    # FE-1's chain variables (security-standards `factory_events.chain`), spelled as literals so
    # `test_intent_edges` reads them. No value is ever logged or put in a message.
    retired = {
        "FACTORY_EVENTS_APPEND_DSN": os.environ.get("FACTORY_EVENTS_APPEND_DSN"),
        "FACTORY_EVENTS_READ_DSN": os.environ.get("FACTORY_EVENTS_READ_DSN"),
        "FACTORY_EVENTS_IMPORT_DSN": os.environ.get("FACTORY_EVENTS_IMPORT_DSN"),
    }
    for name, value in retired.items():
        if value:
            raise _approval_refused(
                f"{name} is retired: set the role's password and the DB settings"
            )
    if os.environ.get("FACTORY_EVENTS_READ_PASSWORD"):
        return _database_package_approval_events()
    if os.environ.get("FACTORY_EVENTS_APPEND_PASSWORD"):
        raise _approval_refused(
            "FACTORY_EVENTS_APPEND_PASSWORD is set but FACTORY_EVENTS_READ_PASSWORD isn't: "
            "the append role can't read the chain"
        )
    raise _approval_refused(
        "FACTORY_EVENTS_READ_PASSWORD is unset: the factory-events database is the chain"
    )


def _approval_event_to_verified(
    event: Mapping[str, Any],
    *,
    package_id: str,
    approved_hash: str,
    revision: int,
    approver: str,
    commit: str,
    event_id: str,
) -> VerifiedApproval | None:
    if event.get("event_id") != event_id:
        return None
    source = event.get("source")
    if not isinstance(source, dict) or source.get("ref") != package_id:
        return None
    if not _matching_event_evidence(
        event.get("evidence"),
        approved_hash=approved_hash,
        revision=revision,
        approver=approver,
        commit=commit,
    ):
        return None
    approved_at = event.get("timestamp")
    if not isinstance(approved_at, str) or not approved_at:
        return None
    return VerifiedApproval(
        approved_by=approver,
        approved_at=approved_at,
        approval_event_id=event_id,
        approval_ledger_commit=commit,
    )


def _approval_refused(cause: str) -> PackageSourceError:
    return PackageSourceError(f"approval verification failed: {cause}")


def _verified_approval_from_events(
    events: list[dict[str, Any]],
    *,
    package_id: str,
    approved_hash: str,
    revision: int,
    approver: str,
    commit: str,
    event_id: str,
) -> VerifiedApproval:
    for event in events:
        verified = _approval_event_to_verified(
            event,
            package_id=package_id,
            approved_hash=approved_hash,
            revision=revision,
            approver=approver,
            commit=commit,
            event_id=event_id,
        )
        if verified is not None:
            return verified
    raise _approval_refused("no matching package.approved event")


def _verify_current_approval(
    path: Path,
    package_id: str,
    approved_hash: str,
    revision: object,
    approval: Mapping[str, Any],
    chain: Callable[[], list[dict[str, Any]]] | None = None,
) -> VerifiedApproval:
    approver = approval.get("approver")
    commit = approval.get("commit")
    event_id = approval.get("event_id")
    if not isinstance(revision, int):
        raise _approval_refused("revision is not an integer")
    if not isinstance(approver, str) or not _is_recognised_approver(approver):
        raise _approval_refused("approver is not recognised")
    if not isinstance(commit, str) or not commit:
        raise _approval_refused("approval commit is empty")
    if not isinstance(event_id, str) or not event_id:
        raise _approval_refused("approval event id is empty")
    sibling_verification = _verify_with_intent_packages_cli(path)
    if sibling_verification is None:
        raise _approval_refused("intent-packages checkout is unavailable")
    if not sibling_verification:
        raise _approval_refused("intent-packages verify-approval failed")
    return _verified_approval_from_events(
        (chain or _verified_package_approval_events)(),
        package_id=package_id,
        approved_hash=approved_hash,
        revision=revision,
        approver=approver,
        commit=commit,
        event_id=event_id,
    )


class _ChainRead:
    """The verified chain's events, read once per emitted payload and shared by every approval
    the payload states, so stating earlier approvals adds no chain read."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] | None = None

    def __call__(self) -> list[dict[str, Any]]:
        if self._events is None:
            self._events = _verified_package_approval_events()
        return self._events


def _earlier_approvals(
    package_id: str,
    revision: object,
    approvals: object,
    chain: Callable[[], list[dict[str, Any]]],
    *,
    checkout: Path,
) -> list[dict[str, object]]:
    """ADR-0055 amendment 39 (HQ's call on D-88's R1 and R2): revision 1's approval and revision
    N-1's (the last before the tip, N the tip's revision), each as the lineage states it and
    whether a verified `package.approved` event backs it, by the tip's rules (approver, hash,
    revision, commit and event id). A verified N-1 entry also carries revision N-1's package
    content, read from `checkout`'s git at the approval's commit (`_content_at`), which the
    carrier hashes against the verified `approved_hash` and compares with the tip (fix round 2 on
    #839). The emitter refuses nothing here: a policy-approved reissue is refused by its reader
    (the work carrier) when either entry is unbacked or N-1's content is missing, and no other
    intake reads them."""
    listed = approvals if isinstance(approvals, list) else []
    numbered = [
        item
        for item in listed
        if isinstance(item, dict)
        and isinstance(item.get("revision"), int)
        and not isinstance(item.get("revision"), bool)
    ]
    first = [item for item in numbered if item["revision"] == 1]
    # Revision N-1's, never merely the last listed: with N-1's approval deleted, revision 1's
    # would otherwise stand in for it (fix round 1 on #839).
    previous = revision - 1 if isinstance(revision, int) else None
    latest = [item for item in numbered if item["revision"] == previous]
    first_entry, latest_entry = (
        _earlier_entry(role, package_id, candidates, chain)
        for role, candidates in zip(_EARLIER_ROLES, (first, latest), strict=True)
    )
    if latest_entry["verified"] is True:
        try:
            latest_entry["content"] = _content_at(checkout, str(latest_entry["commit"]))
        except PackageSourceError as error:
            latest_entry["content_reason"] = str(error)
    return [first_entry, latest_entry]


def _newest_other_approval(
    package_id: str, tip_event_id: str, chain: Callable[[], list[dict[str, Any]]]
) -> dict[str, object]:
    """The highest revision any verified `package.approved` event for the package names, other
    than the tip's own event, and that event's id (ADR-0055 amendment 39, the anchor). An event
    is the package's by `source.ref`, as the approval matchers read it, and names the revisions
    of its evidence items. The work carrier refuses a reissue unless this is below the tip's
    revision, so a tip can't stand on content a later approval superseded. An event whose
    revision can't be ordered is stated without one, so the carrier refuses rather than skips
    it. The emitter refuses nothing here: a missing or unorderable answer carries its reason."""
    try:
        events = chain()
    except PackageSourceError as error:
        return {"revision": None, "event_id": None, "reason": str(error)}
    newest: tuple[int, object] | None = None
    for event in events:
        source = event.get("source")
        event_id = event.get("event_id")
        if not isinstance(source, dict) or source.get("ref") != package_id:
            continue
        if event_id == tip_event_id:
            continue
        evidence = event.get("evidence")
        revisions = [
            item.get("revision")
            for item in (evidence if isinstance(evidence, list) else [])
            if isinstance(item, dict)
        ]
        # `type(...) is int`, never `isinstance`: `True` would order as revision 1.
        numbers = [number for number in revisions if type(number) is int]
        if not revisions or len(numbers) != len(revisions):
            return {
                "revision": None,
                "event_id": event_id,
                "reason": "an approval event for the package names no orderable revision",
            }
        highest = max(numbers)
        if newest is None or highest > newest[0]:
            newest = (highest, event_id)
    if newest is None:
        return {
            "revision": None,
            "event_id": None,
            "reason": "no other approval event names the package",
        }
    return {"revision": newest[0], "event_id": newest[1], "reason": None}


def _content_at(checkout: Path, commit: str) -> dict[str, Any]:
    """The package file in `checkout` (a package directory of an intent-packages clone) as it
    stood at `commit`, parsed as the tip is. The work carrier's clone is shallow, so a commit the
    clone lacks is fetched from its `origin` alone, at depth 1, with the credential and remote
    the clone already used. Every failure is a fixed reason, never git's own text."""
    if not _COMMIT_RE.fullmatch(commit):
        raise PackageSourceError("the approval's commit isn't a full commit hash")
    if _git_read(checkout, "cat-file", "-e", f"{commit}^{{commit}}") is None and (
        # Only into a clone that is already shallow: `fetch --depth` would make a full one
        # shallow, truncating a person's history.
        _git_read(checkout, "rev-parse", "--is-shallow-repository") != "true\n"
        or _git_read(checkout, "fetch", "--quiet", "--depth", "1", "origin", commit) is None
    ):
        raise PackageSourceError("the approval's commit isn't in the checkout and wasn't fetched")
    text = _git_read(checkout, "show", f"{commit}:./package.yaml")
    if text is None:
        raise PackageSourceError("the package file isn't at the approval's commit")
    try:
        return _parse_yaml(text, "package.yaml")
    except PackageSourceError:
        # The parser's message quotes the file; the reason stays fixed.
        raise PackageSourceError(
            "the package file at the approval's commit isn't one YAML mapping"
        ) from None


def _git_read(checkout: Path, *args: str) -> str | None:
    """git's stdout, or `None` for any failure: git's stderr is captured and never relayed, and
    stdout stays the payload's alone."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        result = subprocess.run(
            ["git", "-C", str(checkout), *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=_GIT_READ_TIMEOUT_SECONDS,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return result.stdout if result.returncode == 0 else None


def _earlier_entry(
    role: str,
    package_id: str,
    candidates: list[dict[str, Any]],
    chain: Callable[[], list[dict[str, Any]]],
) -> dict[str, object]:
    if len(candidates) != 1:
        return {"role": role, "verified": False, "reason": "not exactly one approval"}
    approval = candidates[0]
    stated: dict[str, object] = {
        "role": role,
        **{name: approval.get(name) for name in _APPROVAL_FIELDS},
    }
    approver, approved_hash = approval.get("approver"), approval.get("approved_hash")
    commit, event_id = approval.get("commit"), approval.get("event_id")
    if not isinstance(approver, str) or not _is_recognised_approver(approver):
        return {**stated, "verified": False, "reason": "approver is not recognised"}
    if not isinstance(approved_hash, str) or not approved_hash:
        return {**stated, "verified": False, "reason": "approval hash is empty"}
    if not isinstance(commit, str) or not commit:
        return {**stated, "verified": False, "reason": "approval commit is empty"}
    if not isinstance(event_id, str) or not event_id:
        return {**stated, "verified": False, "reason": "approval event id is empty"}
    try:
        _verified_approval_from_events(
            chain(),
            package_id=package_id,
            approved_hash=approved_hash,
            revision=approval["revision"],
            approver=approver,
            commit=commit,
            event_id=event_id,
        )
    except PackageSourceError as error:
        return {**stated, "verified": False, "reason": str(error)}
    return {**stated, "verified": True, "reason": None}


def _matching_approvals(
    approvals: object,
    *,
    approved_hash: str,
    revision: object,
) -> list[dict[str, Any]]:
    if not isinstance(approvals, list):
        raise PackageSourceError("lineage approvals must be a list")
    matching: list[dict[str, Any]] = []
    required = ("revision", "approved_hash", "approver", "approved_at", "commit", "event_id")
    for item in approvals:
        if not isinstance(item, dict):
            raise PackageSourceError("lineage approval entries must be mappings")
        missing = [field for field in required if field not in item]
        if missing:
            raise PackageSourceError(f"lineage approval entry missing {missing[0]}")
        if item.get("revision") == revision and item.get("approved_hash") == approved_hash:
            matching.append(item)
    return matching


def _acceptance_criteria(acceptance: object) -> list[dict[str, object]]:
    if not isinstance(acceptance, list):
        raise PackageSourceError("package acceptance must be a list")
    criteria: list[dict[str, object]] = []
    required = ("id", "condition", "evidence_type", "evidence", "approver")
    for item in acceptance:
        if not isinstance(item, dict):
            raise PackageSourceError("package acceptance entries must be mappings")
        missing = [field for field in required if field not in item]
        if missing:
            raise PackageSourceError(f"package acceptance entry missing {missing[0]}")
        criteria.append(
            {
                "ac_id": item["id"],
                "condition": item["condition"],
                "evidence_type": item["evidence_type"],
                "evidence": item["evidence"],
                "approver": item["approver"],
            }
        )
    return criteria


def _validate_approved_current_state(
    package: Mapping[str, Any],
    lineage: Mapping[str, Any],
) -> None:
    _validate_current_state(
        package,
        lineage,
        expected_state=_EXECUTABLE_INTAKE_STATE,
        error="package current revision is not approved for intake",
    )


def _validate_closed_current_state(
    package: Mapping[str, Any],
    lineage: Mapping[str, Any],
) -> None:
    _validate_current_state(
        package,
        lineage,
        expected_state=_PROTOCOL_FIXTURE_STATE,
        error="package current revision is not closed for protocol fixture intake",
    )


def _validate_current_state(
    package: Mapping[str, Any],
    lineage: Mapping[str, Any],
    *,
    expected_state: str,
    error: str,
) -> None:
    status = package.get("status")
    current_state = lineage.get("current_state")
    if status != current_state:
        raise PackageSourceError("package status does not match lineage current_state")
    if status != expected_state:
        raise PackageSourceError(error)


def load_package_intake_payload(
    path: Path,
    *,
    source_repository: str,
    change_record_id: int | None = None,
    originating_observation_id: str | None = None,
) -> dict[str, object]:
    """The intake payload for an approved package.

    `change_record_id` (ADR-0026) is the one field here that is NOT derived from the package:
    it says what caused the work, and a package cannot know that. It is supplied by whoever
    invokes the emitter -- the carry, from the approved change-manager record it is carrying.

    `originating_observation_id` (ADR-0026 amendment 1) is the second such field and arrives
    the same way, from the same record. It is relayed as the STRING the record carries and is
    not parsed here: this module composes a payload and validates the package, and whether the
    id names an observation is a question only the orchestrator's own database can answer.
    """
    resolved_path = _resolve_source_path(path)
    package = _read_yaml(resolved_path / "package.yaml")
    lineage = _read_yaml(resolved_path / "lineage.yaml")
    _validate_approved_current_state(package, lineage)
    return _load_intake_payload(
        resolved_path,
        package,
        lineage,
        source_repository=source_repository,
        intake_purpose="executable",
        protocol_fixture_only=False,
        change_record_id=change_record_id,
        originating_observation_id=originating_observation_id,
    )


def load_protocol_fixture_intake_payload(
    path: Path,
    *,
    source_repository: str,
) -> dict[str, object]:
    resolved_path = _resolve_source_path(path)
    package = _read_yaml(resolved_path / "package.yaml")
    lineage = _read_yaml(resolved_path / "lineage.yaml")
    _validate_closed_current_state(package, lineage)
    return _load_intake_payload(
        resolved_path,
        package,
        lineage,
        source_repository=source_repository,
        intake_purpose="protocol_fixture",
        protocol_fixture_only=True,
    )


def _load_intake_payload(
    resolved_path: Path,
    package: dict[str, Any],
    lineage: dict[str, Any],
    *,
    source_repository: str,
    intake_purpose: str,
    protocol_fixture_only: bool,
    change_record_id: int | None = None,
    originating_observation_id: str | None = None,
) -> dict[str, object]:
    acceptance_criteria = _acceptance_criteria(package.get("acceptance"))
    revision = package.get("revision")
    approved_hash = canonical_package_hash(package)
    matching_approvals = _matching_approvals(
        lineage.get("approvals"),
        approved_hash=approved_hash,
        revision=revision,
    )
    if not matching_approvals:
        raise PackageSourceError("package revision has no matching approval")
    if len(matching_approvals) != 1:
        raise PackageSourceError("package revision has ambiguous matching approvals")
    approval = matching_approvals[0]
    chain = _ChainRead()
    verified_approval = _verify_current_approval(
        resolved_path,
        str(package["package_id"]),
        approved_hash,
        revision,
        approval,
        chain,
    )
    verification_limitations = {
        "api_recomputes_remote_git_object": False,
        "cli_verified_local_package_hash": True,
        "cli_verified_approval_lineage": True,
    }
    if protocol_fixture_only:
        verification_limitations["protocol_fixture_only"] = True
    enforcement_snapshot: dict[str, Any] = {
        "title": package["title"],
        "outcome": package["outcome"],
        "scope": package["scope"],
        "dependencies": package["dependencies"],
        "profile_fields": package.get("profile_fields"),
        "applicable_standards": package["applicable_standards"],
    }
    # Carried only when the author declared it (WS-P2.18). A `reach: null` key would read as a
    # declaration that reaches nothing, where the truth for every package authored before this
    # field existed is that nobody said. Membership is validated at intake, not here.
    if "reach" in package:
        enforcement_snapshot["reach"] = package["reach"]
    payload: dict[str, object] = {
        "package_id": package["package_id"],
        "source_repository": source_repository,
        "revision": revision,
        "content_hash": approved_hash,
        "source_path": str(resolved_path),
        "source_commit": _git_head(resolved_path),
        "approved_by": verified_approval.approved_by,
        "approved_at": verified_approval.approved_at,
        "approval_event_id": verified_approval.approval_event_id,
        "approval_ledger_commit": verified_approval.approval_ledger_commit,
        "profile": package.get("profile"),
        "status_at_intake": package["status"],
        "intake_purpose": intake_purpose,
        "verification_mode": "caller_attested_cli_verified",
        "verification_limitations": verification_limitations,
        "enforcement_snapshot": enforcement_snapshot,
        "authority": package["authority"],
        "follow_up": package.get("follow_up"),
        "registry_version": 1,
        "acceptance_criteria": acceptance_criteria,
    }
    # OMITTED rather than emitted as null when there is none, for the reason `reach` above is:
    # absent means nobody named a cause, and every payload emitted before ADR-0026 was absent.
    # The intake replay's legacy exemption keys on the key being missing from the stored event,
    # so an unconditional `null` would work too -- but a payload that is byte-identical to what
    # it used to be is a smaller claim than one that is merely equivalent.
    if change_record_id is not None:
        payload["change_record_id"] = change_record_id
    # Omitted on the same terms and for the same reason. Every payload emitted before ADR-0026
    # amendment 1 lacked this key, and the intake replay's legacy exemption keys on the key
    # being missing from the stored event.
    if originating_observation_id is not None:
        payload["originating_observation_id"] = originating_observation_id
    # Stated only for a rotation package's later revision a policy approved, the one shape whose
    # reader builds on an earlier approval (a reissue, ADR-0055 amendment 39); every other
    # payload, a policy-approved bump's among them, is unchanged. The intake route ignores both
    # keys.
    if (
        package.get("profile") == _ROTATION_PROFILE
        and isinstance(revision, int)
        and revision > 1
        and _POLICY_APPROVER_RE.match(verified_approval.approved_by) is not None
    ):
        payload["earlier_approvals"] = _earlier_approvals(
            str(package["package_id"]),
            revision,
            lineage.get("approvals"),
            chain,
            checkout=resolved_path,
        )
        payload["newest_other_approval"] = _newest_other_approval(
            str(package["package_id"]), verified_approval.approval_event_id, chain
        )
    return payload
