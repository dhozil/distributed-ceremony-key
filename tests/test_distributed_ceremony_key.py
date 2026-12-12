"""Direct-mode tests for the DistributedCeremonyKey contract."""

import hashlib
import json
from unittest import mock

from gltest.direct import create_address

CEREMONY_ID = "release-ceremony"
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

OWNER_ADDR = create_address("dck-owner")
ALICE_ADDR = create_address("dck-alice")
BOB_ADDR = create_address("dck-bob")
CAROL_ADDR = create_address("dck-carol")
DAVE_ADDR = create_address("dck-dave")
STRANGER_ADDR = create_address("dck-stranger")

OWNER = "0x" + OWNER_ADDR.hex()
STRANGER = "0x" + STRANGER_ADDR.hex()

SHARE_A = "material 9f2c: first half of the release secret"
SHARE_B = "material 4b81: second half of the release secret"
SHARE_FILLER = "note 0001: this fragment does not combine with anything"

FIRE_JSON = json.dumps(
    {
        "key": "reconstructs",
        "release": "fire",
        "reasoning": (
            "The two revealed fragments concatenate into the release secret and "
            "request an immediate release."
        ),
    }
)
HOLD_JSON = json.dumps(
    {
        "key": "reconstructs",
        "release": "hold",
        "reasoning": (
            "The fragments reconstruct the secret but only state conditions that "
            "must be checked later, so no release may fire now."
        ),
    }
)
ABORT_JSON = json.dumps(
    {
        "key": "does_not_reconstruct",
        "release": "abort",
        "reasoning": (
            "The fragments belong to different ceremonies and cannot be combined "
            "into a single secret."
        ),
    }
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _create(
    direct_vm,
    contract,
    ceremony_id=CEREMONY_ID,
    label=LABEL,
    protocol=PROTOCOL,
    slots=SLOTS,
    quorum=QUORUM,
    bond=BOND,
    window=WINDOW,
):
    direct_vm.sender = OWNER_ADDR
    direct_vm.value = 0
    return contract.create_ceremony(
        ceremony_id=ceremony_id,
        label=label,
        protocol=protocol,
        share_slots=slots,
        quorum=quorum,
        share_bond=bond,
        release_window_seconds=window,
    )


def _commit(direct_vm, contract, sender, share, ceremony_id=CEREMONY_ID, value=BOND):
    direct_vm.sender = sender
    direct_vm.value = value
    return contract.commit_share(
        ceremony_id=ceremony_id, commitment=_sha(share)
    )


def _submit(direct_vm, contract, sender, share, ceremony_id=CEREMONY_ID):
    direct_vm.sender = sender
    direct_vm.value = 0
    return contract.submit_share(ceremony_id=ceremony_id, share_note=share)


def _quorum(direct_vm, contract):
    """Two holders commit and reveal their shares."""
    _commit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    _commit(direct_vm, contract, BOB_ADDR, SHARE_B)
    direct_vm.sender = OWNER_ADDR
    direct_vm.value = 0
    contract.freeze_ceremony(CEREMONY_ID)
    _submit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    _submit(direct_vm, contract, BOB_ADDR, SHARE_B)


def _mock_verdict(direct_vm, payload):
    direct_vm.mock_llm(r"release reasoner for a key ceremony", payload)


def _settle(direct_vm, contract, payload=FIRE_JSON, ceremony_id=CEREMONY_ID):
    _mock_verdict(direct_vm, payload)
    direct_vm.sender = STRANGER_ADDR
    direct_vm.value = 0
    return contract.settle_ceremony(ceremony_id)



import pytest


def test_terms_and_slots(direct_vm, direct_deploy):
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    for args, error in [({"slots": 1}, "between 2 and 10"),
                        ({"quorum": 5}, "Quorum"), ({"bond": 0}, "positive"),
                        ({"window": 60}, "too short"),
                        ({"protocol": "combine"}, "Protocol must")]:
        with direct_vm.expect_revert(error):
            _create(direct_vm, c, **args)
    _create(direct_vm, c, slots=2)
    _commit(direct_vm, c, ALICE_ADDR, SHARE_A)
    with direct_vm.expect_revert("already committed"):
        _commit(direct_vm, c, ALICE_ADDR, SHARE_B)
    _commit(direct_vm, c, BOB_ADDR, SHARE_B)
    with direct_vm.expect_revert("already claimed"):
        _commit(direct_vm, c, CAROL_ADDR, SHARE_FILLER)


def test_commitment_phase_and_auth(direct_vm, direct_deploy):
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, c)
    with direct_vm.expect_revert("Share bond must equal"):
        _commit(direct_vm, c, ALICE_ADDR, SHARE_A, value=BOND-1)
    _commit(direct_vm, c, ALICE_ADDR, SHARE_A)
    with direct_vm.expect_revert("Freeze commitments"):
        _submit(direct_vm, c, ALICE_ADDR, SHARE_A)
    with direct_vm.expect_revert("Only the owner"):
        c.freeze_ceremony(CEREMONY_ID)
    direct_vm.sender = OWNER_ADDR
    with direct_vm.expect_revert("Not enough commitments"):
        c.freeze_ceremony(CEREMONY_ID)
    _commit(direct_vm, c, BOB_ADDR, SHARE_B)
    direct_vm.sender = OWNER_ADDR
    c.freeze_ceremony(CEREMONY_ID)
    with direct_vm.expect_revert("Commit phase is closed"):
        _commit(direct_vm, c, CAROL_ADDR, SHARE_FILLER)
    with direct_vm.expect_revert("does not match"):
        _submit(direct_vm, c, ALICE_ADDR, SHARE_B)
    _submit(direct_vm, c, ALICE_ADDR, SHARE_A)
    with direct_vm.expect_revert("already submitted"):
        _submit(direct_vm, c, ALICE_ADDR, SHARE_A)
    assert c.get_ceremony(CEREMONY_ID)["submitted"] == 1
    with direct_vm.expect_revert("quorum of revealed"):
        _settle(direct_vm, c)


