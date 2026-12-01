//! Host binding for the canonical `soil:agents` contract.
//!
//! The host owns one `AgentBackend`; the WIT surface sees only normalized
//! records. Observe and control are linked independently so a read-only wall
//! (Colony's dashboard) can be granted observe without being granted control.

use soil_agent_host::{AgentBackend, Answer, Binding, Page};
use wasmtime::component::{HasSelf, Linker};

use crate::host::WasiHost;

wasmtime::component::bindgen!({
    path: "../../wit/soil-agents.wit",
    world: "agent-host",
});

pub use self::soil::agents::{control, dispatch, metrics, observe, types};

fn with_backend<T>(
    host: &mut WasiHost,
    call: impl FnOnce(&mut dyn AgentBackend) -> T,
) -> Result<T, types::Error> {
    let Some(backend) = host.agents() else {
        return Err(types::Error::Denied);
    };
    let mut backend = backend.lock().map_err(|_| types::Error::Io)?;
    Ok(call(&mut **backend))
}

fn observe<T>(
    host: &mut WasiHost,
    call: impl FnOnce(&mut dyn AgentBackend) -> T,
) -> Result<T, types::Error> {
    if !host.agents_observe_granted() {
        return Err(types::Error::Denied);
    }
    with_backend(host, call)
}
fn control<T>(
    host: &mut WasiHost,
    call: impl FnOnce(&mut dyn AgentBackend) -> T,
) -> Result<T, types::Error> {
    if !host.agents_control_granted() {
        return Err(types::Error::Denied);
    }
    with_backend(host, call)
}

fn error(error: soil_agent_host::Error) -> types::Error {
    match error {
        soil_agent_host::Error::Denied => types::Error::Denied,
        soil_agent_host::Error::NotFound => types::Error::NotFound,
        soil_agent_host::Error::NotReady => types::Error::NotReady,
        soil_agent_host::Error::Invalid => types::Error::Invalid,
        soil_agent_host::Error::OverBudget => types::Error::OverBudget,
        soil_agent_host::Error::Stale => types::Error::Stale,
        soil_agent_host::Error::Unsupported => types::Error::Unsupported,
        soil_agent_host::Error::Io => types::Error::Io,
    }
}

fn phase(value: soil_agent_host::Phase) -> types::Phase {
    use types::Phase;
    match value {
        soil_agent_host::Phase::Connecting => Phase::Connecting,
        soil_agent_host::Phase::Idle => Phase::Idle,
        soil_agent_host::Phase::Thinking => Phase::Thinking,
        soil_agent_host::Phase::Working => Phase::Working,
        soil_agent_host::Phase::NeedsYou => Phase::NeedsYou,
        soil_agent_host::Phase::Finished => Phase::Finished,
        soil_agent_host::Phase::Failed => Phase::Failed,
        soil_agent_host::Phase::Paused => Phase::Paused,
    }
}

fn activity_kind(value: soil_agent_host::ActivityKind) -> types::ActivityKind {
    use types::ActivityKind;
    match value {
        soil_agent_host::ActivityKind::You => ActivityKind::You,
        soil_agent_host::ActivityKind::Model => ActivityKind::Model,
        soil_agent_host::ActivityKind::Memory => ActivityKind::Memory,
        soil_agent_host::ActivityKind::Files => ActivityKind::Files,
        soil_agent_host::ActivityKind::Shell => ActivityKind::Shell,
        soil_agent_host::ActivityKind::Network => ActivityKind::Network,
        soil_agent_host::ActivityKind::Browser => ActivityKind::Browser,
        soil_agent_host::ActivityKind::Agent => ActivityKind::Agent,
        soil_agent_host::ActivityKind::Skill => ActivityKind::Skill,
        soil_agent_host::ActivityKind::Hook => ActivityKind::Hook,
        soil_agent_host::ActivityKind::Other => ActivityKind::Other,
    }
}

