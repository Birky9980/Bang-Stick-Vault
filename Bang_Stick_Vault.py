"""Bang Stick Vault
==================
A Tkinter desktop application for managing a personal weapon inventory.

Features
--------
- Add, Edit, Delete, Search, and View weapons in an inventory.
- Store weapon details: make, model, caliber, serial number, dates,
  type, action, condition, notes, and photo.
- Photos stored as BLOBs in SQLite; zoomable/scrollable preview window.
- Data persisted in a local SQLite database (weapon_inventory.db).
- CSV export, database backup, and column show/hide support.

Dependencies
------------
    pip install pillow
"""

import csv
import io
import logging
import os
import sqlite3
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DB_NAME = "weapon_inventory.db"
LOG_FILE = "inventory_error.log"

# Named column indices for the fields accessed by position in raw DB tuples.
# These match the SELECT column order used in edit_weapon and duplicate_last_entry.
_COL_SERIAL        = 3
_COL_DATE_PURCHASE = 4
_COL_COST          = 5
_COL_DATE_MFG      = 6
_COL_NOTES         = 10
_COL_PHOTO         = 11

# Static SQL templates — defined once to avoid fragile f-string construction.
_INSERT_WEAPON_SQL = """
    INSERT INTO weapons (
        make, model, caliber, serial_number,
        date_of_purchase, cost_of_purchase, date_of_mfg, type,
        action, condition, notes, photo
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_UPDATE_WEAPON_SQL = """
    UPDATE weapons SET
        make=?, model=?, caliber=?, serial_number=?,
        date_of_purchase=?, cost_of_purchase=?, date_of_mfg=?, type=?,
        action=?, condition=?, notes=?, photo=?
    WHERE id=?
"""

FIELD_DEFS = [
    ("Make", "entry"),
    ("Model", "entry"),
    ("Caliber", "entry"),
    ("Serial Number", "entry"),
    ("Date of Purchase (mm/dd/yyyy)", "entry"),
    ("Cost of Purchase", "entry"),
    ("Date of Mfg (mm/dd/yyyy)", "entry"),
    ("Type", "combo", ["rifle", "pistol", "shotgun", "other"]),
    (
        "Action",
        "combo",
        [
            "bolt-action", "lever-action", "muzzleloader", "single-shot",
            "semi-automatic", "revolver", "pump-action", "other",
        ],
    ),
    ("Condition", "combo", ["New", "Like New", "Very Good", "Good", "Fair", "Poor"]),
    ("Notes", "entry"),
]

TREE_COLUMNS = [
    "make", "model", "caliber", "serial_number",
    "date_of_purchase", "cost_of_purchase", "date_of_mfg",
    "type", "action", "condition", "notes",
]

TREE_HEADINGS = [
    ("make", "Make"),
    ("model", "Model"),
    ("caliber", "Caliber"),
    ("serial_number", "Serial Number"),
    ("date_of_purchase", "Date of Purchase"),
    ("cost_of_purchase", "Cost of Purchase"),
    ("date_of_mfg", "Date of Mfg"),
    ("type", "Type"),
    ("action", "Action"),
    ("condition", "Condition"),
    ("notes", "Notes"),
]


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logger = logging.getLogger("BangStickVault")
logger.setLevel(logging.DEBUG)

try:
    _log_abs = os.path.abspath(LOG_FILE)
    if not any(
        isinstance(h, RotatingFileHandler)
        and getattr(h, "baseFilename", None) == _log_abs
        for h in logger.handlers
    ):
        _handler = RotatingFileHandler(
            LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        _handler.setFormatter(
            logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
        )
        logger.addHandler(_handler)
except Exception:
    logging.basicConfig(level=logging.DEBUG)


def log_error(msg: str) -> None:
    """Log at ERROR level; falls back to a direct file write if the logger is unavailable."""
    try:
        logger.error(msg)
    except Exception:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat()} - {msg}\n")
        except Exception:
            pass


def log_exception(msg: str) -> None:
    """Log an exception with full traceback; falls back to a direct file write."""
    try:
        logger.exception(msg)
    except Exception:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now().isoformat()} - EXCEPTION - {msg}\n")
                f.write(traceback.format_exc())
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def set_db_path(path: str) -> None:
    """Update the active database file path used by connect_db."""
    global DB_NAME
    DB_NAME = path


def connect_db() -> sqlite3.Connection:
    """Open a SQLite connection to DB_NAME with recommended PRAGMAs applied.

    Returns:
        sqlite3.Connection
    """
    conn = sqlite3.connect(str(DB_NAME))
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    except Exception:
        logger.debug("Could not apply PRAGMAs to DB connection.")
    return conn


def init_db() -> None:
    """Create the weapons table if it does not already exist."""
    try:
        with connect_db() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS weapons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    make TEXT NOT NULL,
                    model TEXT NOT NULL,
                    caliber TEXT,
                    serial_number TEXT UNIQUE,
                    date_of_purchase TEXT,
                    cost_of_purchase REAL,
                    date_of_mfg TEXT,
                    type TEXT,
                    action TEXT,
                    condition TEXT,
                    notes TEXT,
                    photo BLOB
                )
            """)
            conn.commit()
    except Exception:
        log_exception("DB Init Error during initialization")


# ---------------------------------------------------------------------------
# Date / text helpers
# ---------------------------------------------------------------------------

