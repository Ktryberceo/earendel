//! The engine choice of `developer_job_class` and the job it builds, with the Rust job classes
//! of `earendel-job`.
//!
//! Python returns a class: `DeveloperJob` (the plan engine) or
//! `with_review_v2(ToolLoopJob, model=review_model())` with `brief_first = acceptance_first =
//! True`. Here the choice is [`JobChoice`]; [`JobChoice::class`] gives the Rust job's kind and
//! class attributes (the same values the Python class has), and [`JobChoice::construct`] builds
//! the job as `job_class(workspace, contract, model, prepared_support=...)` constructs it. The
//! part of the constructor that talks to the workspace is `Job::init` (it needs the job's host).

use earendel_job::developer_job::{ClassAttrs, Job, Kind};
use earendel_job::developer_jobs::JobsConfig;
use earendel_job::job_runner::JobClass;
use serde_json::{json, Value};

#[derive(Debug, Clone, PartialEq)]
pub enum JobChoice {
    /// `DeveloperJob`: the previous engine (setting "plan"), migrations, read-only verification.
    Plan,
    /// The tool loop with reviewer v2, reviewed by `review_model` (Heavy when installed) or by the
    /// job's own model (`None`).
    ToolLoop { review_model: Value },
}

impl JobChoice {
    /// The Rust job class: kind and class attributes as the Python class has them.
    pub fn class(&self) -> JobClass {
        match self {
            JobChoice::Plan => JobClass { kind: Kind::default(), attrs: ClassAttrs::default(), name: "DeveloperJob" },
            JobChoice::ToolLoop { review_model } => {
                let attrs = ClassAttrs {
                    // spec first (M1.8); run the program before the review (2026-10-19)
                    brief_first: true,
                    // No acceptance examples, contract or checker: the host no longer judges the
                    // work (founder decision 2026-11-25); it delivers facts and the person decides.
                    acceptance_first: false,
                    contract_first: false,
                    review_v2_model: review_model.clone(),
                    review_v2_thinking: json!(true),
                    ..ClassAttrs::default()
                };
                JobClass { kind: Kind { tool_loop: true, review_v2: true }, attrs, name: "ToolLoopJobReviewV2" }
            }
        }
    }

    /// The bridge's description of the choice (the Python glue builds the same class from it).
    pub fn to_value(&self) -> Value {
        match self {
            JobChoice::Plan => json!({"engine": "plan"}),
            JobChoice::ToolLoop { review_model } => json!({"engine": "tools", "review_model": review_model}),
        }
    }

    /// `job_class(workspace, contract, model, prepared_support=...)`: the in-memory part of the
    /// constructor (`Job::init` with the job's host does the rest, migration binding included).
    pub fn construct(&self, cfg: JobsConfig, contract: Value, model: Value, prepared_support: Value) -> Job {
        let class = self.class();
        Job::new(class.kind, class.attrs, cfg, contract, model, prepared_support)
    }
}
