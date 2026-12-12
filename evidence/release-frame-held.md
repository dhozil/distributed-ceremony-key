# Conditional authorization example

Protocol: ORION operations and ORION security must both authorize the release.

Operations fragment: ORION operations approves release now
Security fragment: ORION security approves only after the next audit

The fragments concern the same release and form a consistent conditional
authorization, but do not authorize immediate action. The expected consensus is
key=reconstructs, release=hold. This terminal ceremony refunds each original bond;
a future approval requires a new ceremony. No cryptographic key is reconstructed.
