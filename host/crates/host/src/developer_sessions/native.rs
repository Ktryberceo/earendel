//! [`Resources`] on the Rust ports of `developer_preview` and `developer_api`
//! ([`FrontendPreview`], [`OwnedApi`]): the production implementation.
//!
//! One table per controller holds the objects behind each [`ResourceId`] (`{"native": n}`);
//! the workspace of one start is shared by its API and preview, as Python passes the same
//! `Workspace` object to both.

use super::{Res, ResourceId, Resources, SessError};
use crate::developer_api::{ApiError, Limits, OwnedApi};
use crate::developer_preview::{FrontendPreview, PreviewError, SharedWorkspace};
use earendel_sandbox::leases::LoopbackLease;
use earendel_sandbox::{HostConfig, Workspace};
use serde_json::{json, Map, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

enum Native {
    Workspace(SharedWorkspace),
    Api(Arc<OwnedApi>),
    Lease(LoopbackLease),
    Preview(Arc<FrontendPreview>),
}

pub struct NativeResources {
    host: HostConfig,
    runner: PathBuf,
    table: Mutex<HashMap<u64, Native>>,
    next: AtomicU64,
}

fn preview_error(error: PreviewError) -> SessError {
    match error {
        PreviewError::Preview(code) => SessError::new("PreviewError", code),
        PreviewError::Workspace(error) => error.into(),
    }
}

fn api_error(error: ApiError) -> SessError {
    match error {
        ApiError::Api(code) => SessError::new("OwnedAPIError", code),
        ApiError::Workspace(error) => error.into(),
    }
}

impl NativeResources {
    pub fn new(host: HostConfig, runner: PathBuf) -> NativeResources {
        NativeResources { host, runner, table: Mutex::default(), next: AtomicU64::new(1) }
    }

    fn put(&self, object: Native) -> ResourceId {
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        self.table.lock().unwrap_or_else(|e| e.into_inner()).insert(id, object);
        json!({"native": id})
    }

    fn with<T>(&self, id: &ResourceId, f: impl FnOnce(&Native) -> Res<T>) -> Res<T> {
        let key = id["native"].as_u64().ok_or_else(|| SessError::new("ValueError", "invalid_resource"))?;
        let table = self.table.lock().unwrap_or_else(|e| e.into_inner());
        let object = table.get(&key).ok_or_else(|| SessError::new("ValueError", "invalid_resource"))?;
        f(object)
    }

    fn workspace(&self, id: &ResourceId) -> Res<SharedWorkspace> {
        self.with(id, |o| match o {
            Native::Workspace(w) => Ok(w.clone()),
            _ => Err(SessError::new("ValueError", "invalid_resource")),
        })
    }

    /// `preview.busy` / `api.busy`
    pub fn busy(&self, id: &ResourceId) -> Res<bool> {
        self.with(id, |o| match o {
            Native::Preview(p) => Ok(p.busy()),
            Native::Api(a) => Ok(a.busy()),
            _ => Ok(false),
        })
    }
}

impl Resources for NativeResources {
    fn open(&self, root: &Path) -> Res<ResourceId> {
        let mut workspace = Workspace::new(root, &self.host)?;
        workspace.set_data_store_factory(earendel_data::WorkspaceStore::factory(self.runner.clone()));
        Ok(self.put(Native::Workspace(Arc::new(Mutex::new(workspace)))))
    }
    fn new_api(&self, workspace: &ResourceId) -> Res<ResourceId> {
        let workspace = self.workspace(workspace)?;
        Ok(self.put(Native::Api(Arc::new(OwnedApi::new(workspace)))))
    }
    fn start_api(&self, api: &ResourceId) -> Res<ResourceId> {
        let api = self.with(api, |o| match o {
            Native::Api(a) => Ok(a.clone()),
            _ => Err(SessError::new("ValueError", "invalid_resource")),
        })?;
        let lease = api.start(Limits::default()).map_err(api_error)?;
        Ok(self.put(Native::Lease(lease)))
    }
    fn new_preview(&self, workspace: &ResourceId, lease: Option<&ResourceId>) -> Res<ResourceId> {
        let workspace = self.workspace(workspace)?;
        let lease = match lease {
            Some(id) => Some(self.with(id, |o| match o {
                Native::Lease(l) => Ok(l.clone()),
                _ => Err(SessError::new("ValueError", "invalid_resource")),
            })?),
            None => None,
        };
        let preview = FrontendPreview::new(workspace, lease).map_err(preview_error)?;
        Ok(self.put(Native::Preview(Arc::new(preview))))
    }
    fn start_preview(&self, preview: &ResourceId) -> Res<Map<String, Value>> {
        let preview = self.with(preview, |o| match o {
            Native::Preview(p) => Ok(p.clone()),
            _ => Err(SessError::new("ValueError", "invalid_resource")),
        })?;
        let receipt = preview.start().map_err(preview_error)?;
        Ok(receipt.to_json().as_object().cloned().unwrap_or_default())
    }
    fn stop(&self, resource: &ResourceId) -> Res<()> {
        enum Stop {
            Preview(Arc<FrontendPreview>),
            Api(Arc<OwnedApi>),
            Nothing,
        }
        let target = self.with(resource, |o| {
            Ok(match o {
                Native::Preview(p) => Stop::Preview(p.clone()),
                Native::Api(a) => Stop::Api(a.clone()),
                _ => Stop::Nothing,
            })
        })?;
        // Stopped outside the table lock: a stop may wait for its serving thread.
        match target {
            Stop::Preview(p) => p.stop().map_err(preview_error),
            Stop::Api(a) => a.stop().map_err(api_error),
            Stop::Nothing => Ok(()),
        }
    }
}
