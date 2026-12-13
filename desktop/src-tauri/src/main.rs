// Hide the console window that would open next to the app in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    kura_desktop_lib::run()
}
