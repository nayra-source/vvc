# Bridge Protocol Specification (`bridge/PROTOCOL.md`)

Draft JSON-RPC 2.0 specification for communication between the Electron main process and the Python `vvc` sidecar (`bridge/`).

---

## 1. Transport & Framing

- **Transport:** Newline-delimited JSON-RPC 2.0 (`\n`-terminated UTF-8 lines) over the sidecar's `stdin` (requests) and `stdout` (responses & notifications).
- **`stdout` exclusivity:** `stdout` carries **only** JSON-RPC 2.0 messages. All Python `logging` output, FFmpeg/Whisper/OpenCV stderr, and diagnostics MUST go to `stderr` or the `vvc.log` file.
- **Line limit:** Each message is a single JSON object serialized without embedded newlines.

---

## 2. Startup & CLI Arguments

The Electron main process spawns the Python sidecar (`bridge/server.py` or packaged entry) and forwards **only CLI flags that exist in `main.py`**:

- `--log-level <DEBUG|INFO|WARNING|ERROR>`
- `--self-test` (optional one-shot mode, if invoked directly)
- `--reset-settings` (optional one-shot mode)
- `--version` (optional one-shot mode)

> Non-existent `README.md` flags (`--probe`, `--input`, `--cpu`, `--ffmpeg`, `--ffprobe`, `--config-dir`) MUST NOT be forwarded.

---

## 3. Handshake & Versioning

Immediately after spawn, the Electron main process sends `app.init`.

- **`app.init` Request:**
  ```json
  {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "app.init",
    "params": {
      "client_version": "1.0.0",
      "protocol_version": 1
    }
  }
  ```
- **`app.init` Response:**
  ```json
  {
    "jsonrpc": "2.0",
    "id": 1,
    "result": {
      "protocol_version": 1,
      "vvc_version": "1.0.0",
      "dirs": {
        "config": "/path/to/config",
        "cache": "/path/to/cache",
        "logs": "/path/to/logs",
        "models": "/path/to/models",
        "temp": "/path/to/temp"
      },
      "settings": { "...AppSettings..." },
      "hardware": { "...HardwareInfoSummary..." },
      "tools_ok": true,
      "tools_error": null
    }
  }
  ```
- If `require_tools()` fails, `tools_ok` is `false` and `tools_error` carries the user-facing message (the UI shows the fatal empty state with `System Check` instead of crashing).

---

## 4. JSON-RPC Methods

