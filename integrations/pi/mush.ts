/**
 * mush — turn the agent's shell into Mush for this session, on a chosen Desktop.
 *
 * `/mush`                enable; pick the Desktop this directory belongs to
 * `/mush <desktop>`      enable on a named Desktop
 * `/mush off`            disable
 * `/mush status`         show what is selected
 *
 * While enabled, the `mush` tool runs `mush sh -c`: VFS commands go to the
 * Spore and allowlisted host programs (git, cargo, gh, rg, sed, make) run
 * against an overlay of the selected Desktop. There is no raw host shell, and
 * the host file tools (read/write/edit/grep/find/ls) are swapped for `vfs_*`
 * tools that read and write the same Spore, so paths mean one thing only.
 *
 * Config: MUSH_BIN (default "mush"), MUSH_TIMEOUT (default 900s), MUSH_DESKTOP (Desktop to use
 * when `mush origin` cannot tell which one owns the working directory).
 *
 * A managed profile sets MUSH_MANAGED=1 and MUSH_SCOPE: the host loadout is
 * closed before the first request, paths are confined, output is bounded, and
 * writes/edits carry an optional vN/blake3 CAS guard. Per-task worktrees,
 * builds, typed Soil eval, and a Shroud shell are separate tools; the last two
 * fail closed unless an explicit grant is present.
 */
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const BIN = process.env.MUSH_BIN || "mush";
const TIMEOUT = process.env.MUSH_TIMEOUT || "900";
/** Desktop to use when `mush origin` cannot tell which one owns the working directory. */
const DEFAULT_DESKTOP = process.env.MUSH_DESKTOP || null;
/** A managed profile turns this on before the first model request; there is no host fallback. */
const MANAGED = /^(1|true|yes)$/i.test(process.env.MUSH_MANAGED || process.env.PI_MANAGED_TOOLS || "");
/** Optional VFS prefix. Every model-facing path is confined to it. */
const SCOPE = (process.env.MUSH_SCOPE || "").replace(/\/+$/, "");
/** Model-facing output ceiling. The complete result remains in the VFS. */
const MAX_OUTPUT = Math.max(1024, Number(process.env.MUSH_MAX_OUTPUT || 50_000) || 50_000);
/** Task identity used when a caller does not name a worktree thread explicitly. */
const TASK = process.env.PI_TASK_ID || process.env.MUSH_THREAD || null;
/** Typed Soil REPL is opt-in and scoped to one canonical binary, never a shell string. */
const SOIL_REPL_BIN = process.env.MUSH_SOIL_REPL_BIN || "";
const SOIL_REPL_GRANT = /^(1|true|yes)$/i.test(process.env.MUSH_SOIL_REPL_GRANT || "");
const SOIL_REPL_WORKSPACE = process.env.MUSH_SOIL_WORKSPACE || "";
/** The only host build transport besides the VFS build plane. */
const ELMERS_BIN = process.env.MUSH_ELMERS_BIN || "";
const ELMERS_GRANT = /^(1|true|yes)$/i.test(process.env.MUSH_ELMERS_GRANT || "");
const HOST_BUILD_ROOT = process.env.MUSH_HOST_BUILD_ROOT || "";
/** A scoped Shroud shell is a grant, not a tool default. */
const SHROUD_SHELL_GRANT = process.env.MUSH_SHROUD_SHELL_GRANT || "";

type Shell = {
        enabled: boolean;
        desktop: string | null;
        root: string | null;
        /** Host shell tools swapped out while mush is on; `/mush off` puts them back. */
        suspended: string[];
};

const shell: Shell = { enabled: false, desktop: null, root: null, suspended: [] };

function textResult(text: string, isError = false) {
        return {
                content: [{ type: "text" as const, text }],
                details: { isError },
        };
}

function mush(args: string[], stdin?: string) {
        const result = spawnSync(BIN, args, {
                encoding: "utf8",
                input: stdin,
                stdio: [stdin === undefined ? "ignore" : "pipe", "pipe", "pipe"],
                maxBuffer: 32 * 1024 * 1024,
        });
        return {
                status: result.status ?? 1,
                out: `${result.stdout || ""}${result.stderr || ""}`,
                error: result.error ? String(result.error) : null,
        };
}

function shellQuote(value: string): string {
        return `'${value.replace(/'/g, "'\\''")}'`;
}

/** Tools that run commands on the host. While mush is on they are swapped out for `mush`. */
const HOST_SHELL_TOOLS = ["bash", "powershell"];

/** Tools that address the host filesystem: the same paths in the VFS are different files. */
const FILE_TOOLS = ["read", "write", "edit", "grep", "find", "ls"];

/** The VFS-backed replacements, registered inactive and activated by `/mush`. */
const VFS_TOOLS = [
        "vfs_read",
        "vfs_write",
        "vfs_edit",
        "vfs_grep",
        "vfs_find",
        "vfs_ls",
        "vfs_diff",
        "vfs_json",
        "vfs_worktree",
        "build",
        "soil_repl",
        "shroud_shell",
];

/** Everything `/mush` takes away from the model. */
const HOST_TOOLS = [...HOST_SHELL_TOOLS, ...FILE_TOOLS];

/** Make `mush` the agent's only shell: the host shell tools leave the declared tool set. */
function giveShellToMush(pi: ExtensionAPI) {
        const active = pi.getActiveTools();
        const host = active.filter((name) => HOST_TOOLS.includes(name));
        // Re-running `/mush <desktop>` must not forget what `/mush off` has to restore.
        if (host.length) shell.suspended = host;
        // A managed profile is a closed loadout: not even another extension's
        // custom host tool survives. Only the reviewed native tools are named.
        const keep = MANAGED ? [] : active.filter((name) => !HOST_TOOLS.includes(name));
        pi.setActiveTools([...new Set([...keep, "mush", ...VFS_TOOLS])]);
}

/**
 * Re-attach to the Desktop after a reload: the extension's own state is gone, but the tool set
 * still has `mush` instead of the host shell. Tool state is only readable once the runtime
 * exists, so this runs on use, never during extension loading.
 */
