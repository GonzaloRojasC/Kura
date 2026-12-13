//! Starts kura-server (the worker and the local API) when the app opens.
//!
//! The server runs as its own hidden process, so closing the window leaves the
//! worker processing the queue. Opening the app again finds it already running
//! and starts nothing.

use std::fs::{self, OpenOptions};
use std::io;
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

/// Where kura-server listens on this PC (`KURA_PORT`, default 8765).
pub fn server_addr() -> SocketAddr {
    let port = std::env::var("KURA_PORT")
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(8765);
    SocketAddr::from(([127, 0, 0, 1], port))
}

/// True when something accepts connections on `addr`.
pub fn is_running(addr: SocketAddr, timeout: Duration) -> bool {
    TcpStream::connect_timeout(&addr, timeout).is_ok()
}

/// The command that runs kura-server from the worker project.
#[derive(Debug, PartialEq, Eq)]
pub struct Launch {
    pub program: String,
    pub args: Vec<String>,
    pub dir: PathBuf,
}

/// `uv run kura-server` in `worker_dir`, loading `worker_dir/.env` when it exists.
pub fn launch_for(worker_dir: &Path) -> Launch {
    let mut args = vec!["run".to_string()];
    if worker_dir.join(".env").is_file() {
        args.push("--env-file".to_string());
        args.push(".env".to_string());
    }
    args.push("kura-server".to_string());
    Launch {
        program: "uv".to_string(),
        args,
        dir: worker_dir.to_path_buf(),
    }
}

/// `KURA_WORKER_DIR`, or the `worker/` folder of the repository this app was built from.
pub fn worker_dir() -> PathBuf {
    match std::env::var_os("KURA_WORKER_DIR") {
        Some(dir) => PathBuf::from(dir),
        None => Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("worker"),
    }
}

/// `KURA_DATA_DIR`, or the same default kura-server uses.
pub fn data_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("KURA_DATA_DIR") {
        return PathBuf::from(dir);
    }
    match std::env::var_os("LOCALAPPDATA") {
        Some(base) => PathBuf::from(base).join("Kura"),
        None => dirs_home().join(".local").join("share").join("kura"),
    }
}

fn dirs_home() -> PathBuf {
    std::env::var_os("HOME")
        .or_else(|| std::env::var_os("USERPROFILE"))
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

/// Starts kura-server unless it already answers on `addr`. Returns whether it started one.
pub fn ensure_server(addr: SocketAddr, launch: &Launch, log_file: &Path) -> io::Result<bool> {
    if is_running(addr, Duration::from_millis(500)) {
        return Ok(false);
    }
    if let Some(parent) = log_file.parent() {
        fs::create_dir_all(parent)?;
    }
    let log = OpenOptions::new().create(true).append(true).open(log_file)?;
    let mut command = Command::new(&launch.program);
    command
        .args(&launch.args)
        .current_dir(&launch.dir)
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(log.try_clone()?)
        .stderr(log);
    hide_and_detach(&mut command);
    command.spawn()?;
    Ok(true)
}

#[cfg(windows)]
fn hide_and_detach(command: &mut Command) {
    use std::os::windows::process::CommandExt;
    // No console window, and its own process group so it outlives the app.
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
    command.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
}

#[cfg(not(windows))]
fn hide_and_detach(command: &mut Command) {
    use std::os::unix::process::CommandExt;
    // Its own session, so closing the app does not take the server down.
    command.process_group(0);
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn launch_loads_the_env_file_when_the_worker_has_one() {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join(".env"), "").unwrap();
        let launch = launch_for(dir.path());
        assert_eq!(launch.program, "uv");
        assert_eq!(launch.args, ["run", "--env-file", ".env", "kura-server"]);
        assert_eq!(launch.dir, dir.path());
    }

    #[test]
    fn launch_skips_the_env_file_when_there_is_none() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(launch_for(dir.path()).args, ["run", "kura-server"]);
    }

    #[test]
    fn a_listening_port_counts_as_running() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        assert!(is_running(addr, Duration::from_millis(500)));
    }

    #[test]
    fn a_closed_port_does_not_count_as_running() {
        let addr = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap();
        assert!(!is_running(addr, Duration::from_millis(200)));
    }

    #[test]
    fn nothing_starts_when_the_server_already_runs() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let dir = tempfile::tempdir().unwrap();
        let launch = Launch {
            program: "program-that-does-not-exist".to_string(),
            args: vec![],
            dir: dir.path().to_path_buf(),
        };
        let log = dir.path().join("logs").join("kura-server.log");
        let started = ensure_server(listener.local_addr().unwrap(), &launch, &log).unwrap();
        assert!(!started);
        assert!(!log.exists());
    }

    #[test]
    fn a_stopped_server_is_started_with_its_output_in_the_log() {
        let addr = TcpListener::bind("127.0.0.1:0").unwrap().local_addr().unwrap();
        let dir = tempfile::tempdir().unwrap();
        let launch = if cfg!(windows) {
            Launch {
                program: "cmd".to_string(),
                args: vec!["/C".to_string(), "echo started".to_string()],
                dir: dir.path().to_path_buf(),
            }
        } else {
            Launch {
                program: "sh".to_string(),
                args: vec!["-c".to_string(), "echo started".to_string()],
                dir: dir.path().to_path_buf(),
            }
        };
        let log = dir.path().join("logs").join("kura-server.log");
        assert!(ensure_server(addr, &launch, &log).unwrap());
        let mut content = String::new();
        for _ in 0..50 {
            content = fs::read_to_string(&log).unwrap_or_default();
            if content.contains("started") {
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        assert!(content.contains("started"), "log was: {content:?}");
    }
}
