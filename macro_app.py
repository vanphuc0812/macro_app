import json
import os
import sys
import time
import threading
import ctypes
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from pynput import keyboard, mouse
import pyautogui

pyautogui.FAILSAFE = False

user32 = ctypes.windll.user32

# =========================
# GLOBALS
# =========================

events = []
recent_macros = []
recent_macro_labels = {}

recording = False
playing = False

cancel_event = threading.Event()

start_time = None

keyboard_listener = None
mouse_listener = None

# Listener riêng CHỈ để detect cancel khi playback
cancel_mouse_listener = None

last_move_time = 0
last_event_count_update = 0

last_macro_x = 0
last_macro_y = 0

MOVE_CANCEL_THRESHOLD = 10

ignore_next_right_click = False

MAX_RECENT_MACROS = 8
RECENT_MACROS_FILE = "recent_macros.json"


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def recent_macros_path():
    return os.path.join(app_dir(), RECENT_MACROS_FILE)


# =========================
# FAST CURSOR MOVE
# =========================

def set_cursor_pos(x, y):
    global last_macro_x, last_macro_y
    last_macro_x = int(x)
    last_macro_y = int(y)
    user32.SetCursorPos(last_macro_x, last_macro_y)


# =========================
# THREAD-SAFE UI UPDATE
# =========================

def set_status(text):
    root.after(0, lambda: status_label.config(text=text))


def set_event_count():
    root.after(0, lambda: event_count_var.set(f"{len(events):,} events"))


def add_event(event):
    global last_event_count_update

    events.append(event)

    now = time.time()
    if now - last_event_count_update >= 0.2:
        last_event_count_update = now
        set_event_count()


# =========================
# CANCEL LISTENER (chạy độc lập khi playing)
# =========================

def cancel_on_click(x, y, button, pressed):
    global ignore_next_right_click

    if not playing:
        return

    # Bỏ qua right click do macro tự phát
    if ignore_next_right_click and button == mouse.Button.right:
        ignore_next_right_click = False
        return

    if pressed and button == mouse.Button.right:
        cancel_event.set()
        set_status("Playback cancelled by right click")


def cancel_on_move(x, y):
    if not playing:
        return

    dx = abs(x - last_macro_x)
    dy = abs(y - last_macro_y)

    if dx > MOVE_CANCEL_THRESHOLD or dy > MOVE_CANCEL_THRESHOLD:
        cancel_event.set()
        set_status("Playback cancelled by mouse movement")


def start_cancel_listener():
    global cancel_mouse_listener
    cancel_mouse_listener = mouse.Listener(
        on_click=cancel_on_click,
        on_move=cancel_on_move
    )
    cancel_mouse_listener.start()


def stop_cancel_listener():
    global cancel_mouse_listener
    if cancel_mouse_listener:
        cancel_mouse_listener.stop()
        cancel_mouse_listener = None


# =========================
# RECORDING
# =========================

def current_time():
    return time.time() - start_time


def on_key_press(key):
    if not recording:
        return
    try:
        k = key.char
    except:
        k = str(key)
    add_event({"type": "keyboard", "action": "press", "key": k, "time": current_time()})


def on_key_release(key):
    if not recording:
        return
    try:
        k = key.char
    except:
        k = str(key)
    add_event({"type": "keyboard", "action": "release", "key": k, "time": current_time()})


def on_click(x, y, button, pressed):
    if not recording:
        return
    add_event({
        "type": "mouse", "action": "click",
        "x": x, "y": y,
        "button": str(button), "pressed": pressed,
        "time": current_time()
    })


def on_move(x, y):
    global last_move_time
    if not recording:
        return
    now = time.time()
    if now - last_move_time < 0.01:
        return
    last_move_time = now
    add_event({"type": "mouse", "action": "move", "x": x, "y": y, "time": current_time()})


def on_scroll(x, y, dx, dy):
    if not recording:
        return

    dx = int(dx)
    dy = int(dy)
    if dx == 0 and dy == 0:
        return

    add_event({
        "type": "mouse", "action": "scroll",
        "x": int(x), "y": int(y),
        "dx": dx, "dy": dy,
        "time": current_time()
    })


