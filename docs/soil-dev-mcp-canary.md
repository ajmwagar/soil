# soil-dev-mcp canary transcript

host: `agora-one` (Linux x86_64, not Studio, not DGX Spark)
instance: `dev.harness`, source `/tmp/soil-dev-canary/image.soil` (copy of `crates/soil-lang/examples/harness.soil`)
server: `soil-dev-mcp --listen 127.0.0.1:8801 --enable-apply --steps 20000 --timeout-ms 500 --subjects-file subjects.json (0600)`

## 1. MCP negotiation and tool catalogue

```json
{
  "name": "soil-dev-mcp",
  "version": "0.1.0"
}
```

tools: `soil_dev_inspect`, `soil_dev_eval`, `soil_dev_stage`, `soil_dev_apply`, `soil_dev_rollback`, `soil_dev_export`

## 2. Read the live image


#### `soil_dev_inspect` (subject `reader`)

```json
{
  "apply_enabled": true,
  "evaluations": 0,
  "history": [],
  "image": {
    "functions": [
      "main"
    ],
    "generation": 0,
    "grants": [],
    "kind": "soil-lang-runtime",
    "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488",
    "source": "/tmp/soil-dev-canary/image.soil"
  },
  "instance": "dev.harness",
  "limits": {
    "apply_steps": 2000000,
    "depth": 96,
    "max_source_bytes": 262144,
    "memory": "unbounded by this host (Rust heap)",
    "steps": 20000,
    "timeout_ms": 500
  },
  "staged": null,
  "uptime_ms": 9579
}
```

## 3. Evaluate in the image


#### `soil_dev_eval` subject `evaller`: `(main)`

```json
{
  "value": [
    "answer",
    42
  ],
  "text": "(:answer 42)",
  "steps_used": 6,
  "elapsed_ms": 0,
  "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488"
}
```

`soil_dev_eval` subject `evaller`: non-terminating definition. Refused, image still live. Error tail:

```
…nction `spin`: in function `spin`: in function `spin`: in function `spin`: in function `spin`: in function `spin`: in function `spin`: in function `spin`: evaluation depth limit of 96 exceeded; the image did not converge
```

#### `soil_dev_eval` after the refusal: `(main)`

```json
{
  "text": "(:answer 42)",
  "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488"
}
```

## 4. Stage → apply → rollback (CAS)


#### `soil_dev_stage` subject `stager` (base = live revision)

```json
{
  "staged": true,
  "base": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488",
  "candidate": "1dff2f2504e6980275b9d9e38efa05167315c4a13f7df93d145486f90426c82b",
  "bytes": 204,
  "diff": "@@ -3,3 +3,5 @@\n ;   soil-harness --source examples/harness.soil --watch\n (defun main ()\n   (list :answer (+ 40 2)))\n+\n+(defun canary-double (n) (* 2 n))\n"
}
```

file digest unchanged by stage: `True`


#### `soil_dev_apply` subject `applier`

```json
{
  "applied": true,
  "revision": "1dff2f2504e6980275b9d9e38efa05167315c4a13f7df93d145486f90426c82b",
  "generation": 1,
  "changed_forms": [
    "defun:canary-double"
  ],
  "note": "hot source reload of changed forms into this image; a running Spore is replaced by `loam edit apply`"
}
```

#### `soil_dev_eval` subject `evaller`: new definition is live in the same image

```json
{
  "value": 42,
  "text": "42",
  "revision": "1dff2f2504e6980275b9d9e38efa05167315c4a13f7df93d145486f90426c82b"
}
```

#### `soil_dev_rollback` subject `applier`

```json
{
  "rolled_back": true,
  "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488",
  "generation": 2
}
```

file digest restored: `True` (`621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488`)


#### `soil_dev_export` subject `reader`

```json
{
  "generation": 2,
  "instance": "dev.harness",
  "manifest": null,
  "repo": null,
  "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488",
  "source": "/tmp/soil-dev-canary/image.soil",
  "staged": null
}
```

## 5. Permission refusal (not a 200 pretending to be auth)

```json
{
  "error": "subject `stager` has [\"stage\"] but `apply` is not among them",
  "ok": false
}
```

isError: `True`

## 6. Audit trail

`audit.jsonl` has 8 records; ops: open, eval, eval, eval, stage, apply, eval, rollback

last record:

```json
{
  "detail": {
    "ok": true,
    "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488"
  },
  "generation": 2,
  "instance": "dev.harness",
  "op": "rollback",
  "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488",
  "subject": "applier",
  "ts_ms": 1796254777533
}
```

No bearer token appears in the audit (tokens are hashed in memory and never logged).

## 7. Repo binding for a patch

The same binary started read-only against a source **inside this checkout**
(`crates/soil-lang/examples/harness.soil`) binds the image to the repository
without shelling out. A worktree has a `.git` file, not a directory; both shapes
are read. The commit below is the one the export observed at the time of the run;
this evidence section landed in the commit after it.

```json
{
  "generation": 0,
  "instance": "dev.harness.repo",
  "manifest": null,
  "repo": {
    "commit": "54742e1e12054497637be3266250213eaa10eea8",
    "head": "ref: refs/heads/pi/soil-dev-mcp",
    "root": "/home/ajmwagar/src/soil-dev-mcp"
  },
  "revision": "621335a3d55ca38c609321bd0c099aa18396094f91787ae9903b310763bf0488",
  "source": "crates/soil-lang/examples/harness.soil",
  "staged": null
}
```

`apply`/`rollback` refuse a source inside a checkout unless the process was
started with `--allow-repo-write`; the image server does not edit a working tree
just because the file is writable.
