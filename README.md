# DistributedCeremonyKey

Bonded coordination for a public release authorization assembled from complementary
human-readable fragments. Validators decide whether the entire revealed set
supports immediate action, a conditional hold, or abort. The result settles bonds
and records an immutable release decision.

This is semantic coordination, not cryptographic secret sharing. Reveals are public;
no private key is generated, no Shamir reconstruction occurs, and no treasury is
unlocked. Distinct addresses are not proof of distinct humans.

## Deployment and verification

Studionet (chain `61999`): [`0x90B6adfA6219DaE4ea7644F4018107621c097176`](https://explorer-studio.genlayer.com/address/0x90B6adfA6219DaE4ea7644F4018107621c097176).

Deploy transaction: `0xd15804c7db54c4db0383576062848d82b25ec21950225f35d9bf0aafe99fa387`.

Source SHA-256: `c9190fbad732a2e3406313f9aa74b7d26c3f2bc9b1ab11dcd9bb4ec5443e1cb5` (verified against `gen_getContractCode`).

Validation: lint passed; **12 local tests** and **57 on-chain checks** passed over 38 transactions.

| AI outcome | Transaction | Validator votes |
|---|---|---|
| fire | `0x3b971cc745f987449546f66e6664f6406572b7807a6d63d7b9ad603808f38476` | 3 agree, 2 idle, 0 disagree |
| abort | `0x476838a9c42331572fbd7999e4ad0ec9d0909f9545d6e5e18ba3664f6ae84eb1` | 3 agree, 1 idle, 1 disagree |
| hold | `0x3a4f3aafa158117f03c048b4e3e13df4eb9d2ab41e1a336d1da766a8b3eb9e64` | 3 agree, 2 idle, 0 disagree |

[Full receipts, verdicts, transfer messages and outcomes](evidence/verification.json).
All three decisions match terminal storage and emit exactly the two original 100-wei bonds to their holders in the all-revealed examples. The abort case includes one dissenting validator; the network accepted its majority decision.

## Flow and economics

1. Owner calls `create_ceremony` with immutable protocol, 2â€“10 slots, quorum, exact
   bond and a window of 1 hourâ€“180 days. Participation uses distinct addresses.
2. Holders `commit_share` with SHA-256 of their eventual fragment and exact bond.
3. Owner calls `freeze_ceremony` after at least quorum commitments. The roster is
   sealed and a fresh full reveal duration starts. Further commitments are rejected.
4. Each holder `submit_share`s the exact committed text. Nobody can substitute
   another holder's fragment or reveal twice.
5. Anyone may `settle_ceremony` when all committed holders revealed, or after the
   reveal deadline if a revealed quorum exists. Settlement remains possible until
   a further full window elapses. Early settlement cannot confiscate withheld bonds.

| Result | Meaning | Settlement |
|---|---|---|
| `fire` | Every revealed fragment is valid and together authorizes immediate action | Each revealed holder gets its bond plus an equal share of non-revealer bonds; integer remainder to owner |
| `hold` | Valid, consistent authorization requires a later condition | Every original holder gets its own bond back |
| `abort` | Entire set is invalid, inconsistent, irrelevant or contains filler | Every original holder gets its own bond back |

All three outcomes are terminal. `hold` does not schedule a later action; it closes
this ceremony. A subsequent proposal requires a new ceremony and commitments.

Anyone may `expire_ceremony` after the deadline if quorum was not revealed. If there
is a quorum but AI cannot settle, a hard timeout at reveal deadline plus one full
window permits refunds to every original holder without AI. `settle_ceremony` is
rejected at or after that hard timeout, removing a settle/refund ambiguity.
An owner that never freezes cannot lock bonds beyond the initial commit deadline.

## Consensus boundary and limits

The contract assembles fragments from storage. Callers cannot pass a settlement
verdict or replace the evidence. Leader and validators independently analyze the
immutable protocol and public fragments, comparing both `key` and `release` exactly.
`key` describes validity of the entire set, not a valid subset. Irrelevant, duplicate
or contradictory fragments make the whole set invalid; a conditional but consistent
authorization can hold. Reasoning is recorded but never controls payout arithmetic.
All state is terminal before any transfer is emitted, preventing repeated payouts.

Frontends may collect fragments, calculate hashes and display results; they do not
provide an authoritative release decision. Protocol quality and holder selection
remain application responsibilities. Open participation can suffer slot squatting
or Sybil participation; identity/allowlist enforcement is outside this primitive.
An application must select a clear protocol with a meaningful interpretation for
all quorum subsets. The demo uses ORION operations/security approvals.

External messages execute according to network finality. Acceptance and scheduled
payout accounting do not themselves prove recipient delivery. Read the network's
[message semantics](https://docs.genlayer.com/developers/intelligent-contracts/features/messages).

## Reproduce

Python 3.12 with the pinned runner header. Install `requirements.txt`, then run:

```text
genvm-lint check contracts/distributed_ceremony_key.py --json
python -m pytest tests/ -q
python -u scripts/verify_onchain.py
```

The last command deploys a fresh studionet instance, verifies its source bytes, and
executes real `fire`, `hold`, `abort` consensus plus commitment, freeze, authorization
and replay checks. `--address` expects a fresh unused instance. The signing key comes
from `STUDIONET_PRIVATE_KEY` or ignored `.wallets/studionet.json`. Live fee deposits
are estimated by the SDK; private keys are never printed or committed.

Local tests use real SDK storage and a pinned-SDK compatibility bridge. I/O and
transfers are mocked and selected tests invoke the validator callback independently.
They cover withheld-bond distribution, full reveal duration, hard timeout refunds,
exact key/release comparison and terminal replay. Deadline/refund cases use a local
clock warp; the live contract's minimum hour is retained. The live suite exercises
all-revealed settlements and preserves receipts in `evidence/verification.json`.