function tryAutoEnable(pi: ExtensionAPI): boolean {
        if (shell.enabled) return true;
        const active = pi.getActiveTools();
        // `/mush off` already handed the host shell back; do not reclaim it.
        // A managed session never gets that state: returning false keeps the
        // host tools out and lets the caller fail closed.
        if (!MANAGED && active.some((name) => HOST_TOOLS.includes(name))) return false;
        // A headless run has no prompt to type `/mush <desktop>` at, so
        // MUSH_ROOT pins the VFS root directly. It is also how the agent test
        // points a session at a throwaway workspace.
        const pinned = process.env.MUSH_ROOT;
        if (pinned) {
                shell.enabled = true;
                shell.desktop = null;
                shell.root = pinned;
                giveShellToMush(pi);
                return true;
        }
        const resolved = originDesktop();
        const desktop = resolved.desktop ?? DEFAULT_DESKTOP;
        const show = desktop ? mush(["desktop", "show", desktop]) : null;
        if (!desktop || !show || show.status !== 0) {
                giveShellBack(pi);
                return false;
        }
        shell.enabled = true;
        shell.desktop = desktop;
        shell.root = /^root:\s*(.+)$/m.exec(show.out)?.[1]?.trim() ?? null;
        giveShellToMush(pi);
        return true;
}

/** Put the host shell back and drop `mush`. Never leaves the session without a shell. */
function giveShellBack(pi: ExtensionAPI) {
        // `/mush off` is a human escape hatch only in an interactive,
        // non-managed session. A managed profile that loses its root stays
        // closed instead of silently restoring bash and the host filesystem.
        if (MANAGED) {
                pi.setActiveTools(["mush", ...VFS_TOOLS]);
                shell.suspended = [];
                return;
        }
        const active = pi.getActiveTools().filter((name) => name !== "mush" && !VFS_TOOLS.includes(name));
        const restored = (shell.suspended.length ? shell.suspended : HOST_TOOLS).filter(
                (name) => !active.includes(name),
        );
        pi.setActiveTools([...active, ...restored]);
        shell.suspended = [];
}

/** The Desktop this directory belongs to, via `mush origin`. */
function originDesktop(): { desktop: string | null; note: string } {
        const result = mush(["origin", "--json", "--cwd", process.cwd()]);
        const line = result.out.trim().split("\n").pop() || "";
        try {
                const parsed = JSON.parse(line) as { desktop?: string | null; readiness?: string };
                if (parsed.desktop) {
                        return { desktop: parsed.desktop, note: `${parsed.desktop} (${parsed.readiness})` };
                }
                return { desktop: null, note: `no Desktop owns ${process.cwd()}` };
        } catch {
                return { desktop: null, note: `origin failed: ${line || result.error || "no output"}` };
        }
}

function desktops(): string[] {
        return mush(["desktop", "list"])
                .out.split("\n")
                .map((line) => line.split("\t")[0]?.trim())
                .filter((id): id is string => Boolean(id));
}

function statusText(): string {
        if (!shell.enabled) return "mush: off";
        const host = shell.suspended.length ? `host tools off (${shell.suspended.join(", ")})` : "host tools ON";
        return `mush: on  desktop=${shell.desktop ?? "(origin)"}  root=${shell.root ?? "(config)"}  ${host}`;
}

// ---- VFS file tools -------------------------------------------------------
//
// While mush is on, the host file tools are swapped for these. They read and write the same
// Spore the shell does, so a path means the same thing in `mush` and in `vfs_read` — and it is
// never the host checkout's path.

/** `mush sh -c` writes a startup banner to stdout before the command runs. */
function stripBanner(output: string): string {
        const lines = output.split("\n");
        while (lines.length && /^(mush · |help for builtins)/.test(lines[0] ?? "")) lines.shift();
        return lines.join("\n");
}

/** `mush: <path>: Error { code: 1, name: "not-found", message: "…" }` → `not-found: …`. */
function vfsError(output: string): string | null {
        const match = /Error \{ code: \d+, name: "([^"]+)", message: "([^"]*)" \}/.exec(output);
        return match ? `${match[1]}: ${match[2]}` : null;
}

type VfsRun = { ok: boolean; out: string; err: string | null };

/** Run one command line in the VFS on the selected Desktop. */
function vfs(command: string): VfsRun {
        const args: string[] = [];
        if (shell.desktop) args.push("--desktop", shell.desktop);
        else if (shell.root) args.push("--root", shell.root);
        args.push("--timeout", TIMEOUT, "--adaptive-background", "sh", "-c", command);
        const result = mush(args);
        const out = stripBanner(result.out);
        const err = result.error ? String(result.error) : vfsError(out);
        return { ok: result.status === 0 && !err, out, err };
}


/**
 * `mush: …` lines are the shell's own refusals (`json get …: no value at …`), never document
 * or diff content: a diff line always starts with a space, `+`, `-`, `\\`, `@`, or a header.
 */
function shellError(output: string): string | null {
        const line = output.split("\n").find((entry) => entry.startsWith("mush: "));
        return line ? line.slice("mush: ".length) : null;
}

const VFS_PATH_NOTE = "Paths are VFS-absolute: the working directory is `/`, never the host checkout.";

function bounded(text: string, limit = MAX_OUTPUT): string {
        if (text.length <= limit) return text;
        return `${text.slice(0, limit)}\n[truncated ${text.length - limit} bytes; narrow the request or read with offset/limit]`;
}

/** Normalize and confine a model-supplied VFS path. This is a scope check, not a hint. */
function vfsPath(raw: string, allowRoot = false): string {
        if (typeof raw !== "string" || raw.length === 0) throw new Error("path is required");
        if (raw.includes("\0")) throw new Error("path contains NUL");
        if (!raw.startsWith("/")) throw new Error(`path must be VFS-absolute: ${raw}`);
        const parts: string[] = [];
        for (const part of raw.split("/")) {
                if (!part || part === ".") continue;
                if (part === "..") throw new Error(`path traversal is not allowed: ${raw}`);
                parts.push(part);
        }
        const path = `/${parts.join("/")}`;
        if (path === "/" && !allowRoot) throw new Error("a file path is required, not /");
        if (SCOPE) {
                if (path === SCOPE) return path;
                if (!path.startsWith(`${SCOPE}/`)) {
                        throw new Error(`path ${path} is outside the session scope ${SCOPE}`);
                }
        }
        return path;
}

function defaultVfsPath(): string {
        return SCOPE || "/";
}

