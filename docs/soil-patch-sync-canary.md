# Soil patch sync — two-device canary

Devices: **agora-one** (device `dev1`, Linux x86_64) and **batty** (device `dev2`,
Linux x86_64, reachable over the tailnet; `ssh batty` works with the existing
tunnel key). Studio and Neo were probed first and refused SSH
(`Permission denied (publickey…)` for every available key), so this run does not
claim them; see "Blockers".

Transport: `fungos-vfs` content-addressed store, `sync pull` over SSH, then a
local materialization. No shared token and no localhost stand-in for the peer:
device2 is a separate host with its own VFS root, CAS, state directory, and
process. Patches are signed by the dev authoring key and verified independently
on each device.

- base revision: `3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46`
- author trust key: `5f5e17d64f1e825ef735c00a71ac193b69f3d4147f5e6b6af3aedbff7d794c42`
- patch A cid: `b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102`
- patch B cid: `9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82`
- `greet` fingerprint at authoring time: `0a41670b0eca37cbc31b46c43c22cbc16b74d0cde9173b8093ed2c7d3169a235`
- device binary sha256 (same file on both hosts): `fffc6ef6224163092e96329420e8c918d4d2d47d98072a4ba8959ad794e2f289`
- `fungos-vfs` peer binary sha256: `d45d430c0db55ce917840d182c42e55555b892c1b33c334c9261ac75759c3701`

Device1 runs with `--device-id dev1 --patch-vfs-root v1`; device2 runs the same
static binary on batty with `--device-id dev2 --patch-vfs-root v2`. The desired
profile and the signed payloads travel only through the VFS; per-device state,
overrides, and applied order stay local.


## 1. Device1: sign, install, enable, export into the VFS

```text
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/manifest.json",
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/payload.json",
    "path": "patches/b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102/manifest.json",
    "path": "patches/b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102/payload.json",
    "path": "profiles/dev.demo/dev1.json",
sync pull: 0 {"applied":8,"attempts":1,"bytes":11097,"content_bytes":3507,"diverged":0,"duplicate":0,"entries":8,"resumed_from":0,"session":null,"snapshot":false} 
batty v2: 0 [
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/manifest.json",
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/payload.json",
    "path": "patches/b6 
export: 0 {
  "prefix": "patches",
  "written": 4,
  "device": "dev1",
  "revision": "c86798b8c353185b55b39e65b707492e3f805621e2aaff76a17f227178d6e279",
```

## 2. Device2: import over the replicated VFS, apply, restart
remote pid 3052519

##### device2 imports the profile replicated over VFS

```json
{
  "imported": true,
  "from": "dev1",
  "revision": "c86798b8c353185b55b39e65b707492e3f805621e2aaff76a17f227178d6e279",
  "conflicts": []
}
```

##### device2 status (desired vs applied)

```json
{
  "device": "dev2",
  "desired": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "quarantined": [],
  "sync": {
    "last_export": null,
    "offline_ops": true,
    "peers": {
      "dev1": "c86798b8c353185b55b39e65b707492e3f805621e2aaff76a17f227178d6e279"
    }
  }
}
```

##### device2 eval (canary-a)

```json
{
  "elapsed_ms": 0,
  "revision": "3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46",
  "steps_used": 2,
  "text": "1",
  "value": 1
}
```

##### device2 eval (greet)

```json
{
  "elapsed_ms": 0,
  "revision": "3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46",
  "steps_used": 2,
  "text": "\"hello patched\"",
  "value": "hello patched"
}
```
restarted pid 3052728

##### after restart: status

```json
{
  "device": "dev2",
  "desired": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "sync": {
    "last_export": null,
    "offline_ops": true,
    "peers": {
      "dev1": "c86798b8c353185b55b39e65b707492e3f805621e2aaff76a17f227178d6e279"
    }
  }
}
```

##### after restart: eval (greet)

```json
{
  "elapsed_ms": 0,
  "revision": "3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46",
  "steps_used": 2,
  "text": "\"hello patched\"",
  "value": "hello patched"
}
```

## 3. Concurrent edits, tombstone, restart, incompatibility, ACL, export, VFS
### conflict: both devices reorder offline ==

#### dev1 applies its own order

