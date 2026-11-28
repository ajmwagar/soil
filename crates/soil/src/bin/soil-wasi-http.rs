//! Serve a component exporting `wasi:http/incoming-handler`.
//!
//! ```sh
//! soil-wasi-http \
//!   --listen 127.0.0.1:8080 \
//!   --allow-origin https://api.example.com \
//!   component.wasm
//! ```

use std::{env, fs, path::PathBuf, process::ExitCode, sync::Arc};

use anyhow::{Context, Result, bail};
use soil::records_host::{Namespace, NamespacedRecordsHost, RecordsBookHost};
use soil::{
    HttpPolicy, HttpService, NetworkPolicy, UnibusBus, WasiHostBuilder, WasiHostPolicy,
};
use tokio::net::TcpListener;
use wasmtime_wasi::FsPerms;

#[tokio::main]
async fn main() -> ExitCode {
    match run().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("soil-wasi-http: {error:#}");
            ExitCode::FAILURE
        }
    }
}

async fn run() -> Result<()> {
    let options = Options::parse(env::args().skip(1))?;
    let bytes = fs::read(&options.component)
        .with_context(|| format!("read {}", options.component.display()))?;
    let policy = WasiHostPolicy {
        http: options.http,
        network: options.network,
    };
    let mut builder = WasiHostBuilder::new(policy)
        .args(options.args)
        .inherit_env(options.inherit_env)
        .inherit_stdio(options.inherit_stdio);
    for (key, value) in options.env {
        builder = builder.env(key, value);
    }
    for (host, guest, perms) in options.preopens {
        builder = builder.preopen_dir(host, guest, perms);
    }
    if !options.records.is_empty() {
        if options.records.len() == 1 && options.records[0].name.is_none() {
            let spec = &options.records[0];
            let records = RecordsBookHost::open(&spec.root, &spec.book, &spec.collection)
                .with_context(|| format!("open records book in {}", spec.root.display()))?;
            builder = builder.records_book(records);
        } else {
            let root = options
                .records
                .first()
                .map(|spec| spec.root.clone())
                .expect("records is non-empty");
            if options.records.iter().any(|spec| spec.root != root) {
                bail!("all --records entries must share one records root");
            }
            let mut namespaces = Vec::new();
            for spec in &options.records {
                let name = spec
                    .name
                    .clone()
                    .with_context(|| "--records with more than one book needs NAME=DIR:BOOK:COLLECTION")?;
                namespaces.push(Namespace::read(name, &spec.book, &spec.collection));
            }
            let host = NamespacedRecordsHost::open(&root, namespaces)
                .with_context(|| format!("open namespaced records in {}", root.display()))?;
            builder = builder.records_namespaces(host);
        }
        let desktops = options
            .records
            .iter()
            .filter_map(|spec| spec.name.as_ref().map(|name| {
                serde_json::json!({
                    "id": name,
                    "name": desktop_label(name),
                    "kind": if name == "personal" { "personal" } else { "work" },
                })
            }))
            .collect::<Vec<_>>();
        if !desktops.is_empty() {
            builder = builder.request_header(
                "x-fungos-desktops",
                serde_json::to_string(&desktops).context("encode Desktop catalog")?,
            );
        }
    }
    builder = builder.request_header("x-fungos-account", &options.account);
    if let Some(path) = &options.unibus {
        let bus = UnibusBus::from_config_file(path)
            .with_context(|| format!("connect the Unibus hub for {}", path.display()))?;
        builder = builder.bus(Arc::new(bus));
    }
    let mut service = HttpService::from_bytes(&bytes, builder)?;
    if options.instances > 0 {
        service = service.with_pool(options.instances);
    }
    service.warm().await?;
    let service = Arc::new(service);
    let listener = TcpListener::bind(&options.listen)
        .await
        .with_context(|| format!("bind {}", options.listen))?;
    let address = listener.local_addr()?;
    println!("soil-wasi-http: listening on http://{address}");
    service.serve(listener).await
}

#[derive(Default)]
struct Options {
    listen: String,
    component: PathBuf,
    http: HttpPolicy,
    network: NetworkPolicy,
    args: Vec<String>,
    env: Vec<(String, String)>,
    inherit_env: bool,
    inherit_stdio: bool,
    preopens: Vec<(PathBuf, String, FsPerms)>,
    records: Vec<RecordSpec>,
    account: String,
    unibus: Option<PathBuf>,
    /// Reuse this many instantiated Spore instances instead of one per request.
    instances: usize,
}