| Method | Params | Result | Notes |
| :--- | :--- | :--- | :--- |
| `app.init` | `{ client_version, protocol_version }` | `{ protocol_version, vvc_version, dirs, settings, hardware, tools_ok, tools_error }` | Idempotent; safe on reconnect. |
| `settings.get` | `{}` | `AppSettings` | Loads current `settings.json`. |
| `settings.set` | `{ settings: AppSettings }` | `AppSettings` | Validates, persists atomically via `save_settings`, returns normalized settings. |
| `video.probe` | `{ path: string }` | `VideoInfo` | Runs `probe(ffprobe, path)`; adds `path` to media allow-list & `recent_videos`. |
| `analysis.start` | `{ path: string, force?: boolean, settings?: AnalysisSettings }` | `{ task_id: string }` | Starts background `make_analysis_task`; emits `ProgressEvent`, `LogEvent`, `ItemEvent` (`name: "events_ready"` with `{ events_ready: true, caption_events: Record<string, CaptionEventsResult> }`), `DoneEvent` (`{ analysis: AnalysisResultSummary, clips: ScoredClip[] }`). |
| `analysis.rank` | `{ settings?: AnalysisSettings }` | `{ task_id: string }` | Re-ranks the in-memory `AnalysisResult` via `make_rank_task`; emits `DoneEvent` (`{ clips: ScoredClip[] }`). |
| `analysis.cancel` | `{ task_id?: string }` | `{ cancelled: boolean }` | Signals `CancelToken.cancel()`. |
| `cache.info` | `{}` | `{ size_bytes: number, entry_count?: number }` | Queries `AnalysisCache.size_bytes()`. |
| `cache.clear` | `{}` | `{ removed: number, size_bytes: number }` | Calls `AnalysisCache.clear()`. |
| `clips.update` | `{ clips: ScoredClip[] }` | `{ ok: boolean, count: number }` | Syncs edited clip bounds/approvals from renderer to sidecar state. |
| `frame.get` | `{ path: string, t: number, max_width?: number, aspect?: string, fit?: string, face_aware?: boolean, preview_as_output?: boolean, clip_start?: number, clip_end?: number }` | `{ data_url: string, width: number, height: number }` | Grabs single PNG frame (with optional `preview_filter`), base64 data URL. Coalesces stale requests. |
| `thumbs.get` | `{ path: string, timestamps: number[], max_width?: number }` | `{ thumbs: Array<{ t: number, path: string }> }` | Generates/returns cached JPEG thumbnail paths (allow-listed for `vvc-media://`). |
| `reframe.preview` | `{ aspect: string, fit: string, output_height: number, video_width: number, video_height: number, face_aware: boolean, t?: number }` | `{ out_w: number, out_h: number, crop_rect?: { x: number, y: number, w: number, h: number }, face_rect?: { x: number, y: number, w: number, h: number } | null }` | Computes `final_size` and normalized overlay coordinates for WYSIWYG monitor. |
| `captions.events` | `{ clip_id?: number, t0?: number, t1?: number, aspect?: string, fit?: string, output_height?: number, style?: CaptionStyle, word_edits?: Record<string, string> }` | `{ out_w: number, out_h: number, font_family: string, rtl: boolean, cjk: boolean, events: CaptionEvent[] }` | Plans clip-relative word-highlighted caption events for live card overlay preview. |
| `captions.exact_frame` | `{ clip_id?: number, t0?: number, t1?: number, t?: number, aspect?: string, fit?: string, face_aware?: boolean, output_height?: number, captions?: boolean, style?: CaptionStyle, word_edits?: Record<string, string> }` | `{ data_url: string, width: number, height: number }` | Renders a single PNG frame with reframing and burned-in `.ass` subtitles via FFmpeg. |
| `preview.clip` | `{ path: string, start: number, end: number, max_height?: number }` | `{ path: string }` | Renders lightweight preview MP4 into `dirs.cache` and allow-lists it for `vvc-media://`. Background prewarm also emits `ItemEvent` `name: "preview_ready"` with `{ video_path, clip_id, start, end, aspect, fit, speaker_focus, path }`. |
| `export.start` | `{ clips: ScoredClip[], settings?: ExportSettings }` | `{ task_id: string }` | Starts `make_export_task`; emits `ItemEvent` (`clip_started`, `clip_exported`), `ProgressEvent`, `DoneEvent` (`ExportResult[]`). Allow-lists exported paths. |
| `export.cancel` | `{ task_id?: string }` | `{ cancelled: boolean }` | Signals `CancelToken.cancel()`. |
| `ollama.test` | `{ url: string, model: string }` | `{ available: boolean, error?: string }` | Calls `OllamaClient(url, model, log).available()`. |
| `selftest.run` | `{}` | `{ ok: boolean, items: SelfTestItem[], formatted: string }` | Runs `run_self_test(hw, dirs)`. |
| `report.open` | `{ output_dir?: string }` | `{ csv_path: string | null, json_path: string | null }` | Returns report paths if present; Electron opens via `shell.openPath`. |
| `download.fetch` | `{ url: string, cap?: number \| null }` | `{ task_id: string }` | Cancellable task (`download_fetch`, shares heavy-task slot); emits `ItemEvent("stream_info")` and `DoneEvent(StreamInfoSummary)`. |
| `download.reselect` | `{ url?: string, cap: number \| null, mode: string, profile?: number, speed?: string }` | `{ info: StreamInfoSummary, plan: PlanSummary }` | Offline instant re-selection from cached `StreamInfo`. |
| `download.preflight` | `{ url: string, folder: string, stem?: string, mode?: string, cap?: number \| null, add_height_to_name?: boolean }` | `{ ok: boolean, target_path?: string, filename?: string, exists?: boolean, free_bytes?: number, enough_space?: boolean, code?: string, message?: string }` | Checks folder, collision, and free disk space. |
| `download.start` | `DownloadRequest` | `{ task_id: string }` | Starts `download` task; emits progress (`fetch`/`download`/`convert`/`verify`), `error_detail` on failure, `DoneEvent(DownloadResult)`. |
| `download.cancel` | `{ task_id?: string }` | `{ cancelled: boolean }` | Signals `CancelToken.cancel()`. |
| `download.thumb` | `{ url: string }` | `{ path: string \| null }` | Bridge-side fetch (`http`/`https`, `<= 2 MB`, `image/*`, JPEG cached in `dirs.cache/thumbs/`). |
| `download.history.list` | `{}` | `{ entries: DownloadHistoryEntry[] }` | Reads `dirs.config/downloads.json` (max 100 entries). |
| `download.history.verify` | `{}` | `{ entries: DownloadHistoryEntry[] }` | Flags missing files (`missing: true`) without deleting entries. |
| `download.history.remove` | `{ id: string }` | `{ ok: boolean }` | Removes one history entry. |
| `download.history.clear` | `{}` | `{ ok: boolean }` | Clears all history entries. |
| `download.engine.status` | `{ js_runtime_path?: string }` | `EngineStatus` | Returns `yt-dlp` version/source, `yt-dlp-ejs` version, and JS runtime status. |
| `download.engine.check_update` | `{}` | `{ current_version, latest_version, update_available, error? }` | User-triggered HTTPS PyPI check. |
| `download.engine.update` | `{}` | `{ ok: boolean, version: string, message: string }` | User-triggered SHA-256 verified wheel install into `dirs.config/engines/`. |
| `download.engine.revert` | `{}` | `{ ok: boolean, version: string }` | Removes `active.json` override (reverts to bundled). |
| `download.engine.restart` | `{}` | `{ ok: boolean, restart_required: boolean }` | Signals Electron to respawn the sidecar. |

