# Portal submission

DistributedCeremonyKey coordinates a public release authorization from complementary,
committed fragments. The owner freezes commitments before reveal, starting a full
reveal window. Validators independently interpret the immutable protocol and all
revealed fragments, comparing both reconstruction and release fields. Fire records
immediate authorization and distributes withheld bonds only after the deadline;
hold/abort refund each original holder. State becomes terminal before transfer.
A hard timeout refunds all bonds if AI cannot settle a revealed quorum.

Fragments are public semantic approvals, not cryptographic key shares or private-key
reconstruction. A protocol can recognize conditional approvals (hold) or require
unconditional ones (abort for a conditional fragment).

Repository: https://github.com/dhozil/distributed-ceremony-key
Live studionet address: `0x90B6adfA6219DaE4ea7644F4018107621c097176`
Source: `contracts/distributed_ceremony_key.py`
Deployment transaction: `0xd15804c7db54c4db0383576062848d82b25ec21950225f35d9bf0aafe99fa387`

Lint passed; 12 local tests and 57 on-chain checks passed. Real validator
majorities produced fire, hold and abort. Receipts confirm exact recipient addresses
and 100-wei bond amounts; source bytes match the deployment. README distinguishes
real consensus tests from local clock-warp tests for withheld bonds and hard-timeout
refunds. All transaction evidence is in `evidence/verification.json`.