impl Options {
    fn parse(args: impl Iterator<Item = String>) -> Result<Self> {
        let mut options = Self {
            listen: "127.0.0.1:8080".to_string(),
            account: "Local operator".to_string(),
            ..Self::default()
        };
        let mut args = args.peekable();
        while let Some(arg) = args.next() {
            match arg.as_str() {
                "--listen" => {
                    options.listen = next(&mut args, "--listen")?;
                }
                "--allow-origin" => {
                    options
                        .http
                        .allow_origin(&next(&mut args, "--allow-origin")?)?;
                }
                "--max-field-size" => {
                    let value = next(&mut args, "--max-field-size")?;
                    options.http.set_max_field_size(
                        value
                            .parse()
                            .with_context(|| format!("parse --max-field-size {value}"))?,
                    );
                }
                "--allow-tcp-connect" => {
                    options
                        .network
                        .allow_tcp_connect(&next(&mut args, "--allow-tcp-connect")?)?;
                }
                "--allow-tcp-bind" => {
                    options
                        .network
                        .allow_tcp_bind(&next(&mut args, "--allow-tcp-bind")?)?;
                }
                "--allow-tcp-accept" => {
                    options
                        .network
                        .allow_tcp_accept(&next(&mut args, "--allow-tcp-accept")?)?;
                }
                "--allow-udp-send" => {
                    options
                        .network
                        .allow_udp_send(&next(&mut args, "--allow-udp-send")?)?;
                }
                "--allow-udp-receive" => {
                    options
                        .network
                        .allow_udp_receive(&next(&mut args, "--allow-udp-receive")?)?;
                }
                "--allow-udp-bind" => {
                    options
                        .network
                        .allow_udp_bind(&next(&mut args, "--allow-udp-bind")?)?;
                }
                "--allow-dns" => options.network.allow_dns(true),
                "--arg" => options.args.push(next(&mut args, "--arg")?),
                "--env" => {
                    let value = next(&mut args, "--env")?;
                    let (key, value) = value
                        .split_once('=')
                        .ok_or_else(|| anyhow::anyhow!("--env requires KEY=VALUE"))?;
                    options.env.push((key.to_string(), value.to_string()));
                }
                "--inherit-env" => options.inherit_env = true,
                "--inherit-stdio" => options.inherit_stdio = true,
                "--dir" => {
                    let value = next(&mut args, "--dir")?;
                    options.preopens.push(parse_dir(&value)?);
                }
                "--records" => {
                    let value = next(&mut args, "--records")?;
                    options.records.push(parse_records(&value)?);
                }
                "--account" => {
                    options.account = next(&mut args, "--account")?;
                }
                "--unibus" => {
                    let value = next(&mut args, "--unibus")?;
                    options.unibus = Some(PathBuf::from(value));
                }
                "--reuse-instances" => {
                    options.instances = next(&mut args, "--reuse-instances")?
                        .parse()
                        .with_context(|| "parse --reuse-instances")?;
                }
                "--help" | "-h" => {
                    println!("{USAGE}");
                    std::process::exit(0);
                }
                value if value.starts_with('-') => bail!("unknown option {value}\n\n{USAGE}"),
                value => {
                    if !options.component.as_os_str().is_empty() {
                        bail!("unexpected extra argument {value}");
                    }
                    options.component = PathBuf::from(value);
                }
            }
        }
        if options.component.as_os_str().is_empty() {
            bail!("missing COMPONENT.wasm\n\n{USAGE}");
        }
        Ok(options)
    }
}

fn next(args: &mut impl Iterator<Item = String>, flag: &str) -> Result<String> {
    args.next()
        .ok_or_else(|| anyhow::anyhow!("{flag} requires a value"))
}

struct RecordSpec {
    name: Option<String>,
    root: PathBuf,
    book: String,
    collection: String,
}

fn desktop_label(name: &str) -> String {
    if name.eq_ignore_ascii_case("fpl") {
        return "FPL".to_string();
    }
    if name.eq_ignore_ascii_case("mycelium") {
        return "Mycelium".to_string();
    }
    let mut chars = name.chars();
    match chars.next() {
        Some(first) => first.to_uppercase().collect::<String>() + chars.as_str(),
        None => name.to_owned(),
    }
}

