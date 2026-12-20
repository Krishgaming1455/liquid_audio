import os
import sys
import time
import argparse
import threading
import webbrowser
import requests
from typing import Optional
from pathlib import Path

# Set environment variables for Wayland/WebKitGTK stability
os.environ["WEBKIT_DISABLE_COMPOSITING_MODE"] = "1"
if not os.environ.get("GDK_BACKEND"):
    os.environ["GDK_BACKEND"] = "wayland,x11"

# Add project root and deps directory to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEPS_PATH = PROJECT_ROOT / "deps"
if str(DEPS_PATH) not in sys.path:
    sys.path.insert(0, str(DEPS_PATH))
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import uvicorn
from liquid_audio.config import config_manager
from liquid_audio.server.app import app, engine, mpris_server

def is_backend_alive(url: str) -> bool:
    try:
        r = requests.get(f"{url}/api/player/state", timeout=0.8)
        return r.status_code == 200
    except Exception:
        return False

def run_server(host: str, port: int):
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.run()

def open_gtk_window(url: str, icon_path: Optional[str] = None) -> bool:
    try:
        import gi
        gi.require_version('Gtk', '3.0')
        gi.require_version('WebKit2', '4.0')
        from gi.repository import Gtk, WebKit2, GLib, Gdk

        if not Gtk.init_check()[0]:
            print("[LiquidAudio] Gtk.init_check failed (no display connected).")
            return False

        win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        win.set_title("Liquid Audio")
        win.set_default_size(1280, 820)
        win.set_position(Gtk.WindowPosition.CENTER)

        if icon_path and os.path.exists(icon_path):
            try:
                win.set_icon_from_file(icon_path)
            except Exception:
                pass

        settings = WebKit2.Settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_write_console_messages_to_stdout(False)
        settings.set_enable_webgl(False)
        settings.set_enable_smooth_scrolling(True)
        if hasattr(WebKit2, "HardwareAccelerationPolicy"):
            settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.ON_DEMAND)

        webview = WebKit2.WebView.new_with_settings(settings)
        webview.load_uri(url)

        # Auto-recover GUI if WebProcess ever terminates or crashes (debounced so both signals don't double-reload)
        last_recover = [0.0]

        def schedule_recover(wv):
            now = time.monotonic()
            if now - last_recover[0] < 1.0:
                return
            last_recover[0] = now
            GLib.timeout_add(150, lambda: (wv.reload(), False)[1])

        def on_web_process_crashed(wv):
            print("[LiquidAudio] WebProcess crashed. Auto-recovering GUI...")
            schedule_recover(wv)
            return True

        def on_web_process_terminated(wv, reason):
            print(f"[LiquidAudio] WebProcess terminated ({reason}). Auto-recovering GUI...")
            schedule_recover(wv)

        is_fs_state = [False]

        def on_window_state_event(w, ev):
            is_fs_state[0] = bool(ev.new_window_state & Gdk.WindowState.FULLSCREEN)
            return False

        def set_window_fullscreen(enabled=None):
            target = (not is_fs_state[0]) if enabled is None else bool(enabled)
            is_fs_state[0] = target
            GLib.idle_add(win.fullscreen if target else win.unfullscreen)
            return target

        app.state.fullscreen_handler = set_window_fullscreen
        app.state.is_fullscreen_fn = lambda: is_fs_state[0]

        # Guard against WebKitGTK+Wayland SIGABRT on HTML5 requestFullscreen when compositing is disabled
        webview.connect("web-process-crashed", on_web_process_crashed)
        webview.connect("web-process-terminated", on_web_process_terminated)
        webview.connect("enter-fullscreen", lambda *_: True)
        webview.connect("leave-fullscreen", lambda *_: True)
        win.connect("window-state-event", on_window_state_event)

        # Set background color to dark #08090d
        rgba = Gdk.RGBA()
        rgba.parse("#08090d")
        webview.set_background_color(rgba)

        win.add(webview)
        win.connect("destroy", Gtk.main_quit)
        win.show_all()

        print("[LiquidAudio] Native Ubuntu GTK3 WebKit2 window active.")
        Gtk.main()
        return True
    except Exception as e:
        print(f"[LiquidAudio] GTK WebKit window error: {e}")
        return False