```json
{
  "desired": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
  ],
  "applied": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
  ],
  "profile": {
    "acl": [],
    "conflicts": [],
    "device": "dev1",
    "ops": [
      {
        "actor": "dev1",
        "at_ms": 1796258800532,
        "id": "592337755eeda35cc190a46d4f4d06dcad263fc368c0bc902751946eab1ea411",
        "kind": "enable",
        "lamport": 1,
        "payload": "",
        "target": "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
      },
      {
        "actor": "dev1",
        "at_ms": 1796258800558,
        "id": "a34bf6fa963596cb32a94f2e63d63a5a30fe65859868c2e91d653b26dbc56384",
        "kind": "enable",
        "lamport": 2,
        "payload": "",
        "target": "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
      },
      {
        "actor": "dev1",
        "at_ms": 1796258810205,
        "id": "68f780391315c7bce0cc51fc92b2d71c94d1af5aa47079c169f750611fe526c4",
        "kind": "reorder",
        "lamport": 3,
        "payload": "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82,b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
        "target": "order"
      }
    ],
    "revision": "8e82cc78956dd9c2f318cf8a23eaf707cf3302f7ec35c3cdb8bb65998d78db91",
    "schema": 1,
    "scope": "personal",
    "spore": "dev.demo"
  }
}
```

#### dev2 applies its own order

```json
{
  "desired": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "profile": {
    "acl": [],
    "conflicts": [],
    "device": "dev2",
    "ops": [
      {
        "actor": "dev1",
        "at_ms": 1796258800532,
        "id": "592337755eeda35cc190a46d4f4d06dcad263fc368c0bc902751946eab1ea411",
        "kind": "enable",
        "lamport": 1,
        "payload": "",
        "target": "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
      },
      {
        "actor": "dev1",
        "at_ms": 1796258800558,
        "id": "a34bf6fa963596cb32a94f2e63d63a5a30fe65859868c2e91d653b26dbc56384",
        "kind": "enable",
        "lamport": 2,
        "payload": "",
        "target": "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
      },
      {
        "actor": "dev2",
        "at_ms": 1796258810240,
        "id": "d48aab9b372259d382eb08a518c7d476a0b914f7405c9ed78e9fa077e8044d82",
        "kind": "reorder",
        "lamport": 3,
        "payload": "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102,9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
        "target": "order"
      }
    ],
    "revision": "33d4ca9144acd015dc7fe58e446af0f083997e5c5992b594192f10e7e26efe9e",
    "schema": 1,
    "scope": "personal",
    "spore": "dev.demo"
  }
}
```

#### dev1 imports dev2's concurrent profile

```json
{
  "imported": true,
  "conflicts": [
    {
      "a": "68f780391315c7bce0cc51fc92b2d71c94d1af5aa47079c169f750611fe526c4",
      "b": "d48aab9b372259d382eb08a518c7d476a0b914f7405c9ed78e9fa077e8044d82",
      "detail": "reorder from dev1 and reorder from dev2 are concurrent and disagree",
      "target": "order"
    }
  ]
}
```

#### dev1 after merge (applied preserved)

```json
{
  "desired": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
  ],
  "applied": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
  ],
  "quarantined": []
}
```

#### dev2 imports dev1's concurrent profile

```json
{
  "imported": true,
  "conflicts": [
    {
      "a": "68f780391315c7bce0cc51fc92b2d71c94d1af5aa47079c169f750611fe526c4",
      "b": "d48aab9b372259d382eb08a518c7d476a0b914f7405c9ed78e9fa077e8044d82",
      "detail": "reorder from dev1 and reorder from dev2 are concurrent and disagree",
      "target": "order"
    }
  ]
}
```

#### dev2 after merge (applied preserved)

```json
{
  "desired": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "quarantined": []
}
```

### tombstone: dev2 disables A, dev1 converges ==

#### dev1 imports the disable tombstone

```json
{
  "imported": true,
  "conflicts": [
    {
      "a": "68f780391315c7bce0cc51fc92b2d71c94d1af5aa47079c169f750611fe526c4",
      "b": "d48aab9b372259d382eb08a518c7d476a0b914f7405c9ed78e9fa077e8044d82",
      "detail": "reorder from dev1 and reorder from dev2 are concurrent and disagree",
      "target": "order"
    }
  ]
}
```

#### dev1 status: A disabled by the tombstone

```json
{
  "desired": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ]
}
```

### restart device2 ==

#### dev2 after restart

