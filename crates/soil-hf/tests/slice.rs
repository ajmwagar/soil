use soil_hf::hub::sha256_hex;
use soil_hf::{
    FileEntry, Hub, ImportBlocked, ModelProjectRef, Quota, ReleaseDryRun, RepoKind, RepoMetadata,
    Verification, VerifiedArtifact, build_release_dry_run, dataset_plan, model_card, plan_import,
    release_manifest_json, resolve_umie_profile,
};

const MODEL_BLOBS: &str = include_str!("fixtures/model_tiny_blobs.json");
const MODEL_TREE: &str = include_str!("fixtures/model_tiny_tree.json");
const DATASET_BLOBS: &str = include_str!("fixtures/dataset_parquet_blobs.json");
const DATASET_TREE: &str = include_str!("fixtures/dataset_parquet_tree.json");
const UMIE_CATALOG: &str = include_str!("fixtures/umie_catalog_qwen.json");
const QWEN_CONFIG: &[u8] = include_bytes!("fixtures/qwen_config.json");
const QWEN_INDEX: &[u8] = include_bytes!("fixtures/qwen_index.json");
const PROJECT_TTS: &str = include_str!("fixtures/project_tts.json");
const PROJECT_CAD: &str = include_str!("fixtures/project_cad.json");
const VOXCPM2: &str =
    include_str!("fixtures/openbmb_VoxCPM2_32279effe8c19989596f05d353d1447f51d9e915.json");
const GRANITE_DOCLING: &str = include_str!(
    "fixtures/ibm-granite_granite-docling-v2-500m_54ee27705cf09546fe711a6641a30fc65db52bf9.json"
);

fn model() -> RepoMetadata {
    Hub::metadata_from_json(
        RepoKind::Model,
        "hf-internal-testing/tiny-random-bert",
        MODEL_BLOBS,
        Some(MODEL_TREE),
    )
    .unwrap()
}

fn dataset() -> RepoMetadata {
    Hub::metadata_from_json(
        RepoKind::Dataset,
        "hf-internal-testing/librispeech_asr_dummy",
        DATASET_BLOBS,
        Some(DATASET_TREE),
    )
    .unwrap()
}

fn base_voxcpm2() -> RepoMetadata {
    Hub::metadata_from_json(RepoKind::Model, "openbmb/VoxCPM2", VOXCPM2, None).unwrap()
}

fn base_granite_docling() -> RepoMetadata {
    Hub::metadata_from_json(
        RepoKind::Model,
        "ibm-granite/granite-docling-v2-500m",
        GRANITE_DOCLING,
        None,
    )
    .unwrap()
}

fn fixture_quota() -> Quota {
    let mut quota = Quota::public_safe();
    quota.allowed_licenses = vec!["apache-2.0".into(), "unknown".into()];
    quota.allow_missing_license = true;
    quota.max_bytes = 8 * 1024 * 1024;
    quota.max_files = 64;
    quota
}

#[test]
fn metadata_pins_immutable_revision_and_file_manifest() {
    let metadata = model();
    assert_eq!(
        metadata.repo.revision,
        "f171d7baecaf37b5da5a3616d8833b9969753535"
    );
    assert!(!metadata.private);
    assert!(!metadata.gated);
    let lfs = metadata
        .files
        .iter()
        .find(|file| file.path == "pytorch_model.bin")
        .expect("LFS file");
    assert_eq!(
        lfs.lfs_sha256.as_deref(),
        Some("9922e8996d0c7e24c7f4e7a5d9c5b7303549f4ee94de0f1138b103014b51be13")
    );
    assert_eq!(
        lfs.xet_hash.as_deref(),
        Some("75402e74462600f62ca4a08b91c9218f36075860d5f6d7eb07f4c29ed7fa4ad6")
    );
    assert_eq!(lfs.verification(), Verification::LfsSha256);
    let small = metadata
        .files
        .iter()
        .find(|file| file.path == "config.json")
        .expect("config");
    assert_eq!(small.verification(), Verification::GitBlobId);
}

#[test]
fn public_import_plan_is_dry_run_deduped_and_quota_checked() {
    let metadata = model().metadata_only();
    let plan = plan_import(&metadata, "models/tiny-bert", &fixture_quota()).unwrap();
    assert!(plan.dry_run);
    assert_eq!(
        plan.repo.revision,
        "f171d7baecaf37b5da5a3616d8833b9969753535"
    );
    assert!(!plan.verified, "metadata-only files are not LFS verified");
    assert!(!plan.unverified.is_empty());
    assert!(
        plan.actions
            .iter()
            .all(|action| action.vfs_path.starts_with("models/tiny-bert/"))
    );
    assert!(
        plan.actions
            .iter()
            .all(|action| !action.path.ends_with(".safetensors"))
    );

    let duplicate = FileEntry {
        path: "duplicate/config.json".into(),
        size: 10,
        blob_id: "same-blob".into(),
        lfs_sha256: Some("a".repeat(64)),
        xet_hash: None,
    };
    let mut duplicated = metadata.clone();
    duplicated.files.push(duplicate.clone());
    duplicated.files.push(FileEntry {
        path: "duplicate/other.json".into(),
        ..duplicate
    });
    let plan = plan_import(&duplicated, "models/dedupe", &fixture_quota()).unwrap();
    assert!(plan.deduped_bytes > 0);
    assert!(plan.actions.iter().any(|action| action.aliases.len() == 1));
}