type Stat = { version: string; content: string };
function vfsStat(path: string): { stat: Stat | null; error: string | null } {
        const call = vfs(`stat ${shellQuote(path)}`);
        if (!call.ok) return { stat: null, error: call.err ?? "stat failed" };
        const version = /^version:\s*(\d+)/m.exec(call.out)?.[1];
        const content = /^content:\s*(\S+)/m.exec(call.out)?.[1];
        if (!version || !content) return { stat: null, error: "stat did not return a version and content id" };
        return { stat: { version, content }, error: null };
}

function revisionConflict(path: string, expected: string | undefined): string | null {
        if (expected === undefined || expected === "") return null;
        const { stat, error } = vfsStat(path);
        if (!stat) return `cannot verify revision of ${path}: ${error}`;
        const want = String(expected).trim();
        const current = [`v${stat.version}`, stat.version, stat.content, stat.content.replace(/^blake3:/, "")];
        if (!current.includes(want)) {
                return `revision conflict: ${path} is v${stat.version} ${stat.content}; expected ${want}`;
        }
        return null;
}

function hostArgs(): string[] {
        const args: string[] = [];
        if (shell.desktop) args.push("--desktop", shell.desktop);
        else if (shell.root) args.push("--root", shell.root);
        return args;
}

function mushHost(args: string[], timeout = TIMEOUT) {
        const result = spawnSync(BIN, [...hostArgs(), ...args], {
                encoding: "utf8",
                stdio: ["ignore", "pipe", "pipe"],
                timeout: Math.max(1, Number(timeout) || 900) * 1000,
                maxBuffer: 32 * 1024 * 1024,
        });
        return {
                status: result.status ?? 1,
                out: `${result.stdout || ""}${result.stderr || ""}`,
                error: result.error ? String(result.error) : null,
        };
}

function hostResult(command: string, result: { status: number; out: string; error: string | null }) {
        if (result.error) return textResult(`${command} failed to start: ${result.error}`, true);
        const out = bounded(result.out.trim());
        return textResult(out || `[${command}: exit ${result.status}]`, result.status !== 0);
}