def open_pywebview_window(url: str, icon_path: Optional[str] = None) -> bool:
    try:
        import webview
        print("[LiquidAudio] Trying pywebview launcher...")
        window = webview.create_window(
            title="Liquid Audio",
            url=url,
            width=1280,
            height=820,
            min_size=(960, 620),
            background_color="#08090d"
        )
        webview.start(gui="gtk")
        return True
    except Exception as e:
        print(f"[LiquidAudio] pywebview error: {e}")
        return False

def main():
    parser = argparse.ArgumentParser(description="Liquid Audio - Lossless Linux Desktop Music Player")
    parser.add_argument("--host", type=str, default=config_manager.get("server", {}).get("host", "127.0.0.1"), help="Host to bind server")
    parser.add_argument("--port", type=int, default=config_manager.get("server", {}).get("port", 54321), help="Port to bind server")
    parser.add_argument("--web", action="store_true", help="Launch in default web browser instead of native window")
    parser.add_argument("--no-browser", action="store_true", help="Run in background daemon mode without opening window or browser")
    parser.add_argument("--action", type=str, choices=["play-pause", "next", "prev"], help="Send quick playback action to running instance")
    args = parser.parse_args()

    url = f"http://{args.host}:{args.port}"

    if args.action:
        action_map = {
            "play-pause": f"{url}/api/player/toggle",
            "next": f"{url}/api/queue/next",
            "prev": f"{url}/api/queue/prev"
        }
        try:
            resp = requests.post(action_map[args.action], timeout=1.5)
            resp.raise_for_status()
            print(f"[LiquidAudio] Sent desktop action: {args.action}")
        except Exception as e:
            print(f"[LiquidAudio] Could not send action to running instance: {e}")
        return
    icon_path = str(PROJECT_ROOT / "liquid_audio" / "server" / "static" / "assets" / "icon.svg")

    print(f"\n=======================================================")
    print(f"  LIQUID AUDIO - Lossless Linux Desktop Player")
    print(f"  Target: Ubuntu (Wayland / X11 Compatible)")
    print(f"  Lossless Audio Priority: Local FLAC > Subsonic > Stream")
    print(f"  Listening on: {url}")
    print(f"=======================================================\n")

    # Check if backend is already running on this port
    already_running = is_backend_alive(url)
    if already_running:
        print(f"[LiquidAudio] Existing instance detected at {url}. Connecting to active session...")
    else:
        # Start FastAPI server in background thread
        server_thread = threading.Thread(target=run_server, args=(args.host, args.port), daemon=True)
        server_thread.start()

        # Wait for server to be responsive
        for _ in range(30):
            if is_backend_alive(url):
                break
            time.sleep(0.1)

    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

    if args.no_browser:
        print("[LiquidAudio] Running in daemon mode. Press Ctrl+C to terminate.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            if not already_running:
                mpris_server.stop()
                engine.close()
        return

    if args.web or not has_display:
        print(f"[LiquidAudio] Opening browser at {url}...")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            if not already_running:
                mpris_server.stop()
                engine.close()
        return

    # Native Window Launch: First try pure native GTK3 WebKit2 window
    print("[LiquidAudio] Launching native Linux window (GTK3 / WebKit2)...")
    launched = open_gtk_window(url, icon_path)

    if not launched:
        # Fallback to pywebview
        launched = open_pywebview_window(url, icon_path)

    if not launched:
        # Fallback to web browser
        print(f"[LiquidAudio] Native window could not be opened. Launching browser at {url}...")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass

    if not already_running:
        mpris_server.stop()
        engine.close()

if __name__ == "__main__":
    main()