@pytest.mark.parametrize("payload,release", [(FIRE_JSON,"fire"),(HOLD_JSON,"hold"),(ABORT_JSON,"abort")])
def test_consensus_outcomes_and_terminal_replay(direct_vm, direct_deploy, payload, release):
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, c)
    _quorum(direct_vm, c)
    result = _settle(direct_vm, c, payload)
    assert result["release"] == release
    assert c.get_ceremony(CEREMONY_ID)["release"] == release
    assert sorted(amount for _, amount in direct_vm._test_transfers) == [BOND, BOND]
    with direct_vm.expect_revert("already settled"):
        _settle(direct_vm, c)
    with direct_vm.expect_revert("not open"):
        _commit(direct_vm, c, CAROL_ADDR, SHARE_FILLER)


@pytest.mark.parametrize("payload,release", [(FIRE_JSON,"fire"),(HOLD_JSON,"hold"),(ABORT_JSON,"abort")])
def test_withheld_bonds_and_deadline(direct_vm, direct_deploy, payload, release):
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, c)
    _commit(direct_vm, c, CAROL_ADDR, SHARE_FILLER)
    _quorum(direct_vm, c)
    with direct_vm.expect_revert("every reveal or the deadline"):
        _settle(direct_vm, c, payload)
    direct_vm.warp(c.get_ceremony(CEREMONY_ID)["release_deadline"] + "Z")
    result = _settle(direct_vm, c, payload)
    transfers = direct_vm._test_transfers
    assert sum(a for _,a in transfers) == BOND*3
    if release == "fire":
        assert result["each_revealed_paid"] == 150
        assert len(transfers) == 2
    else:
        assert len(transfers) == 3
        assert ("0x"+CAROL_ADDR.hex(), BOND) in transfers
        assert result["owner_refund"] == 0


def test_freeze_guarantees_full_reveal_duration(direct_vm, direct_deploy):
    from datetime import datetime, timedelta
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, c)
    _commit(direct_vm, c, ALICE_ADDR, SHARE_A)
    _commit(direct_vm, c, BOB_ADDR, SHARE_B)
    deadline = datetime.fromisoformat(c.get_ceremony(CEREMONY_ID)["release_deadline"])
    direct_vm.warp(str(deadline-timedelta(seconds=1))+"Z")
    direct_vm.sender = OWNER_ADDR
    c.freeze_ceremony(CEREMONY_ID)
    assert datetime.fromisoformat(c.get_ceremony(CEREMONY_ID)["release_deadline"]) == deadline+timedelta(seconds=WINDOW-1)


def test_consensus_timeout_and_no_quorum_refunds(direct_vm, direct_deploy):
    from datetime import datetime, timedelta
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, c)
    _quorum(direct_vm, c)
    deadline = c.get_ceremony(CEREMONY_ID)["release_deadline"]
    direct_vm.warp(deadline+"Z")
    with direct_vm.expect_revert("must use consensus"):
        c.expire_ceremony(CEREMONY_ID)
    direct_vm.warp(str(datetime.fromisoformat(deadline)+timedelta(seconds=WINDOW))+"Z")
    assert c.expire_ceremony(CEREMONY_ID)["returned_amount"] == 2*BOND
    assert sum(a for _,a in direct_vm._test_transfers) == 2*BOND


def test_validator_reruns_and_rejects_different_key(direct_vm, direct_deploy):
    c = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm,c)
    _quorum(direct_vm,c)
    _settle(direct_vm,c)
    leader, validator, result = direct_vm._captured_validators[-1]
    from genlayer import gl
    assert validator(gl.vm.Return(result))
    direct_vm.clear_mocks()
    _mock_verdict(direct_vm,ABORT_JSON)
    assert not validator(gl.vm.Return(result))


def test_contradictory_model_output_reverts(direct_vm,direct_deploy):
    c=direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm,c)
    _quorum(direct_vm,c)
    with direct_vm.expect_revert("contradicts"):
        _settle(direct_vm,c,json.dumps({"key":"does_not_reconstruct","release":"fire","reasoning":"wrong"}))
