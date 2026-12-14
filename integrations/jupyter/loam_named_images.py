#!/usr/bin/env python3
# SPDX-License-Identifier: MIT OR Apache-2.0
"""Named handles over Loam's existing live-image lifecycle.

This module does not own an image registry. A name resolves to a stable image
id within a Desktop/project/execution scope, and acquire/attach-or-create uses
the existing ``loamd image list/status/plan/start/eval/stop`` protocol. Handles
are local RAII references: closing one never stops the shared image.

Only policy ``persistent`` is supported by the current external core/image
runtime. It has no idle expiry, lease expiry, scoped destruction, generation
counter, fork, or in-image dependency reload, so those operations fail closed
with an explicit diagnostic rather than being emulated.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

ImageResult = Any


class NamedImageError(RuntimeError):
    """Base class for a named-image refusal."""


class ImageMismatch(NamedImageError):
    """The named image exists but is not compatible with the declaration."""


class StaleImageHandle(NamedImageError):
    """A handle was detached, reloaded, or reset by another client."""


class UnsupportedImageControl(NamedImageError):
    """The canonical runtime does not implement the requested control."""


class ImageStateLoss(NamedImageError):
    """An explicit reattach found a different image epoch.

    The old definitions are gone because the shared image restarted. Nothing is
    replayed automatically; the caller must accept the loss and re-run or
    restore a checkpoint explicitly.
    """


def _slug(value: str, fallback: str = "default") -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip()).strip("-.")
    return value or fallback


def scoped_name(name: str, desktop: str, project: str, execution: str) -> str:
    """The human-scoped declaration name. Never used as a path."""
    return "/".join(_slug(part, "default") for part in (desktop, project, execution, name))


def image_id_for(name: str, desktop: str, project: str, execution: str) -> str:
    """Resolve one name to one stable id without a side registry."""
    scope = scoped_name(name, desktop, project, execution)
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:16]
    readable_name = name[len(project) + 1:] if name.startswith(project + "/") else name
    readable = "-".join(_slug(part, "default") for part in (desktop, project, readable_name))[:72]
    return f"soilimg-{readable}-{digest}"


def _now_ms() -> int:
    return int(time.time() * 1000)


def read_image_link(project: str, desktop: str = "fpl", *, root: str | None = None,
                    vfs_bin: str | None = None) -> dict[str, Any]:
    """Read the existing DevEx VFS project->image reference. It is not an ACL."""
    if not project or "/" in project:
        raise NamedImageError(f"invalid project name {project!r}")
    root = root or os.environ.get("LOAM_VFS_ROOT", "/home/ajmwagar/.local/share/fungos/desktops/fpl")
    vfs_bin = vfs_bin or os.environ.get("FUNGOS_VFS_BIN") or shutil.which("fungos-vfs")
    if vfs_bin is None:
        pinned = Path.home() / ".local" / "bin" / "fungos-vfs"
        vfs_bin = str(pinned) if pinned.exists() else "fungos-vfs"
    path = f"projects/{desktop}/{project}/image-links.json"
    try:
        result = subprocess.run(
            [vfs_bin, "get", path, "--root", root], capture_output=True, text=True, timeout=20
        )
    except Exception as error:
        raise NamedImageError(f"read image link: {type(error).__name__}: {error}") from error
    if result.returncode != 0:
        raise NamedImageError((result.stderr or result.stdout or "image link read failed").strip())
    try:
        value = json.loads(result.stdout)
    except ValueError as error:
        raise NamedImageError("image link is not JSON") from error
    if value.get("schema") != "mycelium.project_image_link.v1":
        raise NamedImageError("image link has an unexpected schema")
    if value.get("project") != project:
        raise NamedImageError("image link project does not match the declaration")
    if value.get("desktop") != desktop:
        raise NamedImageError("image link desktop does not match the declaration")
    if value.get("grants_access") is not False:
        raise NamedImageError("image link must not grant access")
    value["_vfs_path"] = f"vfs://{desktop}/{path}"
    return value


@dataclass
class ImageHandle:
    """A local, non-owning attachment to one shared Loam image."""

    manager: "NamedImageManager"
    name: str
    image_id: str
    actor: str
    context: str
    spore: str
    desktop: str
    project: str
    policy: str
    epoch: str
    pid: int | None
    mode: str
    generation: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created: bool = False
    _closed: bool = field(default=False, init=False)

    def __enter__(self) -> "ImageHandle":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    @property
    def closed(self) -> bool:
        return self._closed

    def _open(self) -> None:
        if self._closed:
            raise StaleImageHandle(
                f"image handle {self.name!r} is detached; reacquire the named image"
            )

    def status(self) -> dict[str, Any]:
        self._open()
        data = self.manager.status(self.image_id)
        if data is None:
            raise StaleImageHandle(
                f"image {self.image_id!r} is gone; reacquire explicitly"
            )
        self.manager.assert_compatible(self, data)
        current = self.manager.epoch(data)
        if current != self.epoch:
            raise StaleImageHandle(
                f"stale image handle {self.name!r}: expected epoch {self.epoch}, "
                f"current {current}; reacquire explicitly"
            )
        return data

    def refresh(self) -> dict[str, Any]:
        self._open()
        data = self.manager.status(self.image_id)
        if data is None:
            raise StaleImageHandle(f"image {self.image_id!r} is gone; reacquire explicitly")
        self.manager.assert_compatible(self, data)
        self.epoch = self.manager.epoch(data)
        self.generation = (data.get("view") or {}).get("generation")
        self.pid = (data.get("view") or {}).get("pid")
        return data

    def evaluate(self, source: str, allow_mutation: bool | None = None,
                 expected_generation: int | None = None) -> ImageResult:
        self._open()
        # Check the live image identity/ACL before each call. The external
        # runtime request itself still has no actor field; this is the strongest
        # check available on that transport.
        data = self.status()
        if data["view"].get("principal_actor") != self.manager.actor:
            raise ImageMismatch(
                f"image principal {data['view'].get('principal_actor')!r} "
                f"is not the configured actor {self.manager.actor!r}"
            )
        # Import lazily: loam_image_kernel imports this module for named
        # acquisition, so importing the bridge at module load would be a cycle.
        from loam_image_kernel import execute_image
        return execute_image(
            source,
            image_id=self.image_id,
            actor=self.manager.actor,
            socket=self.manager.socket,
            loamd=self.manager.loamd,
            allow_mutation=allow_mutation,
            timeout=self.manager.timeout,
            expected_generation=expected_generation,
        )

    def load(self, path: str) -> dict[str, Any]:
        """Track one source file in the canonical image so checkpoint can save it."""
        self._open()
        return self.manager.control(self, "load", path, allow_mutation=True)

    def checkpoint(self, path: str) -> dict[str, Any]:
        self._open()
        return self.manager.control(self, "checkpoint", path)

    def restore(self, path: str, *, allow_mutation: bool = False) -> dict[str, Any]:
        self._open()
        if not allow_mutation:
            raise NamedImageError("restore requires allow_mutation=True")
        return self.manager.control(self, "restore", path, allow_mutation=True)

    def reload_dependencies(self) -> dict[str, Any]:
        self._open()
        return self.manager.control(self, "reload", allow_mutation=True)

    def detach(self) -> dict[str, Any]:
        """Release this local handle. The shared image and other handles survive."""
        if self._closed:
            return {"detached": True, "image": self.image_id, "already": True}
        self._closed = True
        return {"detached": True, "image": self.image_id, "already": False}

    close = detach

    def reset(self, expected_epoch: str, *, grant: str = "", confirm: bool = False) -> "ImageHandle":
        """Explicitly stop and restart the shared image after a CAS/confirmation.

        The external core/image runtime has no reset or generation operation.
        This is therefore a destructive lifecycle operation, not a safe-point
        reset, and the caller must name the current epoch and confirm shared
        state. A stale epoch is refused before stop.
        """
        self._open()
        if not confirm:
            raise NamedImageError("reset of shared image state requires confirm=True")
        if not self.manager.allow_reset:
            raise NamedImageError("reset is disabled (LOAM_IMAGE_ALLOW_RESET is not 1)")
        if not self.manager.reset_grant:
            raise NamedImageError("reset grant is not configured")
        if grant != self.manager.reset_grant:
            raise NamedImageError("reset grant refused")
        data = self.status()
        current = self.manager.epoch(data)
        if current != expected_epoch:
            raise StaleImageHandle(
                f"stale reset epoch: expected {expected_epoch}, current {current}"
            )
        # Keep the old handle stale even if restart fails.
        self._closed = True
        self.manager.stop(self.image_id)
        return self.manager._start_and_handle(
            name=self.name,
            image_id=self.image_id,
            spore=self.spore,
            context=self.context,
            desktop=self.desktop,
            project=self.project,
            policy=self.policy,
            created=False,
            reattached=True,
        )


class NamedImageManager:
    """Acquire, attach, inspect and explicitly reset existing Loam images."""

    SUPPORTED_POLICIES = {"persistent"}

    def __init__(
        self,
        *,
        loamd: str | None = None,
        socket: str | None = None,
        actor: str | None = None,
        context: str | None = None,
        desktop: str | None = None,
        project: str | None = None,
        lock_root: str | None = None,
        allow_reset: bool | None = None,
        reset_grant: str | None = None,
        timeout: int = 20,
    ) -> None:
        self.loamd = loamd or os.environ.get("LOAMD_BIN") or shutil.which("loamd") or "loamd"
        self.socket = socket or os.environ.get(
            "LOAM_IMAGE_SOCKET", os.path.expanduser("~/.local/share/loam/loamd.sock")
        )
        self.actor = actor or os.environ.get("LOAM_IMAGE_ACTOR", "")
        self.context = context or os.environ.get("LOAM_IMAGE_CONTEXT", "default")
        self.desktop = desktop or os.environ.get("LOAM_IMAGE_DESKTOP", "default")
        self.project = project or os.environ.get("LOAM_IMAGE_PROJECT", "default")
        self.lock_root = Path(
            lock_root
            or os.environ.get("LOAM_IMAGE_HANDLE_LOCKS", "~/.cache/loam/image-handles")
        ).expanduser()
        self.allow_reset = (
            allow_reset
            if allow_reset is not None
            else os.environ.get("LOAM_IMAGE_ALLOW_RESET", "0") == "1"
        )
        self.reset_grant = reset_grant if reset_grant is not None else os.environ.get(
            "LOAM_IMAGE_RESET_GRANT", ""
        )
        self.timeout = timeout
        if not self.actor:
            raise NamedImageError("a named image requires an authorized actor")

    # -- existing loamd wire -------------------------------------------------
    def _request(self, *args: str) -> Any:
        try:
            result = subprocess.run(
                [self.loamd, "image", *args, "--socket", self.socket],
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except Exception as error:
            raise NamedImageError(f"{type(error).__name__}: {error}") from error
        try:
            payload = json.loads(result.stdout)
        except ValueError as error:
            detail = (result.stderr or result.stdout or "").strip()
            raise NamedImageError(detail or "loamd returned no JSON") from error
        if not isinstance(payload, dict):
            raise NamedImageError("loamd returned an invalid response")
        if not payload.get("ok"):
            raise NamedImageError(str(payload.get("error") or "loamd refused the request"))
        return payload.get("data")

    def plan(self, spore: str) -> dict[str, Any]:
        data = self._request("plan", spore)
        if not isinstance(data, dict):
            raise NamedImageError("image plan is not an object")
        if data.get("refused"):
            names = ", ".join(str(item.get("interface")) for item in data["refused"])
            raise NamedImageError(f"image has refused imports: {names}")
        return data

    def status(self, image_id: str) -> dict[str, Any] | None:
        try:
            return self._request("status", image_id)
        except NamedImageError as error:
            if "unknown image" in str(error).lower():
                return None
            raise

    def stop(self, image_id: str) -> Any:
        return self._request("stop", image_id)

    def list(self) -> list[dict[str, Any]]:
        data = self._request("list")
        return list((data or {}).get("images") or [])

    @staticmethod
    def epoch(status: dict[str, Any]) -> str:
        view = status.get("view") or {}
        # Native images expose generation; external core/image has no generation,
        # so the stable process/start pair is the only real identity token.
        generation = view.get("generation")
        if generation is not None:
            return f"{view.get('started_ms')}:{view.get('pid')}:gen{generation}"
        # External core/image has no generation or instance token. The
        # started_ms:pid pair changes on restart and is the actual CAS token.
        return f"{view.get('started_ms')}:{view.get('pid')}"

    @staticmethod
    def _plan_digest(plan: dict[str, Any]) -> str:
        return hashlib.sha256(
            json.dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    @staticmethod
    def _manifest_lock_mtime_ms(spore: str) -> int:
        root = Path(spore)
        candidates = [root / "spore.toml"]
        if root.is_file():
            candidates = [root]
        candidates += [root / "spore.lock", root / "Spore.lock"]
        values = []
        for path in candidates:
            try:
                values.append(int(path.stat().st_mtime * 1000))
            except OSError:
                pass
        return max(values, default=0)

    def assert_compatible(self, handle: ImageHandle, status: dict[str, Any]) -> None:
        view = status.get("view") or {}
        plan = self.plan(handle.spore)
        requested = str(Path(handle.spore).resolve())
        running = str(Path(str(view.get("spore") or "")).resolve())
        if running != requested:
            raise ImageMismatch(
                f"image {handle.image_id!r} was started from {running}, declaration asks {requested}"
            )
        if view.get("principal_actor") != self.actor:
            raise ImageMismatch(
                f"image principal {view.get('principal_actor')!r} does not match actor {self.actor!r}"
            )
        if (view.get("context") or "default") != handle.context:
            raise ImageMismatch(
                f"image context {view.get('context')!r} does not match {handle.context!r}"
            )
        running_imports = sorted(str(item) for item in (view.get("imports") or []))
        planned_imports = sorted(
            str(item.get("interface")) for item in (plan.get("imports") or [])
        )
        if running_imports != planned_imports:
            raise ImageMismatch(
                "image grant/import set changed since start; reset or create a new image"
            )
        if view.get("refused"):
            raise ImageMismatch(
                "image has refused imports: " + ", ".join(map(str, view["refused"]))
            )
        changed = self._manifest_lock_mtime_ms(handle.spore)
        started = int(view.get("started_ms") or 0)
        # The running image does not retain its original manifest/lock digest,
        # so a post-start manifest/lock edit is the observable mismatch. It is
        # explicit and fails closed; reset or a fresh named image is required.
        if changed and started and changed > started + 1_000:
            raise ImageMismatch(
                "spore manifest/lock changed after image start; reset or create a new image"
            )

    # -- acquire/attach ------------------------------------------------------
    def _lock(self, image_id: str) -> contextlib.AbstractContextManager[Any]:
        self.lock_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.lock_root / f"{image_id}.lock"
        @contextlib.contextmanager
        def locked() -> Iterator[None]:
            with open(path, "a+", encoding="utf-8") as lock:
                os.chmod(path, 0o600)
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        return locked()

    def acquire(
        self,
        name: str,
        spore: str,
        *,
        policy: str = "persistent",
        create: bool = True,
    ) -> ImageHandle:
        if policy not in self.SUPPORTED_POLICIES:
            raise UnsupportedImageControl(
                f"image policy {policy!r} is not supported by the canonical external "
                "core/image runtime; only persistent images exist (no idle/lease expiry)"
            )
        spore = str(Path(spore).resolve())
        plan = self.plan(spore)
        image_id = image_id_for(name, self.desktop, self.project, self.context)
        with self._lock(image_id):
            status = self.status(image_id)
            if status is not None:
                handle = self._handle(name, image_id, spore, policy, status, created=False)
                self.assert_compatible(handle, status)
                return handle
            if not create:
                raise NamedImageError(f"named image {scoped_name(name, self.desktop, self.project, self.context)!r} does not exist")
            return self._start_and_handle(
                name=name,
                image_id=image_id,
                spore=spore,
                context=self.context,
                desktop=self.desktop,
                project=self.project,
                policy=policy,
                created=True,
                plan=plan,
            )

    def bind_existing(
        self,
        name: str,
        image_id: str,
        spore: str,
        *,
        context: str | None = None,
        expected_generation: int | None = None,
        link: dict[str, Any] | None = None,
    ) -> ImageHandle:
        """Attach to an already-running image; never start, stop, or register it."""
        spore = str(Path(spore).resolve())
        status = self.status(image_id)
        if status is None:
            raise NamedImageError(f"existing image {image_id!r} is not running")
        view = status.get("view") or {}
        if (view.get("context") or self.context) != (context or self.context):
            raise ImageMismatch(
                f"image context {view.get('context')!r} does not match {context or self.context!r}"
            )
        if expected_generation is not None and view.get("generation") != expected_generation:
            raise StaleImageHandle(
                f"stale image generation: expected {expected_generation}, "
                f"current {view.get('generation')}"
            )
        handle = self._handle(name, image_id, spore, "persistent", status, created=False)
        self.assert_compatible(handle, status)
        if link is not None:
            if link.get("image") != image_id:
                raise ImageMismatch("VFS image link does not name this image")
            handle.metadata.update({
                "link_path": link.get("_vfs_path"),
                "project": link.get("project"),
                "task": link.get("task"),
                "grants_access": link.get("grants_access"),
            })
        return handle

    def reattach(
        self,
        handle: ImageHandle,
        *,
        accept_state_loss: bool = False,
    ) -> tuple[ImageHandle, dict[str, Any]]:
        """Explicitly re-establish one local handle against the named image.

        This is a local attachment operation, never a cell replay. It first
        checks the existing handle. If that handle is still valid at the same
        epoch, nothing is restarted and no state is lost. If the image is gone
        or its epoch changed, the canonical acquire path re-verifies actor,
        context, plan/imports, and the current generation before returning a
        new handle. A changed epoch is destructive state loss: it is reported,
        and refused unless the caller explicitly accepts it.

        The caller remains responsible for re-running source definitions or
        restoring a checkpoint; this method never sends an image eval.
        """
        previous_epoch = handle.epoch
        previous_generation = handle.generation
        try:
            status = handle.status()
        except ImageMismatch:
            raise
        except NamedImageError:
            status = None
        if status is not None:
            info = {
                "reattached": True,
                "same_epoch": True,
                "state_loss": False,
                "previous_epoch": previous_epoch,
                "epoch": handle.epoch,
                "previous_generation": previous_generation,
                "generation": handle.generation,
                "replayed": False,
                "notice": (
                    f"same image epoch {handle.epoch}; shared definitions are still "
                    "present and no cell was replayed"
                ),
            }
            return handle, info

        fresh = self.acquire(
            handle.name,
            handle.spore,
            policy=handle.policy,
            create=True,
        )
        same_epoch = fresh.epoch == previous_epoch
        info = {
            "reattached": True,
            "same_epoch": same_epoch,
            "state_loss": not same_epoch,
            "previous_epoch": previous_epoch,
            "epoch": fresh.epoch,
            "previous_generation": previous_generation,
            "generation": fresh.generation,
            "replayed": False,
        }
        if not same_epoch and not accept_state_loss:
            fresh.close()
            raise ImageStateLoss(
                f"image {handle.name!r} restarted: epoch changed from "
                f"{previous_epoch} to {fresh.epoch}. Previous definitions were not "
                "replayed. Re-run them explicitly, restore a checkpoint, or repeat "
                "(loam/image reattach :accept-state-loss) to attach anyway."
            )
        if same_epoch:
            info["notice"] = (
                f"reconnected to the same image epoch {fresh.epoch}; shared "
                "definitions are still present and no cell was replayed"
            )
        else:
            info["notice"] = (
                f"image epoch changed from {previous_epoch} to {fresh.epoch}; "
                "previous definitions were not replayed. Re-run definitions or "
                "restore a checkpoint explicitly."
            )
        handle.close()
        return fresh, info

    def _start_and_handle(
        self,
        *,
        name: str,
        image_id: str,
        spore: str,
        context: str,
        desktop: str,
        project: str,
        policy: str,
        created: bool,
        reattached: bool = False,
        plan: dict[str, Any] | None = None,
    ) -> ImageHandle:
        del reattached  # explicit in the control flow, not stored as state
        if plan is None:
            plan = self.plan(spore)
        try:
            self._request("start", spore, "--id", image_id, "--context", context)
        except NamedImageError as error:
            # A racing creator may have won; attach only if the identity matches.
            if "already exists" not in str(error).lower():
                raise
        status = self.status(image_id)
        if status is None:
            raise NamedImageError(f"image {image_id!r} did not appear after start")
        handle = self._handle(name, image_id, spore, policy, status, created=created)
        self.assert_compatible(handle, status)
        return handle

    def _handle(
        self,
        name: str,
        image_id: str,
        spore: str,
        policy: str,
        status: dict[str, Any],
        *,
        created: bool,
    ) -> ImageHandle:
        view = status.get("view") or {}
        return ImageHandle(
            manager=self,
            name=name,
            image_id=image_id,
            actor=self.actor,
            context=str(view.get("context") or self.context),
            spore=spore,
            desktop=self.desktop,
            project=self.project,
            policy=policy,
            epoch=self.epoch(status),
            pid=view.get("pid"),
            mode=str(view.get("mode") or "external"),
            generation=view.get("generation"),
            created=created,
        )

    # -- controls ------------------------------------------------------------
    def control(
        self,
        handle: ImageHandle,
        op: str,
        path: str | None = None,
        *,
        allow_mutation: bool = False,
    ) -> dict[str, Any]:
        handle._open()
        if op in {"restore"} and not allow_mutation:
            raise NamedImageError(f"{op} requires allow_mutation=True")
        handle.status()  # epoch/ACL/compatibility gate before any write
        source = f"(loam/image {op}"
        if path is not None:
            escaped = path.replace("\\", "\\\\").replace('"', '\\"')
            source += f' "{escaped}"'
        source += ")"
        result = handle.evaluate(source, allow_mutation=allow_mutation)
        if not result.ok:
            raise NamedImageError(result.error or f"{op} failed")
        data = result.data
        if not isinstance(data, dict):
            return {"op": op, "result": data}
        if data.get("ok") is False:
            raise NamedImageError(str(data.get("error") or f"{op} failed"))
        return {"op": op, "result": data.get("result", data)}


def acquire_from_env(name: str | None = None, spore: str | None = None) -> ImageHandle:
    manager = NamedImageManager()
    name = name or os.environ.get("LOAM_IMAGE_NAME", "")
    spore = spore or os.environ.get("LOAM_IMAGE_SPORE", "")
    if not name or not spore:
        raise NamedImageError("LOAM_IMAGE_NAME and LOAM_IMAGE_SPORE are required")
    return manager.acquire(name, spore, policy=os.environ.get("LOAM_IMAGE_POLICY", "persistent"))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Named handle over existing Loam images")
    parser.add_argument("name")
    parser.add_argument("spore")
    parser.add_argument("--create", action="store_true", help="create if absent (default)")
    parser.add_argument("--no-create", dest="create", action="store_false")
    parser.add_argument("--policy", default="persistent")
    args = parser.parse_args()
    handle = NamedImageManager().acquire(args.name, args.spore, policy=args.policy,
                                         create=args.create)
    print(json.dumps({
        "name": handle.name,
        "image": handle.image_id,
        "epoch": handle.epoch,
        "pid": handle.pid,
        "context": handle.context,
        "actor": handle.actor,
        "created": handle.created,
        "status": handle.status(),
    }, indent=2, sort_keys=True))
