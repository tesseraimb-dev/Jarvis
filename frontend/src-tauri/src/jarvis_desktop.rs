//! JARVIS desktop integration: background voice service, rest mode and
//! desktop preferences.
//!
//! * The voice service (`jarvis voice run`) is started once the backend is
//!   ready and restarted with back-off if it crashes. As a child of the app,
//!   macOS attributes its microphone use to OpenJarvis (whose Info.plist
//!   carries the usage description), so the user is asked once.
//! * Closing the window can hide it to the tray instead of quitting, so
//!   JARVIS keeps listening (configurable).
//! * Rest mode toggles the main window's full screen; idle time comes from
//!   the HID system (no power assertion is ever taken, so display sleep and
//!   screen lock behave exactly as configured in macOS).

use serde::{Deserialize, Serialize};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;
use tauri::{AppHandle, Manager};
use tokio::sync::Mutex;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(default)]
pub struct DesktopPrefs {
    /// Closing the window hides it to the tray instead of quitting.
    pub keep_running_on_close: bool,
    /// Run the wake-word voice service while the app is open.
    pub voice_service: bool,
}

impl Default for DesktopPrefs {
    fn default() -> Self {
        Self { keep_running_on_close: true, voice_service: true }
    }
}

fn prefs_path() -> PathBuf {
    PathBuf::from(super::home_dir()).join(".openjarvis").join("jarvis_desktop.json")
}

pub fn load_prefs() -> DesktopPrefs {
    std::fs::read_to_string(prefs_path())
        .ok()
        .and_then(|raw| serde_json::from_str(&raw).ok())
        .unwrap_or_default()
}

fn save_prefs(prefs: &DesktopPrefs) -> Result<(), String> {
    let path = prefs_path();
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let tmp = path.with_extension("json.tmp");
    let body = serde_json::to_string_pretty(prefs).map_err(|e| e.to_string())?;
    std::fs::write(&tmp, body).map_err(|e| e.to_string())?;
    std::fs::rename(&tmp, &path).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------------------
// Voice service supervisor
// ---------------------------------------------------------------------------

#[derive(Default)]
pub struct VoiceSupervisor {
    task: Option<tauri::async_runtime::JoinHandle<()>>,
    pid: Arc<Mutex<Option<u32>>>,
}

pub type SharedVoice = Arc<Mutex<VoiceSupervisor>>;

/// Command line for the voice service from a project checkout. The venv's
/// own `jarvis` entry point is preferred over `uv run`, so the process we
/// signal is the Python service itself and never an orphaned grandchild.
pub fn voice_command(root: &std::path::Path, uv_bin: &str) -> (String, Vec<String>) {
    let venv_jarvis = root.join(".venv").join("bin").join("jarvis");
    if venv_jarvis.is_file() {
        (venv_jarvis.display().to_string(), vec!["voice".into(), "run".into()])
    } else {
        (uv_bin.to_string(), vec!["run".into(), "jarvis".into(), "voice".into(), "run".into()])
    }
}

/// Delay before restart attempt `attempt` (1-based): 2, 4, 8 … capped at 60 s.
pub fn restart_delay(attempt: u32) -> Duration {
    let secs = 2u64.saturating_pow(attempt.min(6)).min(60);
    Duration::from_secs(secs.max(2))
}

async fn supervise(pid_slot: Arc<Mutex<Option<u32>>>) {
    let mut attempt: u32 = 0;
    loop {
        let Some(root) = super::find_project_root() else {
            eprintln!("JARVIS voz: projeto não encontrado; serviço de voz não iniciado.");
            return;
        };
        let uv_bin = super::resolve_bin("uv");
        let (program, args) = voice_command(&root, &uv_bin);
        let log_path = PathBuf::from(super::home_dir()).join(".openjarvis").join("jarvis-voice.log");
        let log = std::fs::OpenOptions::new().create(true).append(true).open(&log_path).ok();

        let mut cmd = tokio::process::Command::new(&program);
        cmd.args(&args).current_dir(&root).env("PYTHONUNBUFFERED", "1").stdin(std::process::Stdio::null());
        match log.as_ref().and_then(|f| f.try_clone().ok().zip(f.try_clone().ok())) {
            Some((out, err)) => {
                cmd.stdout(out).stderr(err);
            }
            None => {
                cmd.stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null());
            }
        }
        super::prepare_subprocess_for_appimage(&mut cmd);
        let started = std::time::Instant::now();
        let status = match super::spawn_owned_child(&mut cmd) {
            Ok(mut child) => {
                *pid_slot.lock().await = child.id();
                let status = child.wait().await;
                *pid_slot.lock().await = None;
                status.ok()
            }
            Err(e) => {
                eprintln!("JARVIS voz: não foi possível iniciar ({program}): {e}");
                None
            }
        };
        // Exit code 0: stopped on purpose or another instance already runs.
        if status.map(|s| s.success()).unwrap_or(false) {
            return;
        }
        if started.elapsed() > Duration::from_secs(120) {
            attempt = 0;
        }
        attempt += 1;
        tokio::time::sleep(restart_delay(attempt)).await;
    }
}