def start_recording():
    global recording, events, start_time, keyboard_listener, mouse_listener, last_move_time, last_event_count_update

    events = []
    recording = True
    start_time = time.time()
    last_move_time = 0
    last_event_count_update = 0
    set_event_count()
    set_status("Recording...")

    keyboard_listener = keyboard.Listener(on_press=on_key_press, on_release=on_key_release)
    mouse_listener = mouse.Listener(on_click=on_click, on_move=on_move, on_scroll=on_scroll)
    keyboard_listener.start()
    mouse_listener.start()


def stop_recording():
    global recording
    recording = False
    if keyboard_listener:
        keyboard_listener.stop()
    if mouse_listener:
        mouse_listener.stop()
    set_event_count()
    set_status("Recording stopped")


# =========================
# PLAYBACK
# =========================

def playback_thread():
    global playing

    if not events:
        root.after(0, lambda: messagebox.showwarning("Warning", "No macro loaded."))
        return

    try:
        loops = int(loop_entry.get())
    except:
        loops = 1

    if loops <= 0:
        loops = 1

    playing = True
    cancel_event.clear()

    # Khởi động cancel listener TRƯỚC khi play
    start_cancel_listener()

    set_status("Playing...")

    for loop in range(loops):
        if cancel_event.is_set():
            break
        playback_once()

    playing = False

    # Dừng cancel listener SAU khi xong
    stop_cancel_listener()

    if cancel_event.is_set():
        set_status("Playback cancelled")
    else:
        set_status("Playback finished")


def playback_once():
    global ignore_next_right_click

    start = time.time()

    for event in events:

        if cancel_event.is_set():
            return

        target_time = event["time"]

        while True:
            if cancel_event.is_set():
                return
            if time.time() - start >= target_time:
                break
            time.sleep(0.0005)

        if event["type"] == "mouse":

            if event["action"] == "move":
                set_cursor_pos(event["x"], event["y"])

            elif event["action"] == "click":
                button_name = event["button"]

                if "right" in button_name.lower():
                    ignore_next_right_click = True

                if event["pressed"]:
                    set_cursor_pos(event["x"], event["y"])
                    btn = "right" if "right" in button_name.lower() else "left"
                    pyautogui.mouseDown(button=btn, x=event["x"], y=event["y"])
                else:
                    btn = "right" if "right" in button_name.lower() else "left"
                    pyautogui.mouseUp(button=btn, x=event["x"], y=event["y"])

            elif event["action"] == "scroll":
                set_cursor_pos(event["x"], event["y"])
                if event.get("dy"):
                    pyautogui.scroll(int(event["dy"]), x=event["x"], y=event["y"])
                if event.get("dx") and hasattr(pyautogui, "hscroll"):
                    pyautogui.hscroll(int(event["dx"]), x=event["x"], y=event["y"])

        elif event["type"] == "keyboard":
            key = event["key"].replace("Key.", "")
            try:
                if event["action"] == "press":
                    pyautogui.keyDown(key)
                elif event["action"] == "release":
                    pyautogui.keyUp(key)
            except:
                pass


def start_playback():
    if playing:
        return
    threading.Thread(target=playback_thread, daemon=True).start()


def stop_playback():
    cancel_event.set()


# =========================
# SAVE / LOAD
# =========================

def load_recent_macros():
    try:
        with open(recent_macros_path(), "r") as f:
            paths = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []

    if not isinstance(paths, list):
        return []

    clean_paths = []
    for path in paths:
        if not isinstance(path, str):
            continue
        abs_path = os.path.abspath(path)
        if abs_path.lower().endswith(".json") and os.path.isfile(abs_path) and abs_path not in clean_paths:
            clean_paths.append(abs_path)
        if len(clean_paths) >= MAX_RECENT_MACROS:
            break

    return clean_paths


def save_recent_macros():
    try:
        with open(recent_macros_path(), "w") as f:
            json.dump(recent_macros, f, indent=4)
    except OSError:
        pass


def recent_macro_label(path):
    return f"{os.path.basename(path)} - {os.path.dirname(path)}"


