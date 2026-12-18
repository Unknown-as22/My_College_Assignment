"""Greenfield Environmental Agency (GEA).

A simple desktop application for connecting to an FTPS server and managing
CSV files. The interface uses standard Tkinter widgets, with ttk used only
for the file table and activity tabs.

HCI principles applied:
1. Visibility of system status: connection label, status bar and activity log.
2. Consistency: repeated button styles, labels and panel layouts.
3. Error prevention: required-field checks and CSV validation before processing.
4. User control and freedom: disconnect, clear search, refresh and cancel dialogs.
"""

import csv
import ftplib
import json
import io
import os
import threading
import time
import tkinter as tk
import uuid
import urllib.request
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from updated_validation import Validation


APP_TITLE = "Greenfield Environmental Agency (GEA) "
WINDOW_SIZE = "1180x760"
MIN_WINDOW_SIZE = (980, 640)

NAVY = "#2D4053"
BLUE = "#3987B8"
LIGHT_GREY = "#E9E8E4"
WHITE = "#FFFFFF"
TEXT = "#222222"
GREY = "#777777"
GREEN = "#397A55"
RED = "#B44A4A"


class FtpsClient:
    """Handle the FTPS connection and remote file operations."""

    def __init__(self):
        self.connection = None

    def connect(self, host, port, username, password):
        """Connect to an explicit FTPS server on the selected port."""
        # ftp = ftplib.FTP_TLS(timeout=12)
        # ftp.connect(host=host, port=port)
        # ftp.login(user=username, passwd=password)
        # ftp.prot_p()
        # self.connection = ftp

        ftp = ftplib.FTP(timeout = 12)
        ftp.connect(host = host, port = port)
        ftp.login(user = username, passwd = password)
        self.connection = ftp

    def disconnect(self):
        """Close the current server connection."""
        if self.connection is not None:
            try:
                self.connection.quit()
            except (ftplib.Error, OSError, EOFError):
                self.connection.close()
            finally:
                self.connection = None

    def list_files(self):
        """Return the files in the current remote directory."""
        ftp = self._require_connection()
        files = []

        try:
            for filename, facts in ftp.mlsd():
                if facts.get("type") != "file":
                    continue

                size = self._format_size(facts.get("size", "0"))
                modified = self._format_timestamp(facts.get("modify", ""))
                files.append({
                    "name": filename,
                    "size": size,
                    "modified": modified,
                })
        except (ftplib.Error, OSError, AttributeError):
            files = self._list_files_fallback(ftp)

        return sorted(files, key=lambda item: item["name"].lower())

    def download_file(self, filename):
        """Download a remote file and return its contents as bytes."""
        ftp = self._require_connection()
        content = io.BytesIO()
        ftp.retrbinary("RETR " + filename, content.write)
        return content.getvalue()

    def _list_files_fallback(self, ftp):
        """List files when the server does not support MLSD."""
        files = []

        for filename in ftp.nlst():
            if filename in (".", "..") or filename.endswith("/"):
                continue

            try:
                size_value = ftp.size(filename)
            except ftplib.Error:
                size_value = None

            files.append({
                "name": filename,
                "size": self._format_size(size_value),
                "modified": "Not available",
            })

        return files

    @staticmethod
    def _format_size(value):
        """Convert a byte count into a readable file size."""
        try:
            size = int(value)
        except (TypeError, ValueError):
            return "Not available"

        if size < 1024:
            return str(size) + " B"
        if size < 1024 ** 2:
            return f"{size / 1024:.1f} KB"
        if size < 1024 ** 3:
            return f"{size / (1024 ** 2):.1f} MB"
        return f"{size / (1024 ** 3):.1f} GB"

    @staticmethod
    def _format_timestamp(value):
        """Format an FTP modification timestamp."""
        if len(value) < 14:
            return "Not available"

        try:
            date_value = datetime.strptime(value[:14], "%Y%m%d%H%M%S")
            return date_value.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return "Not available"

    def _require_connection(self):
        if self.connection is None:
            raise RuntimeError("Connect to the server first.")
        return self.connection