/// Start the supervisor if the user wants the voice service and it is not running.
pub async fn ensure_voice_service(voice: &SharedVoice) {
    if !load_prefs().voice_service {
        return;
    }
    let mut sup = voice.lock().await;
    if sup.task.as_ref().map(|t| !t.inner().is_finished()).unwrap_or(false) {
        return;
    }
    let pid = sup.pid.clone();
    sup.task = Some(tauri::async_runtime::spawn(supervise(pid)));
}

/// Stop the voice service gracefully (SIGTERM), then cancel its supervisor.
pub async fn stop_voice_service(voice: &SharedVoice) {
    let mut sup = voice.lock().await;
    let pid = *sup.pid.lock().await;
    if let Some(pid) = pid {
        #[cfg(unix)]
        {
            let _ = std::process::Command::new("kill").args(["-TERM", &pid.to_string()]).status();
            for _ in 0..20 {
                if sup.pid.lock().await.is_none() {
                    break;
                }
                tokio::time::sleep(Duration::from_millis(100)).await;
            }
        }
    }
    if let Some(task) = sup.task.take() {
        task.abort();
        let _ = task.await;
    }
}

// ---------------------------------------------------------------------------
// Idle time
// ---------------------------------------------------------------------------

#[cfg(target_os = "macos")]
#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    fn CGEventSourceSecondsSinceLastEventType(source_state: i32, event_type: u32) -> f64;
}

/// Seconds since the last keyboard, mouse or trackpad event, system-wide.
pub fn idle_seconds() -> Option<f64> {
    #[cfg(target_os = "macos")]
    {
        // kCGEventSourceStateHIDSystemState = 1, kCGAnyInputEventType = ~0
        let secs = unsafe { CGEventSourceSecondsSinceLastEventType(1, u32::MAX) };
        if secs.is_finite() && secs >= 0.0 {
            return Some(secs);
        }
        None
    }
    #[cfg(not(target_os = "macos"))]
    {
        None
    }
}

// ---------------------------------------------------------------------------
// Microphone permission
// ---------------------------------------------------------------------------

/// macOS gives the microphone to the voice service through this app. A
/// background child process cannot show the permission prompt, so it only
/// receives silence until the app itself asks. The app asks at startup when
/// macOS has not decided yet, and restarts the voice service once allowed.
#[cfg(target_os = "macos")]
pub mod microphone {
    use objc::runtime::Object;
    use objc::{class, msg_send, sel, sel_impl};

    #[link(name = "AVFoundation", kind = "framework")]
    extern "C" {
        static AVMediaTypeAudio: *const Object;
    }

    /// 0 not determined, 1 restricted, 2 denied, 3 authorized.
    pub fn status() -> isize {
        unsafe { msg_send![class!(AVCaptureDevice), authorizationStatusForMediaType: AVMediaTypeAudio] }
    }

