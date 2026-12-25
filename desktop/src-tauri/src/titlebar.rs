//! Paints the Windows title bar (and its border) in Kura's background color, so
//! the minimize, maximize and close row blends with the app. Windows 11 only;
//! older Windows ignores these attributes and keeps its default bar.

/// `#0a0a0a`, the app background, as a Windows COLORREF (0x00BBGGRR).
const BACKGROUND: u32 = 0x000A_0A0A;
/// `#f2f2f2`, the app text color.
const TEXT: u32 = 0x00F2_F2F2;

#[cfg(windows)]
pub fn paint(window: &tauri::WebviewWindow) {
    use windows_sys::Win32::Graphics::Dwm::{
        DwmSetWindowAttribute, DWMWA_BORDER_COLOR, DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR, DWMWA_USE_IMMERSIVE_DARK_MODE,
    };

    let Ok(hwnd) = window.hwnd() else { return };
    let set = |attribute, value: u32| unsafe {
        // A failed call only leaves the default bar; nothing else depends on it.
        DwmSetWindowAttribute(hwnd.0, attribute as u32, (&value as *const u32).cast(), size_of::<u32>() as u32);
    };
    set(DWMWA_USE_IMMERSIVE_DARK_MODE, 1);
    set(DWMWA_CAPTION_COLOR, BACKGROUND);
    set(DWMWA_BORDER_COLOR, BACKGROUND);
    set(DWMWA_TEXT_COLOR, TEXT);
}

#[cfg(not(windows))]
pub fn paint(_window: &tauri::WebviewWindow) {}