fn status(value: soil_agent_host::Status) -> types::Status {
    use types::Status;
    match value {
        soil_agent_host::Status::Running => Status::Running,
        soil_agent_host::Status::Ok => Status::Ok,
        soil_agent_host::Status::Failed => Status::Failed,
        soil_agent_host::Status::Blocked => Status::Blocked,
    }
}

fn prompt_kind(value: soil_agent_host::PromptKind) -> types::PromptKind {
    use types::PromptKind;
    match value {
        soil_agent_host::PromptKind::Question => PromptKind::Question,
        soil_agent_host::PromptKind::Approval => PromptKind::Approval,
        soil_agent_host::PromptKind::Choice => PromptKind::Choice,
    }
}

fn role(value: soil_agent_host::Role) -> types::Role {
    use types::Role;
    match value {
        soil_agent_host::Role::User => Role::User,
        soil_agent_host::Role::Assistant => Role::Assistant,
        soil_agent_host::Role::Tool => Role::Tool,
    }
}

fn owner(value: soil_agent_host::Owner) -> types::Owner {
    types::Owner {
        actor: value.actor,
        display_name: value.display_name,
    }
}

fn device(value: soil_agent_host::Device) -> types::Device {
    types::Device {
        id: value.id,
        label: value.label,
        current: value.current,
        attached: value.attached,
        detail: value.detail,
    }
}

fn scope(value: soil_agent_host::Scope) -> types::Scope {
    use types::ScopeKind;
    types::Scope {
        kind: match value.kind {
            soil_agent_host::ScopeKind::Device => ScopeKind::Device,
            soil_agent_host::ScopeKind::Desktop => ScopeKind::Desktop,
            soil_agent_host::ScopeKind::Principal => ScopeKind::Principal,
        },
        id: value.id,
        label: value.label,
        owner: value.owner.map(owner),
    }
}

fn agent(value: soil_agent_host::Agent) -> types::Agent {
    types::Agent {
        id: value.id,
        harness: value.harness,
        title: value.title,
        workspace: value.workspace,
        model: value.model,
        device: value.device,
        avatar: None,
        phase: phase(value.phase),
        goal: value.goal.map(|goal| types::Goal {
            text: goal.text,
            set_at_ms: goal.set_at_ms,
        }),
        owner: value.owner.map(owner),
        parent: value.parent,
        activity: value
            .activity
            .into_iter()
            .map(|row| types::Activity {
                kind: activity_kind(row.kind),
                label: row.label,
                detail: row.detail,
                status: status(row.status),
                started_at_ms: row.started_at_ms,
                finished_at_ms: row.finished_at_ms,
            })
            .collect(),
        prompts: value
            .prompts
            .into_iter()
            .map(|prompt| types::Prompt {
                id: prompt.id,
                kind: prompt_kind(prompt.kind),
                title: prompt.title,
                body: prompt.body,
                details: prompt.details,
                origin: prompt.origin,
                options: prompt
                    .choices
                    .into_iter()
                    .map(|choice| types::Choice {
                        id: choice.id,
                        label: choice.label,
                        detail: choice.detail,
                        danger: choice.danger,
                    })
                    .collect(),
                allows_text: prompt.allows_text,
                asked_at_ms: prompt.asked_at_ms,
                deadline_at_ms: prompt.deadline_at_ms,
            })
            .collect(),
        usage: types::Usage {
            context_tokens: value.usage.context_tokens,
            context_window: value.usage.context_window,
            input_tokens: value.usage.input_tokens,
            output_tokens: value.usage.output_tokens,
            turns: value.usage.turns,
            tool_calls: value.usage.tool_calls,
            tool_errors: value.usage.tool_errors,
            model_time_ms: value.usage.model_time_ms,
        },
        revision: value.revision,
        started_at_ms: value.started_at_ms,
        updated_at_ms: value.updated_at_ms,
    }
}

fn binding(value: Binding) -> types::Binding {
    types::Binding {
        agent: value.agent,
        view: value.view,
    }
}

