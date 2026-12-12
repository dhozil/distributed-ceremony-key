# Public release authorization protocol

Two distinct holder addresses provide complementary ORION authorizations:

- ORION operations approves release now
- ORION security approves release now

Both immediate approvals make the entire authorization valid: fire. A consistent
security approval conditional on a later audit means hold. A fragment for another
project, duplicate or filler invalidates the entire set: abort.

The owner freezes the roster before any reveal, starting a fresh reveal window.
All revealed fragments and the protocol are public. This is semantic coordination,
not cryptographic secret sharing; it generates no private key or treasury transfer.
The on-chain effect is a terminal release record and deterministic bond settlement.
