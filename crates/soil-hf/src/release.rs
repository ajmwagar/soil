use crate::types::{
    DatasetPlan, ImportPlan, ModelProjectRef, ReleaseDryRun, RepoMetadata, UmieProfile,
};

pub fn model_card(metadata: &RepoMetadata) -> String {
    let mut card = String::new();
    card.push_str(&format!("# {}\n\n", metadata.repo.id));
    card.push_str(&format!(
        "- Repository: `{}` ({:?})\n",
        metadata.repo.id, metadata.repo.kind
    ));
    card.push_str(&format!(
        "- Immutable revision: `{}`\n",
        metadata.repo.revision
    ));
    card.push_str(&format!(
        "- License: `{}`\n",
        metadata.license.as_deref().unwrap_or("unknown")
    ));
    card.push_str(&format!("- Gated: `{}`\n", metadata.gated));
    card.push_str(&format!("- Private: `{}`\n", metadata.private));
    card.push_str(&format!("- Files: `{}`\n\n", metadata.files.len()));
    card.push_str("## Files\n\n");
    for file in metadata.files.iter().take(64) {
        card.push_str(&format!(
            "- `{}` — {} bytes — {}\n",
            file.path,
            file.size,
            file.verification()
        ));
    }
    card
}

pub fn dataset_card(metadata: &RepoMetadata) -> String {
    let mut card = model_card(metadata);
    card.push_str("\n## Dataset plan\n\n");
    card.push_str(
        "This card is metadata only. Parquet row streaming remains blocked until the existing soil:index host has an Arrow/Parquet reader.\n",
    );
    card
}

/// Build a dry-run release manifest. It never publishes, uploads, accepts terms,
/// or includes private weights. `founder_approval_required` is always true.
pub fn build_release_dry_run(
    project: &ModelProjectRef,
    model_metadata: &RepoMetadata,
    import_plan: ImportPlan,
    dataset: Option<(&RepoMetadata, DatasetPlan)>,
    umie_profile: Option<UmieProfile>,
    mut blockers: Vec<String>,
) -> ReleaseDryRun {
    if !import_plan.verified {
        blockers.push(format!(
            "{} import action(s) are not LFS-SHA256 verified; bounded read must compute SHA-256 before VFS commit",
            import_plan.unverified.len()
        ));
    }
    if let Some((_, plan)) = &dataset {
        if let Some(blocker) = &plan.blocker {
            blockers.push(blocker.clone());
        }
    } else {
        blockers.push("no public dataset plan included; private datasets stay unexported".into());
    }
    if umie_profile.is_none() {
        blockers.push("no exact UMIE catalog profile matched the verified artifact".into());
    }
    let dataset_hf = dataset.as_ref().map(|(metadata, _)| (*metadata).clone());
    let dataset_plan = dataset.map(|(_, plan)| plan);
    let dataset_card = dataset_hf.as_ref().map(dataset_card);
    ReleaseDryRun {
        schema: "mycelium.hf-release.dry-run.v1".into(),
        live: false,
        dry_run: true,
        publication: "not-published".into(),
        founder_approval_required: true,
        model_project: project.clone(),
        hf: model_metadata.clone(),
        dataset_hf,
        import_plan,
        dataset_plan,
        umie_profile,
        model_card: model_card(model_metadata),
        dataset_card,
        blockers,
    }
}

pub fn release_manifest_json(release: &ReleaseDryRun) -> Result<String, serde_json::Error> {
    serde_json::to_string_pretty(release)
}
