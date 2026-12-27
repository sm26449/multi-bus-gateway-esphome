# 0004: A dedicated broker account for nodes, confined by ACL

- **Status:** accepted
- **Date:** 2026-10-10

## Context

The first images carried a broker account with full access. A board's flash can be read by whoever holds it, so one
lost node would have given full broker access, every other device's commands included.

## Decision

- **Every image carries the `mbg-node` account.**
  - Its password is random and lives only in the service's `.env`, in the broker's password file (hashed), in the
    compiler's `secrets.yaml`, and in the firmware.
- **The account's ACL** (as decided; the full one today is in [mqtt-contract.md](../mqtt-contract.md#broker-accounts-and-acl)):
  ```
  user mbg-node
  topic write mbg/nodes/+/announce
  topic write mbg/nodes/+/event
  topic read mbg/nodes/+/cmd
  ```
  A node can say who it is and answer. It can read commands, but it cannot send any, so a stolen board cannot command
  the others.
- **The service refuses to prepare images** (409) when the node account is missing or the same as its own.
- **The default birth/will topic** (`<name>/status`) lies outside the ACL, so it is disabled. The announcements show
  that a node is alive.

## Consequences

- **A stolen board** gives write access to announcements and events, and read access to commands.
  - It can make other nodes look online or offline (security.md G2).
  - It can read other nodes' update URLs while their tokens live (G5).
- **Rotation** needs a second account, because Mosquitto has one password per user (security.md, "Rotating the node
  password").
- **New node topics** (`state`, `set`) need ACL lines, added together with the feature.