def update_recent_macros_ui():
    recent_macro_labels.clear()

    labels = []
    for path in recent_macros:
        label = recent_macro_label(path)
        recent_macro_labels[label] = path
        labels.append(label)

    recent_combo["values"] = labels
    recent_combo_var.set(labels[0] if labels else "No recent macro files")


def remember_recent_macro(file_path):
    global recent_macros

    abs_path = os.path.abspath(file_path)
    recent_macros = [path for path in recent_macros if path != abs_path and os.path.isfile(path)]
    recent_macros.insert(0, abs_path)
    recent_macros = recent_macros[:MAX_RECENT_MACROS]
    save_recent_macros()
    update_recent_macros_ui()


def forget_recent_macro(file_path):
    global recent_macros

    abs_path = os.path.abspath(file_path)
    recent_macros = [path for path in recent_macros if path != abs_path]
    save_recent_macros()
    update_recent_macros_ui()


def load_macro_file(file_path):
    global events

    try:
        with open(file_path, "r") as f:
            loaded_events = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        messagebox.showerror("Load failed", f"Could not load macro file:\n{exc}")
        return False

    if not isinstance(loaded_events, list):
        messagebox.showerror("Load failed", "Macro file must contain a JSON event list.")
        return False

    events = loaded_events
    set_event_count()
    remember_recent_macro(file_path)
    set_status(f"Loaded {os.path.basename(file_path)}")
    return True


def auto_load_latest_macro():
    if not recent_macros:
        return

    latest_macro = recent_macros[0]
    if not os.path.isfile(latest_macro):
        forget_recent_macro(latest_macro)
        return

    load_macro_file(latest_macro)
    set_status(f"Auto-loaded {os.path.basename(latest_macro)}")


def save_macro():
    if not events:
        messagebox.showwarning("Warning", "No events to save.")
        return
    file_path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON Files", "*.json")])
    if file_path:
        with open(file_path, "w") as f:
            json.dump(events, f, indent=4)
        set_event_count()
        messagebox.showinfo("Saved", "Macro saved")


def load_macro():
    file_path = filedialog.askopenfilename(filetypes=[("JSON Files", "*.json")])
    if file_path:
        if load_macro_file(file_path):
            messagebox.showinfo("Loaded", "Macro loaded")


def load_recent_macro():
    label = recent_combo_var.get()
    file_path = recent_macro_labels.get(label)

    if not file_path:
        messagebox.showwarning("Warning", "No recent macro selected.")
        return

    if not os.path.isfile(file_path):
        messagebox.showwarning("Warning", "Recent macro file no longer exists.")
        forget_recent_macro(file_path)
        return

    if load_macro_file(file_path):
        messagebox.showinfo("Loaded", "Recent macro loaded")


# =========================
# UI
# =========================

root = tk.Tk()
root.title("Macro Recorder")
root.geometry("640x500")
root.minsize(560, 460)
root.configure(bg="#f4f6f8")

style = ttk.Style()
style.theme_use("clam")
style.configure("TFrame", background="#f4f6f8")
style.configure("Card.TFrame", background="#ffffff", relief="flat")
style.configure("TLabel", background="#f4f6f8", foreground="#1f2937", font=("Segoe UI", 10))
style.configure("Card.TLabel", background="#ffffff", foreground="#1f2937", font=("Segoe UI", 10))
style.configure("Title.TLabel", background="#f4f6f8", foreground="#111827", font=("Segoe UI Semibold", 18))
style.configure("Subtitle.TLabel", background="#f4f6f8", foreground="#6b7280", font=("Segoe UI", 9))
style.configure("Section.TLabel", background="#ffffff", foreground="#374151", font=("Segoe UI Semibold", 10))
style.configure("Status.TLabel", background="#e8f1ff", foreground="#1d4ed8", font=("Segoe UI Semibold", 10))
style.configure("Counter.TLabel", background="#ffffff", foreground="#047857", font=("Segoe UI Semibold", 12))
style.configure("TButton", font=("Segoe UI Semibold", 10), padding=(12, 8))
style.configure("Accent.TButton", background="#2563eb", foreground="#ffffff")
style.map("Accent.TButton", background=[("active", "#1d4ed8"), ("pressed", "#1e40af")])
style.configure("Danger.TButton", background="#dc2626", foreground="#ffffff")
style.map("Danger.TButton", background=[("active", "#b91c1c"), ("pressed", "#991b1b")])
style.configure("TEntry", fieldbackground="#ffffff", padding=(8, 6))
style.configure("TCombobox", fieldbackground="#ffffff", padding=(8, 6))

