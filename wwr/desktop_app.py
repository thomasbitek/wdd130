import os
import shutil
import socket
import subprocess
import threading
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from waitress.server import create_server

from app import create_app


APP_NAME = "BITMOI MED"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080


def application_data_directory():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / APP_NAME / "Data"
    return Path.home() / ".bitmoi-med"


def available_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((DEFAULT_HOST, 0))
        return listener.getsockname()[1]


def browser_app_executable():
    candidates = (
        shutil.which("msedge"),
        shutil.which("chrome"),
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    )
    for candidate in candidates:
        if candidate:
            executable = Path(candidate)
            if executable.is_file():
                return executable
    return None


def open_application(url):
    executable = browser_app_executable()
    if executable:
        subprocess.Popen([str(executable), f"--app={url}"])
        return
    webbrowser.open(url)


class DesktopApplication:
    def __init__(self, root):
        self.root = root
        self.server = None
        self.server_thread = None
        self.url = None
        self.browser_opened = False

        root.title(APP_NAME)
        root.geometry("430x230")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.stop)

        frame = tk.Frame(root, padx=24, pady=24)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=APP_NAME, font=("Segoe UI", 18, "bold")).pack(pady=(0, 8))
        self.status = tk.Label(
            frame,
            text="Starting the local pharmacy server...",
            wraplength=360,
            justify="center",
        )
        self.status.pack(pady=(0, 18))

        button_frame = tk.Frame(frame)
        button_frame.pack()
        self.open_button = tk.Button(
            button_frame,
            text="Open BITMOI MED",
            command=self.open_browser,
            state="disabled",
            width=18,
        )
        self.open_button.pack(side="left", padx=(0, 8))
        tk.Button(button_frame, text="Exit", command=self.stop, width=10).pack(side="left")

        root.after(100, self.start_server)

    def start_server(self):
        try:
            port = available_port()
            self.url = f"http://{DEFAULT_HOST}:{port}"
            data_directory = application_data_directory()
            data_directory.mkdir(parents=True, exist_ok=True)
            os.environ["BITMOI_INSTANCE_PATH"] = str(data_directory)
            os.environ["BITMOI_COOKIE_SECURE"] = "0"
            application = create_app()
        except (OSError, RuntimeError) as error:
            self.show_error(f"Could not start BITMOI MED: {error}")
            return

        self.server_thread = threading.Thread(
            target=self.run_server,
            args=(application, port),
            daemon=True,
        )
        self.server_thread.start()
        self.root.after(200, self.wait_for_server)

    def run_server(self, application, port):
        try:
            self.server = create_server(
                application,
                host=DEFAULT_HOST,
                port=port,
                threads=8,
            )
            self.server.run()
        except OSError as error:
            self.root.after(0, lambda: self.show_error(f"Could not start the server: {error}"))

    def wait_for_server(self):
        if not self.server_thread or not self.server_thread.is_alive():
            return
        try:
            with urllib.request.urlopen(self.url, timeout=0.4):
                pass
        except urllib.error.URLError:
            self.root.after(200, self.wait_for_server)
            return

        self.status.config(text=f"BITMOI MED is running at {self.url}")
        self.open_button.config(state="normal")
        if not self.browser_opened:
            self.browser_opened = True
            self.open_browser()

    def open_browser(self):
        if self.url:
            open_application(self.url)

    def show_error(self, message):
        self.status.config(text=message)
        self.open_button.config(state="disabled")

    def stop(self):
        if self.server:
            self.server.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    DesktopApplication(root)
    root.mainloop()


if __name__ == "__main__":
    main()
