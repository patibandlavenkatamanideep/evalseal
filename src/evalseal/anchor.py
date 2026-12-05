"""A local anchor: one file that binds a receipt to its ledger and signature state.

A receipt, the ledger it was sealed into, and the signature over that ledger live in
separate files. An anchor names all three by hash in one small JSON object, so a third
party handed the anchor can check - with no access to the machine that made it - that
the receipt in front of them is the one that was sealed, that the ledger still holds it
in the same position, and whether a key signed that ledger.

## What a local anchor is not

**It is not a timestamp.** `created_at` comes from the clock of whoever ran `evalseal
anchor`, which is exactly as trustworthy as that person. `external_proof` is null here
on purpose: an independent timestamp or transparency-log entry has to come from a party
other than the one being audited, and is the subject of docs/external-anchoring.md.

**It does not prove the eval ran as described.** It proves that these bytes are the
bytes that were anchored, and that they are consistent with the ledger and signature
named. A sealed record of a run that never happened anchors just as well.

## Determinism

Everything except `created_at` is a pure function of the inputs. `subject_digest` is the
hash of the anchor's content with `created_at`, `notes` and `external_proof` left out, so
two anchors of the same receipt and ledger state share it. It is also the single value an
external timestamp authority or transparency log would later attest.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from .ledger import (
    check_record_hash,
    config_fingerprint,
    evaluator_fingerprint,
    load_all,
    verify_chain,
)
from .models import ArtifactProvenance, RunRecord
from .provenance import environment_provenance
from .signing import (
    ALGORITHM,
    load_public_key,
    load_signatures,
    public_key_fingerprint,
    signatures_path,
    verify_signatures,
)

ANCHOR_VERSION = 2
KIND = "evalseal.local-anchor"

# Fields that are about the anchor rather than the thing anchored, and so stay out of
# the subject digest: the clock reading, the prose, and any proof added later.
_UNHASHED = ("created_at", "notes", "external_proofs", "subject_digest")

NOTES = (
    "Local anchor. It binds a receipt to its ledger head and signature state by hash. "
    "created_at is the anchoring machine's own clock and is not an independent "
    "timestamp; external_proof is null because no third party has attested this "
    "anchor. It does not prove the evaluation ran as described."
)


@runtime_checkable
class AnchorBackend(Protocol):
    """A party that can attest a digest existed. EvalSeal is never one of them.

    The value of an external anchor is that it rests on somebody other than whoever is
    being audited, so this project runs no timestamp service, no log and no verifier.
    Backends are adapters onto services that already exist, and the local one attests
    nothing and says so.
    """

    name: str

    def submit(self, subject_digest: str) -> dict:
        """Obtain a proof that `subject_digest` existed. Returns one proof entry."""

    def check(self, subject_digest: str, proof: dict) -> tuple[bool, str]:
        """Re-check a proof. Returns (ok, what this establishes - or why it could not)."""


class LocalBackend:
    """Writes the digest into the anchor and attests nothing.

    Kept because it is honest about the default: an anchor made on your own machine
    binds files together for a third party, and establishes nothing about *when*.
    """

    name = "local"

    def submit(self, subject_digest: str) -> dict:
        return {
            "backend": self.name,
            "id": None,
            "proof": None,
            "established": "nothing about time or custody: this anchor was made by the "
                           "same party that produced the receipt",
        }

    def check(self, subject_digest: str, proof: dict) -> tuple[bool, str]:
        return (True, "local anchor: no external party attested this")


_BACKENDS: dict[str, AnchorBackend] = {"local": LocalBackend()}
_BUILTINS_LOADED = False


def _load_builtin_backends() -> None:
    """Register the adapters that ship with EvalSeal, on first use rather than on import.

    `rfc3161` imports `AnchorError` from this module, so importing it from here at
    module scope made the cycle resolvable only when `anchor` happened to be imported
    first. `from evalseal.rfc3161 import Rfc3161Backend` in a fresh interpreter raised
    `cannot import name 'Rfc3161Backend' from partially initialized module` - and
    `evalseal/__init__` does not import `anchor`, so even importing the package first
    did not save it.

    Deferring to first use breaks the cycle in the direction that caused it: nothing
    here runs until someone asks the registry a question, by which point both modules
    are fully initialised.
    """
    global _BUILTINS_LOADED
    if _BUILTINS_LOADED:
        return
    # Set before importing: a backend whose import fails must not be retried on every
    # call, and must not stop the local backend working.
    _BUILTINS_LOADED = True
    from .rfc3161 import Rfc3161Backend

    # setdefault, so a caller who registered a configured instance first keeps it.
    _BACKENDS.setdefault(Rfc3161Backend.name, Rfc3161Backend())


def register_backend(backend: AnchorBackend) -> None:
    """Add a backend. Adapters for real services register themselves here.

    Process-wide and permanent. For a backend configured with trust supplied for one
    verification, use `temporary_backends` instead - see why there.
    """
    _load_builtin_backends()
    _BACKENDS[backend.name] = backend


@contextmanager
def temporary_backends(*backends: AnchorBackend) -> Iterator[None]:
    """Register backends for one block, then put the registry back as it was.

    `register_backend` mutates a module-global dict that never gets cleaned up. The
    CLI used it to apply the trust root a verifier passed with `--tsa-ca`, which left
    that root configured for every later call in the same process. In a CLI that exits
    straight after, that is invisible; in a test suite, or any program that verifies
    more than one anchor, a root supplied for one verification silently decides the
    next one's result, and a proof can appear verified against a root its verifier
    never chose.
    """
    _load_builtin_backends()
    saved = dict(_BACKENDS)
    try:
        for backend in backends:
            _BACKENDS[backend.name] = backend
        yield
    finally:
        _BACKENDS.clear()
        _BACKENDS.update(saved)


def get_backend(name: str) -> AnchorBackend:
    _load_builtin_backends()
    if name not in _BACKENDS:
        raise AnchorError(
            f"unknown anchor backend {name!r}; available: {', '.join(sorted(_BACKENDS))}")
    return _BACKENDS[name]


def available_backends() -> list[str]:
    _load_builtin_backends()
    return sorted(_BACKENDS)


class AnchorError(ValueError):
    """The inputs cannot be anchored, or the anchor file itself is unusable."""


def _sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def subject_digest(anchor: dict) -> str:
    """Hash of everything an anchor asserts, excluding fields about the anchor itself."""
    return _sha256_bytes(_canonical({k: v for k, v in anchor.items() if k not in _UNHASHED}))


def _case_set_hash(record: RunRecord) -> str | None:
    """Hash of the case ids that actually ran, sorted, so order cannot change it."""
    ids = [c.case_id for c in record.results]
    return _sha256_bytes(_canonical(sorted(ids))) if ids else None


def _artifact(path: Path) -> dict[str, str]:
    return {"path": path.as_posix(), "sha256": _sha256_bytes(path.read_bytes())}


def build_anchor(
    receipt: RunRecord,
    receipt_path: Path,
    ledger: Path | None = None,
    extra_artifacts: list[Path] | None = None,
    *,
    created_at: str | None = None,
    backends: list[str] | None = None,
) -> dict:
    """Build a local anchor for a sealed receipt. Refuses a receipt that does not verify.

    Anchoring a receipt whose stored hash no longer matches its content would put a
    fresh, authoritative-looking stamp on an edited record, so that is an error rather
    than something an anchor records.
    """
    status, sealed_under = check_record_hash(receipt)
    if status not in ("ok", "legacy"):
        raise AnchorError(
            f"refusing to anchor {receipt_path}: its stored hash does not match its content "
            f"({status}). An anchor must not vouch for an edited receipt."
        )

    m = receipt.manifest
    anchor: dict = {
        "anchor_version": ANCHOR_VERSION,
        "kind": KIND,
        "evalseal_version": environment_provenance()["evalseal_version"],
        "receipt_hash": receipt.hash,
        "receipt_schema_version": sealed_under,
        "receipt_evalseal_version": m.environment.evalseal_version,
        "sealed": {
            "evaluator_fingerprint": evaluator_fingerprint(receipt),
            "config_fingerprint": config_fingerprint(receipt),
            "dataset_hash": m.dataset.hash,
            "case_set_hash": _case_set_hash(receipt),
            "n_cases": len(receipt.results),
            "rubric_hash": m.scorer.rubric_hash,
            "judge_prompt_hash": m.scorer.judge_prompt_hash,
            "judge_model": m.scorer.judge.requested_model if m.scorer.judge else None,
            "target_model": m.target.requested_model,
        },
        "ledger": None,
        "signature_present": False,
        "public_key_fingerprint": None,
        # The digests the receipt itself sealed: the cassette above all, which holds
        # the responses the verdicts came from.
        "sealed_artifacts": [
            {"role": a.role, "kind": a.kind, "sha256": a.sha256, "path": a.path}
            for a in receipt.manifest.artifacts
        ],
        "artifact_hashes": {"receipt": _artifact(receipt_path)},
        "external_proofs": [],
    }

    if ledger is not None:
        records = load_all(ledger)
        if not records:
            raise AnchorError(f"{ledger} has no records")
        ok, message = verify_chain(ledger)
        if not ok:
            raise AnchorError(
                f"refusing to anchor against a ledger that does not verify: {message}")
        positions = [i for i, r in enumerate(records) if r.hash == receipt.hash]
        if not positions:
            raise AnchorError(
                f"{receipt_path} is not in {ledger}: no record there has hash "
                f"{receipt.hash[:20]}... Anchor it against the ledger it was sealed into."
            )
        anchor["ledger"] = {
            "path": ledger.as_posix(),
            "receipt_index": positions[0],
            "length": len(records),
            "head_hash": records[-1].hash,
        }
        anchor["artifact_hashes"]["ledger"] = _artifact(ledger)

        entries = load_signatures(ledger)
        if entries:
            sig_ok, sig_message = verify_signatures(ledger)
            if not sig_ok:
                raise AnchorError(
                    f"refusing to anchor: the ledger's signatures do not verify: {sig_message}")
            covering = [e for e in entries if e["record_index"] >= positions[0]]
            if covering:
                latest = max(covering, key=lambda e: e["record_index"])
                anchor["signature_present"] = True
                anchor["public_key_fingerprint"] = public_key_fingerprint(latest["public_key"])
                # The signature itself, not only a note that one exists: with it a
                # third party can check the signature from the anchor alone, without the
                # ledger's .sig.jsonl. Neither the signature nor the public key is secret.
                anchor["signature"] = {
                    "record_index": latest["record_index"],
                    "signed_hash": latest["hash"],
                    "algorithm": latest["algorithm"],
                    "public_key": latest["public_key"],
                    "signature": latest["signature"],
                }
            anchor["artifact_hashes"]["signatures"] = _artifact(signatures_path(ledger))

    for path in extra_artifacts or []:
        anchor["artifact_hashes"][f"artifact:{path.name}"] = _artifact(path)

    anchor["subject_digest"] = subject_digest(anchor)
    # Submitted after the digest is fixed, because the digest is what they attest.
    for name in backends or []:
        proof = dict(get_backend(name).submit(anchor["subject_digest"]))
        proof.setdefault("backend", name)
        proof["submitted_at"] = datetime.now(UTC).isoformat()
        anchor["external_proofs"].append(proof)
    anchor["created_at"] = created_at or datetime.now(UTC).isoformat()
    anchor["notes"] = NOTES
    return anchor


def write_anchor(anchor: dict, path: Path) -> None:
    """Sorted keys and a fixed indent, so the file is byte-stable apart from created_at."""
    path.write_text(json.dumps(anchor, sort_keys=True, indent=2) + "\n", encoding="utf-8")


@dataclass
class ArtifactCheck:
    """One sealed artifact, re-hashed against the file on disk now."""
    role: str
    status: str          # ok | changed | moved | missing | unverifiable
    detail: str


def _cassette_entries(path: Path) -> dict[str, str] | None:
    """One cassette-shaped file's entries, canonicalized for comparison.

    None when the file is not a readable cassette, which a caller must treat as "cannot
    compare" rather than as "nothing changed".
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = raw["entries"]
        if not isinstance(entries, dict):
            return None
        return {k: json.dumps(v, sort_keys=True, separators=(",", ":"))
                for k, v in entries.items()}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _mutable_verdict(
    record: RunRecord, art: ArtifactProvenance, path: Path, base: Path,
) -> tuple[str, str]:
    """Whether a mutable artifact that no longer matches its digest merely moved on.

    The whole-file digest cannot answer this: a later run that appends and a tampered
    response both change it. The receipt's immutable snapshot can, because it holds the
    exact entries this run used. Every one of them still present and byte-identical in
    the live file means the file grew; any of them missing or different means the
    evidence behind this receipt was replaced, which is reported as `changed` and still
    fails. With no snapshot to compare against - every receipt sealed before
    `cassette_snapshot` existed - the answer is unknown, and unknown is reported as the
    stronger claim, not the weaker one.
    """
    snapshot = next((a for a in record.manifest.artifacts
                     if a.role == f"{art.role}_snapshot"), None)
    if snapshot is None or snapshot.path is None:
        return "changed", (
            f"{path} does not match the digest sealed with this record, and this "
            f"record binds no {art.role}_snapshot to narrow that down")
    snap_path = Path(snapshot.path)
    if not snap_path.is_absolute():
        snap_path = base / snap_path
    sealed = _cassette_entries(snap_path)
    if sealed is None:
        return "changed", (
            f"{path} does not match the digest sealed with this record, and its "
            f"snapshot {snap_path} could not be read to narrow that down")
    live = _cassette_entries(path)
    if live is None:
        return "changed", f"{path} is no longer a readable cassette"
    gone = [k for k, v in sealed.items() if live.get(k) != v]
    if gone:
        return "changed", (
            f"{len(gone)} of the {len(sealed)} responses this record was sealed against "
            f"{'is' if len(gone) == 1 else 'are'} no longer in {path}, or no longer "
            f"{'holds' if len(gone) == 1 else 'hold'} the same bytes: the responses "
            f"behind this receipt were replaced, not merely added to")
    return "moved", (
        f"{path} has {len(live) - len(sealed)} more entries than when this record was "
        f"sealed, and all {len(sealed)} it used are still there unchanged. Expected of "
        f"a file later runs record into; not evidence of tampering")