#[test]
fn private_gated_and_license_states_fail_closed() {
    let mut metadata = model();
    metadata.private = true;
    assert_eq!(
        plan_import(&metadata, "x", &fixture_quota()).unwrap_err(),
        ImportBlocked::Private
    );
    metadata.private = false;
    metadata.gated = true;
    assert_eq!(
        plan_import(&metadata, "x", &fixture_quota()).unwrap_err(),
        ImportBlocked::Gated
    );
    metadata.gated = false;
    metadata.license = Some("gpl-3.0".into());
    assert_eq!(
        plan_import(&metadata, "x", &fixture_quota()).unwrap_err(),
        ImportBlocked::LicenseNotAllowed("gpl-3.0".into())
    );
    metadata.license = None;
    let mut strict = fixture_quota();
    strict.allow_missing_license = false;
    assert_eq!(
        plan_import(&metadata, "x", &strict).unwrap_err(),
        ImportBlocked::LicenseMissing
    );
}

#[test]
fn quota_bytes_and_files_fail_closed() {
    let metadata = model().metadata_only();
    let mut quota = fixture_quota();
    quota.max_bytes = 1;
    assert!(matches!(
        plan_import(&metadata, "x", &quota).unwrap_err(),
        ImportBlocked::QuotaBytes { .. }
    ));
    let mut quota = fixture_quota();
    quota.max_files = 1;
    assert!(matches!(
        plan_import(&metadata, "x", &quota).unwrap_err(),
        ImportBlocked::QuotaFiles { .. }
    ));
}

#[test]
fn dataset_parquet_plan_uses_existing_index_target_without_row_claim() {
    let mut quota = fixture_quota();
    quota.max_bytes = 20 * 1024 * 1024;
    let plan = dataset_plan(&dataset(), &quota).unwrap();
    assert!(plan.dry_run);
    assert_eq!(plan.index_target.book, "soil-index");
    assert_eq!(plan.index_target.query_layer, "soil:index");
    assert!(
        plan.index_target
            .collection
            .starts_with("dataset/hf-internal-testing/librispeech_asr_dummy@")
    );
    assert!(!plan.row_streaming);
    assert!(plan.blocker.as_deref().unwrap().contains("Arrow/Parquet"));
    let parquet = plan
        .parquet_files
        .iter()
        .find(|file| file.path.ends_with(".parquet"))
        .expect("parquet");
    assert_eq!(parquet.size, 9192059);
    assert_eq!(
        parquet.lfs_sha256.as_deref(),
        Some("4e69a06fa5edc90921e5e7e39a7084881f8b3ed9c805c574f4f39c6fde27c603")
    );
    assert_eq!(
        parquet.xet_hash.as_deref(),
        Some("11ab33144f8185b0ed8ca0df969dbe14b855d42449b4d2e4bb69c0ee3f1b7b80")
    );
}

#[test]
fn umie_catalog_resolution_requires_exact_revision_and_hashes() {
    let artifact = VerifiedArtifact {
        repo_id: "Qwen/Qwen2.5-3B-Instruct".into(),
        revision: "aa8e72537993ba99e69dfaafa59ed015b17504d1".into(),
        config_sha256: sha256_hex(QWEN_CONFIG),
        tensor_index_sha256: sha256_hex(QWEN_INDEX),
    };
    assert_eq!(
        artifact.config_sha256,
        "eed00b17e22553979d090fa492e587e92885e328914c8e0b0b78f0a0d3576b3b"
    );
    assert_eq!(
        artifact.tensor_index_sha256,
        "bc8aaa0c87d4335177e01c765f1de0db81661c67c1a72fbfb0d521b09f5ddc56"
    );
    let profile = resolve_umie_profile(UMIE_CATALOG, &artifact)
        .unwrap()
        .expect("match");
    assert_eq!(profile.recipe, "qwen2_5_3b_instruct.lua");
    let mut wrong = artifact.clone();
    wrong.config_sha256 = "0".repeat(64);
    assert!(
        resolve_umie_profile(UMIE_CATALOG, &wrong)
            .unwrap()
            .is_none()
    );
    let mut wrong = artifact;
    wrong.revision = "main".into();
    assert!(
        resolve_umie_profile(UMIE_CATALOG, &wrong)
            .unwrap()
            .is_none()
    );
}