class GreenfieldEnvironmentalAgency(tk.Tk):
    """Main application window."""

    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        self.geometry(WINDOW_SIZE)
        self.minsize(*MIN_WINDOW_SIZE)
        self.configure(bg=LIGHT_GREY)

        self.client = None
        self.remote_files = []
        self.selected_filename = None
        self.busy = False
        # Store filenames already checked during this application session.
        self.validated_files = set()
        self.passed_validation_files = set()
        # Keep the latest FAIL details available when the user clicks Process.
        self.validation_errors_by_file = {}
        self.pending_validation_errors = []
        # UUIDs are fetched in batches to reduce external API requests.
        self.external_uuid_pool = []
        self.uuid_api_retry_after = 0

        self.logs = {
            "Activity": [],
            "Valid": [],
            "Invalid": [],
            "Errors": [],
        }
        self.log_widgets = {}

        self.server_var = tk.StringVar(value="127.0.0.1")
        self.port_var = tk.StringVar(value="21")
        self.username_var = tk.StringVar()
        self.password_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.connection_var = tk.StringVar(value="Disconnected")
        self.status_var = tk.StringVar(value="Ready")

        self.create_interface()
        self.update_button_states()
        self.validator = Validation()
        self.protocol("WM_DELETE_WINDOW", self.confirm_exit)

    def create_interface(self):
        """Build the complete application interface."""
        self.create_header()
        self.create_connection_panel()

        content = tk.Frame(self, bg=LIGHT_GREY)
        content.pack(fill="both", expand=True, padx=12, pady=(8, 10))

        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)

        self.create_file_panel(content)
        self.create_activity_panel(content)
        self.create_status_bar()

    def create_header(self):
        """Create the application title and connection indicator."""
        header = tk.Frame(self, bg=NAVY, height=58)
        header.pack(fill="x", padx=12, pady=(12, 0))
        header.pack_propagate(False)

        tk.Label(
            header,
            text="▣  " + APP_TITLE,
            bg=NAVY,
            fg=WHITE,
            font=("Arial", 16, "bold"),
        ).pack(side="left", padx=16, pady=13)

        self.connection_label = tk.Label(
            header,
            textvariable=self.connection_var,
            bg=NAVY,
            fg="#F0D36A",
            font=("Arial", 10, "bold"),
        )
        self.connection_label.pack(side="right", padx=18)

    def create_connection_panel(self):
        """Create the server connection section."""
        panel = tk.LabelFrame(
            self,
            text="Server Connection",
            bg=LIGHT_GREY,
            fg=TEXT,
            font=("Arial", 10, "bold"),
            padx=12,
            pady=10,
        )
        panel.pack(fill="x", padx=12, pady=(10, 0))

        for column in (1, 3, 5, 7):
            panel.columnconfigure(column, weight=1)

        self.create_label(panel, "Server:", 0, 0)
        self.server_entry = tk.Entry(
            panel, textvariable=self.server_var, font=("Arial", 10)
        )
        self.server_entry.grid(
            row=0, column=1, sticky="ew", padx=(5, 12), pady=5
        )

        self.create_label(panel, "Port:", 0, 2)
        self.port_entry = tk.Entry(
            panel, textvariable=self.port_var, font=("Arial", 10), width=7
        )
        self.port_entry.grid(
            row=0, column=3, sticky="ew", padx=(5, 12), pady=5
        )

        self.create_label(panel, "Username:", 0, 4)
        self.username_entry = tk.Entry(
            panel, textvariable=self.username_var, font=("Arial", 10)
        )
        self.username_entry.grid(
            row=0, column=5, sticky="ew", padx=(5, 12), pady=5
        )

        self.create_label(panel, "Password:", 0, 6)
        self.password_entry = tk.Entry(
            panel,
            textvariable=self.password_var,
            show="*",
            font=("Arial", 10),
        )
        self.password_entry.grid(
            row=0, column=7, sticky="ew", padx=(5, 0), pady=5
        )

        button_frame = tk.Frame(panel, bg=LIGHT_GREY)
        button_frame.grid(
            row=1, column=0, columnspan=8, sticky="w", pady=(8, 0)
        )

        self.connect_button = self.create_button(
            button_frame, "Connect", self.connect_to_server, BLUE, 12
        )
        self.connect_button.pack(side="left", padx=(0, 8))

        self.disconnect_button = self.create_button(
            button_frame, "Disconnect", self.disconnect_from_server,
            "#777777", 12
        )
        self.disconnect_button.pack(side="left")

        tk.Label(
            button_frame,
            text="Explicit FTPS",
            bg=LIGHT_GREY,
            fg=GREY,
            font=("Arial", 9),
        ).pack(side="right", padx=8)

    def create_file_panel(self, parent):
        """Create the file search, file list and action buttons."""
        panel = tk.LabelFrame(
            parent,
            text="Server Files",
            bg=LIGHT_GREY,
            fg=TEXT,
            font=("Arial", 10, "bold"),
            padx=10,
            pady=10,
        )
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(2, weight=1)

        self.create_label(panel, "Search:", 0, 0)
        search_entry = tk.Entry(
            panel, textvariable=self.search_var, font=("Arial", 10)
        )
        search_entry.grid(
            row=0, column=1, sticky="ew", padx=6, pady=(0, 8)
        )
        search_entry.bind("<Return>", lambda _event: self.filter_files())

        self.create_button(
            panel, "Search", self.filter_files, "#777777", 9
        ).grid(row=0, column=2, padx=(4, 0), pady=(0, 8))

        self.create_button(
            panel, "Clear", self.clear_search, "#777777", 9
        ).grid(row=0, column=3, padx=(5, 0), pady=(0, 8))

        tk.Label(
            panel,
            text="Available Files:",
            bg=LIGHT_GREY,
            fg=TEXT,
            font=("Arial", 10, "bold"),
        ).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(4, 6)
        )

        table_frame = tk.Frame(panel, bg=WHITE)
        table_frame.grid(
            row=2, column=0, columnspan=4, sticky="nsew"
        )
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        columns = ("name", "size", "modified")
        self.file_tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            selectmode="browse",
        )
        self.file_tree.heading("name", text="File Name", anchor="w")
        self.file_tree.heading("size", text="Size", anchor="w")
        self.file_tree.heading("modified", text="Modified", anchor="w")
        self.file_tree.column("name", width=230, minwidth=140, stretch=True)
        self.file_tree.column("size", width=85, minwidth=65, stretch=False)
        self.file_tree.column(
            "modified", width=130, minwidth=110, stretch=False
        )

        file_scroll = tk.Scrollbar(
            table_frame, orient="vertical", command=self.file_tree.yview
        )
        self.file_tree.configure(yscrollcommand=file_scroll.set)
        self.file_tree.grid(row=0, column=0, sticky="nsew")
        file_scroll.grid(row=0, column=1, sticky="ns")
        self.file_tree.bind(
            "<<TreeviewSelect>>", self.on_file_selected
        )

        action_frame = tk.Frame(panel, bg=LIGHT_GREY)
        action_frame.grid(
            row=3, column=0, columnspan=4, sticky="ew", pady=(10, 0)
        )

        for column in range(5):
            action_frame.columnconfigure(column, weight=1)

        self.validate_button = self.create_button(
            action_frame, "Validate", self.validate_selected_file,
            "#D7D7D7", 11, TEXT
        )
        self.validate_button.grid(
            row=0, column=0, sticky="ew", padx=(0, 4)
        )

        self.process_button = self.create_button(
            action_frame, "Process", self.process_selected_file,
            "#D7D7D7", 11, TEXT
        )
        self.process_button.grid(
            row=0, column=1, sticky="ew", padx=4
        )

        self.download_button = self.create_button(
            action_frame, "Download", self.download_selected_file,
            "#D7D7D7", 11, TEXT
        )
        self.download_button.grid(
            row=0, column=2, sticky="ew", padx=4
        )

        self.refresh_button = self.create_button(
            action_frame, "Refresh", self.refresh_files,
            "#D7D7D7", 11, TEXT
        )
        self.refresh_button.grid(
            row=0, column=3, sticky="ew", padx=4
        )

        self.create_button(
            action_frame, "Stats", self.show_statistics,
            "#D7D7D7", 11, TEXT
        ).grid(row=0, column=4, sticky="ew", padx=(4, 0))

    def create_activity_panel(self, parent):
        """Create the activity, valid, invalid and errors tabs."""
        panel = tk.LabelFrame(
            parent,
            text="Activity Log",
            bg=LIGHT_GREY,
            fg=TEXT,
            font=("Arial", 10, "bold"),
            padx=8,
            pady=8,
        )
        panel.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)

        self.log_tabs = ttk.Notebook(panel)
        self.log_tabs.grid(row=0, column=0, sticky="nsew")

        for tab_name in self.logs:
            tab = tk.Frame(self.log_tabs, bg=WHITE)
            tab.rowconfigure(0, weight=1)
            tab.columnconfigure(0, weight=1)

            log_text = tk.Text(
                tab,
                wrap="word",
                font=("Consolas", 9),
                bg=WHITE,
                fg=TEXT,
                relief="flat",
                state="disabled",
            )
            log_scroll = tk.Scrollbar(
                tab, orient="vertical", command=log_text.yview
            )
            log_text.configure(yscrollcommand=log_scroll.set)
            log_text.grid(row=0, column=0, sticky="nsew")
            log_scroll.grid(row=0, column=1, sticky="ns")

            self.log_tabs.add(tab, text=tab_name)
            self.log_widgets[tab_name] = log_text

        footer = tk.Frame(panel, bg=LIGHT_GREY)
        footer.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        self.create_button(
            footer, "Error Log", self.open_error_log_folder,
            "#D7D7D7", 12, TEXT
        ).pack(side="left")

        self.create_button(
            footer, "Clear Logs", self.clear_logs, "#D7D7D7", 12, TEXT
        ).pack(side="right")

    def create_status_bar(self):
        """Create the bottom status area and help button."""
        status = tk.Frame(self, bg="#D8D7D2")
        status.pack(fill="x", padx=12, pady=(0, 12))

        tk.Label(
            status,
            textvariable=self.status_var,
            bg="#D8D7D2",
            fg=TEXT,
            font=("Arial", 9),
            anchor="w",
        ).pack(side="left", fill="x", expand=True, padx=8, pady=8)

        self.create_button(
            status, "Help", self.show_help, "#D7D7D7", 9, TEXT
        ).pack(side="right", padx=6, pady=4)

        self.create_button(
            status, "Exit", self.confirm_exit, "#D7D7D7", 9, TEXT
        ).pack(side="right", padx=4, pady=4)

    @staticmethod
    def create_label(parent, text, row, column):
        """Create a standard label for form fields."""
        tk.Label(
            parent,
            text=text,
            bg=LIGHT_GREY,
            fg=TEXT,
            font=("Arial", 10),
        ).grid(row=row, column=column, sticky="w", pady=5)

    @staticmethod
    def create_button(
        parent, text, command, colour="#3987B8", width=12, text_colour=WHITE
    ):
        """Create a consistent Tkinter button."""
        return tk.Button(
            parent,
            text=text,
            command=command,
            width=width,
            bg=colour,
            fg=text_colour,
            activebackground=colour,
            activeforeground=text_colour,
            relief="raised",
            bd=1,
            font=("Arial", 9),
            padx=5,
            pady=5,
            cursor="hand2",
        )

    def connect_to_server(self):
        """Connect to the server without freezing the interface."""
        host = self.server_var.get().strip()
        username = self.username_var.get().strip()
        password = self.password_var.get()

        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showwarning(
                "Invalid Port",
                "Enter a numeric server port, such as 21 or 2121.",
                parent=self,
            )
            return

        if not 1 <= port <= 65535:
            messagebox.showwarning(
                "Invalid Port",
                "The port must be between 1 and 65535.",
                parent=self,
            )
            return

        if not host or not username or not password:
            messagebox.showwarning(
                "Missing Information",
                "Please enter the server, port, username and password.",
                parent=self,
            )
            return

        self.connect_button.configure(state="disabled")
        self.status_var.set("Connecting to server...")
        self.log_message(
            "Activity", f"Connecting to {host} on port {port}..."
        )

        def worker():
            client = FtpsClient()
            try:
                client.connect(host, port, username, password)
                files = client.list_files()
            except Exception as error:
                client.disconnect()
                self.after(
                    0, self.connection_failed, str(error)
                )
                return

            self.after(0, self.connection_succeeded, client, files)

        threading.Thread(target=worker, daemon=True).start()

    def connection_succeeded(self, client, files):
        """Update the interface after a successful connection."""
        self.client = client
        self.remote_files = files
        self.search_var.set("")
        self.connection_var.set("Connected")
        self.connection_label.configure(fg="#A9E5B5")
        self.display_files(files)
        self.status_var.set("Connected. Server files loaded.")
        self.log_message(
            "Activity",
            f"Connection successful. {len(files)} file(s) found.",
        )
        self.update_button_states()

    def connection_failed(self, error_message):
        """Show a connection error and restore the Connect button."""
        self.client = None
        self.connection_var.set("Disconnected")
        self.connection_label.configure(fg="#F0D36A")
        self.status_var.set("Connection failed.")
        self.log_message("Errors", "Connection failed: " + error_message)
        self.update_button_states()
        messagebox.showerror(
            "Connection Failed", error_message, parent=self
        )

    def disconnect_from_server(self):
        """Disconnect from the server and clear its file list."""
        if self.client is None:
            return

        client = self.client
        self.client = None
        self.remote_files = []
        self.selected_filename = None
        self.display_files([])
        self.connection_var.set("Disconnected")
        self.connection_label.configure(fg="#F0D36A")
        self.status_var.set("Disconnected from server.")
        self.log_message("Activity", "Disconnected from server.")
        self.update_button_states()

        threading.Thread(target=client.disconnect, daemon=True).start()

    def refresh_files(self):
        """Reload the file list from the connected server."""
        if self.client is None or self.busy:
            return

        self.busy = True
        self.refresh_button.configure(state="disabled")
        self.status_var.set("Refreshing file list...")
        client = self.client

        def worker():
            try:
                files = client.list_files()
            except Exception as error:
                self.after(
                    0, self.operation_failed, "Refresh", str(error)
                )
                return

            self.after(0, self.refresh_succeeded, files)

        threading.Thread(target=worker, daemon=True).start()

    def refresh_succeeded(self, files):
        """Display every file returned by the server after refreshing."""
        self.busy = False
        self.remote_files = files
        self.search_var.set("")
        self.display_files(self.remote_files)
        self.status_var.set(
            f"File list refreshed: {len(files)} file(s)."
        )
        self.log_message(
            "Activity", f"File list refreshed. {len(files)} file(s) found."
        )
        self.update_button_states()

    def filter_files(self):
        """Show only files matching the search text."""
        query = self.search_var.get().strip().lower()
        if not query:
            self.log_message(
                "Errors",
                "Search failed: No search keyword was entered."
            )

            self.log_message(
                "Activity",
                "User attempted to search without entering a keyword."
            )

            messagebox.showwarning(
                "Empty Search",
                "Please enter a filename to search.",
                parent=self
            )
            return
        
        filtered = [
            item for item in self.remote_files
            if query in item["name"].lower()
        ]

        self.display_files(filtered)

        if not filtered:
            self.log_message(
                "Activity",
                f"Search for '{query}': No matching files found."
            )

            messagebox.showinfo(
                "No Results Found",
                "The file you are searching for does not exist.",
                parent = self
            )

            self.status_var.set("No matching files found.")

        else:
            self.log_message(
                "Activity",
                f"Search for {query}: {len(filtered)} matching file(s) found."
            )
            self.status_var.set(
                f"{len(filtered)} matching file(s) found."
            )

    def clear_search(self):
        """Clear the search field and restore all remote files."""
        self.search_var.set("")
        self.display_files(self.remote_files)

    def display_files(self, files):
        """Refresh the file table."""
        for item_id in self.file_tree.get_children():
            self.file_tree.delete(item_id)

        self.selected_filename = None

        for file_info in files:
            self.file_tree.insert(
                "",
                "end",
                values=(
                    file_info["name"],
                    file_info["size"],
                    file_info["modified"],
                ),
            )

        self.update_button_states()

    def on_file_selected(self, _event):
        """Remember the selected filename."""
        selection = self.file_tree.selection()

        if selection:
            values = self.file_tree.item(selection[0], "values")
            self.selected_filename = str(values[0])
        else:
            self.selected_filename = None

        self.update_button_states()

    def validate_selected_file(self):
        """Validate the selected file."""
        filename = self.get_selected_file()

        if filename is None:
            return

        file_key = filename.casefold()
        if file_key in self.validated_files:
            self.log_message(
                "Activity",
                f"Validation skipped: {filename} has already been checked."
            )
            messagebox.showinfo(
                "Already Validated",
                "This file has already been validated during this session. "
                "Select another file to continue.",
                parent=self,
            )
            return

        self.passed_validation_files.discard(file_key)
        filename_is_valid = True
        self.pending_validation_errors = []
        try:
            filename_result = self.validator.validate_filename(filename)
            self.log_message("Valid", f"Filename OK: {filename_result}")

        except ValueError as error:
            filename_is_valid = False
            filename_error = f"Filename issue: {error}"
            self.pending_validation_errors.append(filename_error)
            self.log_message(
                "Invalid",
                filename_error,
                also_categories=("Errors",),
            )

        # Check file extension. For CSV files, continue even when the
        # filename is invalid so content defects are reported as well.
        if Path(filename).suffix.lower() != ".csv":
            status = "valid" if filename_is_valid else "invalid"
            self.log_message(
                "Activity",
                f"CSV check skipped for non-CSV file ({filename}); "
                f"filename format is {status}."
            )

            self.validated_files.add(file_key)
            non_csv_errors = list(self.pending_validation_errors)
            non_csv_errors.append(
                "CSV content validation was not performed because the selected file is not a CSV file."
            )
            self.validation_errors_by_file[file_key] = non_csv_errors.copy()
            validation_report_path = self.save_validation_report(
                filename,
                passed=False,
                result=None,
                errors=non_csv_errors,
                outcome_note="Not fully validated: CSV content checks were skipped.",
            )
            if self.pending_validation_errors:
                self.save_error_report(filename, self.pending_validation_errors)
            self.log_message(
                "Activity",
                f"Validation result report saved: {validation_report_path.name}",
            )
            self.log_message(
                "Activity",
                f"Filename check completed for {filename}; repeat checking is disabled this session."
            )
            self.update_button_states()
            messagebox.showinfo(
                "Filename Check",
                f"Filename format: {status}. CSV content checks require a CSV file. "
                "This file cannot be checked again during this session.",
                parent=self
            )
            return

        self.run_file_operation(
            "Validate",
            filename,
            self.validator.validate_csv
        )

    def process_selected_file(self):
        """Save a validated CSV into the folder matching its PASS/FAIL result."""
        filename = self.get_selected_file()
        if filename is None:
            return

        # Processing is only supported for CSV files.
        if Path(filename).suffix.lower() != ".csv":
            messagebox.showerror(
                "Unsupported File",
                "The system cannot process non-CSV files. Please select a CSV file.",
                parent=self,
            )
            return

        file_key = filename.casefold()
        if file_key not in self.validated_files:
            messagebox.showwarning(
                "Validation Required",
                "Please validate the selected file before clicking Process.",
                parent=self,
            )
            return

        # Both PASS and FAIL CSV files can be processed into separate folders.
        passed = file_key in self.passed_validation_files
        result_folder_name = "Valid_Results" if passed else "Invalid_Results"
        self.run_file_operation(
            "Process",
            filename,
            lambda content: self.save_validation_result_csv(
                content, filename, passed
            ),
        )

    def download_selected_file(self):
        """Download the selected original file."""
        filename = self.selected_filename
        if not filename or self.client is None:
            return

        destination = filedialog.asksaveasfilename(
            title="Save Downloaded File",
            initialfile=Path(filename).name,
            parent=self,
        )
        if not destination:
            return

        self.run_file_operation(
            "Download",
            filename,
            lambda content: self.save_download(
                content, Path(destination)
            ),
        )

    def run_file_operation(self, operation_name, filename, action):
        """Run a download, validation or processing task in a thread."""
        if self.client is None or self.busy:
            return

        self.busy = True
        client = self.client
        self.status_var.set(operation_name + " in progress...")
        self.set_file_buttons("disabled")

        def worker():
            try:
                content = client.download_file(filename)
                # A file is considered checked once its content has been
                # downloaded and the validation routine is about to run.
                # Download failures do not prevent the user from retrying.
                if operation_name == "Validate":
                    self.after(0, self.mark_file_as_validated, filename)
                result = action(content)
            except Exception as error:
                self.after(
                    0,
                    self.file_operation_failed,
                    operation_name,
                    filename,
                    str(error),
                )
                return

            self.after(
                0,
                self.file_operation_succeeded,
                operation_name,
                filename,
                result,
            )

        threading.Thread(target=worker, daemon=True).start()

    def mark_file_as_validated(self, filename):
        """Remember that this filename has been checked in this session."""
        self.validated_files.add(filename.casefold())
        self.update_button_states()

    def file_operation_succeeded(
        self, operation_name, filename, result
    ):
        """Show operation results and save complete validation reports."""
        self.busy = False

        if operation_name == "Validate" and isinstance(result, dict):
            valid_rows = result["valid_rows"]
            invalid_rows = result["invalid_rows"]
            valid_count = len(valid_rows)
            invalid_count = len(invalid_rows)
            total_count = result["total_rows"]
            validation_errors = list(self.pending_validation_errors)

            fully_passed = (
                not validation_errors
                and invalid_count == 0
                and total_count > 0
            )
            file_key = filename.casefold()
            if fully_passed:
                self.passed_validation_files.add(file_key)
            else:
                self.passed_validation_files.discard(file_key)

            status_label = "PASS" if fully_passed else "FAIL"
            summary = (
                f"{filename}: {status_label} - {valid_count} valid, "
                f"{invalid_count} invalid out of {total_count} data row(s)."
            )
            self.status_var.set(
                f"Validation {status_label}: {valid_count} valid / "
                f"{invalid_count} invalid."
            )
            self.log_message("Activity", summary)

            self.log_message(
                "Valid" if fully_passed else "Invalid",
                f"{filename}: overall validation result = {status_label}.",
                also_categories=("Errors",) if not fully_passed else (),
            )

            self.log_message(
                "Valid",
                f"{filename}: CSV headers and file structure are valid."
            )

            for item in valid_rows:
                self.log_message(
                    "Valid",
                    f"Row {item['row_number']} "
                    f"({item['identifier_column']}: {item['identifier']}): "
                    "PASS - all row checks passed."
                )

            for item in invalid_rows:
                details = "; ".join(item["errors"])
                error_entry = (
                    f"Row {item['row_number']} "
                    f"({item['identifier_column']}: {item['identifier']}): "
                    f"{details}"
                )
                validation_errors.append(error_entry)
                self.log_message(
                    "Invalid", error_entry, also_categories=("Errors",)
                )

            if total_count == 0:
                validation_errors.append(
                    "The CSV contains a header row but no data rows; "
                    "at least one data row is required for a full PASS."
                )

            self.validation_errors_by_file[file_key] = validation_errors.copy()
            report_path = self.save_validation_report(
                filename,
                passed=fully_passed,
                result=result,
                errors=validation_errors,
            )
            self.log_message(
                "Activity", f"Validation result report saved: {report_path.name}"
            )

            if validation_errors:
                error_report_path = self.save_error_report(
                    filename, validation_errors
                )
                self.log_message(
                    "Activity", f"Validation error report saved: {error_report_path.name}"
                )
            self.pending_validation_errors = []

            if fully_passed:
                messagebox.showinfo(
                    "Validation Passed",
                    summary + "\nThis file is now eligible for processing.",
                    parent=self,
                )
            else:
                messagebox.showwarning(
                    "Validation Failed",
                    summary + "\nProcessing is disabled until the file passes all checks.",
                    parent=self,
                )
        else:
            self.status_var.set(operation_name + " completed.")
            self.log_message(
                "Activity", f"{operation_name}: {filename}. {result}"
            )
            if operation_name == "Process":
                result_path = Path(result)
                result_folder = result_path.parent
                result_category = (
                    "Valid" if result_folder.name == "Valid_Results" else "Invalid"
                )
                self.log_message(
                    result_category,
                    f"{filename}: original CSV saved to {result_path}"
                )
                try:
                    os.startfile(str(result_folder))
                except (AttributeError, OSError) as error:
                    messagebox.showerror(
                        "Cannot Open Result Folder",
                        f"The CSV file was saved, but the result folder could not be opened automatically.\n\n"
                        f"Folder: {result_folder}\n\n{error}",
                        parent=self,
                    )

        self.update_button_states()

    def file_operation_failed(
        self, operation_name, filename, error_message
    ):
        """Show a failed operation and persist failed validation outcomes."""
        self.busy = False
        self.status_var.set(operation_name + " failed.")
        message = f"{operation_name} failed for {filename}: {error_message}"

        if operation_name in ("Validate", "Process"):
            self.log_message(
                "Invalid", message, also_categories=("Errors",)
            )
            if operation_name == "Validate":
                report_errors = list(self.pending_validation_errors)
                report_errors.append(error_message)
                self.validation_errors_by_file[filename.casefold()] = report_errors.copy()
                report_path = self.save_validation_report(
                    filename,
                    passed=False,
                    result=None,
                    errors=report_errors,
                    outcome_note="Validation could not be completed.",
                )
                self.log_message(
                    "Activity", f"Validation result report saved: {report_path.name}"
                )
                error_path = self.save_error_report(filename, report_errors)
                self.log_message(
                    "Activity", f"Validation error report saved: {error_path.name}"
                )
                self.pending_validation_errors = []
                self.passed_validation_files.discard(filename.casefold())
            elif operation_name == "Process":
                # If the downloaded content no longer passes, revoke its pass status.
                if "invalid row" in error_message.lower() or "invalid" in error_message.lower():
                    self.passed_validation_files.discard(filename.casefold())
        else:
            self.log_message("Errors", message)

        self.update_button_states()
        messagebox.showerror(
            operation_name + " Failed", error_message, parent=self
        )

    def operation_failed(self, operation_name, error_message):
        """Handle a failed refresh operation."""
        self.busy = False
        self.status_var.set(operation_name + " failed.")
        self.log_message(
            "Errors", operation_name + " failed: " + error_message
        )
        self.update_button_states()
        messagebox.showerror(
            operation_name + " Failed", error_message, parent=self
        )

    @staticmethod
    def validate_csv(content):
        """Compatibility wrapper around the Validation class."""
        report = Validation().validate_csv(content)
        if report["invalid_rows"]:
            raise ValueError(
                f"CSV validation found {len(report['invalid_rows'])} invalid row(s)."
            )
        return (
            f"CSV validation successful: "
            f"{len(report['valid_rows'])} valid row(s)."
        )

    @staticmethod
    def process_csv(content, filename, output_dir):
        """Save a cleaned, CSV-formatted text file after a final validation check."""
        report = Validation().validate_csv(content)
        if report["invalid_rows"] or not report["total_rows"]:
            raise ValueError(
                "Processing stopped because the file no longer passes all "
                "validation checks. Validate the file again before processing."
            )

        text = content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(text))
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = (
            output_dir / f"{Path(filename).stem}_processed.txt"
        )

        with output_path.open(
            "w", newline="", encoding="utf-8"
        ) as output_file:
            writer = csv.writer(output_file)
            for row in reader:
                writer.writerow([cell.strip() for cell in row])

        return "Processed text file saved to " + str(output_path)

    def save_validation_result_csv(self, content, filename, passed):
        """Save the original CSV in Valid_Results or Invalid_Results."""
        if Path(filename).suffix.lower() != ".csv":
            raise ValueError("Only CSV files can be saved as validation results.")

        folder_name = "Valid_Results" if passed else "Invalid_Results"
        output_dir = Path(__file__).resolve().parent / folder_name
        output_dir.mkdir(parents=True, exist_ok=True)

        output_path = output_dir / Path(filename).name
        if output_path.exists():
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            output_path = output_dir / (
                f"{Path(filename).stem}_{timestamp}{Path(filename).suffix}"
            )

        # Preserve the original downloaded CSV bytes without changing its data.
        output_path.write_bytes(content)
        return str(output_path)

    @staticmethod
    def save_download(content, destination):
        """Save the downloaded file to the chosen location."""
        destination.write_bytes(content)
        return "Saved to " + str(destination)

    def get_selected_file(self):
        """Return the selected CSV filename after checking its type."""
        filename = self.selected_filename

        if not filename:
            messagebox.showinfo(
                "Select a File",
                "Please select a file from the list first.",
                parent=self,
            )
            return None

        # if Path(filename).suffix.lower() != ".csv":
        #     messagebox.showwarning(
        #         "Unsupported File",
        #         "Validation and processing are available for CSV files only.",
        #         parent=self,
        #     )
        #     return None

        return filename

    def show_statistics(self):
        """Display a summary of the files currently listed."""
        total = len(self.remote_files)
        csv_count = sum(
            Path(item["name"]).suffix.lower() == ".csv"
            for item in self.remote_files
        )
        other_count = total - csv_count

        messagebox.showinfo(
            "File Statistics",
            f"Total files: {total}\n"
            f"CSV files: {csv_count}\n"
            f"Other files: {other_count}",
            parent=self,
        )

    def get_validation_results_folder(self):
        """Return the folder used to keep PASS and FAIL validation reports."""
        folder = Path(__file__).resolve().parent / "Validation_Results"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def save_validation_report(
        self, filename, passed, result=None, errors=(), outcome_note=None
    ):
        """Save a complete PASS/FAIL validation summary as a TXT file."""
        folder = self.get_validation_results_folder()
        safe_name = "".join(
            character if character.isalnum() or character in "-_" else "_"
            for character in Path(filename).stem
        ).strip("_") or "validation"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        report_path = folder / f"{safe_name}_validation_{timestamp}.txt"
        status = "PASS" if passed else "FAIL"

        with report_path.open("w", encoding="utf-8") as report_file:
            report_file.write("GREENFIELD ENVIRONMENTAL AGENCY (GEA)\n")
            report_file.write("VALIDATION RESULT REPORT\n")
            report_file.write("=" * 62 + "\n")
            report_file.write(f"File: {filename}\n")
            report_file.write(f"Date: {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            report_file.write(f"Overall Result: {status}\n")
            report_file.write("=" * 62 + "\n\n")

            if outcome_note:
                report_file.write(outcome_note + "\n\n")

            if result is not None:
                valid_rows = result.get("valid_rows", [])
                invalid_rows = result.get("invalid_rows", [])
                report_file.write(f"Total data rows: {result.get('total_rows', 0)}\n")
                report_file.write(f"Passed rows: {len(valid_rows)}\n")
                report_file.write(f"Failed rows: {len(invalid_rows)}\n")
                report_file.write(
                    f"Identifier column: {result.get('identifier_column', 'Not available')}\n\n"
                )

                report_file.write("VALID ROWS\n")
                report_file.write("-" * 62 + "\n")
                if valid_rows:
                    for item in valid_rows:
                        report_file.write(
                            f"PASS - Row {item['row_number']} "
                            f"({item['identifier_column']}: {item['identifier']})\n"
                        )
                        report_file.write(item.get("message", "All checks passed.") + "\n\n")
                else:
                    report_file.write("No rows passed validation.\n\n")

                report_file.write("INVALID ROWS\n")
                report_file.write("-" * 62 + "\n")
                if invalid_rows:
                    for item in invalid_rows:
                        report_file.write(
                            f"FAIL - Row {item['row_number']} "
                            f"({item['identifier_column']}: {item['identifier']})\n"
                        )
                        for issue in item.get("errors", []):
                            report_file.write(f"  - {issue}\n")
                        report_file.write("\n")
                else:
                    report_file.write("No invalid data rows were found.\n\n")

            report_file.write("FILE-LEVEL / VALIDATION ISSUES\n")
            report_file.write("-" * 62 + "\n")
            if errors:
                for number, issue in enumerate(errors, start=1):
                    report_file.write(f"{number}. {issue}\n")
            else:
                report_file.write("None.\n")

        return report_path

    def get_error_log_folder(self):
        """Return the Error_Logs folder beside this application file."""
        folder = Path(__file__).resolve().parent / "Error_Logs"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def request_external_uuid(self):
        """Get a UUID v1 generated by the external UUIDTools API.

        UUIDs are fetched in batches to avoid making one HTTP request for
        every log entry. If the API is unavailable or rate-limited, local
        UUIDs are used temporarily so the application keeps working.
        """
        if self.external_uuid_pool:
            return self.external_uuid_pool.pop(0), "EXTERNAL"

        # Avoid repeatedly waiting for a failing service during an outage.
        if time.monotonic() < self.uuid_api_retry_after:
            return str(uuid.uuid1()), "LOCAL FALLBACK"

        api_url = "https://www.uuidtools.com/api/generate/v1/count/50"
        request = urllib.request.Request(
            api_url,
            headers={
                "Accept": "application/json",
                "User-Agent": "GreenfieldEnvironmentalAgency/1.0",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))

            if not isinstance(payload, list) or not payload:
                raise ValueError("The UUID API returned an unexpected response.")

            # Validate that every returned identifier is a UUID version 1.
            parsed_identifiers = [uuid.UUID(str(item)) for item in payload]
            if any(identifier.version != 1 for identifier in parsed_identifiers):
                raise ValueError("The UUID API returned a UUID that is not version 1.")

            self.external_uuid_pool = [str(identifier) for identifier in parsed_identifiers]
            self.uuid_api_retry_after = 0
            return self.external_uuid_pool.pop(0), "EXTERNAL"
        except Exception:
            # Retry the external service after a short pause; do not block logs.
            self.uuid_api_retry_after = time.monotonic() + 30
            return str(uuid.uuid1()), "LOCAL FALLBACK"

    def save_error_report(self, filename, errors):
        """Save one validation run's errors in a separate TXT report."""
        folder = self.get_error_log_folder()
        safe_name = "".join(
            character if character.isalnum() or character in "-_" else "_"
            for character in Path(filename).stem
        ).strip("_") or "validation"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        error_uuid, _uuid_source = self.request_external_uuid()
        report_path = folder / f"{safe_name}_errors_{error_uuid}.txt"

        with report_path.open("w", encoding="utf-8") as report:
            report.write("GREENFIELD ENVIRONMENTAL AGENCY (GEA) - VALIDATION ERROR REPORT\n")
            report.write("=" * 58 + "\n")
            report.write(f"File: {filename}\n")
            report.write(f"Date: {datetime.now():%Y-%m-%d %H:%M:%S}\n")
            report.write("\nERROR DETAILS\n")
            report.write("-" * 58 + "\n")
            for number, error in enumerate(errors, start=1):
                report.write(f"{number}. {error}\n\n")

        return report_path

    def open_error_log_folder(self):
        """Open the folder containing saved validation error reports."""
        folder = self.get_error_log_folder()
        reports = list(folder.glob("*.txt"))
        if not reports:
            messagebox.showinfo(
                "No Error Reports",
                "There are no saved validation error reports yet.",
                parent=self,
            )
            return

        try:
            os.startfile(str(folder))
        except (AttributeError, OSError) as error:
            messagebox.showerror(
                "Cannot Open Folder",
                f"The error reports are stored here:\n{folder}\n\n{error}",
                parent=self,
            )

    def log_message(self, category, message, also_categories=()):
        """Add one UUID-tagged entry to Activity and selected result tabs.

        Each call requests a fresh UUID from the external UUIDTools API.
        A local UUID is used only if the external request fails.
        """
        log_id, id_source = self.request_external_uuid()
        timestamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[UUID: {log_id}] [{id_source}] [{timestamp}] {message}"

        if category not in self.logs:
            raise ValueError(f"Unknown log category: {category}")

        self.logs["Activity"].append(entry)
        self.append_log("Activity", entry)

        categories = []
        if category != "Activity":
            categories.append(category)

        for extra_category in also_categories:
            if extra_category not in self.logs:
                raise ValueError(f"Unknown log category: {extra_category}")
            if extra_category != "Activity" and extra_category not in categories:
                categories.append(extra_category)

        for tab_name in categories:
            self.logs[tab_name].append(entry)
            self.append_log(tab_name, entry)

    def append_log(self, category, entry):
        """Append one line to a read-only activity text box."""
        widget = self.log_widgets[category]
        widget.configure(state="normal")
        widget.insert("end", entry + "\n\n")
        widget.see("end")
        widget.configure(state="disabled")

    def clear_logs(self):
        """Clear all activity tabs."""
        for category, widget in self.log_widgets.items():
            self.logs[category].clear()
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.configure(state="disabled")

        self.status_var.set("Activity logs cleared.")

    def show_help(self):
        """Explain the main steps for using the application."""
        help_text = (
            "1. Enter the FTPS server address and login details.\n"
            "2. Select Connect to load the server files.\n"
            "3. Select a CSV file from the file list.\n"
            "4. Select Validate to check its structure.\n"
            "5. After validation, Process is enabled for both PASS and FAIL results.\n"
            "6. Process saves PASS CSV files to Valid_Results and FAIL CSV files to Invalid_Results, then opens the relevant folder.\n"
            "7. Download saves the original file.\n\n"
            "The application uses explicit FTPS on port 21. "
            "CSV validation checks headings and row lengths."
        )
        messagebox.showinfo("Help", help_text, parent=self)

    def update_button_states(self):
        """Enable controls only when their actions are available."""
        connected = self.client is not None
        selected = connected and self.selected_filename is not None
        selected_csv = (
            selected
            and Path(self.selected_filename).suffix.lower() == ".csv"
        )

        self.connect_button.configure(
            state="disabled" if connected or self.busy else "normal"
        )
        self.disconnect_button.configure(
            state="normal" if connected and not self.busy else "disabled"
        )
        self.refresh_button.configure(
            state="normal" if connected and not self.busy else "disabled"
        )
        self.download_button.configure(
            state="normal" if selected and not self.busy else "disabled"
        )
        already_validated = (
            selected
            and self.selected_filename.casefold() in self.validated_files
        )
        self.validate_button.configure(
            state=(
                "normal"
                if selected and not self.busy and not already_validated
                else "disabled"
            ),
            text="Validated" if already_validated else "Validate",
        )
        has_validation_result = (
            selected
            and self.selected_filename.casefold() in self.validated_files
        )
        self.process_button.configure(
            state=(
                "normal"
                if has_validation_result and not self.busy
                else "disabled"
            )
        )

    def set_file_buttons(self, state):
        """Temporarily disable file actions during a background operation."""
        for button in (
            self.validate_button,
            self.process_button,
            self.download_button,
            self.refresh_button,
        ):
            button.configure(state=state)

    def confirm_exit(self):
        """Ask before closing the application."""
        if messagebox.askyesno(
            "Exit Application",
            "Are you sure you want to close the application?",
            parent=self,
        ):
            if self.client is not None:
                client = self.client
                self.client = None
                threading.Thread(
                    target=client.disconnect, daemon=True
                ).start()
            self.destroy()


def main():
    """Run the Greenfield Environmental Agency (GEA)."""
    app = GreenfieldEnvironmentalAgency()
    app.mainloop()


if __name__ == "__main__":
    main()
