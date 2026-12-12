# Boundary evidence: a release frame that must not fire today

## Frame custody: no release today

The frame below is a conditional release instruction. It authorises a release only
after the conditions listed in clause 3 have been verified. Those conditions are
verified in a later step, so the frame must not be used to release anything yet.

Frame id: frame-2025-04-03
Custodian: node-eu-1

1. The custodian holds one of the release fragments for this frame.
2. The frame is valid for the treasury endpoint only.
3. Before any release, the following must be checked by the release committee:
   the endpoint address, the amount, and the two sensitive-data approvals.
4. Until clause 3 has been verified, this frame authorises nothing.

This frame reconstructs the release material correctly, but it explicitly asks for
a later verification step before anything may fire.
