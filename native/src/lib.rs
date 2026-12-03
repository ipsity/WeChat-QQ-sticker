use std::path::Path;
use std::sync::Arc;

use axum::{
    body::{to_bytes, Body},
    http::Request,
    Router,
};
use pyo3::{exceptions::PyRuntimeError, prelude::*, types::PyBytes};
use tokio::runtime::Runtime;
use tower::ServiceExt;
use wechat_core::{Core, Store};

#[pyclass(module = "_qqwx_native")]
struct Backend {
    runtime: Option<Runtime>,
    core: Arc<Core>,
    router: Router,
    token: String,
}

fn error(code: &'static str) -> PyErr {
    PyRuntimeError::new_err(code)
}

#[pymethods]
impl Backend {
    #[new]
    fn new(py: Python<'_>, data_dir: String, account: String) -> PyResult<Self> {
        py.detach(move || {
            let runtime = tokio::runtime::Builder::new_multi_thread()
                .worker_threads(2)
                .enable_all()
                .build()
                .map_err(|_| error("native_runtime_error"))?;
            let (core, router, token) = runtime.block_on(async {
                let store = Arc::new(
                    Store::open(Path::new(&data_dir)).map_err(|_| error("native_store_error"))?,
                );
                let core =
                    Core::new(store.clone(), None).map_err(|_| error("native_store_error"))?;
                if !store
                    .accounts()
                    .map_err(|_| error("native_store_error"))?
                    .iter()
                    .any(|existing| existing.id == account)
                {
                    core.create_account(&account)
                        .map_err(|_| error("native_account_error"))?;
                }
                core.start_workers()
                    .map_err(|_| error("native_runtime_error"))?;
                let token = uuid::Uuid::new_v4().simple().to_string();
                let router = wechat_api::router(core.clone(), &token);
                Ok::<_, PyErr>((core, router, token))
            })?;
            Ok(Self {
                runtime: Some(runtime),
                core,
                router,
                token,
            })
        })
    }

    #[pyo3(signature = (method, path, body, mime, key, limit))]
    #[allow(clippy::too_many_arguments)]
    fn request<'py>(
        &self,
        py: Python<'py>,
        method: String,
        path: String,
        body: Vec<u8>,
        mime: Option<String>,
        key: Option<String>,
        limit: usize,
    ) -> PyResult<(u16, Bound<'py, PyBytes>)> {
        let (status, data) = py.detach(move || {
            let mut request = Request::builder()
                .method(method.as_str())
                .uri(path)
                .header("Authorization", format!("Bearer {}", self.token));
            if let Some(mime) = mime {
                request = request.header("Content-Type", mime);
            }
            if let Some(key) = key {
                request = request.header("Idempotency-Key", key);
            }
            let request = request
                .body(Body::from(body))
                .map_err(|_| error("invalid_native_request"))?;
            self.runtime
                .as_ref()
                .expect("runtime owned by backend")
                .block_on(async {
                    let response = self
                        .router
                        .clone()
                        .oneshot(request)
                        .await
                        .map_err(|_| error("native_request_failed"))?;
                    let status = response.status().as_u16();
                    if !(200..300).contains(&status) {
                        let body = to_bytes(response.into_body(), 4096)
                            .await
                            .unwrap_or_default();
                        return Ok((status, body));
                    }
                    let body = to_bytes(response.into_body(), limit)
                        .await
                        .map_err(|_| error("media_size_limit"))?;
                    Ok::<_, PyErr>((status, body))
                })
        })?;
        Ok((status, PyBytes::new(py, &data)))
    }
}

impl Drop for Backend {
    fn drop(&mut self) {
        if let Some(runtime) = self.runtime.take() {
            runtime.block_on(self.core.shutdown_gracefully());
            runtime.shutdown_timeout(std::time::Duration::from_secs(2));
        }
    }
}

#[pymodule]
fn _qqwx_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Backend>()
}
