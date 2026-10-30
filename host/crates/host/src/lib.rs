//! Earendel's host process (seam S4), ported from the Python task module and its neighbours.

pub mod app_watch;
pub mod at_references;
pub mod bridge;
pub mod capabilities;
pub mod chat_server;
pub mod chat_agent;
pub mod chat_commands;
pub mod chat_context;
pub mod developer_api;
pub mod developer_preview;
pub mod developer_projects;
pub mod developer_runtime;
pub mod developer_sessions;
pub mod developer_settings;
pub mod heavy_model;
pub mod literal_input;
pub mod log_rotation;
pub mod mcp;
pub mod model_roles;
pub mod personal_memory;
pub mod rea_adapter;
pub mod resident_model;
pub mod routines;
pub mod runtime_diagnostics;
pub mod task_loop;
pub mod web_search;
