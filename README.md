# MIDI Music Analyzer

A beginner-friendly desktop app that opens a MIDI file and estimates its key and
mode, lists the pitches used, and displays detected chords with approximate
timestamps. It can read multi-track MIDI files.

## What each file does

- `app.py` creates the Qt window, file picker, playback controls, and result tabs.
- `analyzer.py` reads the melody and estimates its key/mode, existing chords,
  and scale-based chord suggestions.
- `requirements.txt` lists the Python libraries the project needs.
- `test_analyzer.py` checks the analyzer with a small generated MIDI example.
- `.gitignore` keeps the local Python environment and cache files out of Git.

## Requirements

- macOS and Python 3.9 or newer
- Visual Studio Code (optional, but useful for editing)
- The project installs its desktop interface and audio libraries from
  `requirements.txt`; no separate Tk installation is needed.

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

5. Install the project libraries:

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
   **Analyze**. The results appear in the Overview, Notes used, Chord
   suggestions, and Chords tabs.
   The Chords tab displays 50 events per page; use **Next** and **Previous**
   to navigate larger analyses. The chord suggestions table is also paged to
   keep the window responsive.
9. In **Chord suggestions**, select a chord from the menu in each measure.
   Click **Choose a theory-based progression** to let the app balance melody
   fit, shared tones, tonic resolution, and familiar cadences; the advice below
   the table explains the selected progression. This is a starting point, not
   a single objectively correct answer.
10. In the suggestion table, use **Play chord** to turn accompaniment on or
    off for each measure, and **Pattern** to choose a sustained chord, a
    half-measure, a short opening hit, or two evenly spaced hits. These
    patterns follow musical beat positions and the MIDI tempo, including tempo
    changes within a measure. Melody notes continue independently; chords are
    not added on every melody note. Leave
    **Add selected chords** checked, then click **Play melody** to hear the
    selected placement. Use **Playback tempo** to scale the source tempo map
    for both melody and chords while preserving its tempo changes. Turn on
    **Metronome click** to hear quarter-note beats. Uncheck **Add selected
    chords** for melody alone. Playback preparation runs
    in the background after analysis and whenever you change chord choices.
    Wait for **Play melody** to become enabled, then click it; playback starts
    from the prepared audio without rendering on the click. Click **Stop** to
    end playback.
    The label above the table updates the key, mode, and scale estimate using
    the melody and enabled, selected chords. It also lists other plausible
    interpretations; changing a chord, its rhythm, or whether it plays updates
    that estimate.
11. Choose a format from **Export as** and click **Save...**. The MIDI options
    write either the melody with selected chords or chords only. The **MIDI +
    WAV** options create both files with the same melody/chord choice. The WAV
    contains the app's piano-like audio and imports as sound in any DAW; the
    MIDI stays editable but needs an instrument assigned in the DAW. Both use
    the selected tempo and include the metronome if **Metronome click** is on.
    Choose **Music sheet — melody + selected chords (MusicXML)** for a score
    file that can be opened in notation software such as MuseScore. All exports
    follow each measure's selected chord, play toggle, and rhythm pattern.
12. The status line shows the current analysis or playback step. If analysis
    or playback fails, the app displays the error and saves diagnostic details
    to `midi_analyzer.log` in this project folder.
    If the status says playback started but you hear nothing, check the macOS
    volume and **System Settings → Sound → Output**. The app plays through the
    Mac's currently selected output device and refreshes that system-default
    route each time you press **Play melody**.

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
- Suggested chords are triads built from the estimated melody scale and ranked
  by how much of each measure's melody they support, with a small preference
  for chords whose root or third is emphasized. The theory-based progression
  pick additionally considers shared chord tones, a tonic ending, and common
  major- or minor-key cadences. Such conventions are less definitive for modes,
  and these guidelines cannot account for every style or musical context.
- Playback synthesizes the melody notes and selected chords into a temporary
  piano-like audio file, then plays that file through pygame. This avoids
  depending on a MIDI soundfont or system MIDI synthesizer. Audio uses the
  current macOS default output, so select AirPods or another connected device
  in **System Settings → Sound → Output**. Playback progress follows the audio
  player's clock. Accompaniment hits use the source MIDI tempo map, so tempo
  changes keep the chords aligned to the melody's beats.
- MIDI exports contain editable note and tempo data, not recorded instrument
  audio. Use the paired WAV export to hear the app's piano-like sound in a DAW
  without loading a virtual instrument.
- The displayed harmony estimate combines duration-weighted melody notes and
  the chord tones actually selected for enabled measures. Close alternatives
  are shown because a melody and its accompaniment can support multiple
  reasonable interpretations.
- MIDI files can encode ambiguous or unusual events. Percussion is not used for
  key estimation, and the app is intended as an analysis aid rather than a
  substitute for listening or score study.