def db_to_display_date(date_str: str) -> str:
    """Convert an ISO date string (YYYY-MM-DD) to display format (MM/DD/YYYY)."""
    if not date_str:
        return ""
    try:
        return datetime.strptime(date_str[:10], "%Y-%m-%d").strftime("%m/%d/%Y")
    except Exception:
        return date_str


def display_to_db_date(date_str: str) -> str:
    """Convert a display date (MM/DD/YYYY) to ISO format (YYYY-MM-DD) for storage."""
    if not date_str:
        return ""
    try:
        return datetime.strptime(date_str, "%m/%d/%Y").strftime("%Y-%m-%d")
    except Exception:
        return date_str


def normalize_text(s) -> str:
    """Normalize text for case-insensitive, punctuation-tolerant searching.

    Lowercases the input, replaces hyphens and underscores with spaces,
    and collapses whitespace runs.
    """
    if s is None:
        return ""
    try:
        out = str(s).lower().replace("-", " ").replace("_", " ")
        return " ".join(out.split())
    except Exception:
        return str(s)


def get_field_values_from_dialog(data: dict) -> list:
    """Extract and convert dialog field values into a flat list for SQL binding."""
    vals = []
    for label, _widget_type, *_opts in FIELD_DEFS:
        v = data[label]
        if "Date" in label:
            v = display_to_db_date(v)
        vals.append(v)
    vals.append(data["photo_blob"])
    return vals


# ---------------------------------------------------------------------------
# Image viewer
# ---------------------------------------------------------------------------