event_count_var = tk.StringVar(value="0 events")
recent_combo_var = tk.StringVar(value="No recent macro files")

main_frame = ttk.Frame(root, padding=20)
main_frame.pack(fill=tk.BOTH, expand=True)
main_frame.columnconfigure(0, weight=1)

header = ttk.Frame(main_frame)
header.grid(row=0, column=0, sticky="ew")
header.columnconfigure(0, weight=1)

ttk.Label(header, text="Macro Recorder", style="Title.TLabel").grid(row=0, column=0, sticky="w")
ttk.Label(
    header,
    text="Record mouse, keyboard, click, and scroll actions",
    style="Subtitle.TLabel"
).grid(row=1, column=0, sticky="w", pady=(2, 0))
ttk.Label(header, textvariable=event_count_var, style="Counter.TLabel").grid(row=0, column=1, rowspan=2, sticky="e")

controls_card = ttk.Frame(main_frame, style="Card.TFrame", padding=16)
controls_card.grid(row=1, column=0, sticky="ew", pady=(18, 12))
controls_card.columnconfigure((0, 1), weight=1, uniform="controls")

ttk.Label(controls_card, text="Record", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
ttk.Label(controls_card, text="Playback", style="Section.TLabel").grid(row=0, column=1, sticky="w", pady=(0, 8), padx=(12, 0))

ttk.Button(
    controls_card,
    text="Start Recording",
    command=start_recording,
    style="Accent.TButton"
).grid(row=1, column=0, sticky="ew", pady=4)
ttk.Button(
    controls_card,
    text="Stop Recording",
    command=stop_recording
).grid(row=2, column=0, sticky="ew", pady=4)

ttk.Button(
    controls_card,
    text="Play Macro",
    command=start_playback,
    style="Accent.TButton"
).grid(row=1, column=1, sticky="ew", pady=4, padx=(12, 0))
ttk.Button(
    controls_card,
    text="Stop Playback",
    command=stop_playback,
    style="Danger.TButton"
).grid(row=2, column=1, sticky="ew", pady=4, padx=(12, 0))

settings_card = ttk.Frame(main_frame, style="Card.TFrame", padding=16)
settings_card.grid(row=2, column=0, sticky="ew", pady=(0, 12))
settings_card.columnconfigure(1, weight=1)
settings_card.columnconfigure((2, 3), weight=1, uniform="files")

ttk.Label(settings_card, text="Loop count", style="Card.TLabel").grid(row=0, column=0, sticky="w")
loop_entry = ttk.Entry(settings_card, width=10, justify="center")
loop_entry.insert(0, "10000")
loop_entry.grid(row=0, column=1, sticky="w", padx=(10, 20))

ttk.Button(settings_card, text="Save Macro", command=save_macro).grid(row=0, column=2, sticky="ew", padx=(0, 8))
ttk.Button(settings_card, text="Load Macro", command=load_macro).grid(row=0, column=3, sticky="ew")

ttk.Label(settings_card, text="Recent macros", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=(14, 0))
recent_combo = ttk.Combobox(settings_card, textvariable=recent_combo_var, state="readonly")
recent_combo.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(10, 8), pady=(14, 0))
ttk.Button(settings_card, text="Load Recent", command=load_recent_macro).grid(row=1, column=3, sticky="ew", pady=(14, 0))

recent_macros = load_recent_macros()
update_recent_macros_ui()
auto_load_latest_macro()

status_frame = ttk.Frame(main_frame)
status_frame.grid(row=3, column=0, sticky="ew")
status_frame.columnconfigure(0, weight=1)

status_label = ttk.Label(status_frame, text="Ready", style="Status.TLabel", padding=(12, 9), anchor="center")
status_label.grid(row=0, column=0, sticky="ew")

root.mainloop()
