# MusicCSV Exporter

"Spotify and TuneMyMusic make my life hell and CV better"

A desktop app for Windows, macOS and Linux that scans the music on your computer and
exports a CSV file you can upload to [TuneMyMusic](https://www.tunemymusic.com/transfer/csv-to-spotify),
which then recreates your music as a playlist (or Liked Songs) in **Spotify**.

Your music files are only ever **read**, never modified or uploaded. Only the small CSV
file you export leaves your computer, and only when you choose to upload it.

> Independent tool, not affiliated with TuneMyMusic or Spotify.

## Features

- **Add music your way**: pick individual files, pick folders (with or without subfolders), or drag and drop.
- **Formats**: MP3, FLAC, M4A, WAV, AAC, OGG (plus Opus, OGA, AIFF).
- **Metadata** read with [Mutagen](https://mutagen.readthedocs.io): title, artist, album, album artist, track number, year, genre, ISRC, length, format and quality.
  WAV files with the common RIFF "INFO" tags are supported too.
- **Missing tags**: guesses title/artist from the file name (`Artist - Title`, `01 - Artist - Title`, `Artist_-_Title`, `(Official Video)` clutter removed, …).
  Optionally also guesses from `Artist/Album/Track` folder layouts. Guessed values are shown in *italics* so you can review them.
- **Editable table**: double-click any cell to fix it; sort, search, and filter by *missing title/artist*, *missing album*, *guessed*, *duplicates*, *unreadable*. Show or hide columns by right-clicking the header.
- **Bulk tools**: edit a field on many tracks at once, swap title/artist, remove tracks, undo removals.
- **Duplicate handling**: duplicates are highlighted live; a review dialog groups them and pre-selects the lower quality copies for removal.
- **Reliable export**: UTF-8 CSV in TuneMyMusic's layout, written to a temporary file, re-read and verified, then moved into place, so a failed export never destroys an existing file. Large libraries can be split into several files.
- **Built for big libraries**: scanning runs in a background thread with a progress bar and *Cancel*; the table is virtual (tested with 100,000 tracks).
- **Forgiving**: damaged or unreadable files are listed with a reason instead of stopping the scan.

## The CSV format

The file uses the same columns TuneMyMusic writes itself when you use its *Backup to file* feature:

```
Track name,Artist name,Album,Playlist name,Type,ISRC,Spotify - id
"Halo","Beyoncé","I Am... Sasha Fierce","My Local Music","Playlist","USSM10803800",""
```

| Column | What we write |
|---|---|
| Track name / Artist name | Required. TuneMyMusic matches mainly on these. |
| Album | Optional, improves matching. |
| Playlist name | The name you choose (or `Favorite Songs` in favorites mode). |
| Type | `Playlist`, or `Favorite` in favorites mode. |
| ISRC | Written only when the file has a **valid** ISRC. |
| Spotify - id | Always empty, as local files have no Spotify id. |

**How this was verified (December 2026).** TuneMyMusic's upload page lists CSV as a supported
format and says it matches songs on title, artist, album and ISRC. The exact header above
comes from TuneMyMusic's own CSV exports as documented by several independent sources.
Two details are *inferred* from those same sources, not from official documentation: the
`Playlist` value for normal playlist rows, and `Favorite Songs` / `Favorite` for liked songs.
I could not run an authenticated upload against the live service, so **try a small export
first** (add 3-5 tracks, export, upload) before doing your whole library. If TuneMyMusic
ever changes its format, only `TMM_COLUMNS` and `_row_for` in `musiccsv/core/exporter.py` need to change.

Other choices:

- **UTF-8 without a BOM** by default. A BOM can make some parsers misread the first header
  name; tick the BOM option only if Excel shows garbled accents when you open the file.
- Every field is quoted, line breaks inside tags are flattened to spaces.
- TuneMyMusic's free plan limits how many tracks can be moved at once (it was reported as 500
  by a third-party guide; check their current plans). Use **Split into files of N tracks** for large libraries.

## Install and run from source

Requires **Python 3.10 or newer**.

```bash
# 1. get the code and open a terminal in this folder
python -m venv .venv

# 2. activate the virtual environment
#    Windows (PowerShell):   .venv\Scripts\Activate.ps1
#    macOS / Linux:          source .venv/bin/activate

# 3. install the dependencies (PySide6 and Mutagen)
pip install -r requirements.txt

# 4. run
python run.py          # or:  python -m musiccsv
```

**Linux note:** Qt 6.5+ needs one system library on X11 desktops (Ubuntu/Debian):
`sudo apt install libxcb-cursor0`.

You can also pass files or folders on the command line: `python run.py ~/Music`.

## Using the app

1. **Add Folder…** or **Add Files…** (or drag them onto the window). Tick *Include subfolders* to scan everything below a folder.
2. Review the table. Amber cells are missing a title or artist, italics are guesses, indigo rows are duplicates, red status means the file could not be read.
   Use the **Show** drop-down to jump to the rows that need attention.
3. Fix things: double-click to edit, select rows and use **Edit…** to set an artist/album on all of them, or **Swap Title/Artist** if a file name was "Title - Artist".
   **Duplicates…** helps you pick which copy to keep. **Remove** takes tracks out of the list (**Edit > Undo Remove** restores them).
4. **Export CSV…**: choose a playlist name (or favorites), a location and the clean-up options, then export.
5. On tunemymusic.com choose **Upload file** as the source, select your CSV, pick **Spotify** as the destination and follow the prompts.

Keyboard shortcuts: Ctrl/Cmd+O add files · Ctrl/Cmd+Shift+O add folder · Delete remove · Ctrl/Cmd+Z undo remove · Ctrl/Cmd+D duplicates · Ctrl/Cmd+B edit selected · Ctrl/Cmd+E export.

## Project layout

```
run.py                     launcher (also the PyInstaller entry point)
musiccsv/
  app.py                   starts Qt, logging, global error dialog
  core/                    no GUI code, easy to read and test
    formats.py             supported file extensions
    text_utils.py          cleaning and comparison helpers
    models.py              the Track dataclass
    filename_parser.py     guesses metadata from file/folder names
    metadata.py            Mutagen tag reading (never raises)
    scanner.py             finds files, reads tags in batches
    duplicates.py          duplicate groups and "which copy to keep"
    exporter.py            the TuneMyMusic CSV writer
  gui/
    main_window.py         the main window
    track_model.py         table model + search/filter proxy
    dialogs.py             export, duplicates, batch edit, scan report
    scan_worker.py         background scanning thread
    theme.py               stylesheet (follows light/dark mode)
tests/                     pytest suite
packaging/                 build script, icon generator, installer files
```

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The suite covers file-name parsing, every supported audio format (it generates real files
with `ffmpeg`; those tests are skipped if ffmpeg is not installed), scanning, duplicates,
the CSV exporter, and the GUI (headless, including a 100,000-track performance check).
On a headless Linux machine set `QT_QPA_PLATFORM=offscreen`.

## Packaging

[PyInstaller](https://pyinstaller.org) builds a standalone app, so users do not need Python.
It **cannot cross-compile**: build on the OS you are targeting. The apps are large (roughly
170 MB unpacked, about 65 MB compressed) because they include Qt.

```bash
pip install -r requirements-dev.txt
python packaging/build.py
```

No Windows, macOS *and* Linux machines? Push the project to GitHub and run the **Build**
workflow (`.github/workflows/build.yml`, from the Actions tab). It runs the tests and builds
all three, and the results can be downloaded as artifacts.

### Windows

`python packaging/build.py` produces `dist\MusicCSVExporter\MusicCSVExporter.exe` and
`dist\MusicCSVExporter-windows.zip` (unzip anywhere and run).
For a proper installer, install [Inno Setup](https://jrsoftware.org/isinfo.php) and compile
`packaging/windows/installer.iss`. Output: `dist\MusicCSVExporter-Setup-1.0.0.exe`.
*Unsigned apps trigger a SmartScreen warning ("More info" then "Run anyway"). Removing it needs
a code-signing certificate.*

### macOS

`python packaging/build.py` produces `dist/MusicCSVExporter.app`, a `.zip` and, if `hdiutil`
is available, `dist/MusicCSVExporter.dmg`. The icon is built automatically with `iconutil`.
*An unsigned app is blocked by Gatekeeper at first launch: right-click the app, choose Open,
then confirm. To distribute it widely, sign and notarize it with an Apple Developer ID:*

```bash
codesign --deep --force --options runtime --sign "Developer ID Application: YOUR NAME (TEAMID)" dist/MusicCSVExporter.app
xcrun notarytool submit dist/MusicCSVExporter.dmg --keychain-profile "notary-profile" --wait
xcrun stapler staple dist/MusicCSVExporter.dmg
```

Build on an Apple Silicon Mac for an arm64 app, or on an Intel Mac for x86-64.

### Linux

`python packaging/build.py` produces `dist/MusicCSVExporter/` and
`dist/MusicCSVExporter-linux.tar.gz`. Run `dist/MusicCSVExporter/MusicCSVExporter`, or install
a menu entry for the current user with `bash packaging/linux/install.sh`.
Build on the oldest distribution you want to support (the binary needs a glibc at least as new as the build machine's).
For an AppImage, feed the `dist/MusicCSVExporter` folder to
[appimagetool](https://github.com/AppImage/appimagetool) together with
`packaging/linux/musiccsv-exporter.desktop` and `assets/icon_256.png`.

### Changing the icon

`python packaging/make_icons.py` redraws the icon files in `assets/` and
`musiccsv/resources/`. Replace those PNGs with your own artwork if you prefer.

## Troubleshooting

| Problem | Fix |
|---|---|
| App does not start on Linux: *"could not load the Qt platform plugin xcb"* | `sudo apt install libxcb-cursor0` |
| Many tracks say "No artist" | Tick *Guess from file names*, or use **Edit…** to set artists in bulk |
| Accents look wrong when opening the CSV in Excel | Re-export with the *UTF-8 byte-order mark* option ticked |
| TuneMyMusic cannot match many songs | Check the *Missing title or artist* and *Guessed* filters; wrong artists cause mismatches |
| A file is listed as "Unreadable tags" | It may be damaged or not really audio. It is still exported using its file name if a title/artist could be guessed |
| Something unexpected happened | The log is in your user data folder (`musiccsv.log`); the error dialog shows the exact path |

## Limitations

- Local files have no Spotify ids, so matching is done by TuneMyMusic from title, artist, album and ISRC; obscure or region-locked tracks may not be found.
- Duplicate detection compares title and artist (ignoring case, accents and punctuation). Different versions of a song with the same title ("Live", "Remix" in the title text) count as different tracks only if their titles differ.
- Folder-name guessing is a heuristic and is off by default.
- The Windows and macOS builds were not run on real Windows/macOS machines during development (the code is cross-platform and tested on Linux); the GitHub workflow exists so you can build and try them.

## License

MIT, see `LICENSE`.
