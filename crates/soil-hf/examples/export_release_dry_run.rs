//! Generate metadata-only dry-run artifacts for the existing Verk model projects.
//! This example never publishes, downloads weights, or reads private fixtures.

use std::path::PathBuf;

use soil_hf::hub::sha256_hex;
use soil_hf::{
    Hub, ModelProjectRef, Quota, RepoKind, RepoMetadata, VerifiedArtifact, build_release_dry_run,
    dataset_card, dataset_plan, model_card, plan_import, release_manifest_json,
    resolve_umie_profile,
};

const TTS_PROJECT: &str = include_str!("../tests/fixtures/project_tts.json");
const CAD_PROJECT: &str = include_str!("../tests/fixtures/project_cad.json");
const VOXCPM2: &str =
    include_str!("../tests/fixtures/openbmb_VoxCPM2_32279effe8c19989596f05d353d1447f51d9e915.json");
const GRANITE_DOCLING: &str = include_str!(
    "../tests/fixtures/ibm-granite_granite-docling-v2-500m_54ee27705cf09546fe711a6641a30fc65db52bf9.json"
);
const DATASET: &str = include_str!("../tests/fixtures/dataset_parquet_blobs.json");
const DATASET_TREE: &str = include_str!("../tests/fixtures/dataset_parquet_tree.json");
const UMIE_CATALOG: &str = include_str!("../tests/fixtures/umie_catalog_qwen.json");
const QWEN_CONFIG: &[u8] = include_bytes!("../tests/fixtures/qwen_config.json");
const QWEN_INDEX: &[u8] = include_bytes!("../tests/fixtures/qwen_index.json");

fn quota() -> Quota {
    let mut quota = Quota::public_safe();
    quota.allowed_licenses = vec!["apache-2.0".into(), "unknown".into()];
    quota.allow_missing_license = true; // fixture-only; production default is false
    quota.max_bytes = 8 * 1024 * 1024;
    quota
}

fn metadata(kind: RepoKind, id: &str, raw: &str) -> RepoMetadata {
    Hub::metadata_from_json(kind, id, raw, None).expect("fixture metadata")
}

fn main() {
    let out = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("artifacts/hf-release-dry-run");
    std::fs::create_dir_all(&out).expect("artifacts dir");

    let tts_project: ModelProjectRef = serde_json::from_str(TTS_PROJECT).expect("tts project");
    let tts_base = metadata(RepoKind::Model, "openbmb/VoxCPM2", VOXCPM2).metadata_only();
    let tts_plan = plan_import(&tts_base, "models/tts-jarvis/base", &quota()).expect("tts plan");
    let tts = build_release_dry_run(
        &tts_project,
        &tts_base,
        tts_plan,
        None,
        None,
        vec![
            "weights excluded; separate approved import required".into(),
            "TTS-Jarvis adapter is private-local and not published".into(),
            "voice/reference rights are not granted".into(),
        ],
    );
    std::fs::write(
        out.join("tts-jarvis.dry-run.json"),
        release_manifest_json(&tts).expect("tts manifest"),
    )
    .expect("write tts");
    std::fs::write(out.join("tts-jarvis.model-card.md"), model_card(&tts_base)).expect("tts card");

    let cad_project: ModelProjectRef = serde_json::from_str(CAD_PROJECT).expect("cad project");
    let cad_base = metadata(
        RepoKind::Model,
        "ibm-granite/granite-docling-v2-500m",
        GRANITE_DOCLING,
    )
    .metadata_only();
    let cad_plan = plan_import(&cad_base, "models/verk-cad/base", &quota()).expect("cad plan");
    let cad = build_release_dry_run(
        &cad_project,
        &cad_base,
        cad_plan,
        None,
        None,
        vec![
            "weights excluded; separate approved import required".into(),
            "no customer CAD/drawing/DFM data included".into(),
            "no fine-tuned checkpoint or approved dataset exists".into(),
        ],
    );
    std::fs::write(
        out.join("verk-cad-dfm-transmog.dry-run.json"),
        release_manifest_json(&cad).expect("cad manifest"),
    )
    .expect("write cad");
    std::fs::write(
        out.join("verk-cad-dfm-transmog.model-card.md"),
        model_card(&cad_base),
    )
    .expect("cad card");

    let dataset = Hub::metadata_from_json(
        RepoKind::Dataset,
        "hf-internal-testing/librispeech_asr_dummy",
        DATASET,
        Some(DATASET_TREE),
    )
    .expect("dataset metadata");
    let mut dataset_quota = quota();
    dataset_quota.max_bytes = 20 * 1024 * 1024;
    let dataset_plan = dataset_plan(&dataset, &dataset_quota).expect("dataset plan");
    std::fs::write(
        out.join("public-parquet.dataset-plan.json"),
        serde_json::to_string_pretty(&dataset_plan).expect("dataset json"),
    )
    .expect("write dataset plan");
    std::fs::write(
        out.join("public-parquet.dataset-card.md"),
        dataset_card(&dataset),
    )
    .expect("write dataset card");

    let artifact = VerifiedArtifact {
        repo_id: "Qwen/Qwen2.5-3B-Instruct".into(),
        revision: "aa8e72537993ba99e69dfaafa59ed015b17504d1".into(),
        config_sha256: sha256_hex(QWEN_CONFIG),
        tensor_index_sha256: sha256_hex(QWEN_INDEX),
    };
    let profile = resolve_umie_profile(UMIE_CATALOG, &artifact)
        .expect("umie catalog")
        .expect("exact UMIE profile");
    std::fs::write(
        out.join("umie-qwen2.5-3b.profile.json"),
        serde_json::to_string_pretty(&profile).expect("profile json"),
    )
    .expect("write profile");

    println!("wrote metadata-only dry-run artifacts to {}", out.display());
}
