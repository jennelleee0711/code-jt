# MIDI Music Analyzer

A beginner-friendly desktop app that opens a MIDI file and estimates its key and
mode, lists the pitches used, and displays detected chords with approximate
timestamps. It can read multi-track MIDI files.

## What each file does

- `app.py` creates the window, file picker, and result tabs.
- `analyzer.py` reads the MIDI and estimates keys, notes, and chords.
- `requirements.txt` lists the Python library the project needs.
- `test_analyzer.py` checks the analyzer with a small generated MIDI example.
- `.gitignore` keeps the local Python environment and cache files out of Git.

## Requirements

- macOS and Python 3.9 or newer
- Visual Studio Code (optional, but useful for editing)
- Tkinter, included with most standard macOS Python installations

Your current Python 3.9.6 is suitable for this project.

## Set up and run in VS Code

1. Open the project folder in VS Code.
2. Open **Terminal → New Terminal**.
3. Create a private Python environment for this project:

   ```bash
   python3 -m venv .venv
   ```

4. Activate it:

   ```bash
   source .venv/bin/activate
   ```

   You should see `(.venv)` at the start of the terminal prompt.

5. Install the music-analysis library:

   ```bash
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   ```

6. In VS Code, open the Command Palette with **Cmd+Shift+P**, choose
   **Python: Select Interpreter**, and select the interpreter inside this
   project's `.venv` folder.
7. Start the app from the VS Code terminal:

   ```bash
   python app.py
   ```

8. Click **Choose MIDI file…**, select a `.mid` or `.midi` file, then click
   **Analyze**. The results appear in the Overview, Notes used, and Chords tabs.

To run it again later, open the project terminal, activate `.venv` with
`source .venv/bin/activate`, and run `python app.py`.

## Run the built-in check

With `.venv` active, run:

```bash
python -m unittest
```

## How to read the results

- The key/mode result is an estimate based on duration-weighted note evidence:
  tonic, third, fifth, and mode-characteristic notes receive extra weight, and
  notes outside the candidate scale count against it. The app lists close
  alternatives rather than claiming certainty.
- Note counts count each occurrence read from the MIDI, including notes inside
  chord events. Enharmonic spellings (for example, C-sharp and D-flat) are
  treated as the same pitch during key estimation.
- Chord labels are estimated by music21 from the pitches sounding together.
  The timestamp is shown in seconds and follows tempo markings when available;
  otherwise, 120 quarter-note beats per minute is assumed. Chord inversions may
  appear in the chord symbol when music21 can identify them.
- MIDI files can encode ambiguous or unusual events. Percussion is not used for
  key estimation, and the app is intended as an analysis aid rather than a
  substitute for listening or score study.