export default function (pi: ExtensionAPI) {
        pi.registerCommand("mush", {
                description: "Switch this session's shell to Mush, optionally on a named Desktop",
                handler: async (args, ctx) => {
                        const [first, ...rest] = args.trim().split(/\s+/).filter(Boolean);
                        try {
                                if (first === "off") {
                                        shell.enabled = false;
                                        shell.desktop = null;
                                        shell.root = null;
                                        giveShellBack(pi);
                                        ctx.ui.notify("mush: off  (host tools restored)", "info");
                                        return;
                                }
                                if (first === "status" || (!first && shell.enabled)) {
                                        ctx.ui.notify(statusText(), "info");
                                        return;
                                }

                                let desktop = first && first !== "on" ? first : null;
                                let note = "";
                                if (!desktop) {
                                        const origin = originDesktop();
                                        desktop = origin.desktop ?? DEFAULT_DESKTOP;
                                        note = origin.desktop
                                                ? ` (${origin.note})`
                                                : ` (MUSH_DESKTOP; ${origin.note})`;
                                }
                                if (!desktop) {
                                        const known = desktops();
                                        ctx.ui.notify(
                                                `mush: no Desktop selected${note}\nusage: /mush <desktop>${known.length ? `\nknown: ${known.join(", ")}` : ""}`,
                                                "error",
                                        );
                                        return;
                                }

                                const show = mush(["desktop", "show", desktop]);
                                if (show.status !== 0) {
                                        ctx.ui.notify(`mush: unknown Desktop ${desktop}\n${show.out.trim()}`, "error");
                                        return;
                                }
                                const root = /^root:\s*(.+)$/m.exec(show.out)?.[1]?.trim() ?? null;
                                shell.enabled = true;
                                shell.desktop = desktop;
                                shell.root = root;
                                giveShellToMush(pi);
                                const listing = mush(["projects", "--desktop", desktop, "--json"]);
                                let projects = "";
                                try {
                                        const parsed = JSON.parse(listing.out.trim()) as {
                                                projects?: Array<{ name: string; present: boolean }>;
                                        };
                                        const names = (parsed.projects || [])
                                                .filter((project) => project.present)
                                                .map((project) => project.name);
                                        if (names.length) projects = `\nprojects: ${names.join(", ")}`;
                                } catch {
                                        /* the list is a convenience; enabling still succeeded */
                                }
                                const host = shell.suspended.length ? `host tools off (${shell.suspended.join(", ")})` : "host tools ON";
                                ctx.ui.notify(
                                        `mush: on  desktop=${desktop}${note}${root ? `  root=${root}` : ""}  ${host}${projects}`,
                                        "info",
                                );
                                if (rest.length) ctx.ui.notify("mush: ignoring extra arguments", "info");
                        } catch (error) {
                                ctx.ui.notify(`mush: ${String(error)}`, "error");
                        }
                },
        });

        pi.registerTool({
                name: "mush",
                label: "mush shell",
                defaultActive: false,
                description:
                        "Run a shell command inside Mush on the selected Desktop. VFS commands run in the Spore; " +
                        "allowlisted host programs (git, cargo, gh, rg, sed, make) run against an overlay of the VFS. " +
                        "No raw host shell, no network except through an allowlisted program.",
                parameters: Type.Object({
                        command: Type.String({ description: "Command line. Chained with ;, && and ||." }),
                        cwd: Type.Optional(
                                Type.String({ description: "VFS directory to run in. Mush does not persist cd between calls." }),
                        ),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) {
                                return textResult("mush is off for this session; ask the human to run /mush first", true);
                        }
                        const { command, cwd } = params as { command: string; cwd?: string };
                        let line = command;
                        if (cwd) {
                                try {
                                        line = `cd ${shellQuote(vfsPath(cwd, true))} && ${command}`;
                                } catch (error) {
                                        return textResult(`mush failed: ${String(error)}`, true);
                                }
                        }
                        const args: string[] = [];
                        if (shell.desktop) args.push("--desktop", shell.desktop);
                        else if (shell.root) args.push("--root", shell.root);
                        args.push("--timeout", TIMEOUT, "--adaptive-background", "sh", "-c", line);
                        const result = mush(args);
                        if (result.error) {
                                return textResult(`mush failed to start: ${result.error}`, true);
                        }
                        return textResult(bounded(result.out) || `[exit ${result.status}]`, result.status !== 0);
                },
        });

        pi.registerTool({
                name: "vfs_read",
                label: "vfs read",
                defaultActive: false,
                description: `Read a file from the Mush VFS. ${VFS_PATH_NOTE} Returns the file's lines, numbered.`,
                parameters: Type.Object({
                        path: Type.String({ description: "VFS-absolute path, e.g. /project/src/main.rs" }),
                        offset: Type.Optional(Type.Number({ description: "1-indexed first line to return" })),
                        limit: Type.Optional(Type.Number({ description: "How many lines to return" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const input = params as { path: string; offset?: number; limit?: number };
                        let path: string;
                        try {
                                path = vfsPath(input.path);
                        } catch (error) {
                                return textResult(`read failed: ${String(error)}`, true);
                        }
                        const offset = input.offset;
                        const limit = input.limit;
                        const call = vfs(`cat ${shellQuote(path)}`);
                        if (!call.ok) return textResult(`read ${path} failed: ${call.err ?? "unknown error"}`, true);
                        const stat = vfsStat(path).stat;
                        const revision = stat ? `  v${stat.version} ${stat.content}` : "";
                        const lines = call.out.replace(/\n$/, "").split("\n");
                        const start = offset && offset > 1 ? offset - 1 : 0;
                        const end = limit ? start + limit : lines.length;
                        const shown = lines.slice(start, end);
                        const body = shown
                                .map((line, index) => `${start + index + 1}\t${line}`)
                                .join("\n");
                        const tail = end < lines.length ? `\n[${lines.length - end} more line(s); use offset/limit]` : "";
                        return textResult(bounded(`${path} (${lines.length} ${lines.length === 1 ? "line" : "lines"})${revision}\n${body}${tail}`), false);
                },
        });

        pi.registerTool({
                name: "vfs_write",
                label: "vfs write",
                defaultActive: false,
                description: `Create or replace a file in the Mush VFS. ${VFS_PATH_NOTE} Content is written byte for byte: no trailing newline is added or removed.`,
                parameters: Type.Object({
                        path: Type.String({ description: "VFS-absolute path" }),
                        content: Type.String({ description: "Full file contents" }),
                        expected_revision: Type.Optional(
                                Type.String({
                                        description:
                                                "CAS guard: current `vN` or blake3 content id observed from an earlier read/stat. A mismatch refuses the write.",
                                }),
                        ),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const { path: rawPath, content, expected_revision } = params as {
                                path: string;
                                content: string;
                                expected_revision?: string;
                        };
                        let path: string;
                        try {
                                path = vfsPath(rawPath);
                        } catch (error) {
                                return textResult(`write failed: ${String(error)}`, true);
                        }
                        const conflict = revisionConflict(path, expected_revision);
                        if (conflict) return textResult(`write ${path} failed: ${conflict}`, true);
                        // `write` normalises a trailing newline onto the file; `printf '%s'` does not,
                        // so edits round-trip byte for byte.
                        const call = vfs(`printf '%s' ${shellQuote(content)} > ${shellQuote(path)}`);
                        if (!call.ok) return textResult(`write ${path} failed: ${call.err ?? "unknown error"}`, true);
                        const after = vfsStat(path).stat;
                        const revision = after ? ` (v${after.version} ${after.content})` : "";
                        return textResult(bounded(`${call.out.trim() || `wrote ${path} (${content.length} bytes)`}${revision}`), false);
                },
        });

        pi.registerTool({
                name: "vfs_edit",
                label: "vfs edit",
                defaultActive: false,
                description:
                        `Replace an exact string in a file in the Mush VFS. ${VFS_PATH_NOTE} ` +
                        "`old_string` must appear exactly once unless `replace_all` is set.",
                parameters: Type.Object({
                        path: Type.String({ description: "VFS-absolute path" }),
                        old_string: Type.String({ description: "Exact text to replace" }),
                        new_string: Type.String({ description: "Replacement text" }),
                        replace_all: Type.Optional(Type.Boolean({ description: "Replace every occurrence" })),
                        expected_revision: Type.Optional(
                                Type.String({
                                        description:
                                                "CAS guard: current `vN` or blake3 content id. The edit is refused if the file moved between read and write.",
                                }),
                        ),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const { path: rawPath, old_string, new_string, replace_all, expected_revision } = params as {
                                path: string;
                                old_string: string;
                                new_string: string;
                                replace_all?: boolean;
                                expected_revision?: string;
                        };
                        let path: string;
                        try {
                                path = vfsPath(rawPath);
                        } catch (error) {
                                return textResult(`edit failed: ${String(error)}`, true);
                        }
                        const before = revisionConflict(path, expected_revision);
                        if (before) return textResult(`edit ${path} failed: ${before}`, true);
                        const read = vfs(`cat ${shellQuote(path)}`);
                        if (!read.ok) return textResult(`edit ${path} failed: ${read.err ?? "unknown error"}`, true);
                        const observed = vfsStat(path).stat;
                        if (!observed) return textResult(`edit ${path} failed: could not stat the file`, true);
                        // Close the read/modify/write window as far as a versioned
                        // store allows: if another writer advanced the file after
                        // our read, refuse instead of overwriting their version.
                        const raced = revisionConflict(path, expected_revision);
                        if (raced) return textResult(`edit ${path} failed: ${raced}`, true);
                        const again = vfsStat(path).stat;
                        if (!again || again.content !== observed.content) {
                                return textResult(
                                        `edit ${path} failed: revision conflict: file moved from ${observed.content} to ${again?.content ?? "unknown"}; re-read before editing`,
                                        true,
                                );
                        }
                        // Raw bytes: stripping the trailing newline here is what made an edit
                        // change a file it only meant to touch in one place.
                        const original = read.out;
                        const hits = old_string ? original.split(old_string).length - 1 : 0;
                        if (hits === 0) return textResult(`edit ${path} failed: old_string not found`, true);
                        if (hits > 1 && !replace_all) {
                                return textResult(
                                        `edit ${path} failed: old_string appears ${hits} times; pass replace_all or add context`,
                                        true,
                                );
                        }
                        const at = original.indexOf(old_string);
                        const updated = replace_all
                                ? original.split(old_string).join(new_string)
                                : original.slice(0, at) + new_string + original.slice(at + old_string.length);
                        const write = vfs(`printf '%s' ${shellQuote(updated)} > ${shellQuote(path)}`);
                        if (!write.ok) return textResult(`edit ${path} failed: ${write.err ?? "unknown error"}`, true);
                        const after = vfsStat(path).stat;
                        const revision = after ? ` (v${after.version} ${after.content})` : "";
                        return textResult(bounded(`${write.out.trim() || `wrote ${path}`}\n${hits} replacement(s) in ${path}${revision}`), false);
                },
        });

        pi.registerTool({
                name: "vfs_grep",
                label: "vfs grep",
                defaultActive: false,
                description: `Regex search inside the Mush VFS. ${VFS_PATH_NOTE}`,
                parameters: Type.Object({
                        pattern: Type.String({ description: "Regular expression to search for" }),
                        path: Type.Optional(Type.String({ description: "VFS path to search; defaults to /" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const { pattern, path: rawPath } = params as { pattern: string; path?: string };
                        let path: string;
                        try {
                                path = vfsPath(rawPath || defaultVfsPath(), true);
                        } catch (error) {
                                return textResult(`grep failed: ${String(error)}`, true);
                        }
                        const call = vfs(`tgrep ${shellQuote(pattern)} ${shellQuote(path)}`);
                        // `tgrep` reports "no matches" as empty output, not as an error.
                        const out = call.out.trim();
                        if (out) return textResult(bounded(out), false);
                        if (call.err) return textResult(`grep failed: ${call.err}`, true);
                        return textResult(`no matches for ${JSON.stringify(pattern)}`, false);
                },
        });

        pi.registerTool({
                name: "vfs_find",
                label: "vfs find",
                defaultActive: false,
                description: `Find files by glob in the Mush VFS. ${VFS_PATH_NOTE} Use ** for any depth, e.g. /**/*.rs`,
                parameters: Type.Object({
                        pattern: Type.String({ description: "Glob matched against the whole VFS path" }),
                        path: Type.Optional(Type.String({ description: "VFS subtree to search; defaults to /" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const { pattern, path: rawPath } = params as { pattern: string; path?: string };
                        let path: string;
                        try {
                                path = vfsPath(rawPath || defaultVfsPath(), true);
                        } catch (error) {
                                return textResult(`find failed: ${String(error)}`, true);
                        }
                        // The Spore's own find: no tree parsing, no reconstructing paths from
                        // indentation, and the same matcher the shell uses.
                        const call = vfs(`find ${shellQuote(path)} -name ${shellQuote(pattern)}`);
                        if (!call.ok) return textResult(`find failed: ${call.err ?? "unknown error"}`, true);
                        const hits = call.out.split("\n").filter((line) => line.trim().length > 0);
                        return textResult(bounded(hits.length ? hits.join("\n") : `no paths match ${pattern}`), false);
                },
        });

        pi.registerTool({
                name: "vfs_ls",
                label: "vfs ls",
                defaultActive: false,
                description: `List a directory in the Mush VFS. ${VFS_PATH_NOTE}`,
                parameters: Type.Object({
                        path: Type.Optional(Type.String({ description: "VFS directory; defaults to /" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const { path } = params as { path?: string };
                        let dir: string;
                        try {
                                dir = vfsPath(path || defaultVfsPath(), true);
                        } catch (error) {
                                return textResult(`ls failed: ${String(error)}`, true);
                        }
                        const call = vfs(`ls -l ${shellQuote(dir)}`);
                        if (!call.ok) return textResult(`ls ${dir} failed: ${call.err ?? "unknown error"}`, true);
                        const rows = call.out
                                .split("\n")
                                .map((line) => /^([fd])\s+(\d+)\s+(\S*)\s+(.*)$/.exec(line.trim()))
                                .filter((m): m is RegExpExecArray => Boolean(m))
                                .map((m) => (m[1] === "d" ? `${m[4]}/` : `${m[4]}  (${m[2]} B)`));
                        return textResult(bounded(rows.length ? `${dir}\n${rows.join("\n")}` : `${dir}: empty`), false);
                },
        });

        pi.registerTool({
                name: "vfs_diff",
                label: "vfs diff",
                defaultActive: false,
                description:
                        `Unified line diff between two files in the Mush VFS. ${VFS_PATH_NOTE} ` +
                        "Files that differ are a result, not a failure. The diff is computed inside the Spore, so it costs no overlay.",
                parameters: Type.Object({
                        left: Type.String({ description: "VFS-absolute path of the original file" }),
                        right: Type.String({ description: "VFS-absolute path of the file to compare with" }),
                        context: Type.Optional(
                                Type.Number({ description: "Lines of context around each change (default 3, 0 for none)" }),
                        ),
                        brief: Type.Optional(Type.Boolean({ description: "Only ask whether the files differ" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const { left: rawLeft, right: rawRight, context, brief } = params as {
                                left: string;
                                right: string;
                                context?: number;
                                brief?: boolean;
                        };
                        let left: string;
                        let right: string;
                        try {
                                left = vfsPath(rawLeft);
                                right = vfsPath(rawRight);
                        } catch (error) {
                                return textResult(`diff failed: ${String(error)}`, true);
                        }
                        const flags = [
                                brief ? "-q" : null,
                                context !== undefined ? `-U ${Math.max(0, Math.floor(context))}` : null,
                        ].filter((flag): flag is string => Boolean(flag));
                        const head = flags.length ? `${flags.join(" ")} ` : "";
                        const call = vfs(`diff ${head}${shellQuote(left)} ${shellQuote(right)}`);
                        // A VFS error is only "not-found: …", so it needs the file names; the shell's own
                        // refusals already name the command and the path.
                        const failure = call.err
                                ? `diff ${left} ${right} failed: ${call.err}`
                                : shellError(call.out);
                        if (failure) return textResult(failure, true);
                        const out = call.out.replace(/\n$/, "");
                        if (!out.trim()) return textResult(`${left} and ${right} are identical`, false);
                        return textResult(bounded(out), false);
                },
        });

        pi.registerTool({
                name: "vfs_json",
                label: "vfs json",
                defaultActive: false,
                description:
                        `Read and edit a JSON document in the Mush VFS. ${VFS_PATH_NOTE} ` +
                        "Paths are dot/bracket: `a.b`, `list[0]`, and `[\"a.b\"]` for a key that contains a dot. " +
                        "Edits keep the document's key order and indentation, and are refused if someone else wrote the file first.",
                parameters: Type.Object({
                        action: Type.Union([
                                Type.Literal("get"),
                                Type.Literal("set"),
                                Type.Literal("del"),
                                Type.Literal("merge"),
                                Type.Literal("pretty"),
                        ]),
                        file: Type.String({ description: "VFS-absolute path of the JSON document" }),
                        path: Type.Optional(
                                Type.String({ description: "Document path for get/set/del, e.g. nested.count or list[0]" }),
                        ),
                        value: Type.Optional(
                                Type.String({
                                        description:
                                                'For set: the new value as JSON text. A string needs its JSON quotes: "\"text\"", not "text".',
                                }),
                        ),
                        sources: Type.Optional(
                                Type.Array(Type.String(), {
                                        description: "For merge: documents merged into file, later ones win",
                                }),
                        ),
                        indent: Type.Optional(
                                Type.Number({ description: "For pretty: spaces per level (0 minifies); default keeps 2" }),
                        ),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const input = params as {
                                action: "get" | "set" | "del" | "merge" | "pretty";
                                file: string;
                                path?: string;
                                value?: string;
                                sources?: string[];
                                indent?: number;
                        };
                        let filePath: string;
                        try {
                                filePath = vfsPath(input.file);
                        } catch (error) {
                                return textResult(`json ${input.action} failed: ${String(error)}`, true);
                        }
                        const file = shellQuote(filePath);
                        let command: string;
                        switch (input.action) {
                                case "get":
                                        command = `json get ${file}${input.path ? ` ${shellQuote(input.path)}` : ""}`;
                                        break;
                                case "set":
                                        if (input.value === undefined) {
                                                return textResult("set needs `value`", true);
                                        }
                                        command = `json set ${file} ${shellQuote(input.path ?? "$")} ${shellQuote(input.value)}`;
                                        break;
                                case "del":
                                        if (!input.path) return textResult("del needs `path`", true);
                                        command = `json del ${file} ${shellQuote(input.path)}`;
                                        break;
                                case "merge":
                                        if (!input.sources?.length) return textResult("merge needs `sources`", true);
                                        command = `json merge ${file} ${input.sources.map(shellQuote).join(" ")}`;
                                        break;
                                case "pretty":
                                        command = `json pretty${
                                                input.indent === undefined ? "" : ` --indent ${Math.max(0, Math.floor(input.indent))}`
                                        } ${file}`;
                                        break;
                        }
                        const call = vfs(command);
                        const failure = call.err
                                ? `json ${input.action} ${filePath} failed: ${call.err}`
                                : shellError(call.out);
                        if (failure) return textResult(failure, true);
                        return textResult(bounded(call.out.replace(/\n$/, "")), false);
                },
        });

        // ---- canonical VFS worktrees ---------------------------------------
        //
        // Mush's worktree records are content-addressed trees in the same
        // records/VFS store as the files. The id is stable across a detach and
        // a later resume, and a snapshot is enough to keep unmerged work after
        // the checkout path is gone. This is the GitMyc-compatible tree
        // identity; it does not create a second worktree registry.
        pi.registerTool({
                name: "vfs_worktree",
                label: "vfs worktree",
                defaultActive: false,
                description:
                        `Create and manage per-task worktrees in the Mush VFS. ${VFS_PATH_NOTE} ` +
                        "Worktrees are content-addressed trees with a durable thread/task identity; " +
                        "`diff` compares two worktrees, and `revoke` snapshots before removing the checkout so unmerged work is preserved.",
                parameters: Type.Object({
                        action: Type.Union([
                                Type.Literal("create"),
                                Type.Literal("list"),
                                Type.Literal("show"),
                                Type.Literal("status"),
                                Type.Literal("snapshot"),
                                Type.Literal("diff"),
                                Type.Literal("checkout"),
                                Type.Literal("revoke"),
                        ]),
                        path: Type.Optional(Type.String({ description: "VFS path for create/checkout target" })),
                        id: Type.Optional(Type.String({ description: "Worktree id; create accepts an explicit id for resume" })),
                        thread: Type.Optional(Type.String({ description: "Task/thread identity; defaults to PI_TASK_ID" })),
                        name: Type.Optional(Type.String({ description: "Human name for create" })),
                        from: Type.Optional(Type.String({ description: "VFS path to seed create from" })),
                        left: Type.Optional(Type.String({ description: "Left worktree id for diff" })),
                        right: Type.Optional(Type.String({ description: "Right worktree id for diff" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const input = params as {
                                action: string;
                                path?: string;
                                id?: string;
                                thread?: string;
                                name?: string;
                                from?: string;
                                left?: string;
                                right?: string;
                        };
                        const bias = ["worktree", input.action];
                        const thread = input.thread || TASK;
                        try {
                                if (input.action === "create") {
                                        if (!input.path) return textResult("worktree create needs `path`", true);
                                        if (!thread) return textResult("worktree create needs `thread` or PI_TASK_ID", true);
                                        bias.push(vfsPath(input.path, true), "--thread", thread);
                                        if (input.id) bias.push("--id", input.id);
                                        if (input.name) bias.push("--name", input.name);
                                        if (input.from) bias.push("--from", vfsPath(input.from, true));
                                } else if (input.action === "list") {
                                        if (input.thread || TASK) bias.push("--thread", input.thread || TASK!);
                                } else if (input.action === "diff") {
                                        if (!input.left || !input.right) return textResult("worktree diff needs `left` and `right`", true);
                                        bias.push(input.left, input.right);
                                } else {
                                        if (!input.id) return textResult(`worktree ${input.action} needs \`id\``, true);
                                        bias.push(input.id);
                                        if (input.action === "snapshot" && input.path) bias.push(vfsPath(input.path, true));
                                        if (input.action === "checkout") {
                                                if (!input.path) return textResult("worktree checkout needs `path`", true);
                                                bias.push(vfsPath(input.path, true));
                                        }
                                        if (input.action === "revoke") {
                                                // Snapshot first. The tree record survives the
                                                // checkout removal, so unmerged work is kept.
                                                const snap = mushHost(["worktree", "snapshot", input.id]);
                                                if (snap.error || snap.status !== 0) {
                                                        return hostResult(`worktree snapshot ${input.id}`, snap);
                                                }
                                                const listed = mushHost(["worktree", "list", "--thread", thread || ""].filter(Boolean));
                                                const row = listed.out
                                                        .split("\n")
                                                        .map((line) => line.split("\t"))
                                                        .find((cols) => cols[0] === input.id);
                                                const listedPath = row?.[2] || "";
                                                const checkout = listedPath && !listedPath.startsWith("/") ? `/${listedPath}` : listedPath;
                                                const receipt = {
                                                        schema: "fpl.pi.worktree-revoke@1",
                                                        id: input.id,
                                                        thread: row?.[1] || thread || null,
                                                        checkout,
                                                        snapshot: snap.out.trim(),
                                                        revoked_at: new Date().toISOString(),
                                                        unmerged_work_preserved: true,
                                                };
                                                const receiptRoot = `${SCOPE || ""}/.pi/worktrees`;
                                                const receiptPath = vfsPath(`${receiptRoot}/${input.id}.json`, false);
                                                const write = vfs(`mkdir -p ${shellQuote(receiptRoot)} && printf '%s' ${shellQuote(JSON.stringify(receipt))} > ${shellQuote(receiptPath)}`);
                                                if (!write.ok) return textResult(`worktree revoke failed to write receipt: ${write.err}`, true);
                                                if (checkout && checkout !== "/" && checkout !== SCOPE) {
                                                        const rm = vfs(`rm -r ${shellQuote(checkout)}`);
                                                        // Mush's recursive rm can unlink the last
                                                        // child and still report the final rmdir as
                                                        // not-found. The only thing that matters is
                                                        // whether the path is gone.
                                                        const gone = !vfsStat(checkout).stat;
                                                        if (!rm.ok && !gone) {
                                                                return textResult(`worktree revoke snapshot kept but cleanup failed for ${checkout}: ${rm.err}`, true);
                                                        }
                                                }
                                                return textResult(
                                                        bounded(`${snap.out.trim()}\nrevoked ${input.id}; snapshot retained; receipt ${receiptPath}`),
                                                        false,
                                                );
                                        }
                                }
                                return hostResult(`worktree ${input.action}`, mushHost(bias));
                        } catch (error) {
                                return textResult(`worktree ${input.action} failed: ${String(error)}`, true);
                        }
                },
        });

        // ---- build / test plane ---------------------------------------------
        //
        // Cargo and Bob run through Mush's existing overlay and allowlist. A
        // real Elmers run is not a shell: it needs an explicit host grant and
        // a fixed host workspace. No model-supplied absolute host path exists.
        pi.registerTool({
                name: "build",
                label: "build/test",
                defaultActive: false,
                description:
                        "Run a bounded build/test in the selected worktree. `cargo` and `bob` execute through Mush's host-program overlay " +
                        "(the build plane already owns fleet routing); `elmers` requires an explicit host grant and fixed workspace.",
                parameters: Type.Object({
                        engine: Type.Union([Type.Literal("cargo"), Type.Literal("bob"), Type.Literal("elmers")]),
                        action: Type.Optional(
                                Type.Union([
                                        Type.Literal("check"),
                                        Type.Literal("test"),
                                        Type.Literal("build"),
                                        Type.Literal("status"),
                                        Type.Literal("doctor"),
                                ]),
                        ),
                        cwd: Type.Optional(Type.String({ description: "VFS directory; defaults to the scoped root" })),
                        args: Type.Optional(Type.Array(Type.String(), { description: "Extra arguments after the fixed action" })),
                }),
                async execute(_id, params) {
                        if (!tryAutoEnable(pi)) return textResult("mush is off for this session", true);
                        const input = params as { engine: "cargo" | "bob" | "elmers"; action?: string; cwd?: string; args?: string[] };
                        const action = input.action || (input.engine === "bob" ? "status" : "check");
                        const extra = (input.args || []).map(shellQuote).join(" ");
                        try {
                                if (input.engine === "elmers") {
                                        if (!ELMERS_GRANT || !ELMERS_BIN || !HOST_BUILD_ROOT) {
                                                return textResult(
                                                        "build elmers refused: requires MUSH_ELMERS_GRANT=1, MUSH_ELMERS_BIN and MUSH_HOST_BUILD_ROOT",
                                                        true,
                                                );
                                        }
                                        const args = [action === "doctor" ? "doctor" : action, ...(input.args || [])];
                                        const result = spawnSync(ELMERS_BIN, args, {
                                                cwd: HOST_BUILD_ROOT,
                                                encoding: "utf8",
                                                timeout: Math.max(1, Number(TIMEOUT) || 900) * 1000,
                                                maxBuffer: 32 * 1024 * 1024,
                                                stdio: ["ignore", "pipe", "pipe"],
                                        });
                                        return hostResult(`elmers ${action}`, {
                                                status: result.status ?? 1,
                                                out: `${result.stdout || ""}${result.stderr || ""}`,
                                                error: result.error ? String(result.error) : null,
                                        });
                                }
                                let dir: string;
                                try {
                                        dir = vfsPath(input.cwd || defaultVfsPath(), true);
                                } catch (error) {
                                        return textResult(`build failed: ${String(error)}`, true);
                                }
                                const command =
                                        input.engine === "bob"
                                                ? `fpl-bob ${action}${extra ? ` ${extra}` : ""}`
                                                : `cargo ${action}${extra ? ` ${extra}` : ""}`;
                                const call = vfs(`cd ${shellQuote(dir)} && ${command}`);
                                const output = bounded(call.out.trim());
                                return textResult(output || `[${command}: exit 0]`, !call.ok);
                        } catch (error) {
                                return textResult(`build ${input.engine} failed: ${String(error)}`, true);
                        }
                },
        });

        // ---- typed Soil REPL ------------------------------------------------
        //
        // The REPL is a capability, not a shell. It runs one reviewed native
        // binary with a fixed workspace/records root; there is no command line
        // interpolation and no ambient host environment beyond the grant.
        pi.registerTool({
                name: "soil_repl",
                label: "soil repl",
                defaultActive: false,
                description:
                        "Evaluate Soil through a granted native REPL rooted at a fixed workspace. " +
                        "Returns bounded output; refuses without MUSH_SOIL_REPL_GRANT, a binary, and explicit workspace/records roots.",
                parameters: Type.Object({
                        action: Type.Union([Type.Literal("eval"), Type.Literal("describe")]),
                        source: Type.Optional(Type.String({ description: "Soil form(s) for eval" })),
                }),
                async execute(_id, params) {
                        const input = params as { action: "eval" | "describe"; source?: string };
                        if (!SOIL_REPL_GRANT || !SOIL_REPL_BIN || !SOIL_REPL_WORKSPACE) {
                                return textResult(
                                        "soil_repl refused: requires MUSH_SOIL_REPL_GRANT=1, MUSH_SOIL_REPL_BIN and MUSH_SOIL_WORKSPACE",
                                        true,
                                );
                        }
                        const records = process.env.MUSH_SOIL_RECORDS || "";
                        const args = ["--workspace-root", SOIL_REPL_WORKSPACE];
                        if (records) args.push("--records-root", records, "--allow-exec");
                        const inputLine = input.action === "describe" ? ":help" : `:eval ${input.source || ""}`;
                        const result = spawnSync(SOIL_REPL_BIN, args, {
                                cwd: SOIL_REPL_WORKSPACE,
                                encoding: "utf8",
                                input: `${inputLine}\n:quit\n`,
                                timeout: Math.max(1, Number(TIMEOUT) || 900) * 1000,
                                maxBuffer: 32 * 1024 * 1024,
                                stdio: ["pipe", "pipe", "pipe"],
                        });
                        return hostResult(`soil_repl ${input.action}`, {
                                status: result.status ?? 1,
                                out: `${result.stdout || ""}${result.stderr || ""}`,
                                error: result.error ? String(result.error) : null,
                        });
                },
        });

        // ---- scoped Shroud shell -------------------------------------------
        //
        // The default profile never exposes a host shell. A Shroud VM shell is
        // only available when a grant file names the exact host and an
        // allowlist of commands, and the grant has not expired.
        pi.registerTool({
                name: "shroud_shell",
                label: "shroud shell",
                defaultActive: false,
                description:
                        "Run one explicitly granted command in a scoped Shroud VM. Refuses unless MUSH_SHROUD_SHELL_GRANT names a valid grant file.",
                parameters: Type.Object({
                        action: Type.Union([Type.Literal("status"), Type.Literal("run")]),
                        command: Type.Optional(Type.String({ description: "Must exactly match one command in the grant" })),
                }),
                async execute(_id, params) {
                        const input = params as { action: "status" | "run"; command?: string };
                        if (!SHROUD_SHELL_GRANT) {
                                return textResult("shroud_shell refused: no MUSH_SHROUD_SHELL_GRANT", true);
                        }
                        let grant: any;
                        try {
                                grant = JSON.parse(readFileSync(SHROUD_SHELL_GRANT, "utf8"));
                        } catch (error) {
                                return textResult(`shroud_shell refused: unreadable grant: ${String(error)}`, true);
                        }
                        if (!grant || typeof grant.host !== "string" || !Array.isArray(grant.commands)) {
                                return textResult("shroud_shell refused: grant must name host and commands[]", true);
                        }
                        if (grant.expires_at && Date.parse(grant.expires_at) <= Date.now()) {
                                return textResult("shroud_shell refused: grant expired", true);
                        }
                        if (input.action === "status") {
                                return textResult(`shroud_shell grant: host=${grant.host} commands=${grant.commands.length} expires=${grant.expires_at || "never"}`, false);
                        }
                        if (!input.command || !grant.commands.includes(input.command)) {
                                return textResult("shroud_shell refused: command is not in the grant", true);
                        }
                        const result = spawnSync("ssh", ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", grant.host, "--", input.command], {
                                encoding: "utf8",
                                timeout: Math.max(1, Number(TIMEOUT) || 900) * 1000,
                                maxBuffer: 16 * 1024 * 1024,
                                stdio: ["ignore", "pipe", "pipe"],
                        });
                        return hostResult(`shroud_shell ${grant.host}`, {
                                status: result.status ?? 1,
                                out: `${result.stdout || ""}${result.stderr || ""}`,
                                error: result.error ? String(result.error) : null,
                        });
                },
        });

        // A managed profile closes the loadout before the first model request.
        // It is not enough for the tools to be inactive: the runtime must also
        // never fall back to the host set when the root is missing.
        pi.on("session_start", (_event, ctx) => {
                if (!MANAGED) return;
                const enabled = tryAutoEnable(pi);
                if (!enabled) {
                        // Keep only the reviewed names; every native call fails
                        // closed until a root or Desktop is supplied.
                        pi.setActiveTools(["mush", ...VFS_TOOLS]);
                        try {
                                ctx.ui.notify("managed Pi: no VFS root/Desktop; host tools stay disabled", "error");
                        } catch {
                                /* headless sessions have no UI */
                        }
                }
        });

        // `!cmd` is the human's shell. While mush is on it runs in the same place the agent's
        // commands do, so "the session is on mush" is true for both halves of the session.
        // The agent has to know its paths are VFS paths, not host paths, or every file tool call
        // silently addresses the wrong filesystem.
        pi.on("before_agent_start", (event) => {
                if (!shell.enabled) return undefined;
                const where = shell.desktop ? `Desktop "${shell.desktop}"` : `root ${shell.root ?? "(config)"}`;
                return {
                        systemPrompt:
                                `${event.systemPrompt}\n\n## Mush session\n\n` +
                                `The shell and file tools run inside the Mush ${where}. The working directory is \`/\` ` +
                                "in the VFS, not the host checkout. Every path is VFS-absolute " +
                                "(\`/project/src/main.rs\`), never a host path such as \`/Users/...\`. " +
                                "Host shell tools are unavailable while mush is on.\n",
                };
        });

        pi.on("user_bash", (event) => {
                if (!shell.enabled) {
                        if (!MANAGED) return undefined;
                        return {
                                result: {
                                        output: "managed Pi: the host shell is disabled; use the `mush` tool\n",
                                        exitCode: 126,
                                        cancelled: false,
                                        truncated: false,
                                },
                        };
                }
                const args: string[] = [];
                if (shell.desktop) args.push("--desktop", shell.desktop);
                else if (shell.root) args.push("--root", shell.root);
                args.push("--timeout", TIMEOUT, "sh", "-c", event.command);
                const result = mush(args);
                if (result.error) {
                        // No mush binary after all: hand the shell back rather than blocking `!`.
                        shell.enabled = false;
                        giveShellBack(pi);
                        return undefined;
                }
                return {
                        result: {
                                output: result.out,
                                exitCode: result.status,
                                cancelled: false,
                                truncated: false,
                        },
                };
        });

        // Belt and braces: tool_search can activate `bash` again behind our back. While mush is on
        // a host-shell call is refused, so "no raw host shell" holds even then.
        pi.on("tool_call", (event) => {
                if (!shell.enabled && !MANAGED) return undefined;
                if (!HOST_TOOLS.includes(event.toolName)) return undefined;
                return {
                        block: true,
                        reason: "mush is on for this session: use the `mush` tool, not the host shell or host file tools",
                };
        });

}