#[test]
fn release_dry_run_is_not_a_publication() {
    let project: ModelProjectRef = serde_json::from_str(PROJECT_TTS).unwrap();
    let metadata = base_voxcpm2().metadata_only();
    let plan = plan_import(&metadata, "models/tts-jarvis/base", &fixture_quota()).unwrap();
    let release: ReleaseDryRun = build_release_dry_run(
        &project,
        &metadata,
        plan,
        None,
        None,
        vec!["weights excluded; separate approved import required".into()],
    );
    assert!(!release.live);
    assert!(release.dry_run);
    assert_eq!(release.publication, "not-published");
    assert!(release.founder_approval_required);
    assert_eq!(release.model_project.project_id, "model/tts-jarvis");
    assert_eq!(
        release.hf.repo.revision,
        "32279effe8c19989596f05d353d1447f51d9e915"
    );
    assert_eq!(release.hf.license.as_deref(), Some("apache-2.0"));
    assert!(
        release
            .blockers
            .iter()
            .any(|b| b.contains("weights excluded"))
    );
    assert!(model_card(&metadata).contains("apache-2.0"));
    let json = release_manifest_json(&release).unwrap();
    let value: serde_json::Value = serde_json::from_str(&json).unwrap();
    assert_eq!(value["publication"], "not-published");
    assert_eq!(value["founder_approval_required"], true);

    let cad: ModelProjectRef = serde_json::from_str(PROJECT_CAD).unwrap();
    let cad_metadata = base_granite_docling().metadata_only();
    let cad_plan = plan_import(&cad_metadata, "models/verk-cad/base", &fixture_quota()).unwrap();
    let cad_release = build_release_dry_run(
        &cad,
        &cad_metadata,
        cad_plan,
        None,
        None,
        vec!["no customer CAD/drawing data included".into()],
    );
    assert_eq!(cad_release.model_project.release_state, "blocked");
    assert!(
        cad_release
            .blockers
            .iter()
            .any(|b| b.contains("customer CAD"))
    );
}

#[test]
fn live_public_metadata_and_umie_hashes() {
    if std::env::var("SOIL_HF_LIVE").ok().as_deref() != Some("1") {
        return;
    }
    let hub = Hub::public().unwrap();
    let model = hub
        .metadata(
            RepoKind::Model,
            "hf-internal-testing/tiny-random-bert",
            Some("f171d7baecaf37b5da5a3616d8833b9969753535"),
        )
        .unwrap();
    assert_eq!(
        model.repo.revision,
        "f171d7baecaf37b5da5a3616d8833b9969753535"
    );
    assert!(model.files.iter().any(|file| file.path == "config.json"));
    let dataset = hub
        .metadata(
            RepoKind::Dataset,
            "hf-internal-testing/librispeech_asr_dummy",
            Some("5be91486e11a2d616f4ec5db8d3fd248585ac07a"),
        )
        .unwrap();
    assert!(
        dataset
            .files
            .iter()
            .any(|file| file.path.ends_with(".parquet"))
    );

    let config = hub
        .metadata_sha256(
            RepoKind::Model,
            "Qwen/Qwen2.5-3B-Instruct",
            "aa8e72537993ba99e69dfaafa59ed015b17504d1",
            "config.json",
        )
        .unwrap();
    let index = hub
        .metadata_sha256(
            RepoKind::Model,
            "Qwen/Qwen2.5-3B-Instruct",
            "aa8e72537993ba99e69dfaafa59ed015b17504d1",
            "model.safetensors.index.json",
        )
        .unwrap();
    let artifact = VerifiedArtifact {
        repo_id: "Qwen/Qwen2.5-3B-Instruct".into(),
        revision: "aa8e72537993ba99e69dfaafa59ed015b17504d1".into(),
        config_sha256: config,
        tensor_index_sha256: index,
    };
    assert!(
        resolve_umie_profile(UMIE_CATALOG, &artifact)
            .unwrap()
            .is_some()
    );
}

#[test]
fn wit_contract_parses_with_reviewed_package_and_interface() {
    let source = include_str!("../../../wit/soil-hf.wit");
    let mut resolve = wit_parser::Resolve::default();
    let package_id = resolve.push_str("soil-hf.wit", source).unwrap();
    let package = &resolve.packages[package_id];
    assert_eq!(package.name.to_string(), "soil:hf@0.1.0");
    let interface_id = *package.interfaces.get("hub").expect("hub interface");
    let interface = &resolve.interfaces[interface_id];
    for function in [
        "read-model",
        "read-dataset",
        "plan-import",
        "plan-dataset",
        "resolve-umie",
        "model-card",
        "release-dry-run",
    ] {
        assert!(
            interface.functions.contains_key(function),
            "missing {function}"
        );
    }
}
