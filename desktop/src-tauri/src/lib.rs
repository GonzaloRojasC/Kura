mod launcher;

/// Opens the Kura window after making sure kura-server is running.
pub fn run() {
    let log_file = launcher::data_dir().join("kura-server.log");
    let launch = launcher::launch_for(&launcher::worker_dir());
    if let Err(error) = launcher::ensure_server(launcher::server_addr(), &launch, &log_file) {
        // The window still opens and shows that the PC API is unreachable.
        eprintln!("Could not start kura-server: {error}");
    }

    tauri::Builder::default()
        .run(tauri::generate_context!())
        .expect("error while running the Kura window");
}
