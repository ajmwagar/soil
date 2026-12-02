# Durable Soil patches — canary transcript

host: `agora-one`; disposable dev Spore `dev.demo`; base source `work/image.soil`
base revision: `3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46`

Manifests are Ed25519-signed by the development key from `examples/sign_patch`; the server trusts exactly that public key.

## 1. Sign, install, and bind to real fingerprints


#### install A (signature verified, tests run, evidence stored)

```json
{
  "installed": true,
  "cid": "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
  "verified": true,
  "tests": [
    {
      "actual": "1",
      "error": null,
      "expect": "1",
      "name": "answers one",
      "ok": true
    }
  ],
  "evidence": "/tmp/soil-patch-canary/work/patches/a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada/evidence.json"
}
```

`soil_symbols` gives the author the live fingerprint of `greet`: `0a41670b0eca37cbc31b46c43c22cbc16b74d0cde9173b8093ed2c7d3169a235`

- A `canary-a` → `a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada`
- B `canary-b` (payload `1e82fd18395db1a7efa7743b6afe6d8b242212733a70a3196824f2f9dec3b24b`) → `2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f`


#### install B

```json
{
  "installed": true,
  "cid": "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
  "verified": true,
  "tests": [
    {
      "actual": "\"hello patched\"",
      "error": null,
      "expect": "\"hello patched\"",
      "name": "greets",
      "ok": true
    }
  ]
}
```

## 2. Enable both; live image = base + ordered patches


#### enable A

```json
{
  "enabled": [
    "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada"
  ],
  "effective_revision": "8fe2c32609f4eabbffd0980acc4c94436b083d248ecd59e21bfc1684f8d872da",
  "activation_generation": 1
}
```

#### enable B

```json
{
  "enabled": [
    "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
    "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f"
  ],
  "effective_revision": "16ee54ccc9573af4ad96f4315bb87801c72beed5e96ac8134db7a287cef09047",
  "activation_generation": 2
}
```

#### eval `(canary-a)`

```json
{
  "value": 1,
  "text": "1"
}
```

#### eval `(greet)`

```json
{
  "value": "hello patched",
  "text": "\"hello patched\""
}
```

base file sha256 unchanged: `True`

## 3. Disable one; the other survives; rollback restores


#### disable B

```json
{
  "enabled": [
    "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada"
  ],
  "effective_revision": "8fe2c32609f4eabbffd0980acc4c94436b083d248ecd59e21bfc1684f8d872da"
}
```

#### eval `(greet)` — base behaviour is back

```json
{
  "value": "hello",
  "text": "\"hello\""
}
```

#### eval `(canary-a)` — A is untouched

```json
{
  "value": 1,
  "text": "1"
}
```

#### rollback activation (B returns)

```json
{
  "enabled": [
    "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
    "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f"
  ],
  "effective_revision": "16ee54ccc9573af4ad96f4315bb87801c72beed5e96ac8134db7a287cef09047"
}
```

#### eval `(greet)`

```json
{
  "value": "hello patched",
  "text": "\"hello patched\""
}
```

## 4. Conflicts and order


#### install C (declares conflict with A)

```json
{
  "error": "patch is incompatible with this image: conflicts with enabled patch a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
  "ok": false
}
```

#### enable C — refused, activation unchanged

```json
{
  "error": "cannot enable 59104a617b773ace7eccd8aa7584f6f1bf126dc6b70cff30de932bd9e9988400: conflicts with enabled patch a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
  "ok": false
}
```

`canary-a` fingerprint in the A-enabled image: `c46f4206c94267ba6a2b9db201b1ee2f7ac400e2176abb64d56ddb42ebaafe22`


#### install D (depends on A, replaces A's function)

```json
{
  "installed": true,
  "cid": "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a"
}
```

#### enable D

```json
{
  "enabled": [
    "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
    "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
    "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a"
  ],
  "effective_revision": "a1e4b474cb48bc70b5dbebf9a254c504b6d65014538ccf39cbb5316f2a0c6bfc"
}
```

#### eval `(canary-a)` — D wins in order

```json
{
  "value": 2,
  "text": "2"
}
```

#### reorder [D, A, B] — refused (D before its dependency), state unchanged

```json
{
  "error": "reorder would quarantine a patch: missing dependency a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada (install and enable it first) (dependent-d)",
  "ok": false
}
```

#### state after refusal

```json
{
  "patches": {
    "activation_generation": 5,
    "effective_revision": "a1e4b474cb48bc70b5dbebf9a254c504b6d65014538ccf39cbb5316f2a0c6bfc",
    "enabled": [
      "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
      "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
      "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a"
    ],
    "note": "payloads are immutable and content-addressed; this activation is per instance",
    "quarantined": [],
    "spore": "dev.demo",
    "state": "/tmp/soil-patch-canary/work/state/canary.json",
    "store": "/tmp/soil-patch-canary/work"
  }
}
```

## 5. Selective export (no commit, no merge, base untouched)


`export {cids:[A]}`:

