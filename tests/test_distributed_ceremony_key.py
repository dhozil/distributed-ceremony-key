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
    _submit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    _submit(direct_vm, contract, BOB_ADDR, SHARE_B)


def _mock_verdict(direct_vm, payload):
    direct_vm.mock_llm(r"release reasoner for a key ceremony", payload)


def _settle(direct_vm, contract, payload=FIRE_JSON, ceremony_id=CEREMONY_ID):
    _mock_verdict(direct_vm, payload)
    direct_vm.sender = STRANGER_ADDR
    direct_vm.value = 0
    return contract.settle_ceremony(ceremony_id)


def test_create_ceremony_validates_the_protocol_and_economics(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    direct_vm.check_pickling = True

    with direct_vm.expect_revert("Ceremony id must be 1-64 characters"):
        _create(direct_vm, contract, ceremony_id="")
    with direct_vm.expect_revert("Label must be 3-160 characters"):
        _create(direct_vm, contract, label="ab")
    with direct_vm.expect_revert("Protocol must explain how the shares reconstruct"):
        _create(direct_vm, contract, protocol="shares combine")
    with direct_vm.expect_revert("Share slots must be between 2 and 10"):
        _create(direct_vm, contract, slots=1)
    with direct_vm.expect_revert("Quorum must be between 2 and the number of slots"):
        _create(direct_vm, contract, slots=4, quorum=1)
    with direct_vm.expect_revert("Quorum must be between 2 and the number of slots"):
        _create(direct_vm, contract, slots=3, quorum=4)
    with direct_vm.expect_revert("Share bond must be positive"):
        _create(direct_vm, contract, bond=0)
    with direct_vm.expect_revert("Release window is too short"):
        _create(direct_vm, contract, window=60)
    with direct_vm.expect_revert("Release window exceeds 180 days"):
        _create(direct_vm, contract, window=181 * 24 * 3600)

    result = _create(direct_vm, contract)
    assert result["status"] == "open"
    assert result["quorum"] == QUORUM
    assert result["share_slots"] == SLOTS
    assert len(result["ceremony_binding"]) == 64

    with direct_vm.expect_revert("Ceremony already exists"):
        _create(direct_vm, contract)


def test_commit_share_claims_a_slot_with_the_exact_bond(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)

    direct_vm.sender = ALICE_ADDR
    direct_vm.value = BOND
    with direct_vm.expect_revert("Share commitment must be 64 hex characters"):
        contract.commit_share(ceremony_id=CEREMONY_ID, commitment="abc")

    with direct_vm.expect_revert("Share bond must equal the ceremony bond"):
        _commit(direct_vm, contract, ALICE_ADDR, SHARE_A, value=BOND - 1)

    result = _commit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    assert result["status"] == "pending"
    assert result["participants"] == 1
    assert result["holder"].lower() == "0x" + ALICE_ADDR.hex().lower()

    with direct_vm.expect_revert("This holder already committed a share"):
        _commit(direct_vm, contract, ALICE_ADDR, SHARE_B)

    share = contract.get_share(CEREMONY_ID, "0x" + ALICE_ADDR.hex())
    assert share["status"] == "pending"
    assert share["commitment"] == _sha(SHARE_A)
    assert share["bond"] == BOND


def test_share_slots_are_bounded_by_the_ceremony(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract, slots=2, quorum=2)

    _commit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    _commit(direct_vm, contract, BOB_ADDR, SHARE_B)

    with direct_vm.expect_revert("Every share slot is already claimed"):
        _commit(direct_vm, contract, CAROL_ADDR, SHARE_FILLER)


def test_reveal_must_match_the_commitment(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)

    with direct_vm.expect_revert("This holder has not committed a share yet"):
        _submit(direct_vm, contract, BOB_ADDR, SHARE_B)

    _commit(direct_vm, contract, ALICE_ADDR, SHARE_A)

    with direct_vm.expect_revert("Revealed share does not match the commitment"):
        _submit(direct_vm, contract, ALICE_ADDR, SHARE_B)

    result = _submit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    assert result["status"] == "submitted"
    assert result["revealed"] == 0

    with direct_vm.expect_revert("already submitted"):
        _submit(direct_vm, contract, ALICE_ADDR, SHARE_A)

    share = contract.get_share(CEREMONY_ID, "0x" + ALICE_ADDR.hex())
    assert share["note"] == SHARE_A


def test_submitted_share_must_be_a_judgeable_fragment(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)

    cases = (
        (ALICE_ADDR, "no", "too short to be a protocol fragment"),
        (BOB_ADDR, "x" * 281, "too long"),
        (CAROL_ADDR, "fragment with emoji \u2b50 inside", "unsupported characters"),
    )
    for sender, note, message in cases:
        _commit(direct_vm, contract, sender, note)
        with direct_vm.expect_revert(message):
            _submit(direct_vm, contract, sender, note)


def test_settlement_requires_a_quorum_of_revealed_shares(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)

    _commit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    with direct_vm.expect_revert("has not reached its quorum of revealed shares"):
        _settle(direct_vm, contract)

    _submit(direct_vm, contract, ALICE_ADDR, SHARE_A)
    _commit(direct_vm, contract, BOB_ADDR, SHARE_B)
    with direct_vm.expect_revert("has not reached its quorum of revealed shares"):
        _settle(direct_vm, contract)


def test_fire_pays_the_revealed_holders_and_forfeits_the_rest(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _quorum(direct_vm, contract)
    _commit(direct_vm, contract, CAROL_ADDR, SHARE_FILLER)

    result = _settle(direct_vm, contract)

    assert result["release"] == "fire"
    assert result["status"] == "settled"
    assert result["each_revealed_paid"] == BOND + (BOND // 2)
    assert result["owner_refund"] == 0
    assert result["participants"] == 3

    ceremony = contract.get_ceremony(CEREMONY_ID)
    assert ceremony["status"] == "settled"
    assert ceremony["fires_at"] != ""

    for address in (ALICE_ADDR, BOB_ADDR):
        share = contract.get_share(CEREMONY_ID, "0x" + address.hex())
        assert share["status"] == "revealed"
        assert share["revealed_at"] != ""


def _non_firing_settlement(direct_vm, direct_deploy, payload):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _quorum(direct_vm, contract)
    _commit(direct_vm, contract, CAROL_ADDR, SHARE_FILLER)

    result = _settle(direct_vm, contract, payload=payload)

    assert result["each_revealed_paid"] == BOND
    assert result["owner_refund"] == BOND
    assert contract.get_ceremony(CEREMONY_ID)["fires_at"] == ""
    return result


def test_hold_returns_every_bond(direct_vm, direct_deploy):
    assert _non_firing_settlement(direct_vm, direct_deploy, HOLD_JSON)["release"] == "hold"


def test_abort_returns_every_bond(direct_vm, direct_deploy):
    assert _non_firing_settlement(direct_vm, direct_deploy, ABORT_JSON)["release"] == "abort"


def test_settlement_is_terminal_and_cannot_be_replayed(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _quorum(direct_vm, contract)
    _settle(direct_vm, contract)

    with direct_vm.expect_revert("Ceremony is already settled"):
        _settle(direct_vm, contract)
    with direct_vm.expect_revert("Ceremony is not open"):
        _commit(direct_vm, contract, CAROL_ADDR, SHARE_FILLER)
    with direct_vm.expect_revert("Ceremony is not open"):
        _submit(direct_vm, contract, ALICE_ADDR, SHARE_A)


def test_unknown_verdict_is_rejected_by_the_settlement(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _quorum(direct_vm, contract)

    with direct_vm.expect_revert("unknown verdict"):
        _settle(
            direct_vm,
            contract,
            payload=json.dumps(
                {"key": "reconstructs", "release": "release_now", "reasoning": "x"}
            ),
        )


def test_settlement_reads_the_revealed_fragments_not_the_commitments(
    direct_vm, direct_deploy
):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _quorum(direct_vm, contract)

    seen = []

    def fake(prompt):
        seen.append(prompt)
        return json.loads(FIRE_JSON)

    with mock.patch(
        "genlayer.gl.nondet.exec_prompt", side_effect=lambda *a, **k: fake(a[0])
    ):
        result = contract.settle_ceremony(CEREMONY_ID)

    assert result["release"] == "fire"
    prompt = seen[0]
    assert SHARE_A in prompt
    assert SHARE_B in prompt
    assert _sha(SHARE_A) not in prompt
    assert len(result["digest"]) == 64


def test_expire_returns_bonds_after_the_window(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _commit(direct_vm, contract, ALICE_ADDR, SHARE_A)

    with direct_vm.expect_revert("The release window has not closed"):
        contract.expire_ceremony(CEREMONY_ID)

    direct_vm.warp("2099-01-01T00:00:00Z")
    result = contract.expire_ceremony(CEREMONY_ID)

    assert result["status"] == "expired"
    assert result["returned_holders"] == 1
    assert result["returned_amount"] == BOND

    with direct_vm.expect_revert("Ceremony is not open"):
        contract.expire_ceremony(CEREMONY_ID)


def test_views_expose_the_record(direct_vm, direct_deploy):
    contract = direct_deploy("contracts/distributed_ceremony_key.py")
    _create(direct_vm, contract)
    _quorum(direct_vm, contract)

    shares = contract.get_ceremony_shares(CEREMONY_ID)
    assert [item["slot"] for item in shares] == [0, 1]
    assert [item["status"] for item in shares] == ["submitted", "submitted"]

    ceremony = contract.get_ceremony(CEREMONY_ID)
    assert ceremony["participant_count"] == 2
    assert ceremony["quorum"] == QUORUM
    assert ceremony["protocol"] == PROTOCOL

    with direct_vm.expect_revert("Ceremony not found"):
        contract.get_ceremony("missing")
    with direct_vm.expect_revert("Share not found"):
        contract.get_share(CEREMONY_ID, STRANGER)