fn page(value: Page) -> observe::Page {
    observe::Page {
        turns: value
            .turns
            .into_iter()
            .map(|turn| types::Turn {
                role: role(turn.role),
                text: turn.text,
                at_ms: turn.at_ms,
            })
            .collect(),
        before: value.before,
    }
}

impl observe::Host for WasiHost {
    fn agents(&mut self) -> Result<Vec<types::Agent>, types::Error> {
        observe(self, |backend| {
            backend.list().into_iter().map(agent).collect()
        })
    }

    fn escalations(&mut self) -> Result<Vec<types::Escalation>, types::Error> {
        observe(self, |backend| {
            backend
                .list()
                .into_iter()
                .flat_map(|row| {
                    let title = row.title.clone();
                    let id = row.id.clone();
                    row.prompts
                        .into_iter()
                        .map(move |prompt| types::Escalation {
                            agent_id: id.clone(),
                            agent_title: title.clone(),
                            prompt: agent(soil_agent_host::Agent {
                                id: id.clone(),
                                harness: String::new(),
                                title: title.clone(),
                                workspace: None,
                                model: None,
                                device: None,
                                phase: soil_agent_host::Phase::Idle,
                                goal: None,
                                owner: None,
                                parent: None,
                                activity: Vec::new(),
                                prompts: vec![prompt],
                                usage: Default::default(),
                                revision: 0,
                                started_at_ms: 0,
                                updated_at_ms: 0,
                            })
                            .prompts
                            .remove(0),
                        })
                })
                .collect()
        })
    }

    fn devices(&mut self) -> Vec<types::Device> {
        observe(self, |backend| {
            backend.devices().into_iter().map(device).collect()
        })
        .unwrap_or_default()
    }

    fn models(&mut self) -> Vec<String> {
        observe(self, |backend| backend.models()).unwrap_or_default()
    }

    fn get(&mut self, id: String) -> Result<types::Agent, types::Error> {
        observe(self, |backend| {
            backend.get(&id).map(agent).ok_or(types::Error::NotFound)
        })?
    }

    fn intent(&mut self) -> types::Binding {
        observe(self, |backend| binding(backend.binding())).unwrap_or(types::Binding {
            agent: None,
            view: None,
        })
    }

    fn current_scope(&mut self) -> types::Scope {
        observe(self, |backend| scope(backend.scope())).unwrap_or(types::Scope {
            kind: types::ScopeKind::Device,
            id: None,
            label: None,
            owner: None,
        })
    }

    fn transcript(
        &mut self,
        id: String,
        before: Option<u64>,
        limit: u32,
    ) -> Result<observe::Page, types::Error> {
        observe(self, |backend| {
            backend
                .transcript(&id, before, limit)
                .map(page)
                .map_err(error)
        })?
    }
}

impl control::Host for WasiHost {
    fn respond(
        &mut self,
        id: String,
        prompt_id: String,
        answer: types::Response,
    ) -> Result<(), types::Error> {
        control(self, |backend| {
            backend
                .answer(
                    &id,
                    &prompt_id,
                    Answer {
                        choice: answer.choice,
                        text: answer.text,
                    },
                )
                .map_err(error)
        })?
    }
    fn send(&mut self, id: String, text: String) -> Result<(), types::Error> {
        control(self, |backend| backend.send(&id, &text).map_err(error))?
    }
    fn interrupt(&mut self, id: String) -> Result<(), types::Error> {
        control(self, |backend| backend.interrupt(&id).map_err(error))?
    }
}