def show_image_viewer(parent, pil_image, title: str = "Photo Preview"):
    """Open a zoomable, scrollable viewer for a PIL Image in a Toplevel window.

    Returns:
        tk.Toplevel on success, None on failure.
    """
    try:
        top = tk.Toplevel(parent)
        top.title(title)
        top.geometry("900x700")

        # Toolbar
        ctrl_frm = ttk.Frame(top)
        ctrl_frm.pack(side="top", fill="x")
        zoom_in_btn  = ttk.Button(ctrl_frm, text="Zoom In")
        zoom_out_btn = ttk.Button(ctrl_frm, text="Zoom Out")
        fit_btn      = ttk.Button(ctrl_frm, text="Fit to Window")
        actual_btn   = ttk.Button(ctrl_frm, text="Actual Size")
        for btn in (zoom_in_btn, zoom_out_btn, fit_btn, actual_btn):
            btn.pack(side="left", padx=4, pady=4)

        # Viewer canvas + scrollbars
        viewer_frm = ttk.Frame(top)
        viewer_frm.pack(fill="both", expand=True)
        canvas = tk.Canvas(viewer_frm, background="black")
        hbar = ttk.Scrollbar(viewer_frm, orient="horizontal", command=canvas.xview)
        vbar = ttk.Scrollbar(viewer_frm, orient="vertical",   command=canvas.yview)
        canvas.configure(xscrollcommand=hbar.set, yscrollcommand=vbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        viewer_frm.rowconfigure(0, weight=1)
        viewer_frm.columnconfigure(0, weight=1)

        img_container = ttk.Frame(canvas)
        canvas.create_window((0, 0), window=img_container, anchor="nw")

        top._orig_image = pil_image.copy()
        top._zoom = 1.0

        def render():
            try:
                iw, ih = top._orig_image.size
                factor = max(0.01, top._zoom)
                new_size = (max(1, int(iw * factor)), max(1, int(ih * factor)))
                img = top._orig_image.resize(new_size, Image.LANCZOS)
                top._photo_img = ImageTk.PhotoImage(img)
                for child in img_container.winfo_children():
                    child.destroy()
                tk.Label(img_container, image=top._photo_img, background="black").pack()
                img_container.update_idletasks()
                canvas.configure(scrollregion=canvas.bbox("all"))
            except Exception:
                pass

        def zoom_in():
            top._zoom *= 1.25
            render()

        def zoom_out():
            top._zoom /= 1.25
            render()

        def actual_size():
            top._zoom = 1.0
            render()

        def fit_to_window():
            vw = canvas.winfo_width()  or viewer_frm.winfo_width()  or 800
            vh = canvas.winfo_height() or viewer_frm.winfo_height() or 600
            iw, ih = top._orig_image.size
            if iw == 0 or ih == 0:
                return
            top._zoom = min(vw / iw, vh / ih)
            render()

        zoom_in_btn.configure(command=zoom_in)
        zoom_out_btn.configure(command=zoom_out)
        fit_btn.configure(command=fit_to_window)
        actual_btn.configure(command=actual_size)

        top.after(100, fit_to_window)
        return top
    except Exception:
        return None


# ---------------------------------------------------------------------------
# ToolTip widget
# ---------------------------------------------------------------------------

class ToolTip:
    """Simple hover tooltip for any Tkinter widget."""

    def __init__(self, widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self.tipwindow = None
        widget.bind("<Enter>", self.show_tip)
        widget.bind("<Leave>", self.hide_tip)

    def show_tip(self, event=None) -> None:
        if self.tipwindow or not self.text:
            return
        x, y, _, cy = self.widget.bbox("insert")
        x = x + self.widget.winfo_rootx() + 25
        y = y + cy + self.widget.winfo_rooty() + 25
        self.tipwindow = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tk.Label(
            tw, text=self.text, justify=tk.LEFT,
            background="#ffffe0", relief=tk.SOLID, borderwidth=1,
            font=("tahoma", "8", "normal"),
        ).pack(ipadx=1)

    def hide_tip(self, event=None) -> None:
        tw, self.tipwindow = self.tipwindow, None
        if tw:
            tw.destroy()


# ---------------------------------------------------------------------------
# Weapon Entry Dialog
# ---------------------------------------------------------------------------

class WeaponEntryDialog(tk.Toplevel):
    """Modal dialog for adding or editing a weapon record."""

    def __init__(
        self, parent, title: str = "Weapon Entry", initial: dict = None
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.result = None
        self.photo_blob = initial.get("photo_blob") if initial else None
        self.vars: dict = {}

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        for i, (label, widget_type, *opts) in enumerate(FIELD_DEFS):
            ttk.Label(frm, text=label + ":").grid(
                row=i, column=0, sticky="e", pady=2, padx=4
            )
            val = ""
            if initial and label in initial:
                raw = initial[label]
                if "Date" in label:
                    val = db_to_display_date(raw)
                else:
                    val = "" if raw is None else raw

            if label == "Notes":
                self.notes_text = tk.Text(frm, width=50, height=8, wrap="word")
                self.notes_text.grid(row=i, column=1, sticky="w", pady=2)
                self.notes_text.insert("1.0", val)
            elif widget_type == "entry":
                var = tk.StringVar(value=val)
                ttk.Entry(frm, textvariable=var, width=30).grid(
                    row=i, column=1, sticky="w", pady=2
                )
                self.vars[label] = var
            elif widget_type == "combo":
                var = tk.StringVar(value=val if val else opts[0][0])
                ttk.Combobox(
                    frm, textvariable=var, values=opts[0], state="readonly", width=28
                ).grid(row=i, column=1, sticky="w", pady=2)
                self.vars[label] = var

        # Photo section
        photo_row = len(FIELD_DEFS)
        ttk.Label(frm, text="Photo:").grid(
            row=photo_row, column=0, sticky="e", pady=2, padx=4
        )
        ttk.Button(frm, text="Select Photo", command=self.pick_photo).grid(
            row=photo_row, column=1, sticky="w", pady=2
        )
        self.photo_label = ttk.Label(frm)
        self.photo_label.grid(row=photo_row + 1, column=1, sticky="w", pady=2)
        self.photo_label.bind("<Button-1>", lambda e: self.view_photo_blob())
        ToolTip(self.photo_label, "Click to view larger")

        if self.photo_blob:
            self.show_photo_preview(self.photo_blob)

        # Action buttons
        btn_frm = ttk.Frame(frm)
        btn_frm.grid(row=photo_row + 2, column=0, columnspan=2, pady=(10, 0))
        ok_btn = ttk.Button(btn_frm, text="OK", command=self.on_ok)
        ok_btn.pack(side="left", padx=5)
        ttk.Button(btn_frm, text="Cancel", command=self.on_cancel).pack(
            side="left", padx=5
        )

        # Key bindings: Enter submits unless the Notes text widget has focus.
        def on_return(event=None):
            try:
                if self.focus_get() is self.notes_text:
                    self.notes_text.insert("insert", "\n")
                    return "break"
            except Exception:
                pass
            self.on_ok()

        # Shift+Enter always inserts a newline in Notes.
        def on_shift_return(event=None):
            try:
                self.notes_text.insert("insert", "\n")
                return "break"
            except Exception:
                return None

        self.bind("<Return>", on_return)
        self.bind("<Shift-Return>", on_shift_return)
        self.bind("<Escape>", lambda e: self.on_cancel())
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)
        ok_btn.focus_set()
        self.transient(parent)
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = self.winfo_width()
        h = self.winfo_height()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")
        self.grab_set()
        self.wait_window()

    def pick_photo(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Photo",
            filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.gif")],
        )
        if not path:
            return
        try:
            image = Image.open(path)
            image.thumbnail((800, 800))
            image = image.convert("RGB")
            buf = io.BytesIO()
            image.save(buf, format="JPEG", quality=85)
            self.photo_blob = buf.getvalue()
            self.show_photo_preview(self.photo_blob)
        except Exception as e:
            messagebox.showerror(
                "Error", f"Could not open or process image:\n{e}", parent=self
            )

    def view_photo_blob(self) -> None:
        """Open a zoomable viewer for the currently selected photo."""
        if not self.photo_blob:
            messagebox.showinfo("No Photo", "No photo selected to view.", parent=self)
            return
        try:
            orig_image = Image.open(io.BytesIO(self.photo_blob))
            viewer = show_image_viewer(self, orig_image, title="Photo Preview")
            if viewer is None:
                raise RuntimeError("Could not open image viewer")
        except Exception as e:
            messagebox.showerror(
                "Error", f"Could not display photo:\n{e}", parent=self
            )

    def show_photo_preview(self, blob: bytes) -> None:
        """Render a small thumbnail in the dialog."""
        try:
            image = Image.open(io.BytesIO(blob))
            image.thumbnail((80, 80))
            photo_img = ImageTk.PhotoImage(image)
            self.photo_label.configure(image=photo_img)
            self.photo_label.image = photo_img
        except Exception:
            pass

    def on_ok(self) -> None:
        data = {label: var.get() for label, var in self.vars.items()}
        data["Notes"] = self.notes_text.get("1.0", "end").strip()

        if not data["Make"] or not data["Model"]:
            messagebox.showerror("Error", "Make and Model are required.", parent=self)
            return

        # Validate and parse Cost of Purchase
        cost_str = data.get("Cost of Purchase", "").strip()
        if not cost_str:
            data["Cost of Purchase"] = None
        else:
            try:
                parsed = float(cost_str.replace("$", "").replace(",", ""))
                if parsed < 0:
                    raise ValueError("Negative cost")
                data["Cost of Purchase"] = parsed
            except (ValueError, AttributeError):
                messagebox.showerror(
                    "Error",
                    "Cost of Purchase must be a non-negative number or left blank.",
                    parent=self,
                )
                return

        # Validate date fields
        for date_label in (
            "Date of Purchase (mm/dd/yyyy)",
            "Date of Mfg (mm/dd/yyyy)",
        ):
            date_val = data[date_label].strip()
            if date_val:
                try:
                    datetime.strptime(date_val, "%m/%d/%Y")
                except ValueError:
                    messagebox.showerror(
                        "Error",
                        f"{date_label} must be in mm/dd/yyyy format and valid.",
                        parent=self,
                    )
                    return

        data["photo_blob"] = self.photo_blob
        self.result = data
        self._cleanup_image_preview()
        self.destroy()

    def on_cancel(self) -> None:
        self.result = None
        self._cleanup_image_preview()
        self.destroy()

    def _cleanup_image_preview(self) -> None:
        if hasattr(self, "photo_label") and self.photo_label:
            self.photo_label.configure(image="")
            self.photo_label.image = None


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------

class WeaponInventoryApp:
    """Main application controller for Bang Stick Vault."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Bang Stick Vault")
        init_db()
        self._configure_styles()
        self.status_var = tk.StringVar()
        self.summary_var = tk.StringVar()
        self.build_ui()
        self.refresh_inventory()
        self.set_status("Ready")
        self.refresh_summary()
        self._bind_shortcuts()

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background="#ffffff",
            foreground="#000000",
            fieldbackground="#ffffff",
            font=("Segoe UI", 10),
            rowheight=26,
        )
        style.map(
            "Treeview",
            background=[("selected", "#0078d7")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        style.configure("TButton", font=("Segoe UI", 10))
        style.configure(
            "NavBtn.TButton",
            font=("Segoe UI", 9, "bold"),
            padding=(10, 4),
            background="#dce6f0",
            foreground="#1a3a5c",
            relief="solid",
            borderwidth=1,
            bordercolor="#5a7fa0",
        )
        style.map(
            "NavBtn.TButton",
            background=[("active", "#b8d0e8"), ("pressed", "#0078d7")],
            foreground=[("active", "#1a3a5c"), ("pressed", "#ffffff")],
            bordercolor=[("active", "#0078d7"), ("pressed", "#004f99")],
        )

    def _bind_shortcuts(self) -> None:
        bindings = [
            ("<Control-n>",       lambda _: self.add_weapon()),
            ("<Control-e>",       lambda _: self.edit_weapon()),
            ("<Delete>",          lambda _: self.delete_weapon()),
            ("<Control-f>",       lambda _: self.search_weapon()),
            ("<Control-r>",       lambda _: self.refresh_inventory()),
            ("<Control-Shift-d>", lambda _: self.duplicate_last_entry()),
            ("<Control-Home>",    lambda _: self.go_to_first_record()),
            ("<Control-End>",     lambda _: self.go_to_last_record()),
        ]
        for key, handler in bindings:
            try:
                self.root.bind(key, handler)
            except Exception:
                logger.debug("Could not bind shortcut: %s", key)

    def _build_menu_bar(self) -> None:
        """Attach a native menu bar to the root window."""
        menubar = tk.Menu(self.root)
        self.root.configure(menu=menubar)

        # ── File ──────────────────────────────────────────────────────────────
        file_menu = tk.Menu(menubar, tearoff=False)
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(
            label="Add Weapon\tCtrl+N",
            command=self.add_weapon,
        )
        file_menu.add_command(
            label="Duplicate Last Entry\tCtrl+Shift+D",
            command=self.duplicate_last_entry,
        )
        file_menu.add_separator()
        file_menu.add_command(label="Export to CSV…",    command=self.export_csv)
        file_menu.add_command(label="Backup Database…",  command=self.backup_db)
        file_menu.add_separator()
        file_menu.add_command(label="Exit",              command=self.root.quit)

        # ── Edit ──────────────────────────────────────────────────────────────
        edit_menu = tk.Menu(menubar, tearoff=False)
        menubar.add_cascade(label="Edit", menu=edit_menu)
        edit_menu.add_command(
            label="Edit Selected\tCtrl+E",
            command=self.edit_weapon,
        )
        edit_menu.add_command(
            label="Delete Selected\tDel",
            command=self.delete_weapon,
        )
        edit_menu.add_separator()
        edit_menu.add_command(
            label="Search…\tCtrl+F",
            command=self.search_weapon,
        )

        # ── View ──────────────────────────────────────────────────────────────
        view_menu = tk.Menu(menubar, tearoff=False)
        menubar.add_cascade(label="View", menu=view_menu)
        view_menu.add_command(
            label="Refresh\tCtrl+R",
            command=self.refresh_inventory,
        )
        view_menu.add_command(
            label="Show/Hide Columns…",
            command=self.show_hide_columns_dialog,
        )
        view_menu.add_separator()
        view_menu.add_command(
            label="Go to First Record\tCtrl+Home",
            command=self.go_to_first_record,
        )
        view_menu.add_command(
            label="Go to Last Record\tCtrl+End",
            command=self.go_to_last_record,
        )
        view_menu.add_separator()
        view_menu.add_command(
            label="Show Selected Photo",
            command=self.show_selected_photo,
        )

        # ── Help ──────────────────────────────────────────────────────────────
        help_menu = tk.Menu(menubar, tearoff=False)
        menubar.add_cascade(label="Help", menu=help_menu)
        help_menu.add_command(label="About…", command=self.show_about_dialog)

    def show_about_dialog(self) -> None:
        """Display a simple About dialog."""
        top = tk.Toplevel(self.root)
        top.title("About")
        top.resizable(False, False)
        top.transient(self.root)
        top.grab_set()
        frm = ttk.Frame(top, padding=20)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm, text="Bang Stick Vault",
            font=("Segoe UI", 13, "bold"),
        ).pack(pady=(0, 6))
        ttk.Label(
            frm,
            text=(
                "A desktop application for managing a personal weapon inventory.\n"
                "Stores make, model, caliber, serial number, dates, type, action,\n"
                "condition, notes, and photos in a local SQLite database."
            ),
            justify="center",
        ).pack(pady=(0, 10))
        ttk.Label(
            frm,
            text="Keyboard shortcuts:\n"
                 "  Ctrl+N      — Add Weapon\n"
                 "  Ctrl+E      — Edit Selected\n"
                 "  Del         — Delete Selected\n"
                 "  Ctrl+F      — Search\n"
                 "  Ctrl+R      — Refresh\n"
                 "  Ctrl+Home   — Go to First Record\n"
                 "  Ctrl+End    — Go to Last Record\n"
                 "  Ctrl+Shift+D — Duplicate Last Entry",
            justify="left",
            font=("Consolas", 9),
        ).pack(pady=(0, 14))
        ttk.Button(frm, text="Close", command=top.destroy).pack()
        top.bind("<Escape>", lambda _: top.destroy())
        top.bind("<Return>",  lambda _: top.destroy())
        top.update_idletasks()
        sw, sh = top.winfo_screenwidth(), top.winfo_screenheight()
        w,  h  = top.winfo_width(),       top.winfo_height()
        top.geometry(f"+{(sw - w) // 2}+{(sh - h) // 2}")

    def build_ui(self) -> None:
        self.root.configure(bg="white")
        self._build_menu_bar()
        tk.Label(
            self.root,
            text="Weapon Inventory Manager",
            font=("Segoe UI", 14, "bold"),
            bg="white",
        ).pack(pady=(10, 0))

        tree_frame = ttk.Frame(self.root, padding=(10, 10, 10, 0))
        tree_frame.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(
            tree_frame, columns=TREE_COLUMNS, show="headings", height=12
        )
        self.tree.pack(side="left", fill="both", expand=True)

        column_widths = {
            "make": 110, "model": 80, "caliber": 125,
            "serial_number": 170, "date_of_purchase": 140,
            "cost_of_purchase": 90, "date_of_mfg": 140,
            "type": 90, "action": 125, "condition": 100, "notes": 600,
        }
        for col, text in TREE_HEADINGS:
            self.tree.heading(
                col, text=text,
                command=lambda _col=col: self.treeview_sort_column(_col, False),
            )
            anchor = "w" if col == "notes" else "center"
            self.tree.column(
                col, width=column_widths.get(col, 140),
                minwidth=80, anchor=anchor, stretch=True,
            )

        self.tree.tag_configure("oddrow",  background="#f8f8ff")
        self.tree.tag_configure("evenrow", background="#e6e6fa")

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        vsb.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=vsb.set)

        # Double-click to edit
        self.tree.bind("<Double-1>", lambda _: self.edit_weapon())

        btn_frame = ttk.Frame(self.root, padding=(10, 10, 10, 10))
        btn_frame.pack(fill="x")

        buttons = [
            ("Add Weapon",        self.add_weapon,               "Add a new weapon entry (Ctrl+N)"),
            ("Edit Selected",     self.edit_weapon,              "Edit the selected entry (Ctrl+E)"),
            ("Delete Selected",   self.delete_weapon,            "Delete the selected entry (Del)"),
            ("Search",            self.search_weapon,            "Search inventory (Ctrl+F)"),
            ("Refresh",           self.refresh_inventory,        "Refresh the table"),
            ("Show Photo",        self.show_selected_photo,      "Show photo for selected entry"),
            ("Backup DB",         self.backup_db,                "Backup the database"),
            ("Export CSV",        self.export_csv,               "Export inventory to CSV"),
            ("Duplicate Last",    self.duplicate_last_entry,     "Duplicate the most recent entry (Ctrl+Shift+D)"),
            ("Show/Hide Columns", self.show_hide_columns_dialog, "Show or hide table columns"),
            ("Exit",              self.root.quit,                "Exit the application"),
        ]
        for i, (text, cmd, tip) in enumerate(buttons):
            btn = ttk.Button(btn_frame, text=text, command=cmd)
            btn.grid(row=0, column=i, padx=7, ipadx=4, ipady=2)
            ToolTip(btn, tip)

        # Status bar at the very bottom, summary/nav panel just above it.
        ttk.Label(
            self.root, textvariable=self.status_var,
            anchor="w", relief="sunken", font=("Segoe UI", 9),
        ).pack(fill="x", side="bottom")

        tk.Frame(self.root, height=1, background="#c0c8d0").pack(
            fill="x", side="bottom"
        )
        nav_bar = tk.Frame(self.root, background="#f0f4f8")
        nav_bar.pack(fill="x", side="bottom")
        ttk.Label(
            nav_bar, textvariable=self.summary_var,
            anchor="w", font=("Segoe UI", 10, "italic"), background="#f0f4f8",
        ).pack(side="left", padx=8, pady=4)
        last_btn = ttk.Button(
            nav_bar, text="▼  Last", style="NavBtn.TButton",
            command=self.go_to_last_record,
        )
        last_btn.pack(side="right", padx=(2, 8), pady=4)
        ToolTip(last_btn, "Jump to last record (Ctrl+End)")
        ttk.Label(nav_bar, text="│", background="#f0f4f8",
                  foreground="#aab0ba").pack(side="right", pady=4)
        first_btn = ttk.Button(
            nav_bar, text="▲  First", style="NavBtn.TButton",
            command=self.go_to_first_record,
        )
        first_btn.pack(side="right", padx=(0, 2), pady=4)
        ToolTip(first_btn, "Jump to first record (Ctrl+Home)")

        self.visible_columns = {col: True for col in TREE_COLUMNS}

    def refresh_summary(self) -> None:
        try:
            with connect_db() as conn:
                total = conn.execute("SELECT COUNT(*) FROM weapons").fetchone()[0]
                type_counts = conn.execute(
                    "SELECT type, COUNT(*) FROM weapons GROUP BY type"
                ).fetchall()
            type_str = (
                ", ".join(f"{t}: {c}" for t, c in type_counts)
                if type_counts else "No weapons"
            )
            self.summary_var.set(f"Total weapons: {total} | Types: {type_str}")
        except Exception:
            self.summary_var.set("Summary unavailable.")

    def show_hide_columns_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Show/Hide Columns")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        checks = {}
        for i, (col, heading) in enumerate(TREE_HEADINGS):
            var = tk.BooleanVar(value=self.visible_columns[col])
            tk.Checkbutton(dialog, text=heading, variable=var).grid(
                row=i, column=0, sticky="w", padx=10, pady=2
            )
            checks[col] = var

        def apply():
            for col, var in checks.items():
                self.visible_columns[col] = var.get()
            self.update_tree_columns()
            dialog.destroy()

        btn = ttk.Button(dialog, text="Apply", command=apply)
        btn.grid(row=len(TREE_HEADINGS), column=0, pady=10)
        btn.focus_set()
        dialog.bind("<Escape>", lambda e: dialog.destroy())
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)

    def update_tree_columns(self) -> None:
        self.tree["displaycolumns"] = [
            col for col in TREE_COLUMNS if self.visible_columns.get(col, True)
        ]

    def treeview_sort_column(self, col: str, reverse: bool) -> None:
        data_list = [(self.tree.set(k, col), k) for k in self.tree.get_children("")]
        if col == "cost_of_purchase":
            def parse_cost(val):
                try:
                    return float(val.replace("$", "").replace(",", ""))
                except (ValueError, AttributeError):
                    return 0.0
            data_list.sort(key=lambda t: parse_cost(t[0]), reverse=reverse)
        else:
            try:
                data_list.sort(
                    key=lambda t: float(t[0].replace(",", "").replace("$", "")),
                    reverse=reverse,
                )
            except ValueError:
                data_list.sort(key=lambda t: t[0].lower(), reverse=reverse)
        for index, (_, k) in enumerate(data_list):
            self.tree.move(k, "", index)
        self.tree.heading(
            col, command=lambda: self.treeview_sort_column(col, not reverse)
        )

    def set_status(self, msg: str) -> None:
        self.status_var.set(msg)
        self.root.update_idletasks()

    def go_to_first_record(self) -> None:
        """Select and scroll to the first row in the treeview."""
        children = self.tree.get_children()
        if not children:
            self.set_status("No records to navigate.")
            return
        first = children[0]
        self.tree.selection_set(first)
        self.tree.see(first)
        self.set_status("Jumped to first record.")

    def go_to_last_record(self) -> None:
        """Select and scroll to the last row in the treeview."""
        children = self.tree.get_children()
        if not children:
            self.set_status("No records to navigate.")
            return
        last = children[-1]
        self.tree.selection_set(last)
        self.tree.see(last)
        self.set_status("Jumped to last record.")

    def refresh_inventory(self, query=None) -> None:
        try:
            for row in self.tree.get_children():
                self.tree.delete(row)
            with connect_db() as conn:
                cursor = conn.cursor()
                if query is None:
                    cursor.execute(
                        "SELECT make, model, caliber, serial_number, date_of_purchase, "
                        "cost_of_purchase, date_of_mfg, type, action, condition, notes, id "
                        "FROM weapons"
                    )
                elif isinstance(query, tuple):
                    cursor.execute(query[0], query[1])
                else:
                    cursor.execute(query)
                for idx, row in enumerate(cursor.fetchall()):
                    row_dict = dict(zip(TREE_COLUMNS + ["id"], row))
                    row_dict["date_of_purchase"] = db_to_display_date(
                        row_dict["date_of_purchase"]
                    )
                    row_dict["date_of_mfg"] = db_to_display_date(
                        row_dict["date_of_mfg"]
                    )
                    cost = row_dict["cost_of_purchase"]
                    row_dict["cost_of_purchase"] = (
                        f"${cost:,.2f}" if cost not in (None, "") else ""
                    )
                    tag = "evenrow" if idx % 2 == 0 else "oddrow"
                    self.tree.insert(
                        "", "end",
                        values=[row_dict[col] for col in TREE_COLUMNS],
                        iid=row_dict["id"],
                        tags=(tag,),
                    )
            self.set_status("Inventory refreshed.")
            self.refresh_summary()
        except Exception:
            log_exception("Refresh Error while refreshing inventory")
            messagebox.showerror(
                "Error",
                "Could not refresh inventory. Please check your database connection or file permissions.",
            )
            self.set_status("Inventory refresh failed.")

    def get_selected_id(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("Warning", "No item selected.")
            self.set_status("No item selected.")
            return None
        return selected[0]

    def add_weapon(self) -> None:
        dialog = WeaponEntryDialog(self.root, title="Add Weapon")
        if not dialog.result:
            return
        data = dialog.result
        try:
            with connect_db() as conn:
                conn.execute(_INSERT_WEAPON_SQL, get_field_values_from_dialog(data))
                conn.commit()
            messagebox.showinfo("Success", "Weapon added.")
            self.set_status("Weapon added.")
            self.refresh_inventory()
        except sqlite3.IntegrityError:
            messagebox.showerror("Error", "Serial number must be unique.")
            self.set_status("Serial number must be unique.")
        except Exception:
            log_exception("Add Error while saving new weapon")
            messagebox.showerror(
                "Error", "Could not add weapon. Please check your input and try again."
            )
            self.set_status("Add weapon failed.")

    def edit_weapon(self) -> None:
        weapon_id = self.get_selected_id()
        if not weapon_id:
            return
        try:
            with connect_db() as conn:
                weapon = conn.execute(
                    "SELECT make, model, caliber, serial_number, date_of_purchase, "
                    "cost_of_purchase, date_of_mfg, type, action, condition, notes, photo, id "
                    "FROM weapons WHERE id=?",
                    (weapon_id,),
                ).fetchone()
        except Exception:
            log_exception("Edit Error while fetching weapon for editing")
            messagebox.showerror("Error", "Could not load weapon data. Please try again.")
            return

        if not weapon:
            messagebox.showerror("Error", "Weapon not found.")
            self.set_status("Weapon not found.")
            return

        initial = {label: weapon[i] for i, (label, *_) in enumerate(FIELD_DEFS)}
        initial["photo_blob"] = weapon[_COL_PHOTO]

        dialog = WeaponEntryDialog(self.root, title="Edit Weapon", initial=initial)
        if not dialog.result:
            return
        data = dialog.result
        try:
            with connect_db() as conn:
                conn.execute(
                    _UPDATE_WEAPON_SQL,
                    get_field_values_from_dialog(data) + [weapon_id],
                )
                conn.commit()
            messagebox.showinfo("Success", "Weapon updated.")
            self.set_status("Weapon updated.")
            self.refresh_inventory()
        except sqlite3.IntegrityError:
            messagebox.showerror("Error", "Serial number must be unique.")
            self.set_status("Serial number must be unique.")
        except Exception:
            log_exception("Edit Error while updating weapon")
            messagebox.showerror(
                "Error",
                "Could not edit weapon. Please check your input and try again.",
            )
            self.set_status("Edit weapon failed.")

    def delete_weapon(self) -> None:
        weapon_id = self.get_selected_id()
        if not weapon_id:
            return
        if not messagebox.askyesno(
            "Confirm", "Are you sure you want to delete this entry?"
        ):
            return
        try:
            with connect_db() as conn:
                conn.execute("DELETE FROM weapons WHERE id=?", (weapon_id,))
                conn.commit()
            messagebox.showinfo("Deleted", "Weapon removed from inventory.")
            self.set_status("Weapon removed from inventory.")
            self.refresh_inventory()
        except Exception:
            log_exception("Delete Error while removing weapon")
            messagebox.showerror(
                "Error",
                "Could not delete weapon. Please try again or check database permissions.",
            )
            self.set_status("Delete weapon failed.")

    def search_weapon(self) -> None:
        search_term = simpledialog.askstring(
            "Search", "Enter search term (make, model, serial, etc):"
        )
        if not search_term:
            return
        try:
            norm = normalize_text(search_term)
            like_term = f"%{norm}%"
            fields = [
                "make", "model", "caliber", "serial_number",
                "type", "action", "condition", "notes",
            ]
            conditions = " OR ".join(
                f"LOWER(REPLACE(REPLACE({f}, '-', ' '), '_', ' ')) LIKE ?"
                for f in fields
            )
            query = (
                "SELECT make, model, caliber, serial_number, date_of_purchase, "
                "cost_of_purchase, date_of_mfg, type, action, condition, notes, id "
                f"FROM weapons WHERE {conditions}",
                (like_term,) * len(fields),
            )
            self.refresh_inventory(query)
            self.set_status(f"Search results for '{search_term}'.")
        except Exception:
            log_exception("Search Error while performing search")
            messagebox.showerror(
                "Error",
                "Could not search inventory. Please check your search term and try again.",
            )
            self.set_status("Search failed.")

    def show_selected_photo(self) -> None:
        weapon_id = self.get_selected_id()
        if not weapon_id:
            return
        try:
            with connect_db() as conn:
                result = conn.execute(
                    "SELECT photo FROM weapons WHERE id=?", (weapon_id,)
                ).fetchone()
            if result and result[0]:
                viewer = show_image_viewer(
                    self.root,
                    Image.open(io.BytesIO(result[0])),
                    title="Weapon Photo",
                )
                if viewer is None:
                    raise RuntimeError("Could not open image viewer")
                self.set_status("Photo displayed.")
            else:
                messagebox.showinfo("No Photo", "No photo available for this entry.")
                self.set_status("No photo available for this entry.")
        except Exception:
            log_exception("Photo Error while displaying photo")
            messagebox.showerror(
                "Error",
                "Could not display photo. The image may be corrupted or missing.",
            )
            self.set_status("Show photo failed.")

    def backup_db(self) -> None:
        backup_path = filedialog.asksaveasfilename(
            title="Backup Database",
            defaultextension=".db",
            filetypes=[("SQLite DB", "*.db"), ("All Files", "*.*")],
        )
        if not backup_path:
            return
        if os.path.exists(backup_path):
            if not messagebox.askyesno(
                "Overwrite File?",
                f"The file '{backup_path}' already exists. Overwrite?",
                parent=self.root,
            ):
                self.set_status("Backup cancelled by user.")
                return
        try:
            # Use sqlite3's online backup API for a safe, consistent copy that
            # works correctly even with an active WAL journal.
            with connect_db() as src, sqlite3.connect(backup_path) as dst:
                src.backup(dst)
            messagebox.showinfo("Backup", f"Database backed up to:\n{backup_path}")
            self.set_status("Database backup successful.")
        except Exception:
            log_exception("Backup Error while creating database backup")
            messagebox.showerror(
                "Error",
                "Database backup failed. Please check file permissions and available disk space.",
            )
            self.set_status("Database backup failed.")

    def duplicate_last_entry(self) -> None:
        """Duplicate the most recent database entry.

        The duplicated row has its serial_number cleared to avoid the UNIQUE
        constraint, and a timestamp note is appended to the Notes field.
        """
        try:
            with connect_db() as conn:
                row = conn.execute(
                    "SELECT make, model, caliber, serial_number, date_of_purchase, "
                    "cost_of_purchase, date_of_mfg, type, action, condition, notes, photo "
                    "FROM weapons ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if not row:
                    messagebox.showinfo(
                        "Info", "No entries found to duplicate.", parent=self.root
                    )
                    self.set_status("No entry to duplicate.")
                    return

                row_list = list(row)
                row_list[_COL_SERIAL] = None  # Clear serial to avoid UNIQUE conflicts
                timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                orig_notes = row_list[_COL_NOTES] or ""
                row_list[_COL_NOTES] = (
                    f"{orig_notes}\n[DUPLICATED on {timestamp}]".strip()
                )

                conn.execute(_INSERT_WEAPON_SQL, row_list)
                conn.commit()
            messagebox.showinfo("Success", "Last entry duplicated (serial cleared).")
            self.set_status("Last entry duplicated.")
            self.refresh_inventory()
        except Exception:
            log_exception("Duplicate Error while duplicating last entry")
            messagebox.showerror(
                "Error",
                "Could not duplicate the last entry. Check database permissions and logs.",
            )
            self.set_status("Duplicate failed.")

    def export_csv(self) -> None:
        export_path = filedialog.asksaveasfilename(
            title="Export Inventory to CSV",
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")],
        )
        if not export_path:
            return
        if os.path.exists(export_path):
            if not messagebox.askyesno(
                "Overwrite File?",
                f"The file '{export_path}' already exists. Overwrite?",
                parent=self.root,
            ):
                self.set_status("CSV export cancelled by user.")
                return
        try:
            with connect_db() as conn:
                rows = conn.execute(
                    "SELECT make, model, caliber, serial_number, date_of_purchase, "
                    "cost_of_purchase, date_of_mfg, type, action, condition, notes "
                    "FROM weapons"
                ).fetchall()
            with open(export_path, "w", newline="", encoding="utf-8") as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow([heading for _, heading in TREE_HEADINGS])
                for row in rows:
                    row = list(row)
                    row[_COL_DATE_PURCHASE] = db_to_display_date(row[_COL_DATE_PURCHASE])
                    row[_COL_COST] = (
                        f"${row[_COL_COST]:,.2f}"
                        if row[_COL_COST] not in (None, "") else ""
                    )
                    row[_COL_DATE_MFG] = db_to_display_date(row[_COL_DATE_MFG])
                    writer.writerow(row)
            messagebox.showinfo("Export", f"Inventory exported to:\n{export_path}")
            self.set_status("Inventory exported to CSV.")
        except Exception:
            log_exception("Export CSV Error while exporting inventory to CSV")
            messagebox.showerror(
                "Error",
                "Export to CSV failed. Please check file permissions and available disk space.",
            )
            self.set_status("Export to CSV failed.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    root = tk.Tk()
    root.minsize(900, 500)
    root.state("zoomed")
    root.protocol("WM_DELETE_WINDOW", root.quit)
    app = WeaponInventoryApp(root)
    root.mainloop()
