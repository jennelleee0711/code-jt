"""Tkinter desktop interface for MIDI Music Analyzer."""

import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from analyzer import analyze_midi


class MidiAnalyzerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("MIDI Music Analyzer")
        self.root.geometry("850x600")
        self._configure_style()
        self.file_path = None

        toolbar = tk.Frame(root, background="#f4f6f8", padx=12, pady=12)
        toolbar.pack(fill="x")

        self.choose_button = tk.Button(
            toolbar,
            text="Choose MIDI file...",
            command=self.choose_file,
            background="#dbeafe",
            foreground="#12345a",
            activebackground="#bfdbfe",
            activeforeground="#12345a",
            disabledforeground="#6b7280",
            relief="raised",
            borderwidth=1,
            padx=12,
            pady=7,
            font=("Helvetica", 13, "bold"),
        )
        self.choose_button.pack(side="left")

        self.file_label = tk.Label(
            toolbar,
            text="No file selected",
            background="#f4f6f8",
            foreground="#17212b",
            font=("Helvetica", 13),
        )
        self.file_label.pack(side="left", padx=12, fill="x", expand=True)

        self.analyze_button = tk.Button(
            toolbar,
            text="Analyze",
            command=self.start_analysis,
            state="disabled",
            background="#dbeafe",
            foreground="#12345a",
            activebackground="#bfdbfe",
            activeforeground="#12345a",
            disabledforeground="#6b7280",
            relief="raised",
            borderwidth=1,
            padx=12,
            pady=7,
            font=("Helvetica", 13, "bold"),
        )
        self.analyze_button.pack(side="right")

        self.status = tk.Label(
            root,
            text="Choose a .mid or .midi file to begin.",
            background="#f4f6f8",
            foreground="#17212b",
            padx=12,
            pady=8,
            anchor="w",
            font=("Helvetica", 12),
        )
        self.status.pack(fill="x")

        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self.overview = self._text_tab("Overview")
        self.notes = self._text_tab("Notes used")
        self.chord_tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(self.chord_tab, text="Chords")
        self.chord_table = ttk.Treeview(
            self.chord_tab,
            columns=("time", "chord", "duration", "notes"),
            show="headings",
        )
        for column, heading, width in (
            ("time", "Time", 100),
            ("chord", "Chord", 180),
            ("duration", "Duration", 110),
            ("notes", "Notes sounding", 380),
        ):
            self.chord_table.heading(column, text=heading)
            self.chord_table.column(column, width=width, anchor="w")
        scrollbar = ttk.Scrollbar(
            self.chord_tab, orient="vertical", command=self.chord_table.yview
        )
        self.chord_table.configure(yscrollcommand=scrollbar.set)
        self.chord_table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def _configure_style(self):
        # Tk's macOS Aqua theme can inherit dark appearance while its controls
        # retain dark-mode colors, making labels and buttons effectively vanish.
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.root.configure(background="#f4f6f8")
        style.configure("TFrame", background="#f4f6f8")
        style.configure(
            "TLabel",
            background="#f4f6f8",
            foreground="#17212b",
            font=("Helvetica", 13),
        )
        style.configure(
            "TButton",
            background="#dbeafe",
            foreground="#12345a",
            padding=(12, 7),
            font=("Helvetica", 13, "bold"),
        )
        style.map(
            "TButton",
            background=[("active", "#bfdbfe"), ("disabled", "#e5e7eb")],
            foreground=[("disabled", "#6b7280")],
        )
        style.configure(
            "TNotebook",
            background="#f4f6f8",
            borderwidth=0,
            tabmargins=(4, 6, 4, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background="#e2e8f0",
            foreground="#263445",
            padding=(14, 8),
            font=("Helvetica", 12, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", "#ffffff"), ("active", "#dbeafe")],
            foreground=[("selected", "#12345a")],
        )
        style.configure(
            "Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#17212b",
            rowheight=28,
            font=("Helvetica", 12),
        )
        style.configure(
            "Treeview.Heading",
            background="#e2e8f0",
            foreground="#17212b",
            font=("Helvetica", 12, "bold"),
        )
        style.map("Treeview", background=[("selected", "#bfdbfe")])

    def _text_tab(self, title):
        frame = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(frame, text=title)
        text = tk.Text(
            frame,
            wrap="word",
            padx=8,
            pady=8,
            state="disabled",
            background="#ffffff",
            foreground="#17212b",
            insertbackground="#17212b",
            selectbackground="#bfdbfe",
            font=("Helvetica", 13),
            relief="flat",
        )
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        return text

    def choose_file(self):
        path = filedialog.askopenfilename(
            title="Choose a MIDI file",
            filetypes=[("MIDI files", "*.mid *.midi"), ("All files", "*")],
        )
        if path:
            self.file_path = path
            self.file_label.configure(text=path.split("/")[-1])
            self.analyze_button.configure(state="normal")
            self.status.configure(text="Ready to analyze.")

    def start_analysis(self):
        if not self.file_path:
            return
        self.choose_button.configure(state="disabled")
        self.analyze_button.configure(state="disabled")
        self.status.configure(text="Analyzing MIDI file…")
        threading.Thread(target=self._analyze_in_background, daemon=True).start()

    def _analyze_in_background(self):
        try:
            result = analyze_midi(self.file_path)
        except Exception as error:
            self.root.after(0, self._show_error, str(error))
            return
        self.root.after(0, self._show_results, result)

    def _show_error(self, message):
        self.choose_button.configure(state="normal")
        self.analyze_button.configure(state="normal")
        self.status.configure(text="Analysis could not be completed.")
        messagebox.showerror(
            "MIDI analysis error",
            f"Could not analyze this MIDI file.\n\n{message}",
            parent=self.root,
        )

    @staticmethod
    def _set_text(widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def _show_results(self, result):
        best, *alternatives = result["keys"]
        alternatives_text = "\n".join(
            f"  {index}. {item['root_name']} {item['mode']} "
            f"(match score {item['score']:.3f})"
            for index, item in enumerate(alternatives[:4], start=2)
        )
        close = (
            len(alternatives) > 0
            and best["score"] - alternatives[0]["score"] < 0.08
        )
        overview = (
            f"Most likely key and mode\n"
            f"{best['root_name']} {best['mode']}\n"
            f"Scale: {', '.join(best['scale'])}\n"
            f"Match score: {best['score']:.3f}\n\n"
            f"Other possible keys and modes\n{alternatives_text or 'None'}\n\n"
            f"Interpretation: {'The top results are close, so the key/mode is ambiguous.' if close else 'The top result scored higher than the alternatives, but this is an estimate.'}\n\n"
            f"Pitch classes used: {', '.join(result['pitch_classes'])}\n"
            f"Chord events found: {len(result['chords'])}\n\n"
            "The estimate is based on note durations and scale-note evidence. "
            "Modal identification is inherently uncertain, especially for short "
            "or chromatic passages."
        )
        self._set_text(self.overview, overview)

        notes_text = (
            f"Distinct note pitches found: {len(result['notes'])}\n\n"
            "Note\tOccurrences\n"
            + "\n".join(
                f"{item['name']}\t{item['count']}"
                for item in result["notes"]
            )
        )
        self._set_text(self.notes, notes_text)

        for row in self.chord_table.get_children():
            self.chord_table.delete(row)
        for item in result["chords"]:
            self.chord_table.insert(
                "",
                "end",
                values=(
                    f"{item['seconds']:.2f} s",
                    item["name"],
                    f"{item['duration']:.2f} s",
                    ", ".join(item["notes"]),
                ),
            )

        self.choose_button.configure(state="normal")
        self.analyze_button.configure(state="normal")
        self.status.configure(text="Analysis complete.")


def main():
    root = tk.Tk()
    MidiAnalyzerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