```json
{
  "desired": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "sync": {
    "last_export": "a2dc1f5d4205b30917e08308f5974ddac1fc9e38e9ef35a73973edb376556fab",
    "offline_ops": false,
    "peers": {
      "dev1": "8e82cc78956dd9c2f318cf8a23eaf707cf3302f7ec35c3cdb8bb65998d78db91"
    }
  },
  "profile": {
    "acl": [],
    "conflicts": [
      {
        "a": "68f780391315c7bce0cc51fc92b2d71c94d1af5aa47079c169f750611fe526c4",
        "b": "d48aab9b372259d382eb08a518c7d476a0b914f7405c9ed78e9fa077e8044d82",
        "detail": "reorder from dev1 and reorder from dev2 are concurrent and disagree",
        "target": "order"
      }
    ],
    "device": "dev2",
    "ops": [
      {
        "actor": "dev1",
        "at_ms": 1796258800532,
        "id": "592337755eeda35cc190a46d4f4d06dcad263fc368c0bc902751946eab1ea411",
        "kind": "enable",
        "lamport": 1,
        "payload": "",
        "target": "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
      },
      {
        "actor": "dev1",
        "at_ms": 1796258800558,
        "id": "a34bf6fa963596cb32a94f2e63d63a5a30fe65859868c2e91d653b26dbc56384",
        "kind": "enable",
        "lamport": 2,
        "payload": "",
        "target": "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
      },
      {
        "actor": "dev1",
        "at_ms": 1796258810205,
        "id": "68f780391315c7bce0cc51fc92b2d71c94d1af5aa47079c169f750611fe526c4",
        "kind": "reorder",
        "lamport": 3,
        "payload": "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82,b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102",
        "target": "order"
      },
      {
        "actor": "dev2",
        "at_ms": 1796258810240,
        "id": "d48aab9b372259d382eb08a518c7d476a0b914f7405c9ed78e9fa077e8044d82",
        "kind": "reorder",
        "lamport": 3,
        "payload": "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102,9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
        "target": "order"
      },
      {
        "actor": "dev2",
        "at_ms": 1796258813032,
        "id": "cb625e936b428123655b4c2164ef3bf7677559ec9b1fe67358211c6481a6398f",
        "kind": "disable",
        "lamport": 4,
        "payload": "",
        "target": "b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102"
      }
    ],
    "revision": "a2dc1f5d4205b30917e08308f5974ddac1fc9e38e9ef35a73973edb376556fab",
    "schema": 1,
    "scope": "personal",
    "spore": "dev.demo"
  }
}
```

### base upgrade incompatibility on device2 ==

#### dev2 quarantine after the base moved

```json
{
  "desired": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [],
  "quarantined": [
    {
      "cid": "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82",
      "name": "canary-b",
      "reason": "authored against base 3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46; this image is at 04e940996b5094ff362e0883b7c8f1a03a91d3922ba76b07dc012fb6d0e11be0"
    }
  ]
}
```

#### dev2 base still evaluates

```json
{
  "elapsed_ms": 0,
  "revision": "04e940996b5094ff362e0883b7c8f1a03a91d3922ba76b07dc012fb6d0e11be0",
  "steps_used": 2,
  "text": "\"hello\"",
  "value": "hello"
}
```

#### dev2 after restoring the base revision

```json
{
  "desired": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "applied": [
    "9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82"
  ],
  "quarantined": []
}
```

### selective Git export on device2 ==
@@ -1,2 +1,4 @@
 (defun greet () "hello")
 (defun answer () 41)
+
+(defun canary-a () 1)


### org ACL denial ==

#### org instance refuses a device outside its ACL

```json
{
  "error": "device `dev1` is not in the org ACL [\"org1\"]",
  "ok": false
}
```

