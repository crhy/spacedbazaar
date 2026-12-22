#!/usr/bin/env python3
"""End-user votes for the curated SpacedBazaar catalog, fully offline.

The ledger is a hash-chained JSONL file. Each vote names one voter identity
(a 64-hex key), one catalogued app, and a CoinKitty stake tier; a vote is
counted once per identity per app. CoinKitty is a reputation signal, not a
pay-to-rank shortcut: tiers only scale vote weight, and the catalog, the
remote, and installs work the same with zero votes. Ranking is deterministic
and auditable: every entry carries its own HMAC signature and the digest of
the previous entry, so a tampered ledger fails to load.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import hmac
import json
import pathlib
import re
import sys
from typing import Any

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import spaced_github_repo as github_repo


IDENTITY_RE = re.compile(r"^[0-9a-f]{64}$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
TIER_WEIGHTS = {"plain": 1, "supporter": 3, "patron": 10}
GENESIS_HASH = "0" * 64


class VoteLedgerError(RuntimeError):
    """A vote ledger entry, chain, or signature invariant was violated."""


def _canonical_line(entry: dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"))


def _sign(entry: dict[str, Any], key: str) -> str:
    unsigned = {
        name: value for name, value in entry.items()
        if name not in ("signature", "entry_hash")
    }
    return hmac.new(key.encode("utf-8"), _canonical_line(unsigned).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _entry_hash(entry: dict[str, Any]) -> str:
    unsigned = {name: value for name, value in entry.items() if name != "entry_hash"}
    return hashlib.sha256((_canonical_line(unsigned) + entry["prev_hash"]).encode("utf-8")).hexdigest()


def _new_entry(entry: dict[str, Any], key: str, prev_hash: str) -> dict[str, Any]:
    entry["prev_hash"] = prev_hash
    entry["signature"] = _sign(entry, key)
    entry["entry_hash"] = _entry_hash(entry)
    return entry


def _validate_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not TIMESTAMP_RE.fullmatch(value):
        return False
    try:
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _stake_tier(payload: Any) -> tuple[str, bool]:
    if payload is None:
        return "plain", True
    if not isinstance(payload, dict):
        return "plain", False
    coinkitty = payload.get("coinkitty")
    if not isinstance(coinkitty, dict):
        return "plain", False
    tier = coinkitty.get("tier")
    if not isinstance(tier, str) or tier not in TIER_WEIGHTS:
        return "plain", False
    return tier, True


def load_ledger(ledger_path: pathlib.Path) -> list[dict[str, Any]]:
    if not ledger_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    prev_hash = GENESIS_HASH
    for lineno, line in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as error:
            raise VoteLedgerError(f"vote ledger line {lineno} is not valid JSON: {error}") from error
        if not isinstance(entry, dict) or entry.get("type") not in ("vote", "appeal"):
            raise VoteLedgerError(f"vote ledger line {lineno} is not a vote or appeal entry")
        if entry.get("prev_hash") != prev_hash:
            raise VoteLedgerError(f"vote ledger hash chain broken at line {lineno}")
        key = entry.get("identity") if entry["type"] == "vote" else entry.get("maintainer")
        if not isinstance(key, str):
            raise VoteLedgerError(f"vote ledger line {lineno} has no signing key")
        if entry.get("signature") != _sign(entry, key):
            raise VoteLedgerError(f"vote ledger signature invalid at line {lineno}")
        if entry.get("entry_hash") != _entry_hash(entry):
            raise VoteLedgerError(f"vote ledger hash chain broken at line {lineno}")
        entries.append(entry)
        prev_hash = entry["entry_hash"]
    return entries


def _append_entry(ledger_path: pathlib.Path, entry: dict[str, Any]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as handle:
        handle.write(_canonical_line(entry) + "\n")


def _result(state: str, reason: str, weight: int) -> dict[str, Any]:
    return {"state": state, "reason": reason, "weight": weight}


def record_vote(
    catalog: dict[str, Any],
    ledger_path: pathlib.Path,
    identity: str,
    app_id: str,
    recorded_at: str,
    stake_payload: Any,
) -> dict[str, Any]:
    entries = load_ledger(ledger_path)
    prev_hash = entries[-1]["entry_hash"] if entries else GENESIS_HASH
    app_ids = [app["id"] for app in catalog["apps"]]
    tier, stake_valid = _stake_tier(stake_payload)

    if not isinstance(identity, str) or not IDENTITY_RE.fullmatch(identity):
        state, reason, weight = "rejected", "invalid-identity", 0
    elif not isinstance(app_id, str) or not github_repo.APP_ID_RE.fullmatch(app_id):
        state, reason, weight = "rejected", "invalid-app-id", 0
    elif app_id not in app_ids:
        state, reason, weight = "rejected", "unknown-app", 0
    elif not _validate_timestamp(recorded_at):
        state, reason, weight = "rejected", "invalid-timestamp", 0
    elif not stake_valid:
        state, reason, weight = "rejected", "invalid-stake-attestation", 0
    elif any(entry["type"] == "vote" and entry["state"] == "accepted"
             and entry["identity"] == identity and entry["app_id"] == app_id
             for entry in entries):
        state, reason, weight = "rejected", "duplicate-voter", 0
    else:
        state, reason, weight = "accepted", "accepted", TIER_WEIGHTS[tier]

    entry = _new_entry(
        {
            "type": "vote",
            "app_id": app_id,
            "identity": identity,
            "stake_tier": tier,
            "recorded_at": recorded_at,
            "state": state,
            "reason": reason,
        },
        identity if isinstance(identity, str) else "",
        prev_hash,
    )
    _append_entry(ledger_path, entry)
    return _result(state, reason, weight)


def record_appeal(
    catalog: dict[str, Any],
    ledger_path: pathlib.Path,
    voter: str,
    app_id: str,
    maintainer: str,
    recorded_at: str,
) -> dict[str, Any]:
    entries = load_ledger(ledger_path)
    prev_hash = entries[-1]["entry_hash"] if entries else GENESIS_HASH
    app_ids = [app["id"] for app in catalog["apps"]]

    if not isinstance(voter, str) or not IDENTITY_RE.fullmatch(voter):
        state, reason = "rejected", "invalid-voter"
    elif not isinstance(maintainer, str) or not IDENTITY_RE.fullmatch(maintainer):
        state, reason = "rejected", "invalid-maintainer"
    elif not isinstance(app_id, str) or not github_repo.APP_ID_RE.fullmatch(app_id):
        state, reason = "rejected", "invalid-app-id"
    elif app_id not in app_ids:
        state, reason = "rejected", "unknown-app"
    elif not _validate_timestamp(recorded_at):
        state, reason = "rejected", "invalid-timestamp"
    elif not any(entry["type"] == "vote" and entry["state"] == "rejected"
                 and entry["identity"] == voter and entry["app_id"] == app_id
                 for entry in entries):
        state, reason = "rejected", "no-rejected-vote"
    else:
        state, reason = "accepted", "accepted"

    entry = _new_entry(
        {
            "type": "appeal",
            "voter": voter,
            "app_id": app_id,
            "decision": "reinstate",
            "maintainer": maintainer,
            "recorded_at": recorded_at,
            "state": state,
            "reason": reason,
        },
        maintainer if isinstance(maintainer, str) else "",
        prev_hash,
    )
    _append_entry(ledger_path, entry)
    return _result(state, reason, TIER_WEIGHTS["plain"] if state == "accepted" else 0)


def build_ranking(catalog: dict[str, Any], ledger_path: pathlib.Path) -> dict[str, Any]:
    entries = load_ledger(ledger_path)
    reinstated = {
        (entry["voter"], entry["app_id"])
        for entry in entries
        if entry["type"] == "appeal" and entry["state"] == "accepted" and entry["decision"] == "reinstate"
    }
    counted: dict[str, dict[str, dict[str, Any]]] = {app["id"]: {} for app in catalog["apps"]}
    for entry in entries:
        if entry["type"] != "vote" or entry["app_id"] not in counted:
            continue
        pair = (entry["identity"], entry["app_id"])
        current = counted[entry["app_id"]].get(entry["identity"])
        if entry["state"] == "accepted" or (current is None and pair in reinstated):
            counted[entry["app_id"]][entry["identity"]] = entry

    names = {app["id"]: app["name"] for app in catalog["apps"]}
    rows = []
    for app_id, voters in counted.items():
        weight = sum(TIER_WEIGHTS[entry["stake_tier"]] for entry in voters.values())
        rows.append({"app_id": app_id, "name": names[app_id], "votes": len(voters), "weight": weight})
    rows.sort(key=lambda row: (-row["weight"], row["app_id"]))
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return {"generated_by": "spacedbazaar-votes ranking", "ranking": rows}


def _path(value: str) -> pathlib.Path:
    return pathlib.Path(value).expanduser().resolve()


def _read_stake(value: str | None) -> Any:
    if value is None:
        return None
    if value == "-":
        return json.load(sys.stdin)
    return json.loads(_path(value).read_text(encoding="utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ledger",
        type=_path,
        default=_path("bazaar-votes.jsonl"),
        help="hash-chained vote ledger (default: bazaar-votes.jsonl)",
    )
    parser.add_argument(
        "--catalog",
        type=_path,
        default=_path("catalog/crhy-flatpaks.json"),
        help="normalized catalog (default: catalog/crhy-flatpaks.json)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    record = subparsers.add_parser("record", help="record one end-user vote for a catalogued app")
    record.add_argument("--identity", required=True, help="voter identity: a 64-hex key")
    record.add_argument("--app-id", required=True)
    record.add_argument("--stake", help="CoinKitty stake attestation JSON file, or - for stdin")
    record.add_argument("--recorded-at", required=True, help="UTC timestamp, e.g. 2026-12-22T00:00:00Z")

    subparsers.add_parser("ranking", help="print the deterministic vote ranking as JSON")

    appeal = subparsers.add_parser("appeal", help="reinstate one rejected vote with a maintainer key")
    appeal.add_argument("--voter", required=True, help="the rejected voter's 64-hex identity")
    appeal.add_argument("--app-id", required=True)
    appeal.add_argument("--maintainer", required=True, help="maintainer's 64-hex signing key")
    appeal.add_argument("--recorded-at", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        catalog = github_repo.load_catalog(args.catalog)
        if args.command == "record":
            result = record_vote(
                catalog, args.ledger, args.identity, args.app_id,
                args.recorded_at, _read_stake(args.stake),
            )
        elif args.command == "appeal":
            result = record_appeal(
                catalog, args.ledger, args.voter, args.app_id,
                args.maintainer, args.recorded_at,
            )
            if result["state"] == "rejected":
                print(f"error: appeal rejected: {result['reason']}", file=sys.stderr)
                return 1
            print(json.dumps(result, sort_keys=True))
            return 0
        else:
            result = build_ranking(catalog, args.ledger)
        if args.command == "record" and result["state"] == "rejected":
            print(f"error: vote rejected: {result['reason']}", file=sys.stderr)
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    except (VoteLedgerError, github_repo.CatalogError, json.JSONDecodeError, OSError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    sys.exit(main())