def check_artifacts(record: RunRecord, base_dir: Path | None = None) -> list[ArtifactCheck]:
    """Re-hash every artifact a record was sealed against.

    A file that is absent is reported as missing, never as passing: a verification that
    quietly skips what it cannot find reads as more than it proved.
    """
    base = base_dir or Path(".")
    checks: list[ArtifactCheck] = []
    for art in record.manifest.artifacts:
        if art.sha256 is None or art.path is None:
            checks.append(ArtifactCheck(
                art.role, "unverifiable",
                art.note or "sealed without a digest, so there is nothing to check"))
            continue
        path = Path(art.path)
        if not path.is_absolute():
            path = base / path
        if not path.exists():
            checks.append(ArtifactCheck(
                art.role, "missing", f"{path} is not here; its digest cannot be checked"))
            continue
        actual = _sha256_bytes(path.read_bytes())
        if actual == art.sha256:
            checks.append(ArtifactCheck(art.role, "ok", f"{path} matches the sealed digest"))
        elif art.kind == "mutable":
            # The file moved on, or its responses were replaced. Reporting both as
            # `changed` made an honest later run look like tampering, which teaches
            # people to stop reading the one check that would catch the real thing;
            # reporting both as `moved` would hide the real thing. The snapshot tells
            # them apart.
            status, detail = _mutable_verdict(record, art, path, base)
            checks.append(ArtifactCheck(art.role, status, detail))
        else:
            checks.append(ArtifactCheck(
                art.role, "changed",
                f"{path} does not match the digest sealed with this record"))
    return checks