---

## 5. Notifications (`Event` -> JSON-RPC Notification)

Every `vvc.core.events.Event` is pushed to `stdout` as a JSON-RPC 2.0 notification (`method: "event"`):

```json
{
  "jsonrpc": "2.0",
  "method": "event",
  "params": {
    "task_id": "task_12",
    "type": "progress",
    "kind": "analyze",
    "stage": "transcribe",
    "fraction": 0.42,
    "message": "Transcribing: ...",
    "eta_s": 18.4
  }
}
```

| `Event` Class | `params.type` | Fields |
| :--- | :--- | :--- |
| `LogEvent` | `"log"` | `kind: string`, `level: "debug"|"info"|"warning"|"error"|"critical"`, `text: string` |
| `ProgressEvent` | `"progress"` | `kind: string`, `stage: string`, `fraction: number (0..1)`, `message: string`, `eta_s: number | null` |
| `ItemEvent` | `"item"` | `kind: string`, `name: "clip_started" | "clip_exported" | string`, `payload: ClipStartedPayload | ExportResult | unknown` |
| `DoneEvent` | `"done"` | `kind: string`, `cancelled: boolean`, `payload: unknown` |
| `ErrorEvent` | `"error"` | `kind: string`, `message: string`, `traceback: string`, `code: string`, `user_message: string`, `user_hint: string`, `retryable: boolean`, `technical_detail: string` |

