"""tkinter desktop app for KMZ/KML parsing and Excel export."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from export import export_to_excel, extended_data_keys
from kmz_parser import (
    KmlImportResult,
    KmlTreeNode,
    STANDARD_COLUMNS,
    iter_tree_nodes,
    parse_kml_file,
    parse_kmz_file,
    placemarks_under_nodes,
)

CHECKED = "\u2611"
UNCHECKED = "\u2610"

DEFAULT_COLUMNS = {"name", "latitude", "longitude"}


class KmzParserApp:
    """Main application window for KMZ/KML export."""

    def __init__(self, root: tk.Tk) -> None:
        """Initialize widgets and application state.

        Args:
            root: Root tkinter window.
        """
        self.root = root
        self.root.title("KMZ Parser")
        self.root.geometry("960x680")
        self.root.minsize(760, 520)

        self.import_result: Optional[KmlImportResult] = None
        self.node_selection: dict[str, bool] = {}
        self.item_to_node_id: dict[str, str] = {}
        self.column_vars: dict[str, tk.BooleanVar] = {}
        self.extended_column_vars: dict[str, tk.BooleanVar] = {}

        self._build_widgets()

    def _build_widgets(self) -> None:
        """Create and lay out all UI widgets."""
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        path_frame = ttk.Frame(self.root, padding=(10, 10, 10, 0))
        path_frame.grid(row=0, column=0, sticky="ew")
        path_frame.columnconfigure(1, weight=1)

        ttk.Label(path_frame, text="KMZ/KML file:").grid(row=0, column=0, sticky="w")
        self.path_var = tk.StringVar()
        ttk.Entry(path_frame, textvariable=self.path_var).grid(
            row=0, column=1, sticky="ew", padx=(8, 8)
        )
        ttk.Button(path_frame, text="Browse...", command=self._browse_file).grid(
            row=0, column=2, padx=(0, 8)
        )
        ttk.Button(path_frame, text="Load", command=self._load_file).grid(row=0, column=3)

        content = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        content.grid(row=1, column=0, sticky="nsew", padx=10, pady=10)

        tree_frame = ttk.LabelFrame(content, text="KML Structure", padding=8)
        content.add(tree_frame, weight=3)
        tree_frame.rowconfigure(1, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        tree_controls = ttk.Frame(tree_frame)
        tree_controls.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(tree_controls, text="Select All", command=self._select_all_nodes).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(tree_controls, text="Clear", command=self._clear_node_selection).pack(
            side=tk.LEFT
        )
        ttk.Label(
            tree_controls,
            text="Double-click Include to toggle. Folder selection exports all child placemarks.",
        ).pack(side=tk.LEFT, padx=(12, 0))

        tree_container = ttk.Frame(tree_frame)
        tree_container.grid(row=1, column=0, sticky="nsew")
        tree_container.rowconfigure(0, weight=1)
        tree_container.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            tree_container,
            columns=("include", "type", "name"),
            show="headings",
            selectmode="extended",
        )
        self.tree.heading("include", text="Include")
        self.tree.heading("type", text="Type")
        self.tree.heading("name", text="Name")
        self.tree.column("include", width=70, anchor="center", stretch=False)
        self.tree.column("type", width=90, anchor="w", stretch=False)
        self.tree.column("name", width=320, anchor="w", stretch=True)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", self._on_tree_double_click)

        tree_scroll = ttk.Scrollbar(tree_container, orient=tk.VERTICAL, command=self.tree.yview)
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=tree_scroll.set)

        columns_frame = ttk.LabelFrame(content, text="Export Columns", padding=8)
        content.add(columns_frame, weight=2)
        columns_frame.rowconfigure(0, weight=1)
        columns_frame.columnconfigure(0, weight=1)

        self.columns_canvas = tk.Canvas(columns_frame, highlightthickness=0)
        self.columns_canvas.grid(row=0, column=0, sticky="nsew")
        columns_scroll = ttk.Scrollbar(
            columns_frame, orient=tk.VERTICAL, command=self.columns_canvas.yview
        )
        columns_scroll.grid(row=0, column=1, sticky="ns")
        self.columns_canvas.configure(yscrollcommand=columns_scroll.set)

        self.columns_inner = ttk.Frame(self.columns_canvas)
        self.columns_window = self.columns_canvas.create_window(
            (0, 0), window=self.columns_inner, anchor="nw"
        )
        self.columns_inner.bind(
            "<Configure>",
            lambda _event: self.columns_canvas.configure(
                scrollregion=self.columns_canvas.bbox("all")
            ),
        )
        self.columns_canvas.bind(
            "<Configure>",
            lambda event: self.columns_canvas.itemconfigure(
                self.columns_window, width=event.width
            ),
        )

        self._build_column_checkboxes()

        footer = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)

        self.status_var = tk.StringVar(value="Select a KMZ or KML file to begin.")
        ttk.Label(footer, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        ttk.Button(footer, text="Export to Excel...", command=self._export).grid(
            row=0, column=1, sticky="e"
        )

    def _build_column_checkboxes(self) -> None:
        """Create standard export column checkboxes."""
        for widget in self.columns_inner.winfo_children():
            widget.destroy()

        self.column_vars.clear()
        self.extended_column_vars.clear()

        ttk.Label(self.columns_inner, text="Standard fields").grid(
            row=0, column=0, sticky="w", pady=(0, 4)
        )
        for index, column in enumerate(STANDARD_COLUMNS, start=1):
            var = tk.BooleanVar(value=column in DEFAULT_COLUMNS)
            self.column_vars[column] = var
            ttk.Checkbutton(
                self.columns_inner,
                text=column,
                variable=var,
            ).grid(row=index, column=0, sticky="w")

        self.extended_label_row = len(STANDARD_COLUMNS) + 1
        self.extended_header = ttk.Label(self.columns_inner, text="Extended Data")
        self.extended_header.grid(row=self.extended_label_row, column=0, sticky="w", pady=(12, 4))
        self.extended_header.grid_remove()

        self.extended_placeholder = ttk.Label(
            self.columns_inner,
            text="Load a file to discover ExtendedData fields.",
            foreground="#666666",
        )
        self.extended_placeholder.grid(row=self.extended_label_row + 1, column=0, sticky="w")

    def _browse_file(self) -> None:
        """Open a native file picker for KMZ/KML files."""
        selected = filedialog.askopenfilename(
            title="Select KMZ or KML file",
            filetypes=[
                ("KMZ/KML files", "*.kmz *.kml"),
                ("KMZ files", "*.kmz"),
                ("KML files", "*.kml"),
                ("All files", "*.*"),
            ],
        )
        if selected:
            self.path_var.set(selected)

    def _load_file(self) -> None:
        """Parse the selected KMZ/KML file and populate the tree."""
        path_text = self.path_var.get().strip()
        if not path_text:
            messagebox.showwarning("No file", "Enter or browse to a KMZ or KML file path.")
            return

        path = Path(path_text)
        if not path.is_file():
            messagebox.showerror("File not found", f"File not found:\n{path}")
            return

        suffix = path.suffix.lower()
        try:
            if suffix == ".kmz":
                self.import_result = parse_kmz_file(str(path))
            elif suffix == ".kml":
                self.import_result = parse_kml_file(str(path))
            else:
                messagebox.showerror(
                    "Unsupported file",
                    "Only .kmz and .kml files are supported.",
                )
                return
        except ValueError as exc:
            messagebox.showerror("Parse error", str(exc))
            self.status_var.set("Failed to parse file.")
            return

        self._populate_tree()
        self._populate_extended_columns()
        placemark_count = len(self.import_result.records)
        folder_count = sum(
            1 for node in iter_tree_nodes(self.import_result.tree) if node.node_type == "folder"
        )
        self.status_var.set(
            f"Loaded {placemark_count} placemark(s) in {folder_count} folder(s) from {path.name}."
        )

    def _populate_tree(self) -> None:
        """Fill the tree view from the parsed KML hierarchy."""
        self.tree.delete(*self.tree.get_children())
        self.node_selection.clear()
        self.item_to_node_id.clear()

        if self.import_result is None:
            return

        for node in self.import_result.tree:
            self._insert_tree_node("", node)

        for item in self.tree.get_children():
            self.tree.item(item, open=True)

    def _insert_tree_node(self, parent_item: str, node: KmlTreeNode) -> None:
        """Recursively insert a KML tree node into the Treeview.

        Args:
            parent_item: Parent Treeview item id.
            node: KML node to insert.
        """
        self.node_selection[node.id] = node.node_type == "placemark"
        item_id = self.tree.insert(
            parent_item,
            tk.END,
            values=(
                CHECKED if self.node_selection[node.id] else UNCHECKED,
                node.node_type.capitalize(),
                node.name,
            ),
        )
        self.item_to_node_id[item_id] = node.id
        for child in node.children:
            self._insert_tree_node(item_id, child)

    def _on_tree_double_click(self, event: tk.Event) -> None:
        """Toggle include checkbox when the Include column is double-clicked."""
        region = self.tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        column = self.tree.identify_column(event.x)
        if column != "#1":
            return
        item_id = self.tree.identify_row(event.y)
        if not item_id:
            return
        self._toggle_node_item(item_id)

    def _toggle_node_item(self, item_id: str) -> None:
        """Toggle selection state for one tree item.

        Args:
            item_id: Treeview item id.
        """
        node_id = self.item_to_node_id.get(item_id)
        if node_id is None:
            return
        current = self.node_selection.get(node_id, False)
        self.node_selection[node_id] = not current
        values = list(self.tree.item(item_id, "values"))
        values[0] = CHECKED if not current else UNCHECKED
        self.tree.item(item_id, values=values)

    def _select_all_nodes(self) -> None:
        """Mark every tree node as included for export."""
        for item_id, node_id in self.item_to_node_id.items():
            self.node_selection[node_id] = True
            values = list(self.tree.item(item_id, "values"))
            values[0] = CHECKED
            self.tree.item(item_id, values=values)

    def _clear_node_selection(self) -> None:
        """Clear include selection on all tree nodes."""
        for item_id, node_id in self.item_to_node_id.items():
            self.node_selection[node_id] = False
            values = list(self.tree.item(item_id, "values"))
            values[0] = UNCHECKED
            self.tree.item(item_id, values=values)

    def _populate_extended_columns(self) -> None:
        """Add ExtendedData column checkboxes discovered in the loaded file."""
        for widget in self.columns_inner.grid_slaves(row=self.extended_label_row + 1):
            widget.destroy()

        if self.import_result is None:
            return

        keys = extended_data_keys(self.import_result.records.values())
        if not keys:
            self.extended_header.grid_remove()
            self.extended_placeholder.grid(
                row=self.extended_label_row + 1, column=0, sticky="w"
            )
            return

        self.extended_placeholder.grid_remove()
        self.extended_header.grid(row=self.extended_label_row, column=0, sticky="w", pady=(12, 4))

        for offset, key in enumerate(keys, start=1):
            var = tk.BooleanVar(value=False)
            self.extended_column_vars[key] = var
            ttk.Checkbutton(
                self.columns_inner,
                text=key,
                variable=var,
            ).grid(row=self.extended_label_row + offset, column=0, sticky="w")

    def _selected_node_ids(self) -> set[str]:
        """Return node ids currently marked for export."""
        return {node_id for node_id, selected in self.node_selection.items() if selected}

    def _selected_columns(self) -> list[str]:
        """Return export column names in display order."""
        columns: list[str] = []
        for column in STANDARD_COLUMNS:
            var = self.column_vars.get(column)
            if var is not None and var.get():
                columns.append(column)
        for key in sorted(self.extended_column_vars):
            var = self.extended_column_vars[key]
            if var.get():
                columns.append(key)
        return columns

    def _export(self) -> None:
        """Export selected placemarks and columns to Excel."""
        if self.import_result is None:
            messagebox.showwarning("No data", "Load a KMZ or KML file before exporting.")
            return

        selected_nodes = self._selected_node_ids()
        if not selected_nodes:
            messagebox.showwarning(
                "No nodes selected",
                "Select at least one Document, Folder, or Placemark to export.",
            )
            return

        columns = self._selected_columns()
        if not columns:
            messagebox.showwarning(
                "No columns selected",
                "Select at least one export column.",
            )
            return

        records = placemarks_under_nodes(
            self.import_result.tree,
            self.import_result.records,
            selected_nodes,
        )
        if not records:
            messagebox.showwarning(
                "No placemarks",
                "The selected nodes do not contain any placemarks.",
            )
            return

        output_path = filedialog.asksaveasfilename(
            title="Save Excel file",
            defaultextension=".xlsx",
            filetypes=[("Excel workbook", "*.xlsx")],
        )
        if not output_path:
            return

        try:
            export_to_excel(records, columns, output_path)
        except ValueError as exc:
            messagebox.showerror("Export failed", str(exc))
            self.status_var.set("Export failed.")
            return
        except OSError as exc:
            messagebox.showerror("Export failed", f"Could not write file:\n{exc}")
            self.status_var.set("Export failed.")
            return

        self.status_var.set(
            f"Exported {len(records)} placemark(s) to {Path(output_path).name}."
        )
        messagebox.showinfo(
            "Export complete",
            f"Saved {len(records)} placemark(s) to:\n{output_path}",
        )


def main() -> None:
    """Launch the KMZ Parser application."""
    root = tk.Tk()
    KmzParserApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