### VFS contents ==
[
  {
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/manifest.json",
    "content_id": "blake3:b0c039be0e457cfdde80a2e7c74c83511853748e42a43d98b2c6fcb5efa7ee6b",
    "size": 873,
    "media_type": "application/json",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258800512,
    "mode": 420
  },
  {
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/payload.json",
    "content_id": "blake3:61afd0af33b7157a2bcf5de591573c69a3f77a87ade3a87046c41f13a96422ff",
    "size": 170,
    "media_type": "application/json",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258800518,
    "mode": 420
  },
  {
    "path": "patches/b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102/manifest.json",
    "content_id": "blake3:fcf418e50210b7f789fd9b8411ccaf280ff31d9de79dafb0673096b668e618d0",
    "size": 873,
    "media_type": "application/json",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258800487,
    "mode": 420
  },
  {
    "path": "patches/b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102/payload.json",
    "content_id": "blake3:593f28bc5f1421c97f740913dfaf61e02841e8836475c4a33971cc1ef9577f05",
    "size": 75,
    "media_type": "application/json",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258800494,
    "mode": 420
  },
  {
    "path": "profiles/dev.demo/dev1.json",
    "content_id": "blake3:957829aff8c8910cd4f61a0e2a06785216895f353aa1cbc05d6d14332d0fd5b0",
    "size": 2109,
    "media_type": "application/json",
    "version": 8,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258814286,
    "mode": 420
  },
  {
    "path": "profiles/dev.demo/dev2.json",
    "content_id": "blake3:dece455fc4952a7e7400486a44da02d7022f37e5245e34a420ddf44194942749",
    "size": 2109,
    "media_type": "application/octet-stream",
    "version": 8,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258814267,
    "mode": 420
  }
]

[
  {
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/manifest.json",
    "content_id": "blake3:b0c039be0e457cfdde80a2e7c74c83511853748e42a43d98b2c6fcb5efa7ee6b",
    "size": 873,
    "media_type": "application/octet-stream",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258801621,
    "mode": 420
  },
  {
    "path": "patches/9990eea53a2a4255719e8ea2adc4e3996659c6fedf595399d12f204fd7381f82/payload.json",
    "content_id": "blake3:61afd0af33b7157a2bcf5de591573c69a3f77a87ade3a87046c41f13a96422ff",
    "size": 170,
    "media_type": "application/octet-stream",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258801625,
    "mode": 420
  },
  {
    "path": "patches/b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102/manifest.json",
    "content_id": "blake3:fcf418e50210b7f789fd9b8411ccaf280ff31d9de79dafb0673096b668e618d0",
    "size": 873,
    "media_type": "application/octet-stream",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258801614,
    "mode": 420
  },
  {
    "path": "patches/b67ba8a13cf87446d8280b3fbabf0dba37a8ed5e700335c0fc1c09c8aa8d9102/payload.json",
    "content_id": "blake3:593f28bc5f1421c97f740913dfaf61e02841e8836475c4a33971cc1ef9577f05",
    "size": 75,
    "media_type": "application/octet-stream",
    "version": 1,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258801618,
    "mode": 420
  },
  {
    "path": "profiles/dev.demo/dev1.json",
    "content_id": "blake3:4197a1d0794b2419257a524376be791f38dcf3229e05d03e6fde7c64016f7481",
    "size": 1814,
    "media_type": "application/octet-stream",
    "version": 7,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258813926,
    "mode": 420
  },
  {
    "path": "profiles/dev.demo/dev2.json",
    "content_id": "blake3:dece455fc4952a7e7400486a44da02d7022f37e5245e34a420ddf44194942749",
    "size": 2109,
    "media_type": "application/json",
    "version": 11,
    "hydration": "present",
    "pinned": false,
    "updated_at_ms": 1796258819166,
    "mode": 420
  }
]


## 4. What this run proves, and what it does not

Proved on two hosts:

- signed payloads replicate through the VFS content store and are verified
  independently on the second device;
- the desired profile (operations, order, tombstones) replicates separately
  from the immutable payloads;
- concurrent reorders conflict and each device keeps its applied order — no
  silent last-writer-wins;
- a disable tombstone propagates and survives a restart;
- a base revision change quarantines the patch with a diagnostic, the base still
  runs, and restoring the base revision clears the quarantine;
- an org-scoped instance refuses a profile from a device outside its ACL;
- selective export on device2 is a diff only; the base source is unchanged and
  no commit or merge is made.

Not claimed / blockers:

- **Studio and Neo were not used** (SSH denied to every available key). Device2
  is batty. Do not read this as fleet sync across the desktops.
- **No Spore runtime was patched through Loam.** The patches target the
  `soil-lang` image; `loam edit` on an installed Spore was not exercised.
  `wit/soil-patch.wit` is the contract for that lifecycle; a running Wasm Spore
  still needs `loam edit build|save|apply` (staged replacement, not hot swap).
- **MCP authorization is still a loopback bearer token.** `unibus-mcp` forwards
  no upstream authorization header and has no unix-socket provider transport,
  so provider-principal delegation is not wired; no raw-token fix was claimed.
- Composition is a staged source reload. No atomic component hot swap exists in
  this runtime.
