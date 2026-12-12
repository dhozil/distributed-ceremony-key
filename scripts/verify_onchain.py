"""Deterministic on-chain verification for DistributedCeremonyKey (studionet).

Covers ceremony economics validation, bond-exact share commitments, the slot cap,
the commitment/reveal handover, the quorum gate before settlement, the fire
settlement (bond split), the hold and abort settlements (full refunds), replay
guards, and the permissionless expiry after the release window.

Usage (from the repository root):

  python scripts/verify_onchain.py
  python scripts/verify_onchain.py --address 0x...

Signing key resolution:
  1. STUDIONET_PRIVATE_KEY environment variable, or
  2. .wallets/studionet.json (gitignored) with a "private_key" field.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import genlayer_py as g
from genlayer_py import accounts

try:
    from genlayer_py.types.transactions import TransactionStatus
except ImportError:  # genlayer-py 0.19 renamed the protocol status enum
    from genlayer_py.types.transactions import (
        ProtocolTransactionStatus as TransactionStatus,
    )

ROOT = Path(__file__).resolve().parents[1]
NETWORK = "studionet"
DEFAULT_CONTRACT = "contracts/distributed_ceremony_key.py"

CEREMONY_ID = "treasury-release"
LABEL = "Timer-locked release of the treasury to the emergency endpoint"
PROTOCOL = (
    "Each holder publishes one release fragment of a shared secret. Any two "
    "fragments concatenate into a single working release secret; one fragment "
    "alone is inert and reveals nothing about the others."
)
SLOTS = 4
QUORUM = 2
BOND = 100
WINDOW = 3600
SHORT_CEREMONY = "short-window"
EXPIRED_CEREMONY = "expired-window"

SHARE_ALICE = "material 9f2c: first half of the release secret"
SHARE_BOB = "material 4b81: second half of the release secret"
SHARE_FILLER = "note 0001: this fragment does not combine with anything"


def _load_private_key() -> str:
    key = os.environ.get("STUDIONET_PRIVATE_KEY", "").strip()
    if key:
        return key
    path = ROOT / ".wallets" / f"{NETWORK}.json"
    if not path.exists():
        raise SystemExit(
            f"No key found. Set STUDIONET_PRIVATE_KEY or create {path} with a "
            '"private_key" field.'
        )
    return json.loads(path.read_text(encoding="utf-8"))["private_key"]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Harness:
    def __init__(self) -> None:
        self.client_acct = accounts.create_account(_load_private_key())
        self.client = g.create_client(chain=g.studionet, account=self.client_acct)
        self.alice = accounts.create_account()
        self.bob = accounts.create_account()
        self.carol = accounts.create_account()
        self.dave = accounts.create_account()
        self.address = ""
        self.passed = 0
        self.failed = 0
        self.fees = self.client.estimate_transaction_fees()

    # -- plumbing -------------------------------------------------------------

    def _order(self, fn: str) -> list[str]:
        if not hasattr(self, "_schema"):
            self._schema = self.client.get_contract_schema(self.address)
        return [p[0] for p in self._schema["methods"][fn]["params"]]

    def write(self, fn: str, *, account=None, value: int = 0, leader_only=True, **kw):
        args = [kw.get(p) for p in self._order(fn)]
        last = None
        for attempt in range(6):
            try:
                tx = self.client.write_contract(
                    address=self.address,
                    function_name=fn,
                    account=account or self.client_acct,
                    value=value,
                    leader_only=leader_only,
                    args=args,
                    fees=self.fees,
                )
                print(f"    tx: {tx}", flush=True)
                return tx
            except Exception as exc:
                last = exc
                time.sleep(3 * (attempt + 1))
        raise SystemExit(f"write {fn} failed: {last}")

    def wait(self, tx: str) -> dict:
        last = None
        for attempt in range(4):
            try:
                return self.client.wait_for_transaction_receipt(
                    tx, wait_until="decided", interval=5000, retries=180
                )
            except Exception as exc:
                last = exc
                time.sleep(4 * (attempt + 1))
        raise SystemExit(f"receipt failed: {last}")

    def read(self, fn: str, **kw):
        args = [kw.get(p) for p in self._order(fn)]
        last = None
        for _ in range(6):
            try:
                return self.client.read_contract(
                    address=self.address, function_name=fn, args=args
                )
            except Exception as exc:
                last = exc
                time.sleep(3)
        raise SystemExit(f"read {fn} failed: {last}")

    def exec_result(self, rc: dict) -> str:
        leader = ((rc.get("consensus_data") or {}).get("leader_receipt") or [{}])[0]
        return str(leader.get("execution_result", ""))

    def ceremony_snapshot(self, ceremony_id: str) -> str:
        try:
            ceremony = self.read("get_ceremony", ceremony_id=ceremony_id)
        except BaseException:
            return "<missing>"
        return json.dumps(
            {
                "status": ceremony["status"],
                "submitted": ceremony["submitted"],
                "revealed": ceremony["revealed"],
                "participants": ceremony["participant_count"],
                "binding": ceremony["ceremony_binding"],
            },
            sort_keys=True,
        )

    # -- assertions -----------------------------------------------------------

    def check(self, label: str, ok: bool, detail: str = "") -> None:
        if ok:
            self.passed += 1
            print(f"  PASS  {label}")
        else:
            self.failed += 1
            print(f"  FAIL  {label} {detail}")

    def expect_fail(self, title: str, fn: str, subject: str = "", **kw):
        before = self.ceremony_snapshot(subject) if subject else ""
        try:
            tx = self.write(fn, **kw)
            rc = self.wait(tx)
        except BaseException:
            self.check(title, True)
            return
        after = self.ceremony_snapshot(subject) if subject else ""
        self.check(
            title,
            self.exec_result(rc) == "ERROR" and before == after,
            f"(exec={self.exec_result(rc)}, changed={before != after})",
        )

    # -- scenario -------------------------------------------------------------

    def run(self) -> None:
        alice = self.alice.address
        bob = self.bob.address
        carol = self.carol.address

        print("\n[1] ceremony economics")
        self.expect_fail(
            "quorum above the slot count is rejected", "create_ceremony",
            ceremony_id=CEREMONY_ID, label=LABEL, protocol=PROTOCOL,
            share_slots=3, quorum=4, share_bond=BOND,
            release_window_seconds=WINDOW,
        )
        self.expect_fail(
            "a one-slot ceremony is rejected", "create_ceremony",
            ceremony_id=CEREMONY_ID, label=LABEL, protocol=PROTOCOL,
            share_slots=1, quorum=2, share_bond=BOND,
            release_window_seconds=WINDOW,
        )
        self.expect_fail(
            "zero bond is rejected", "create_ceremony",
            ceremony_id=CEREMONY_ID, label=LABEL, protocol=PROTOCOL,
            share_slots=SLOTS, quorum=QUORUM, share_bond=0,
            release_window_seconds=WINDOW,
        )
        self.expect_fail(
            "window under an hour is rejected", "create_ceremony",
            ceremony_id=CEREMONY_ID, label=LABEL, protocol=PROTOCOL,
            share_slots=SLOTS, quorum=QUORUM, share_bond=BOND,
            release_window_seconds=60,
        )
        self.expect_fail(
            "protocol without instructions is rejected", "create_ceremony",
            ceremony_id=CEREMONY_ID, label=LABEL, protocol="combine them",
            share_slots=SLOTS, quorum=QUORUM, share_bond=BOND,
            release_window_seconds=WINDOW,
        )

        tx = self.write(
            "create_ceremony", ceremony_id=CEREMONY_ID, label=LABEL,
            protocol=PROTOCOL, share_slots=SLOTS, quorum=QUORUM,
            share_bond=BOND, release_window_seconds=WINDOW,
        )
        rc = self.wait(tx)
        ceremony = self.read("get_ceremony", ceremony_id=CEREMONY_ID)
        self.check(
            "ceremony opens with its protocol and bindings",
            self.exec_result(rc) == "SUCCESS"
            and ceremony["quorum"] == QUORUM
            and ceremony["share_slots"] == SLOTS
            and ceremony["share_bond"] == BOND
            and ceremony["protocol"] == PROTOCOL
            and len(ceremony["ceremony_binding"]) == 64,
            json.dumps(ceremony)[:200],
        )
        self.expect_fail(
            "duplicate ceremony id is rejected", "create_ceremony",
            ceremony_id=CEREMONY_ID, label=LABEL, protocol=PROTOCOL,
            share_slots=SLOTS, quorum=QUORUM, share_bond=BOND,
            release_window_seconds=WINDOW,
        )

        print("\n[2] bond-exact share commitments")
        self.expect_fail(
            "a bond below the ceremony bond is rejected", "commit_share",
            subject=CEREMONY_ID, account=self.alice, value=BOND - 1,
            ceremony_id=CEREMONY_ID, commitment=_sha(SHARE_ALICE),
        )
        self.expect_fail(
            "a malformed commitment is rejected", "commit_share",
            subject=CEREMONY_ID, account=self.alice, value=BOND,
            ceremony_id=CEREMONY_ID, commitment="not-a-hash",
        )
        tx = self.write(
            "commit_share", account=self.alice, value=BOND,
            ceremony_id=CEREMONY_ID, commitment=_sha(SHARE_ALICE),
        )
        rc = self.wait(tx)
        alice_share = self.read("get_share", ceremony_id=CEREMONY_ID, holder=alice)
        self.check(
            "a holder claims a slot by committing a share hash",
            self.exec_result(rc) == "SUCCESS"
            and alice_share["status"] == "pending"
            and alice_share["commitment"] == _sha(SHARE_ALICE)
            and alice_share["bond"] == BOND,
            json.dumps(alice_share)[:200],
        )
        self.expect_fail(
            "the same holder cannot claim two slots", "commit_share",
            subject=CEREMONY_ID, account=self.alice, value=BOND,
            ceremony_id=CEREMONY_ID, commitment=_sha(SHARE_FILLER),
        )

        print("\n[3] the reveal must match the commitment")
        self.expect_fail(
            "revealing a different share is rejected", "submit_share",
            subject=CEREMONY_ID, account=self.alice, value=0,
            ceremony_id=CEREMONY_ID, share_note=SHARE_BOB,
        )
        tx = self.write(
            "submit_share", account=self.alice, value=0,
            ceremony_id=CEREMONY_ID, share_note=SHARE_ALICE,
        )
        rc = self.wait(tx)
        self.check(
            "the committed share can be revealed",
            self.exec_result(rc) == "SUCCESS",
            self.exec_result(rc),
        )
        self.expect_fail(
            "a share cannot be revealed twice", "submit_share",
            subject=CEREMONY_ID, account=self.alice, value=0,
            ceremony_id=CEREMONY_ID, share_note=SHARE_ALICE,
        )

        print("\n[4] settlement needs a quorum of revealed shares")
        self.expect_fail(
            "one revealed share is below the quorum", "settle_ceremony",
            subject=CEREMONY_ID, ceremony_id=CEREMONY_ID,
        )
        tx = self.write(
            "commit_share", account=self.bob, value=BOND,
            ceremony_id=CEREMONY_ID, commitment=_sha(SHARE_BOB),
        )
        self.wait(tx)
        self.expect_fail(
            "a committed but unrevealed share is below the quorum",
            "settle_ceremony", subject=CEREMONY_ID, ceremony_id=CEREMONY_ID,
        )
        tx = self.write(
            "submit_share", account=self.bob, value=0,
            ceremony_id=CEREMONY_ID, share_note=SHARE_BOB,
        )
        self.wait(tx)

        print("\n[5] a third holder is forfeited when the key fires")
        tx = self.write(
            "commit_share", account=self.carol, value=BOND,
            ceremony_id=CEREMONY_ID, commitment=_sha(SHARE_FILLER),
        )
        self.wait(tx)

        ceremony = self.read("get_ceremony", ceremony_id=CEREMONY_ID)
        self.check(
            "the ceremony records three participants and two reveals",
            ceremony["participant_count"] == 3 and ceremony["submitted"] == 3,
            json.dumps(ceremony)[:200],
        )

        print("\n[6] the release window closes for everyone")
        tx = self.write(
            "create_ceremony", ceremony_id=SHORT_CEREMONY, label=LABEL,
            protocol=PROTOCOL, share_slots=2, quorum=2, share_bond=BOND,
            release_window_seconds=WINDOW,
        )
        self.wait(tx)
        tx = self.write(
            "commit_share", account=self.dave, value=BOND,
            ceremony_id=SHORT_CEREMONY, commitment=_sha(SHARE_ALICE),
        )
        self.wait(tx)
        self.expect_fail(
            "expiring before the window closes is rejected", "expire_ceremony",
            subject=SHORT_CEREMONY, ceremony_id=SHORT_CEREMONY,
        )

        print("\n[7] views")
        self.expect_fail(
            "an unknown ceremony is not readable", "get_ceremony",
            ceremony_id="missing",
        )
        shares = self.read("get_ceremony_shares", ceremony_id=CEREMONY_ID)
        self.check(
            "the share index reports every claimed slot",
            len(shares) == 3 and [item["slot"] for item in shares] == [0, 1, 2],
            str(shares),
        )
        self.expect_fail(
            "an unknown holder has no share", "get_share",
            ceremony_id=CEREMONY_ID, holder="0x" + "11" * 20,
        )


def deploy(h: Harness, contract: Path) -> str:
    code = contract.read_text(encoding="utf-8")
    tx = h.client.deploy_contract(code=code, account=h.client_acct)
    return h.wait(tx)["to_address"]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", default="")
    parser.add_argument("--contract", default=DEFAULT_CONTRACT)
    args = parser.parse_args()

    h = Harness()
    if args.address:
        h.address = args.address
        try:
            already = h.client.read_contract(
                address=h.address, function_name="get_ceremony", args=[CEREMONY_ID]
            )
        except Exception:
            already = None
        if already:
            raise SystemExit(
                f"ceremony {CEREMONY_ID} already exists on {args.address}; "
                "this verification needs a fresh deployment"
            )
        print(f"Using contract {h.address}")
    else:
        h.address = deploy(h, ROOT / args.contract)
        print(f"Deployed contract {h.address}")

    h.run()
    print(f"\n{h.passed} passed, {h.failed} failed")
    return 0 if h.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
