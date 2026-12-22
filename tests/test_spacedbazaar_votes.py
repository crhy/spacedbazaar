#!/usr/bin/env python3

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = REPOSITORY_ROOT / "scripts" / "spacedbazaar_votes.py"
SPEC = importlib.util.spec_from_file_location("spacedbazaar_votes", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
votes = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(votes)

CATALOG_PATH = REPOSITORY_ROOT / "catalog" / "crhy-flatpaks.json"


def identity_for(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()


def entry_lines(ledger: pathlib.Path) -> list[dict]:
    return [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]


class VoteLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = votes.github_repo.load_catalog(CATALOG_PATH)
        self.app_ids = [app["id"] for app in self.catalog["apps"]]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger = pathlib.Path(self.tmp.name) / "votes.jsonl"

    def record(self, name: str, app_index: int = 0, tier_payload: dict | None = None,
               recorded_at: str = "2026-12-22T00:00:00Z") -> dict:
        return votes.record_vote(
            self.catalog,
            self.ledger,
            identity_for(name),
            self.app_ids[app_index],
            recorded_at,
            tier_payload,
        )

    def test_valid_vote_is_accepted_and_chained(self) -> None:
        result = self.record("alice")
        self.assertEqual(result["state"], "accepted")
        self.assertEqual(result["reason"], "accepted")
        self.assertEqual(result["weight"], 1)
        entries = entry_lines(self.ledger)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["prev_hash"], "0" * 64)
        self.assertEqual(entries[0]["identity"], identity_for("alice"))
        self.assertEqual(entries[0]["app_id"], self.app_ids[0])
        self.assertEqual(entries[0]["stake_tier"], "plain")
        self.assertEqual(entries[0]["state"], "accepted")
        loaded = votes.load_ledger(self.ledger)
        self.assertEqual(len(loaded), 1)

    def test_duplicate_vote_for_same_identity_and_app_is_rejected(self) -> None:
        self.record("alice")
        result = self.record("alice")
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "duplicate-voter")
        self.assertEqual(result["weight"], 0)
        entries = entry_lines(self.ledger)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[1]["state"], "rejected")
        self.assertEqual(entries[1]["prev_hash"], entries[0]["entry_hash"])

    def test_same_identity_can_vote_for_a_different_app(self) -> None:
        self.record("alice", app_index=0)
        result = self.record("alice", app_index=1)
        self.assertEqual(result["state"], "accepted")

    def test_unknown_app_is_rejected(self) -> None:
        result = votes.record_vote(
            self.catalog, self.ledger, identity_for("alice"),
            "io.github.crhy.NotCatalogued", "2026-12-22T00:00:00Z", None,
        )
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "unknown-app")

    def test_malformed_app_id_is_rejected(self) -> None:
        result = votes.record_vote(
            self.catalog, self.ledger, identity_for("alice"),
            "not-an-app-id", "2026-12-22T00:00:00Z", None,
        )
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "invalid-app-id")

    def test_invalid_identity_is_rejected(self) -> None:
        result = votes.record_vote(
            self.catalog, self.ledger, "alice",
            self.app_ids[0], "2026-12-22T00:00:00Z", None,
        )
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "invalid-identity")

    def test_invalid_timestamp_is_rejected(self) -> None:
        result = votes.record_vote(
            self.catalog, self.ledger, identity_for("alice"),
            self.app_ids[0], "yesterday", None,
        )
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "invalid-timestamp")

    def test_stake_tiers_scale_the_weight(self) -> None:
        plain = self.record("alice", app_index=0)
        supporter = self.record(
            "bob", app_index=1, tier_payload={"coinkitty": {"tier": "supporter"}}
        )
        patron = self.record(
            "carol", app_index=2, tier_payload={"coinkitty": {"tier": "patron"}}
        )
        self.assertEqual((plain["weight"], supporter["weight"], patron["weight"]), (1, 3, 10))

    def test_invalid_stake_attestation_is_rejected_but_recorded(self) -> None:
        result = self.record("alice", tier_payload={"coinkitty": {"tier": "tycoon"}})
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "invalid-stake-attestation")
        self.assertEqual(result["weight"], 0)
        entries = entry_lines(self.ledger)
        self.assertEqual(entries[0]["stake_tier"], "plain")
        self.assertEqual(entries[0]["state"], "rejected")

    def test_malformed_stake_attestation_shape_is_rejected(self) -> None:
        result = self.record("alice", tier_payload={"coinkitty": "supporter"})
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "invalid-stake-attestation")

    def test_ranking_is_deterministic_and_lists_zero_vote_apps(self) -> None:
        self.record("alice", app_index=0)
        self.record("bob", app_index=0, tier_payload={"coinkitty": {"tier": "patron"}})
        self.record("carol", app_index=1)
        ranking = votes.build_ranking(self.catalog, self.ledger)
        again = votes.build_ranking(self.catalog, self.ledger)
        self.assertEqual(ranking, again)
        rows = ranking["ranking"]
        self.assertEqual(len(rows), len(self.app_ids))
        self.assertEqual(rows[0]["app_id"], self.app_ids[0])
        self.assertEqual(rows[0]["weight"], 11)
        self.assertEqual(rows[0]["votes"], 2)
        self.assertEqual(rows[1]["app_id"], self.app_ids[1])
        self.assertEqual(rows[1]["weight"], 1)
        zero_rows = [row for row in rows if row["weight"] == 0]
        self.assertEqual(len(zero_rows), len(self.app_ids) - 2)
        self.assertEqual(
            [row["app_id"] for row in zero_rows],
            sorted(row["app_id"] for row in zero_rows),
        )
        self.assertEqual([row["rank"] for row in rows], list(range(1, len(rows) + 1)))

    def test_ranking_ties_break_by_app_id(self) -> None:
        self.record("alice", app_index=5)
        self.record("bob", app_index=4)
        rows = votes.build_ranking(self.catalog, self.ledger)["ranking"]
        top = [row["app_id"] for row in rows if row["weight"] == 1]
        self.assertEqual(top, sorted(top))

    def test_ranking_works_with_no_ledger_file(self) -> None:
        ranking = votes.build_ranking(self.catalog, self.ledger)
        self.assertTrue(all(row["weight"] == 0 for row in ranking["ranking"]))
        self.assertFalse(self.ledger.exists())

    def test_tampered_entry_breaks_the_hash_chain(self) -> None:
        self.record("alice", app_index=0)
        self.record("bob", app_index=0)
        entries = entry_lines(self.ledger)
        entries[0]["app_id"] = self.app_ids[1]
        tampered = pathlib.Path(self.tmp.name) / "tampered.jsonl"
        tampered.write_text(
            "\n".join(json.dumps(entry, sort_keys=True) for entry in entries) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(votes.VoteLedgerError):
            votes.load_ledger(tampered)

    def test_tampered_signature_is_rejected_on_load(self) -> None:
        self.record("alice", app_index=0)
        entries = entry_lines(self.ledger)
        entries[0]["signature"] = "0" * 64
        tampered = pathlib.Path(self.tmp.name) / "bad-signature.jsonl"
        tampered.write_text(
            "\n".join(json.dumps(entry, sort_keys=True) for entry in entries) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(votes.VoteLedgerError):
            votes.load_ledger(tampered)

    def test_malformed_ledger_line_is_rejected(self) -> None:
        self.ledger.write_text("{not json\n", encoding="utf-8")
        with self.assertRaises(votes.VoteLedgerError):
            votes.load_ledger(self.ledger)

    def test_appeal_reinstates_a_rejected_vote(self) -> None:
        self.record("alice", tier_payload={"coinkitty": {"tier": "tycoon"}})
        ranking = votes.build_ranking(self.catalog, self.ledger)
        row = next(row for row in ranking["ranking"] if row["app_id"] == self.app_ids[0])
        self.assertEqual(row["weight"], 0)
        result = votes.record_appeal(
            self.catalog, self.ledger, identity_for("alice"), self.app_ids[0],
            identity_for("maintainer"), "2026-12-22T01:00:00Z",
        )
        self.assertEqual(result["state"], "accepted")
        ranking = votes.build_ranking(self.catalog, self.ledger)
        row = next(row for row in ranking["ranking"] if row["app_id"] == self.app_ids[0])
        self.assertEqual(row["weight"], 1)
        self.assertEqual(row["votes"], 1)

    def test_appeal_without_a_rejected_vote_is_rejected(self) -> None:
        self.record("alice", app_index=0)
        result = votes.record_appeal(
            self.catalog, self.ledger, identity_for("alice"), self.app_ids[0],
            identity_for("maintainer"), "2026-12-22T01:00:00Z",
        )
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "no-rejected-vote")

    def test_appeal_for_unknown_app_is_rejected(self) -> None:
        result = votes.record_appeal(
            self.catalog, self.ledger, identity_for("alice"),
            "io.github.crhy.NotCatalogued", identity_for("maintainer"),
            "2026-12-22T01:00:00Z",
        )
        self.assertEqual(result["state"], "rejected")
        self.assertEqual(result["reason"], "unknown-app")

    def test_reinstated_vote_counts_once_when_an_accepted_vote_exists(self) -> None:
        self.record("alice", app_index=0)
        self.record("alice", app_index=0)
        votes.record_appeal(
            self.catalog, self.ledger, identity_for("alice"), self.app_ids[0],
            identity_for("maintainer"), "2026-12-22T01:00:00Z",
        )
        row = next(
            row for row in votes.build_ranking(self.catalog, self.ledger)["ranking"]
            if row["app_id"] == self.app_ids[0]
        )
        self.assertEqual(row["votes"], 1)
        self.assertEqual(row["weight"], 1)

    def test_ledger_entries_are_minimal(self) -> None:
        self.record("alice", tier_payload={"coinkitty": {"tier": "supporter"}})
        entry = entry_lines(self.ledger)[0]
        self.assertEqual(
            sorted(entry),
            sorted([
                "type", "app_id", "identity", "stake_tier", "recorded_at",
                "state", "reason", "prev_hash", "signature", "entry_hash",
            ]),
        )
        self.assertNotIn("balance", json.dumps(entry))
        self.assertNotIn("account", json.dumps(entry))
        self.assertNotIn("email", json.dumps(entry))

    def test_stake_attestation_balance_is_not_stored(self) -> None:
        self.record(
            "alice",
            tier_payload={"coinkitty": {"tier": "patron", "balance_usd": 500}},
        )
        entry = entry_lines(self.ledger)[0]
        self.assertEqual(entry["stake_tier"], "patron")
        self.assertNotIn("balance_usd", json.dumps(entry))

    def test_cli_record_and_ranking(self) -> None:
        stake_file = pathlib.Path(self.tmp.name) / "stake.json"
        stake_file.write_text(
            json.dumps({"coinkitty": {"tier": "supporter"}}), encoding="utf-8"
        )
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            rc = votes.main([
                "--ledger", str(self.ledger),
                "record",
                "--identity", identity_for("alice"),
                "--app-id", self.app_ids[0],
                "--stake", str(stake_file),
                "--recorded-at", "2026-12-22T00:00:00Z",
            ])
            self.assertEqual(rc, 0)
            rc = votes.main(["--ledger", str(self.ledger), "ranking"])
        self.assertEqual(rc, 0)
        ranking = json.loads(stdout.getvalue().splitlines()[-1])
        row = next(row for row in ranking["ranking"] if row["app_id"] == self.app_ids[0])
        self.assertEqual(row["weight"], 3)

    def test_cli_rejects_invalid_identity_with_exit_code(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            rc = votes.main([
                "--ledger", str(self.ledger),
                "record",
                "--identity", "nope",
                "--app-id", self.app_ids[0],
                "--recorded-at", "2026-12-22T00:00:00Z",
            ])
        self.assertEqual(rc, 1)
        self.assertIn("error:", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()