    /// Show the system prompt; `done` runs with the answer.
    pub fn request(done: impl Fn(bool) + 'static) {
        let block = block2::RcBlock::new(move |granted: objc2::runtime::Bool| done(granted.as_bool()));
        let ptr = &*block as *const block2::Block<dyn Fn(objc2::runtime::Bool)> as *const std::ffi::c_void;
        unsafe {
            let _: () = msg_send![
                class!(AVCaptureDevice),
                requestAccessForMediaType: AVMediaTypeAudio
                completionHandler: ptr
            ];
        }
    }
}

/// Ask for the microphone if macOS has not decided yet, then restart the
/// voice service so it opens the microphone with the new permission.
pub fn request_microphone_for_voice(voice: SharedVoice) {
    #[cfg(target_os = "macos")]
    {
        if microphone::status() != 0 {
            return;
        }
        microphone::request(move |granted| {
            if !granted {
                return;
            }
            let voice = voice.clone();
            tauri::async_runtime::spawn(async move {
                stop_voice_service(&voice).await;
                ensure_voice_service(&voice).await;
            });
        });
    }
    #[cfg(not(target_os = "macos"))]
    {
        let _ = voice;
    }
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn system_idle_seconds() -> Result<f64, String> {
    idle_seconds().ok_or_else(|| "Tempo ocioso indisponível neste sistema".to_string())
}

#[tauri::command]
pub fn set_rest_mode(app: AppHandle, enabled: bool) -> Result<(), String> {
    let window = app.get_webview_window("main").ok_or("Janela principal não encontrada")?;
    if enabled {
        window.show().map_err(|e| e.to_string())?;
        window.set_fullscreen(true).map_err(|e| e.to_string())?;
        let _ = window.set_focus();
    } else {
        window.set_fullscreen(false).map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[tauri::command]
pub fn get_desktop_prefs() -> DesktopPrefs {
    load_prefs()
}

#[tauri::command]
pub async fn set_desktop_prefs(
    voice: tauri::State<'_, SharedVoice>,
    prefs: DesktopPrefs,
) -> Result<DesktopPrefs, String> {
    let before = load_prefs();
    save_prefs(&prefs)?;
    let shared: SharedVoice = voice.inner().clone();
    if prefs.voice_service && !before.voice_service {
        ensure_voice_service(&shared).await;
    } else if !prefs.voice_service && before.voice_service {
        stop_voice_service(&shared).await;
    }
    Ok(prefs)
}

#[tauri::command]
pub async fn voice_service_running(voice: tauri::State<'_, SharedVoice>) -> Result<bool, String> {
    let sup = voice.lock().await;
    let running = sup.pid.lock().await.is_some();
    Ok(running)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prefs_default_keeps_running_and_voice_on() {
        let p: DesktopPrefs = serde_json::from_str("{}").unwrap();
        assert_eq!(p, DesktopPrefs { keep_running_on_close: true, voice_service: true });
        let p: DesktopPrefs = serde_json::from_str(r#"{"voice_service": false}"#).unwrap();
        assert!(p.keep_running_on_close);
        assert!(!p.voice_service);
    }

    #[test]
    fn restart_delay_backs_off_and_caps() {
        assert_eq!(restart_delay(1), Duration::from_secs(2));
        assert_eq!(restart_delay(2), Duration::from_secs(4));
        assert_eq!(restart_delay(5), Duration::from_secs(32));
        assert_eq!(restart_delay(30), Duration::from_secs(60));
    }

    #[test]
    fn voice_command_prefers_the_venv_entry_point() {
        let dir = std::env::temp_dir().join(format!("jarvis-voice-test-{}", std::process::id()));
        let bin = dir.join(".venv").join("bin");
        std::fs::create_dir_all(&bin).unwrap();
        let (program, args) = voice_command(&dir, "/usr/bin/uv");
        assert_eq!(program, "/usr/bin/uv");
        assert_eq!(args, vec!["run", "jarvis", "voice", "run"]);
        std::fs::write(bin.join("jarvis"), "#!/bin/sh\n").unwrap();
        let (program, args) = voice_command(&dir, "/usr/bin/uv");
        assert!(program.ends_with(".venv/bin/jarvis"));
        assert_eq!(args, vec!["voice", "run"]);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