JSON-RPC error responses (`-32001`, `-32002`, `-32603`) also include `error.data`: `{ code, user_message, user_hint, technical_detail, retryable }` while logging the full traceback to the sidecar log file.

---

## 6. Data Schemas

### `VideoInfo`
```json
{
  "path": "string",
  "duration": "number (seconds)",
  "width": "integer",
  "height": "integer",
  "fps": "number",
  "video_codec": "string",
  "audio_codec": "string | null",
  "has_audio": "boolean",
  "size_bytes": "integer",
  "bit_rate": "integer",
  "rotation": "integer"
}
```

### `ScoredClip`
```json
{
  "id": "integer",
  "rank": "integer",
  "start": "number",
  "end": "number",
  "final_score": "integer (0..100)",
  "text_score": "number (0..1)",
  "audio_score": "number (0..1)",
  "visual_score": "number (0..1)",
  "sentiment": "number",
  "wpm": "number",
  "boundary_quality": "number (0..1)",
  "hook_text": "string",
  "text": "string",
  "hook_mode": "\"llm\" | \"heuristic\"",
  "approved": "boolean"
}
```

### `AnalysisResultSummary`
Large NumPy arrays from `AudioFeatures` and `VisualFeatures` are downsampled to `<= 4000` points before crossing the bridge:
```json
{
  "video": "VideoInfo",
  "whisper_model": "string",
  "language": "string",
  "language_hint": "string | null",
  "pipeline_version": "integer",
  "created_at": "number",
  "counts": {
    "words": "integer",
    "spikes": "integer",
    "faces": "integer",
    "cuts": "integer"
  },
  "timeline": {
    "duration": "number",
    "point_count": "integer (<= 4000)",
    "rms_db": "number[] (length <= 4000)",
    "spikes_t": "number[]",
    "cuts": "number[]",
    "speech_intervals": "Array<[number, number]>",
    "face_track": {
      "step_s": "number",
      "frame_w": "integer",
      "frame_h": "integer",
      "face_backend": "\"yunet\" | \"haar\" | \"none\"",
      "cx": "Array<number | null> (<= 4000)",
      "cy": "Array<number | null> (<= 4000)",
      "w": "Array<number | null> (<= 4000)",
      "h": "Array<number | null> (<= 4000)"
    }
  },
  "transcript_segments": [
    {
      "text": "string",
      "start": "number",
      "end": "number",
      "words": [{ "text": "string", "start": "number", "end": "number", "prob": "number" }]
    }
  ]
}
```

### `ExportResult`
```json
{
  "clip_id": "integer",
  "ok": "boolean",
  "path": "string | null",
  "mode": "\"copy\" | \"encode\" | \"\"",
  "encoder": "string",
  "seconds": "number",
  "error": "string | null",
  "notes": "string[]"
}
```

### `ExportSettings`
```json
{
  "output_dir": "string | null",
  "ext": "\".mp4\" | \".mov\" | \".mkv\" | \".avi\" | \".webm\"",
  "quality": "0 | 1 | 2",
  "fast_copy": "boolean",
  "aspect": "\"Original\" | \"9:16 Vertical\" | \"4:5 Vertical\" | \"1:1 Square\" | \"16:9 Landscape\"",
  "fit": "\"Crop to fill\" | \"Fit with bars\" | \"Blur background\"",
  "face_aware": "boolean",
  "captions": "boolean",
  "caption_style": {
    "font": "string",
    "size_ratio": "number",
    "primary_color": "string (#RRGGBB)",
    "highlight_color": "string (#RRGGBB)",
    "outline_color": "string (#RRGGBB)",
    "outline": "number",
    "position": "\"bottom\" | \"middle\" | \"top\"",
    "margin_v_ratio": "number",
    "words_per_line": "integer",
    "uppercase": "boolean",
    "highlight_active_word": "boolean"
  },
  "use_hw_encoder": "boolean",
  "name_template": "string",
  "output_height": "integer"
}
```