fn parse_records(value: &str) -> Result<RecordSpec> {
    // Existing form: DIR:BOOK:COLLECTION. Namespaced form:
    // DESKTOP=DIR:BOOK:COLLECTION. A Desktop name is a word, never a path.
    let (name, rest) = match value.split_once('=') {
        Some((name, rest)) if !name.is_empty() && !name.contains(':') && rest.contains(':') => {
            (Some(name.to_owned()), rest)
        }
        _ => (None, value),
    };
    let mut parts = rest.splitn(3, ':');
    let root = parts
        .next()
        .filter(|part| !part.is_empty())
        .ok_or_else(|| anyhow::anyhow!("--records requires [DESKTOP=]DIR:BOOK:COLLECTION"))?;
    let book = parts
        .next()
        .filter(|part| !part.is_empty())
        .ok_or_else(|| anyhow::anyhow!("--records requires [DESKTOP=]DIR:BOOK:COLLECTION"))?;
    let collection = parts.next().ok_or_else(|| {
        anyhow::anyhow!("--records requires [DESKTOP=]DIR:BOOK:COLLECTION")
    })?;
    if collection.is_empty() && name.is_none() {
        bail!("--records requires a collection for a single-book host");
    }
    Ok(RecordSpec {
        name,
        root: PathBuf::from(root),
        book: book.to_string(),
        collection: collection.to_string(),
    })
}

fn parse_dir(value: &str) -> Result<(PathBuf, String, FsPerms)> {
    let mut parts = value.splitn(3, ':');
    let host = parts
        .next()
        .filter(|part| !part.is_empty())
        .ok_or_else(|| anyhow::anyhow!("--dir requires HOST:GUEST[:ro|rw]"))?;
    let guest = parts
        .next()
        .filter(|part| !part.is_empty())
        .ok_or_else(|| anyhow::anyhow!("--dir requires HOST:GUEST[:ro|rw]"))?;
    let perms = match parts.next() {
        None | Some("ro") => FsPerms::ReadOnly,
        Some("rw") => FsPerms::ReadWrite,
        Some(other) => bail!("--dir mode must be ro or rw, got {other}"),
    };
    Ok((PathBuf::from(host), guest.to_string(), perms))
}

const USAGE: &str = "\
usage: soil-wasi-http [OPTIONS] COMPONENT.wasm

  --listen ADDR               bind address (default 127.0.0.1:8080)
  --allow-origin ORIGIN       allow outgoing wasi:http to an origin (repeatable)
  --max-field-size BYTES      wasi:http field-map limit
  --allow-tcp-connect CIDR    allow outbound TCP to a CIDR (repeatable)
  --allow-tcp-bind CIDR       allow TCP binds/listens to a CIDR (repeatable)
  --allow-tcp-accept CIDR     allow inbound TCP accepts from a CIDR (repeatable)
  --allow-udp-send CIDR       allow UDP sends to a CIDR (repeatable)
  --allow-udp-receive CIDR    allow UDP receives from a CIDR (repeatable)
  --allow-udp-bind CIDR       allow UDP binds to a CIDR (repeatable)
  --allow-dns                 enable wasi:sockets/ip-name-lookup
  --arg VALUE                 append a guest argument (repeatable)
  --env KEY=VALUE             set a guest environment variable (repeatable)
  --inherit-env               inherit the host environment
  --inherit-stdio             inherit stdin/stdout/stderr
  --dir HOST:GUEST[:ro|rw]    preopen a directory (default ro, repeatable)
  --records [DESKTOP=]DIR:BOOK:COLLECTION
                              link soil:records to a book and collection. Repeat
                              with DESKTOP= names to expose a host-authorized
                              namespace set; a Spore names only the namespace.
  --account NAME              display account in host-injected request context
  --reuse-instances N         reuse N warm Spore instances across requests, so
                              guest statics (including a cache) survive. Only for
                              a guest that resets per-request state itself.
  --unibus CONFIG.json       connect the Unibus hub named by an unibus-sdk
                              `ClientConfig` and link soil:unibus, so a Spore
                              that imports it can poll and publish frames. The
                              credential stays in the host.";

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_single_book_legacy_form() {
        let spec = parse_records("/tmp/records:personal/avery/marbles:marbles").unwrap();
        assert!(spec.name.is_none());
        assert_eq!(spec.book, "personal/avery/marbles");
        assert_eq!(spec.collection, "marbles");
    }

    #[test]
    fn parses_desktop_namespace_and_empty_collection() {
        let spec = parse_records("fpl=/tmp/records:fpl/avery/marbles:").unwrap();
        assert_eq!(spec.name.as_deref(), Some("fpl"));
        assert!(spec.collection.is_empty());
    }

    #[test]
    fn single_book_requires_a_collection() {
        assert!(parse_records("/tmp/records:book:").is_err());
    }

    #[test]
    fn desktop_labels_keep_the_product_name() {
        assert_eq!(desktop_label("fpl"), "FPL");
        assert_eq!(desktop_label("personal"), "Personal");
    }
}