impl metrics::Host for WasiHost {
    fn stats(
        &mut self,
        _since_ms: Option<u64>,
        _until_ms: Option<u64>,
    ) -> Result<metrics::Report, types::Error> {
        if !self.agents_metrics_granted() {
            return Err(types::Error::Denied);
        }
        observe(self, |backend| {
            let agents = backend.list();
            let mut by_harness = std::collections::BTreeMap::new();
            let mut report = metrics::Report {
                since_ms: 0,
                until_ms: 0,
                agents: agents.len() as u32,
                active: 0,
                needs_you: 0,
                input_tokens: 0,
                output_tokens: 0,
                turns: 0,
                tool_calls: 0,
                tool_errors: 0,
                tokens_per_second_milli: 0,
                measured_agents: 0,
                by_harness: Vec::new(),
            };
            for row in &agents {
                if row.phase != soil_agent_host::Phase::Idle
                    && row.phase != soil_agent_host::Phase::Finished
                {
                    report.active += 1;
                }
                if row.phase == soil_agent_host::Phase::NeedsYou {
                    report.needs_you += 1;
                }
                report.input_tokens += row.usage.input_tokens;
                report.output_tokens += row.usage.output_tokens;
                report.turns += row.usage.turns;
                report.tool_calls += row.usage.tool_calls;
                report.tool_errors += row.usage.tool_errors;
                let measured = row.usage.model_time_ms > 0;
                if measured {
                    report.measured_agents += 1;
                }
                let entry =
                    by_harness
                        .entry(row.harness.clone())
                        .or_insert(metrics::HarnessMetrics {
                            harness: row.harness.clone(),
                            agents: 0,
                            input_tokens: 0,
                            output_tokens: 0,
                            tool_calls: 0,
                            tool_errors: 0,
                            tokens_per_second_milli: 0,
                            measured_agents: 0,
                        });
                entry.agents += 1;
                entry.input_tokens += row.usage.input_tokens;
                entry.output_tokens += row.usage.output_tokens;
                entry.tool_calls += row.usage.tool_calls;
                entry.tool_errors += row.usage.tool_errors;
                if measured {
                    entry.measured_agents += 1;
                }
            }
            let model_ms: u64 = agents.iter().map(|row| row.usage.model_time_ms).sum();
            if let Some(rate) = report
                .output_tokens
                .saturating_mul(1000)
                .checked_div(model_ms)
            {
                report.tokens_per_second_milli = rate;
            }
            for entry in by_harness.values_mut() {
                let harness_ms: u64 = agents
                    .iter()
                    .filter(|row| row.harness == entry.harness)
                    .map(|row| row.usage.model_time_ms)
                    .sum();
                if let Some(rate) = entry
                    .output_tokens
                    .saturating_mul(1000)
                    .checked_div(harness_ms)
                {
                    entry.tokens_per_second_milli = rate;
                }
            }
            report.by_harness = by_harness.into_values().collect();
            report
        })
    }
}

impl dispatch::Host for WasiHost {
    fn dispatch(&mut self, _task: dispatch::Task) -> Result<dispatch::Started, types::Error> {
        if !self.agents_dispatch_granted() {
            return Err(types::Error::Denied);
        }
        // A read-only host does not own session incarnation. The interface is
        // linked so a guest that imports it fails at the call, not at load.
        Err(types::Error::Unsupported)
    }
}

pub fn add_observe_to_linker<T>(linker: &mut Linker<T>) -> anyhow::Result<()>
where
    T: observe::Host + 'static,
{
    observe::add_to_linker::<T, HasSelf<T>>(linker, |state| state)?;
    Ok(())
}
pub fn add_control_to_linker<T>(linker: &mut Linker<T>) -> anyhow::Result<()>
where
    T: control::Host + 'static,
{
    control::add_to_linker::<T, HasSelf<T>>(linker, |state| state)?;
    Ok(())
}
pub fn add_metrics_to_linker<T>(linker: &mut Linker<T>) -> anyhow::Result<()>
where
    T: metrics::Host + 'static,
{
    metrics::add_to_linker::<T, HasSelf<T>>(linker, |state| state)?;
    Ok(())
}
pub fn add_dispatch_to_linker<T>(linker: &mut Linker<T>) -> anyhow::Result<()>
where
    T: dispatch::Host + 'static,
{
    dispatch::add_to_linker::<T, HasSelf<T>>(linker, |state| state)?;
    Ok(())
}