@dataclass
class AnchorCheck:
    name: str
    passed: bool
    detail: str
    required: bool = True


def verify_anchor(
    anchor: dict,
    receipt: RunRecord,
    *,
    ledger: Path | None = None,
    base_dir: Path | None = None,
) -> list[AnchorCheck]:
    """Re-check every claim an anchor makes, and say which ones could not be checked.

    A missing optional file is reported as not checked rather than as passed: a
    verification that quietly skips what it cannot see reads as more than it proved.
    """
    base = base_dir or Path(".")
    checks: list[AnchorCheck] = []

    if anchor.get("anchor_version") != ANCHOR_VERSION or anchor.get("kind") != KIND:
        return [AnchorCheck(
            "anchor format", False,
            f"unsupported anchor (version {anchor.get('anchor_version')!r}, "
            f"kind {anchor.get('kind')!r})")]

    recomputed = subject_digest(anchor)
    checks.append(AnchorCheck(
        "anchor integrity", recomputed == anchor.get("subject_digest"),
        "the anchor's content matches its subject digest" if recomputed ==
        anchor.get("subject_digest") else "the anchor file was edited after it was made"))

    status, _ = check_record_hash(receipt)
    checks.append(AnchorCheck(
        "receipt integrity", status in ("ok", "legacy"),
        "the receipt's content matches its sealed hash" if status in ("ok", "legacy")
        else f"the receipt's content does not match its sealed hash ({status})"))
    checks.append(AnchorCheck(
        "receipt identity", receipt.hash == anchor.get("receipt_hash"),
        "this is the receipt that was anchored" if receipt.hash == anchor.get("receipt_hash")
        else f"this receipt ({receipt.hash[:20]}...) is not the anchored one "
             f"({str(anchor.get('receipt_hash'))[:20]}...)"))

    sig = anchor.get("signature")
    if anchor.get("signature_present") and sig:
        checks.append(_embedded_signature_check(anchor, sig, receipt))

    anchored_ledger = anchor.get("ledger")
    if anchored_ledger is not None:
        ledger_path = ledger or (base / anchored_ledger["path"])
        if not ledger_path.exists():
            checks.append(AnchorCheck(
                "ledger", False, f"not checked: {ledger_path} is not available", required=False))
        else:
            records = load_all(ledger_path)
            ok, message = verify_chain(ledger_path)
            checks.append(AnchorCheck("ledger chain", ok, message))
            n = anchored_ledger["length"]
            idx = anchored_ledger["receipt_index"]
            prefix_ok = len(records) >= n and records[n - 1].hash == anchored_ledger["head_hash"]
            checks.append(AnchorCheck(
                "ledger head", prefix_ok,
                f"record {n - 1} is still the anchored head; later appends are allowed"
                if prefix_ok else "the ledger no longer has the anchored head at the anchored "
                                  "position; its history was rewritten"))
            placed = len(records) > idx and records[idx].hash == receipt.hash
            checks.append(AnchorCheck(
                "receipt in ledger", placed,
                f"the receipt is record {idx} of the ledger" if placed
                else f"record {idx} of the ledger is not this receipt"))

            if anchor.get("signature_present"):
                sig_ok, sig_message = verify_signatures(ledger_path)
                fingerprints = {public_key_fingerprint(e["public_key"])
                                for e in load_signatures(ledger_path)}
                same_key = anchor.get("public_key_fingerprint") in fingerprints
                checks.append(AnchorCheck(
                    "signature", sig_ok and same_key,
                    sig_message if not sig_ok
                    else "signed by the anchored key" if same_key
                    else "no signature by the anchored key is present"))

    for role, art in sorted(anchor.get("artifact_hashes", {}).items()):
        if role == "receipt":
            continue          # checked above by content, which survives re-serialisation
        if role == "ledger" or role == "signatures":
            continue          # appends are legitimate; the head check covers history
        path = base / art["path"]
        if not path.exists():
            checks.append(AnchorCheck(
                role, False, f"not checked: {path} is not available", required=False))
            continue
        same = _sha256_bytes(path.read_bytes()) == art["sha256"]
        checks.append(AnchorCheck(
            role, same, "unchanged" if same else f"{path} changed after it was anchored"))

    for art in anchor.get("sealed_artifacts", []):
        if not art.get("sha256") or not art.get("path"):
            continue
        path = base / art["path"]
        role = f"sealed:{art['role']}"
        if not path.exists():
            checks.append(AnchorCheck(
                role, False, f"not checked: {path} is not available", required=False))
            continue
        same = _sha256_bytes(path.read_bytes()) == art["sha256"]
        checks.append(AnchorCheck(
            role, same,
            "matches the digest sealed in the receipt" if same
            else f"{path} changed since the receipt was sealed"))

    # Reported rather than left out. Every other line above is a check that passed or
    # failed; this one is a check that *cannot* be made, and a reader comparing two
    # anchors needs to see that stated where they read the rest of the verdict.
    stamped = anchor.get("created_at") or "not recorded"
    checks.append(AnchorCheck(
        "created_at (not verified)", True,
        f"{stamped} is the anchoring machine's own clock. Nothing here establishes that "
        "the anchor was made then; a backdated clock produces a backdated anchor",
        required=False))

    proofs = anchor.get("external_proofs") or []
    # An anchor is a file; `external_proofs` holds whatever was written into it. This
    # loop used to call `.get` on every entry, so `"external_proofs": ["no"]` left a
    # traceback and `AttributeError: 'str' object has no attribute 'get'` where a
    # verdict belongs, and a string here would be iterated one character at a time.
    # It failed closed, which is the only reason it was not worse. A proof that cannot
    # be read is reported as one that cannot be read.
    if not isinstance(proofs, list):
        checks.append(AnchorCheck(
            "external proof", False,
            f"not checked: `external_proofs` is {type(proofs).__name__}, not a list of "
            "proof objects, so nothing in it can be verified"))
        proofs = []
    elif not proofs:
        checks.append(AnchorCheck(
            "external proof", True,
            "none: this is a local anchor, so nothing here establishes when it was made",
            required=False))
    for proof in proofs:
        if not isinstance(proof, dict):
            checks.append(AnchorCheck(
                "external proof (unreadable)", False,
                f"not checked: {proof!r} is not a proof object. An entry nothing can "
                "read is not external evidence"))
            continue
        name = proof.get("backend", "?")
        try:
            backend = get_backend(name)
        except AnchorError:
            checks.append(AnchorCheck(
                f"external proof ({name})", False,
                f"not checked: no backend named {name!r} is available here", required=False))
            continue
        # A backend that can report its state is read that way, so an imprint nobody
        # verified is not shown as a required check that passed. The prose already said
        # "NOT verified"; a required tick beside it is the assurance label being
        # upgraded by the display. Backends with only the boolean `check` keep their
        # previous behaviour, since a bool cannot tell the two apart.
        verify = getattr(backend, "verify", None)
        subject = anchor.get("subject_digest", "")
        if callable(verify):
            state, detail = verify(subject, proof)
            # Only imprint-only is demoted. A proof that FAILED stays required, or
            # an anchor whose token does not verify against the root you supplied
            # would pass: the first version of this line read `state == "verified"`
            # and made `anchor-verify --tsa-ca wrong-root.pem` exit 0 saying
            # "Anchor verified."
            checks.append(AnchorCheck(
                f"external proof ({name})", state != "failed", detail,
                required=state != "imprint_only"))
        else:
            ok, detail = backend.check(subject, proof)
            checks.append(AnchorCheck(f"external proof ({name})", ok, detail))
    return checks


