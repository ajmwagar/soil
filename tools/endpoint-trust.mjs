#!/usr/bin/env node
/**
 * Endpoint trust and SSRF checks for inference connections.
 *
 * Two kinds are deliberately distinct:
 *   external-api  public provider endpoint; HTTPS only; public DNS only
 *   self-hosted   loopback/private/Tailscale/UMIE/Yggdrasil endpoint; HTTP is
 *                 allowed only when every resolved address is non-public
 *
 * A validated result carries the exact addresses that were checked. The HTTP
 * client pins its DNS lookup to those addresses so a rebinding answer cannot
 * change the destination after validation.
 */
import dns from "node:dns/promises";
import net from "node:net";

const METADATA_HOSTS = new Set([
  "metadata.google.internal",
  "metadata.google.com",
  "instance-data",
  "metadata",
]);

const METADATA_IPS = new Set([
  "169.254.169.254",
  "169.254.170.2",
  "100.100.100.200", // Alibaba metadata
  "fd00:ec2::254",
]);

const PROVIDER_HOSTS = new Set([
  "api.openai.com",
  "api.anthropic.com",
  "openrouter.ai",
  "opencode.ai",
  "generativelanguage.googleapis.com",
  "ai.fpl.dev",
]);

function ipv4Class(address) {
  const parts = address.split(".").map(Number);
  if (parts.length !== 4 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) return "invalid";
  const [a, b] = parts;
  if (a === 0) return "unspecified";
  if (a === 10) return "private";
  if (a === 100 && b >= 64 && b <= 127) return "shared";
  if (a === 127) return "loopback";
  if (a === 169 && b === 254) return "link-local";
  if (a === 172 && b >= 16 && b <= 31) return "private";
  if (a === 192 && b === 168) return "private";
  if (a >= 224 && a <= 239) return "multicast";
  if (a >= 240) return "reserved";
  return "public";
}

function ipv6Class(address) {
  const lower = address.toLowerCase();
  if (lower === "::" || lower === "::/128") return "unspecified";
  if (lower === "::1") return "loopback";
  if (lower.startsWith("::ffff:")) {
    const v4 = lower.slice("::ffff:".length);
    return net.isIP(v4) === 4 ? ipv4Class(v4) : "invalid";
  }
  if (lower.startsWith("fc") || lower.startsWith("fd")) return "private";
  if (lower.startsWith("fe8") || lower.startsWith("fe9") || lower.startsWith("fea") || lower.startsWith("feb")) return "link-local";
  if (lower.startsWith("ff")) return "multicast";
  return "public";
}

export function classifyAddress(address) {
  const family = net.isIP(address);
  if (family === 4) return { address, family, class: ipv4Class(address) };
  if (family === 6) return { address, family, class: ipv6Class(address) };
  return { address, family: 0, class: "invalid" };
}

function isDisallowedMetadata(address) {
  const normalized = address.toLowerCase();
  return METADATA_IPS.has(normalized) || normalized === "::ffff:169.254.169.254";
}

function isNonPublic(classification) {
  return ["private", "loopback", "shared", "link-local", "unspecified", "multicast", "reserved", "invalid"].includes(classification.class);
}

export async function defaultResolver(hostname) {
  return dns.lookup(hostname, { all: true, verbatim: true });
}

function addReason(reasons, code) {
  if (!reasons.includes(code)) reasons.push(code);
}

function parseUrl(raw) {
  try {
    return new URL(raw);
  } catch {
    return null;
  }
}

function queryContainsSecret(url) {
  for (const key of url.searchParams.keys()) {
    if (/^(api[_-]?key|key|token|access[_-]?token|secret|password|authorization)$/i.test(key)) return true;
  }
  return false;
}

/**
 * Validate an endpoint before a connection is saved or requested.
 *
 * `resolver` is injectable for deterministic tests. Production callers must
 * pass the returned `addresses` into `endpoint-client.mjs` so the request uses
 * the validated address rather than resolving again.
 */
export async function validateEndpoint({
  url: rawUrl,
  kind = "external-api",
  allowCustom = false,
  allowedHosts = [],
  resolver = defaultResolver,
} = {}) {
  const reasons = [];
  const parsed = parseUrl(rawUrl);
  if (!parsed) {
    return { schema: "fpl.loki.endpoint-trust.v1", url: rawUrl || null, kind, allowed: false, reasons: ["invalid_url"], addresses: [] };
  }
  if (!["http:", "https:"].includes(parsed.protocol)) addReason(reasons, "unsupported_scheme");
  if (parsed.username || parsed.password) addReason(reasons, "userinfo_not_allowed");
  if (parsed.hash) addReason(reasons, "fragment_not_allowed");
  if (queryContainsSecret(parsed)) addReason(reasons, "secret_in_query");
  if (parsed.port === "0") addReason(reasons, "invalid_port");
  if (!parsed.hostname) addReason(reasons, "missing_host");
  if (kind !== "external-api" && kind !== "self-hosted") addReason(reasons, "unknown_kind");
  if (kind === "external-api" && parsed.protocol !== "https:") addReason(reasons, "https_required");

  const host = parsed.hostname.toLowerCase();
  if (METADATA_HOSTS.has(host) || host.endsWith(".metadata.google.internal")) addReason(reasons, "metadata_host");
  if (kind === "external-api" && /(^|\.)localhost$|(^|\.)local$|(^|\.)internal$/.test(host)) {
    addReason(reasons, "private_hostname");
  }

  let addresses = [];
  if (net.isIP(host)) {
    addresses = [classifyAddress(host)];
  } else {
    try {
      const resolved = await resolver(host);
      addresses = resolved.map((entry) => classifyAddress(entry.address));
    } catch {
      addReason(reasons, "dns_resolution_failed");
    }
  }
  if (addresses.length === 0) addReason(reasons, "no_addresses");

  for (const address of addresses) {
    if (isDisallowedMetadata(address.address)) addReason(reasons, "metadata_address");
    if (kind === "external-api" && isNonPublic(address)) addReason(reasons, "external_endpoint_resolves_private");
    if (kind === "self-hosted" && address.class === "public" && parsed.protocol !== "https:") {
      addReason(reasons, "self_hosted_public_requires_https");
    }
  }

  const knownHost = [...PROVIDER_HOSTS, ...allowedHosts].some(
    (allowed) => host === allowed || host.endsWith(`.${allowed}`),
  );
  if (kind === "external-api" && !knownHost && !allowCustom) addReason(reasons, "custom_endpoint_not_authorized");

  const trust = addresses.every((entry) => entry.class === "public")
    ? "public"
    : addresses.every((entry) => entry.class === "loopback")
      ? "loopback"
      : "private";

  return {
    schema: "fpl.loki.endpoint-trust.v1",
    url: parsed.toString(),
    kind,
    scheme: parsed.protocol.replace(":", ""),
    host,
    port: parsed.port ? Number(parsed.port) : parsed.protocol === "https:" ? 443 : 80,
    path: parsed.pathname || "/",
    trust,
    known_host: knownHost,
    custom_authorized: allowCustom,
    allowed: reasons.length === 0,
    reasons,
    addresses: addresses.map((entry) => ({ address: entry.address, family: entry.family, class: entry.class })),
  };
}