### `AnalysisSettings`
```json
{
  "min_duration": "number",
  "max_duration": "number",
  "top_n": "integer",
  "min_score": "integer",
  "whisper_model": "\"tiny\" | \"base\" | \"small\" | \"medium\" | \"large-v3\"",
  "device": "\"auto\" | \"cpu\" | \"cuda\"",
  "language": "string | null",
  "use_llm": "boolean",
  "ollama_model": "string",
  "ollama_url": "string"
}
```

### `AppSettings`
```json
{
  "analysis": "AnalysisSettings",
  "export": "ExportSettings",
  "ffmpeg_override": "string",
  "ffprobe_override": "string",
  "appearance": "string",
  "last_input_dir": "string",
  "force_cpu": "boolean",
  "recent_videos": "string[]",
  "window_geometry": "string"
}
```

### `HardwareInfo` Summary
```json
{
  "os_name": "\"windows\" | \"macos\" | \"linux\"",
  "arch": "string",
  "ffmpeg_path": "string",
  "ffprobe_path": "string",
  "ffmpeg_version": "string",
  "encoders": "string[]",
  "has_libx264": "boolean",
  "has_subtitles_filter": "boolean",
  "cuda_available": "boolean",
  "cuda_device_name": "string",
  "whisper_device": "string",
  "whisper_compute": "string",
  "h264_encoder": {
    "name": "string",
    "hardware": "boolean"
  },
  "notes": "string[]",
  "summary": "string"
}
```

### `SelfTestItem`
```json
{
  "name": "string",
  "ok": "boolean",
  "detail": "string",
  "fatal": "boolean"
}
```

---

## 7. Error Model, Cancellation, Ordering & Reconnect

- **Error Codes:**
  - `-32600`..`-32603`: Standard JSON-RPC errors (invalid request, method not found, invalid params, internal error).
  - `-32001`: `VVCError` (user-presentable domain error).
  - `-32002`: `ToolMissingError` (`ffmpeg` / `ffprobe` missing).
  - `-32003`: `BusyError` (a long-running task is already active).
  - `-32004`: `Cancelled` (task cancelled via `CancelToken`).
- **Cancellation:** Calling `analysis.cancel` or `export.cancel` sets the active task's `CancelToken.cancel()`, terminating child FFmpeg processes and emitting a single terminal `DoneEvent(cancelled=true)`.
- **Ordering & Backpressure:**
  - Only one heavy background task (`probe`, `analyze`, `rank`, `export`) runs at a time.
  - `ProgressEvent` notifications are throttled in the bridge (e.g., max 20 Hz unless `fraction == 1.0`) to prevent flooding Electron IPC.
  - `frame.get` requests coalesce by dropping queued superseded timestamps when a newer `frame.get` arrives.
- **Reconnect / Crash Recovery:** If the Python sidecar exits unexpectedly, Electron main marks active tasks failed, respawns the sidecar with the same CLI flags, re-runs `app.init`, and notifies the renderer.

---

## 8. Media Protocol (`vvc-media://`)

- **Allow-list:** Electron main maintains an explicit `Set<string>` of normalized, `realpath`-resolved file paths:
  1. Probed source video (`video.probe` result)
  2. Generated thumbnails (`thumbs.get` results)
  3. Rendered preview clips (`preview.clip` results)
  4. Exported clips (`export.start` `ExportResult.path`)
- **Security:** Any `vvc-media://` request whose resolved path is not in the allow-list returns `403 Forbidden`. Path traversal (`..`) and symlinks outside the allow-list are rejected.
- **HTTP `Range` Support:** Video responses MUST parse `Range: bytes=start-end`, return `206 Partial Content` with `Content-Range`, `Accept-Ranges: bytes`, `Content-Length`, and `Content-Type` (`video/mp4`, `image/jpeg`, `image/png`, etc.) so `<video>` scrubbing and seeking work smoothly.