```diff
@@ -1,2 +1,4 @@
 (defun greet () "hello")
 (defun answer () 41)
+
+(defun canary-a () 1)
```

`export {}` (enabled order ['a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada', '2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f', '52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a']):

```diff
@@ -1,2 +1,4 @@
-(defun greet () "hello")
-(defun answer () 41)
+(defun greet () "hello patched")
+(defun answer () 41)
+
+(defun canary-a () 2)
```

base file sha256 still `3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46`: `True`

## 6. Restart: durable payloads + per-instance activation


#### inspect after restart

```json
{
  "patches": {
    "activation_generation": 5,
    "effective_revision": "a1e4b474cb48bc70b5dbebf9a254c504b6d65014538ccf39cbb5316f2a0c6bfc",
    "enabled": [
      "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
      "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
      "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a"
    ],
    "note": "payloads are immutable and content-addressed; this activation is per instance",
    "quarantined": [],
    "spore": "dev.demo",
    "state": "/tmp/soil-patch-canary/work/state/canary.json",
    "store": "/tmp/soil-patch-canary/work"
  }
}
```

#### eval `(canary-a)` after restart

```json
{
  "value": 2,
  "text": "2"
}
```

## 7. Base upgrade quarantines; it does not rebase


#### inspect after the base moved

```json
{
  "patches": {
    "activation_generation": 5,
    "effective_revision": "450d66c3de783f32fcc14fa8014a57a4a5188ad2c17d4fa6e98e42f6a85e1058",
    "enabled": [
      "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
      "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
      "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a"
    ],
    "note": "payloads are immutable and content-addressed; this activation is per instance",
    "quarantined": [
      {
        "cid": "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
        "name": "canary-a",
        "reason": "authored against base 3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46; this image is at 04e940996b5094ff362e0883b7c8f1a03a91d3922ba76b07dc012fb6d0e11be0"
      },
      {
        "cid": "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
        "name": "canary-b",
        "reason": "authored against base 3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46; this image is at 04e940996b5094ff362e0883b7c8f1a03a91d3922ba76b07dc012fb6d0e11be0"
      },
      {
        "cid": "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a",
        "name": "dependent-d",
        "reason": "authored against base 3b1d5665fb62f4a9c74ae6f4d9e7802044f7a342864de10c0e0596fd642a6e46; this image is at 04e940996b5094ff362e0883b7c8f1a03a91d3922ba76b07dc012fb6d0e11be0"
      }
    ],
    "spore": "dev.demo",
    "state": "/tmp/soil-patch-canary/work/state/canary.json",
    "store": "/tmp/soil-patch-canary/work"
  }
}
```

#### eval `(greet)` — the base is live, no tweak silently applied

```json
{
  "value": "hello",
  "text": "\"hello\""
}
```

#### after restoring the base revision, activation is compatible again

```json
{
  "patches": {
    "activation_generation": 5,
    "effective_revision": "a1e4b474cb48bc70b5dbebf9a254c504b6d65014538ccf39cbb5316f2a0c6bfc",
    "enabled": [
      "a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada",
      "2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f",
      "52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a"
    ],
    "note": "payloads are immutable and content-addressed; this activation is per instance",
    "quarantined": [],
    "spore": "dev.demo",
    "state": "/tmp/soil-patch-canary/work/state/canary.json",
    "store": "/tmp/soil-patch-canary/work"
  }
}
```

#### eval `(canary-a)`

```json
{
  "value": 2,
  "text": "2"
}
```

## 8. ACL negatives


#### read-only subject enabling a patch

```json
{
  "error": "subject `reader` has [\"read\"] but `patch` is not among them",
  "ok": false
}
```

#### eval-only subject installing

```json
{
  "error": "subject `evaller` has [\"eval\"] but `patch` is not among them",
  "ok": false
}
```

#### eval-only subject exporting

```json
{
  "error": "subject `evaller` has [\"eval\"] but `read` is not among them",
  "ok": false
}
```

## 9. On disk

```text
image.soil 46 bytes
patches/2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f/evidence.json 518 bytes
patches/2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f/manifest.json 975 bytes
patches/2f7fb70d31fbf7f419d96a18ef7e76ff6ae042043154d15af53114530654857f/payload.json 170 bytes
patches/52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a/evidence.json 367 bytes
patches/52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a/manifest.json 949 bytes
patches/52a79d7964d1515f5f9850b0f648e97e47346f4f2ab7fcbda82e56317903f93a/payload.json 160 bytes
patches/59104a617b773ace7eccd8aa7584f6f1bf126dc6b70cff30de932bd9e9988400/manifest.json 949 bytes
patches/59104a617b773ace7eccd8aa7584f6f1bf126dc6b70cff30de932bd9e9988400/payload.json 79 bytes
patches/a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada/evidence.json 491 bytes
patches/a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada/manifest.json 967 bytes
patches/a0bb5573e625f7385cbffcfbcfe891af07ce4b716b336869a063cfb889a01ada/payload.json 75 bytes
soil-dev-audit.jsonl 17892 bytes
state/canary.json 630 bytes
```