def _embedded_signature_check(anchor: dict, sig: dict, receipt: RunRecord) -> AnchorCheck:
    """Verify the signature carried in the anchor, with no other file.

    When the signature covers the receipt's own record, this proves the key signed this
    receipt. When it covers a later record, it proves the key signed that later head;
    tying the head back to this receipt then needs the ledger, and the ledger checks do.
    """
    from cryptography.exceptions import InvalidSignature

    if sig.get("algorithm") != ALGORITHM:
        return AnchorCheck("embedded signature", False,
                           f"unsupported algorithm {sig.get('algorithm')!r}")
    if public_key_fingerprint(sig["public_key"]) != anchor.get("public_key_fingerprint"):
        return AnchorCheck("embedded signature", False,
                           "the embedded public key does not match the recorded fingerprint")
    try:
        load_public_key(sig["public_key"]).verify(
            base64.b64decode(sig["signature"]), sig["signed_hash"].encode())
    except (InvalidSignature, ValueError):
        return AnchorCheck("embedded signature", False,
                           "the embedded signature is not valid for the signed hash")
    if sig["signed_hash"] == receipt.hash:
        return AnchorCheck("embedded signature", True,
                           "valid, and it signs this receipt's own record")
    return AnchorCheck("embedded signature", True,
                       f"valid for ledger record {sig['record_index']}, a later head; "
                       "the ledger checks tie that head back to this receipt")


def anchor_passed(checks: list[AnchorCheck]) -> bool:
    """Every required check passed. Optional checks that could not run do not count."""
    return all(c.passed for c in checks if c.required)

