# Ceremony protocol: the treasury release key

This document is the protocol a ceremony commits to. It is quoted verbatim in every
prompt the contract sends, so the standard a release is judged against cannot be
changed after the fact.

## The secret

The release secret is a single 32-byte value that authorises one transfer from the
treasury endpoint. It is never written anywhere. It was split into four release
fragments at the signing ceremony; any two fragments concatenate into the working
secret. One fragment alone is inert and reveals nothing about the others.

## What a fragment looks like

A fragment is a short raw string, for example:

    material 9f2c: first half of the release secret

It is submitted as-is. Prose about having contributed, an offer to contribute, or a
claim of good faith is not a fragment and does not count towards the quorum.

## Firing and holding

A ceremony fires when the revealed fragments reconstruct the secret and carry an
instruction to release now. A ceremony holds when the fragments reconstruct the
secret but only state conditions that must be verified later, and aborts when the
fragments cannot reconstruct the secret at all.

## Why the contract decides

No single holder can release the funds, and no off-chain note can decide whether
the key exists. The contract assembles the revealed fragments itself and asks
validators one categorical question about them; the bond payouts then follow from
their answer in deterministic code.
