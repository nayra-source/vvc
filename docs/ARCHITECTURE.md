# Architecture & System Design

Viral Video Clipper (`vvc`) is designed as a modular, local-first video analytics and editing engine with strict architectural boundaries between data contracts, business logic, media pipelines, and GUI presentation.

---

## 1. Import Direction & Dependency Layers

Dependencies strictly flow from left to right; circular dependencies and backwards imports are prohibited.

```
models
  └── config
        └── platform_utils
              └── hardware
                    └── core.events
                          ├── core.assets (zero-download provisioner)
                          ├── analysis (audio, visual, text, candidates, scoring)
                          ├── media (probe, reframe, active_speaker, light_asd, captions, preview, export)
                          ├── download (models, formats, errors, info, plan, convert, engine, engine_mgmt)
                          └── core.workers / cache (PIPELINE_VERSION = 2)
                                └── bridge (JSON-RPC 2.0 sidecar)
                                      └── Electron main -> preload -> renderer (3-step UI)
```

### Architectural Contract Rules
1. **Core / Analysis / Media have zero GUI dependencies**: No UI libraries (`customtkinter`, `tkinter`, `ttk`) may be imported in `vvc/models.py`, `vvc/config.py`, `vvc/analysis/`, or `vvc/media/`.
2. **Pathlib Only**: All filesystem interactions use `pathlib.Path` objects. Raw path strings are converted at the boundary.
3. **No `shell=True`**: All subprocess invocations pass explicit argument lists to `subprocess.Popen` or `subprocess.run` to prevent shell injection and handle path spaces across platforms.
4. **Cooperative Cancellation**: Long-running operations take a `CancelToken` and call `cancel.raise_if_cancelled()` at least once per frame/chunk.
5. **JSON-RPC Bridge**: Electron Main (`app/src/main/bridgeProcess.ts`) spawns `bridge/server.py` (or frozen `vvc-bridge`) and communicates over newline-delimited JSON-RPC 2.0 via `preload.ts` (`window.vvc`). Background tasks emit `progress`, `item`, `log`, `done`, and `error` events.

---

## 2. Event Flow & Threading Architecture

The application uses an asynchronous producer-consumer pattern for background jobs (probing, AI analysis, video re-encoding, and frame extraction).

```mermaid
sequenceDiagram
    participant User as User / GUI
    participant App as App (_pump_loop)
    participant Task as BackgroundTask (Worker Thread)
    participant Engine as Pipeline / FFmpeg (Subprocess)
    participant Bridge as UiBridge (Queue)

    User->>App: Clicks "Analyze Video" or "Export Clips"
    App->>Task: Spawns BackgroundTask(target, cancel, emit)
    App->>App: Schedules _pump_loop via self.after(50, ...)
    Task->>Engine: Runs FFmpeg / Faster-Whisper / YuNet
    Engine-->>Task: Progress / Chunks / Frames
    Task->>Bridge: emit.progress() / emit.log()
    App->>Bridge: bridge.drain() (Main Thread)
    Bridge-->>App: List[Event]
    App->>User: Updates Progress Bar, Timeline, Toasts, Logs
    Task->>Bridge: emit.done(result)
    App->>User: Renders Results & Unlocks Next Workspace
```

---

## 3. Subsystem Breakdown

### `vvc.models`
Defines immutable and dataclass contracts representing the video domain:
- `VideoInfo`: Container format, resolution, fps, duration, codecs.
- `AudioFeatures`: Hop size, RMS dB energy, onset peaks, loudness spikes.
- `VisualFeatures`: Scene cuts, frame motion intensity, bounding boxes & centroids for speaker face tracking.
- `Transcript`, `Segment`, `Word`: Word-level speech timing and confidence scores.
- `ScoredClip`: Start, end, viral scores, hook mode, and user approval flag.
- `ExportSettings`, `ExportResult`: Render parameters, container specs, encoder choices, and diagnostics.

### `vvc.analysis`
- `audio.py`: Computes RMS energy, STFT spectrogram, loudness variance, and syllable onset pace.
- `visual.py`: Executes OpenCV scene cut detection and YuNet face tracking.
- `text.py`: Computes hook quality using power-word vocabularies, question openers, and VADER sentiment (or optional local Ollama LLM).
- `candidates.py`: Generates candidate clip bounds snapped to natural speech pauses and scene cuts within length constraints.
- `scoring.py`: Combines multimodal scores and performs Non-Maximum Suppression (NMS) to eliminate overlapping candidates.

### `vvc.media`
- `probe.py`: Fast JSON metadata extraction via `ffprobe`.
- `reframe.py`: Geometry transformation mathematics. Generates piecewise-linear FFmpeg crop filters for dynamic face tracking, letterbox padding, and background blur.
- `captions.py`: Generates styled SubStation Alpha (`.ass`) karaoke subtitles with word-by-word highlight colors.
- `preview.py`: Extracts single frames and thumbnail strips at specified timestamps.
- `export.py`: Multi-format batch export engine (`.mp4`, `.mov`, `.mkv`, `.webm`) supporting hardware acceleration and automatic software retry fallback.

### `vvc.gui`
- `theme.py`: Design token system (`T.BG`, `T.SURFACE`, `T.ACCENT`, `T.OK`, typography hierarchy).
- `widgets/`: Reusable CustomTkinter components (Chips, SegmentedControls, MetricCards, Buttons, Toasts, Modals).
- `review_model.py`: Observable pure data model managing clip triage, selections, playhead state, and boundary trimming.
- `workspaces/`: The four core workspace views (`SourceWorkspace`, `AnalyzeWorkspace`, `ReviewWorkspace`, `ExportWorkspace`).
- `app.py`: Central desktop window, menu shortcuts, background task coordination, and event pump.

---

## 4. Extending the Engine: Adding a Transcriber Backend

To plug in a custom speech-to-text backend (e.g. Whisper.cpp, MLX Whisper for Apple Silicon, or a local fine-tuned model):

1. **Implement the Contract**:
   Your transcriber must produce a `vvc.models.Transcript` containing `Segment` and `Word` dataclasses with exact float timestamps (`start`, `end`):
   ```python
   from vvc.models import Transcript, Segment, Word

   def custom_transcribe(audio_path: Path, language: str | None = None) -> Transcript:
       # Run your transcription backend here...
       segments = [
           Segment(
               text="Welcome to the podcast.",
               start=0.0,
               end=1.8,
               words=[
                   Word("Welcome", 0.0, 0.6, 0.98),
                   Word("to", 0.6, 0.8, 0.99),
                   Word("the", 0.8, 1.0, 0.99),
                   Word("podcast.", 1.0, 1.8, 0.97),
               ],
           )
       ]
       return Transcript(language=language or "en", segments=segments)
   ```

2. **Integrate into `vvc.analysis.pipeline`**:
   Add a selection branch in the analysis task runner based on `settings.analysis.whisper_model`.

3. **Verify Compliance**:
   Run the regression contracts test to verify AST compatibility:
   ```bash
   python tests/test_contracts.py
   ```
