# PolarSim v3.1.1 HTTP API reference

Use the [user guide](HELP.en.md) for workflow decisions and the [integration contract](PROGRAMS.en.md) for program development. An Agent can begin at `GET /api/agent/context` or the [MCP guide](MCP.en.md). The searchable endpoint directory at the end is generated from OpenAPI.

## Sessions and access

The default local origin is `http://127.0.0.1:8787`. Use UTF-8 JSON except for file transfers and HTML pages. Initialize through the sign-in page. On a configured server, send `email` and `password` to `POST /api/auth/login`. A legacy administrator without a bound address can use the previous password alone. Retain the `polar_session` cookie and use the returned `csrf` in `X-CSRF-Token` for session writes. Send `{}` for actions without other JSON parameters. Sign out with `POST /api/auth/logout`.

Use `Authorization: Bearer <token>` for automation. The endpoint directory lists eligible grants. A token cannot exceed the account's current permissions. Keep passwords, cookies, setup codes and tokens out of URLs, logs and example files. Use a verified HTTPS connection across machines.

`GET /api/health` and `GET /api/auth/status` report service and session state. `POST /api/auth/setup` initializes a new server. `POST /api/auth/register` requires open registration. `GET /api/openapi.json` returns the contract. `GET /api/code-schema` returns the code format. Display language leaves JSON names and values unchanged.

Successful calls typically return 200. Operations accepted for background work may return 202. Inspect `error` or `detail`. Invalid parameters and stale previews generally return 400. Check credentials on 401, group permissions, scope and CSRF on 403, identity or visibility on 404 and request shape on 422. After a timeout, read the sequence list before resubmitting a creation request.

## Agents and MCP

In Accounts open API · MCP and create an expiring token. Set `POLARSIM_API_TOKEN` in the MCP host's secret environment and launch `app\PolarSim.exe --mcp`. Start with `start_here`. From source run `.venv\Scripts\python.exe launcher.py --mcp`. Keep the manager running separately. Offline tools can read contracts, generate examples and check drafts.

Grant read, personal templates, simulation and program management independently. The HTTP interface only inspects and stages drafts. Use `--allow-local-programs` solely for trusted local execution with program permissions. `GET /api/agent/context` returns effective grants. See [MCP setup, five program examples and troubleshooting](MCP.en.md).

### First authenticated call

Create a token with the `run` grant and pass it in the local `POLARSIM_API_TOKEN` environment variable. This Python script previews two fixed bit errors per frame. It leaves the code library and sequences unchanged.

```python
import json
import os
from urllib.request import Request, urlopen

def submit(route, body):
    req = Request("http://127.0.0.1:8787/api/" + route,
                  data=json.dumps(body).encode("utf-8"),
                  headers={"Content-Type": "application/json",
                           "Authorization": "Bearer " + os.environ["POLARSIM_API_TOKEN"]})
    with urlopen(req, timeout=60) as response:
        return json.load(response)

experiment = {"config": {"source_bits": 32, "snrs": [0], "adaptive": False, "max_frames": 37,
                         "channel": {"model": "llr-input", "parameters": {"source": "ones", "flips": "1,4"}}},
              "start": False}
plan = submit("experiments/preview", experiment)
assert plan["tasks_count"] == 1 and not plan["invalid_metrics"]
trace = submit("signals/bits", {"experiment": experiment, "frames": 37})
assert (trace["bit_errors"], trace["bit_total"]) == (74, 1184)
```

To create the paused experiment, call `submit("experiments", dict(experiment, plan_hash=plan["plan_hash"]))`. The hash checks for changes between preview and launch. Repeated launches can create multiple sequences.

## Statistics, comparisons and optional stages

Open New sequence → Custom link. Select statistics or comparison. Coding, transceiver, propagation and decoding can be switched independently. Follow the preview to check the actual reference, hard decisions and metrics. The template editor uses the same controls.

- For waveform measurements, disable coding and decoding. Set bits per frame. Keep an I/Q channel or switch propagation off for noiseless loopback. Try Uncoded QAM or OFDM / OTFS / AFDM.
- For channel measurements alone, direct LLR channels use an all-zero reference with hard decisions. This fast path uses the selected code length, rate and decoder profile and skips message encoding.
- With both waveform and propagation off, try Encoder weights or Decoder with controlled LLR. Random, all-zero and all-one messages run the selected encoder. A zero word bypasses encoding. Flip indices are zero-based and identical in every frame. Choose a positive LLR magnitude and one point. Use a fixed frame count for deterministic inputs.
- Without FEC decoding, BER uses N transmitted bits and excludes waveform filler. With a decoder it uses net payload bits. Built-in decoders need a compatible code. An extension may support `x_uncoded`. Comparisons reject mixed BER references.

Use the same request for `POST /api/experiments/preview` and `POST /api/experiments`. Use `source_bits` or a nonempty `code_ids` list. Omit `waveform` for direct LLR input. Omitting the channel still defaults to AWGN. Select `iq_loopback` with a waveform or `llr-input` without one to skip propagation. For example `{"config":{"source_bits":32,"channel":{"model":"llr-input","parameters":{"source":"ones","strength":12,"flips":"1,4"}},"snrs":[0],"max_frames":37,"adaptive":false},"start":false}` produces two sign errors per frame. After 37 frames the count is 74 / 1184, BER 0.0625.

`POST /api/signals/bits` and MCP `bit_trace` accept `task_id` or `experiment` and optional `frames` from 1 to 64. Inspect the first 256 bits of frame one, received LLR, per-frame weights and pre-decoder error counts. `POST /api/signals/bits.npz` exports all bits of the previewed frames without committing samples.

Select FER, BER, pre-decoder BER, SER, EVM, PAPR, sample count, channel powers and timing. Compare variants against one baseline. The FER and BER plots offer an I/Q SNR axis based on payload bits per transmitted sample. Eb includes prefix and filler. Loopback has no sample SNR. The built-in models assume independent frames, ideal synchronization and known CSI.
**Preview before creating jobs**　Send `{"revision":1,"start":false}` to `POST /api/templates/waveform-loopback/preview`. Forward the returned `sample_request` object as the entire body of `POST /api/signals/bits` or `POST /api/signals/trace`. The two `.npz` endpoints accept the same body. Sampling requires `run`. Add `frames` (1–64) at the top level if desired. Statistics sample the first job. Comparisons default to the baseline. For template `waveforms`, set the top-level `variant` to 0, 1 or 2 to inspect the first point of OFDM, OTFS or AFDM respectively. Omit `variant` for a task ID or a statistical experiment. The preview creates no sequence. Use the template response’s outer `plan_hash` for launch. The inner `experiment.plan_hash` guards sampling. Preview again after editing settings.

Use `POST /api/experiments/preview` for a statistical or comparison plan. Submit it to `POST /api/experiments` with the optional `plan_hash`. Both `POST /api/signals/trace` and `/api/signals/trace.npz` take a `task_id` or a statistics or comparison `experiment` plus optional `frames`. See [examples, signal conventions and batch interfaces](WAVEFORMS.en.md).

See [waveform examples, layouts and batch contracts](WAVEFORMS.en.md). For `POST /api/signals/trace`, `samples.tx` and `samples.rx` show up to 1024 [I,Q] pairs from frame one. Where available, `reference` and `estimated` show up to 2048 symbols from the batch. `POST /api/signals/trace.npz` exports the preview batch. Neither preview commits samples.

## Templates, versions and launch parameters

Anyone can create personal templates without administrator approval. Customize a built-in to make your own copy. Details lets you review earlier revisions, export JSON or archive and restore. Template JSON carries parameters and version references only. Provide the matching codes and programs at the destination. Revisions do not change existing tasks. A sequence backup retains the template reference. Export your personal recipes separately. Compute and program installation permissions are independent.

|Request|Purpose|
|---|---|
|`GET /api/templates`|List personal and built-in summaries including type, programs, metrics, editable keys, revision and archive status.|
|`POST /api/templates/check`|Send a definition. Inspect `definition`, `preview`, `options` and `open_code`. Ensure `preview.invalid_metrics` is empty.|
|`POST /api/templates`|Create from a definition. For a new revision add `id` and the latest `revision`.|
|`GET /api/templates/{id}?revision=1`|Omit the query to read the latest. Returns `history` and `latest`.|
|`POST /api/templates/from-sequence`|Send `sequence_id` and optional `task_id` for an unsaved draft.|
|`POST /api/templates/{id}/availability`|Send latest `revision` and boolean `archived` to archive or restore.|
|`POST /api/templates/{id}/preview` and `/create`|Preview and submit the same settings with the returned `plan_hash` at the top level. Creation requires compute access.|

Try `{"name":"QPSK","recipe":{"task_type":"statistics","config":{"source_bits":128,"waveform":{"model":"single_carrier"},"snrs":[0,2],"adaptive":false,"max_frames":1000,"seed":"724"}},"editable":["snrs","seed","budget"]}`. Use a statistics or comparison body from `/api/experiments` as `recipe`. Leave out scheduling, baseline task, point overrides and preview hashes. `schema_version` is 1. Optional `note` and `pins`. Maximum definition size 64 KiB. For a code slot include `code_ids` in `editable`. Stored fingerprints are checked again at launch.

To launch use `{"revision":1,"start":false,"values":{"snrs":[1,2],"seed":"9223372036854775807","budget":{"max_frames":256}}}`. Optional top-level name, priority, note, description and scheduled Unix seconds. `values` accepts only keys in `editable`. Use arrays for `code_ids`, `list_sizes`, `snrs` and `metrics`. Supply one shared code for a comparison. `batch` takes `chunk_size,batch_size`. `budget` changes frame counts and stopping conditions, limited to `max_frames,alpha` in comparisons. Other keys include `source_bits,timing,decoder_parameters,channel_parameters,waveform_parameters`. Parameter objects replace prior objects. Omit unchanged groups.

## Fair comparisons and plots

Select New sequence → Comparison. Compare decoders including L, channels, code designs or full pipelines. Add 2–16 variants, choose the baseline and enter common SNRs, seed, fixed frames, chunk size and batch size once. Identical streams requires matching block length, payload, channel and randomness. Use Same seed only for different channels or rates. This does not imply identical noise. Choose an integer number of Doppler episodes. Each sequence supports up to 2000 points. Pause, resume, back up or archive as usual. Adding or deleting individual points and changing budgets is disabled.

For timing, start with one warm-up and three measured calls. Isolated rotation drains concurrent jobs, then uses one dedicated worker per chunk, rotating the first variant by chunk and SNR index. Process mode pins one logical CPU. Thread mode uses the same thread. Other users may run between chunks. Keep hardware, resource mode and batch sizes fixed, limit external load and repeat the experiment. Ordinary statistics retain parallel execution.

Open Compare results or More → Metric plots. Across sequences, choose stored curves and click Compare metrics. Switch metric, baseline, difference, ratio, line, bars at a selected SNR, log scale and live updates. Common fields share key, unit and reduction. Raw values show committed coverage. Differences and ratios require matched, finished points with the same frame count and full coverage. Design attributes are available immediately. A dash indicates missing data or a zero denominator. Log axes omit non-positive values. Exploratory plots across sequences do not enforce pairing. Export CSV, SVG, PNG, Python or MATLAB. The FER / BER plot and paired-frame view remain available.

Preview with `POST /api/comparisons/preview` and `{"axis":"decoder","common":{"code_id":"CODE_HASH","snrs":[1,2],"max_frames":10000,"timing":{"warmup":1,"repeats":3}},"variants":[{"label":"SC","list_size":1},{"label":"SCL","list_size":4}],"baseline":0,"metrics":["decoder.time_us","FER","BER"],"isolated":true,"fairness":"paired","start":false}`. Resolve any `invalid_metrics`. Add `comparison.plan_hash` as a top-level `plan_hash` and send the original request to `POST /api/comparisons`. Axis choices are decoder, design, channel and pipeline. Fairness choices are paired or seed. Read `GET /api/comparisons/{id}`, `GET /api/statistics/curves?sequences=id1,id2` or POST a `curve_ids` array to the latter path.

## Unified statistics and timing

Ordinary jobs are statistics tasks. Open Statistics in task details to filter by keyword and source, export a metrics CSV or inspect program diagrams. The catalog covers FER, BER, FER confidence intervals, code properties, custom outputs and SCL diagnostics. Missing observations and zero denominators appear as a dash. SCL shares divide by SCL error frames. Some flags overlap. The detailed SCL view and frame export retain locations, path metrics and likelihoods. Built-in constellation views show ideal symbols.

Expand Outputs and timing in the batch form. Timing is off by default. When enabled, choose 0–10 decoder warm-ups on the first batch of each chunk and 1–20 measured calls on each batch. A monotonic clock measures worker-side calls including adapter validation and custom outputs. Scheduling, initial construction, warm-up, repeat comparisons, sparse-record conversion, persistence and plotting are excluded. The channel runs once and frame counts stay unchanged. Timing counts only full calls when a prefix is truncated. Microseconds per frame account for covered frames and repeats. Hardware, contention and caches affect wall time. Concurrent tasks provide indicative measurements. Archives, backup and frame rebuild retain original timing.

New programs may declare `outputs` and `batch:"numpy-v1"`. See Programs → Integration guide or `PROGRAMS.en.md`. Batch compatibility and measured throughput are required for new installations. Historical tasks keep their fingerprints.

Set `config.timing` to `true` for one measured call without warm-up, or to `{"warmup":1,"repeats":3}`. `GET /api/statistics` lists standard metrics. `GET /api/tasks/{id}/statistics` returns fields, units, values, coverage and completeness. Export long-form CSV with `GET /api/tasks/{id}/statistics.csv` or `GET /api/sequences/{id}/statistics.csv`. `POST /api/programs/preview` accepts `kind,task_id` or `kind,id,version,parameters` and optional `code_id,list_size,snr`.

### Coverage and SCL errors

`points[].frames` counts committed frames. `BER` can be null. When `ber_complete` is false, only some frames contribute. Use `bit_errors / bit_total`. For FEC the denominator normally counts `ber_frames × payload`. For hard decisions it counts `ber_frames × N`. Inspect `bit_reference`. The FER confidence sequence applies to frame errors.

Read `GET /api/tasks/{task_id}/statistics`, `GET /api/tasks/{task_id}/statistics.csv` or `GET /api/sequences/{identity}/statistics.csv` for estimates and coverage. The SCL detail download at `GET /api/tasks/{task_id}/scl-errors.csv` covers the available committed snapshot. Cause 1 indicates pruning and cause 2 indicates terminal competition. A `first_pruned_bit` of −1 indicates survival to the end. Flags can overlap. Bit values 1, 2, 4, 8 and 16 indicate a valid path above truth, a better valid likelihood than the selection, the selected valid path above truth, an exact terminal PM tie with truth and an empty CRC-valid list, respectively. Missing historical diagnostics stay unknown. Restore archived details before per-frame export.

## Compatibility, updates and removal

Open Programs to inspect, search and import code designers, channels and decoders. List versions with `GET /api/programs` and read the integration guide at `/api/programs/contract?lang=en`. Post one ZIP up to 3 MiB to `/api/programs/import`. Review its source on the server before running ImportProgram.cmd. Compatibility checks must pass. Existing tasks keep their original versions. Back up the programs directory separately.

Select IRA-LDPC in Generator to inspect parity checks and matrix density. Use ldpc_minsum with L=1, an iteration budget and a normalization factor. The polar code workflow remains available.

All four kinds of built-in programs ship with PolarSim and cannot be replaced or uninstalled separately. An administrator can disable a version for new work. Only administrators and groups with import permission can import, update or uninstall third-party programs in the shared library.

- To update, select a ZIP with the same kind and ID and a higher version than all local releases of this program. The web form checks and stages the ZIP. Review its origin and source on the host, then run `ImportProgram.cmd` for compatibility and speed tests. Select Rescan. Both versions remain available. Existing tasks and templates keep their pinned versions.
- To uninstall, check the name, version and fingerprint and confirm removal. This removes the version from new job choices for everyone. Edit dependent templates or reinstall the original. Self-contained saved codes remain usable. New signal jobs that need an external encoder require its registered version.
- Runtime files stay on disk for existing tasks, exports and archival replay. To reinstall, submit identical manifest, source and README files for testing. Give modified files a new version. Back up the complete `programs` directory separately, including `compatibility.json` and any `registration.json` files. Keep them intact during migration.

`POST /api/programs/import` accepts a ZIP. Supply both `previous_key` and `previous_sha256` query parameters for an update check. To remove a version, post `kind,id,version,sha256` to `/api/programs/uninstall/preview`. Within 180 seconds post those fields plus the returned `token` and `confirm` set to the returned `program` to `/api/programs/uninstall`. Use the same session. Each confirmation is valid once.

## Preview and save a Polar code

Send the following body to `POST /api/codes/generate` to preview a small Polar code. Omit `save` to keep the library unchanged.

```json
{
  "N": 64,
  "payload": 24,
  "family": "polar",
  "method": "pw",
  "crc": {"width": 8, "polynomial": "0x107"},
  "name": "Polar 64 / CRC-8"
}
```

The returned code has `K = 32`, a zero-based `profile` and a sparse `support`. The net rate is `payload / N`. The family is derived from the verified constraints. Dynamic constraints are expanded to earlier information positions. For example, `"support": {"4": [1, 3]}` means `u[4] = u[1] ^ u[3]` when positions 1 and 3 carry information and 4 is frozen. Other frozen positions default to zero.

| Setting | Accepted values |
| --- | --- |
| `N` | Power of two from 2 to 16384. For `5g`, use 32, 64, 128, 256, 512 or 1024. |
| `family` | `polar`, `pac`, `polar_subcode` or the generation template `ebch`. |
| `method` | `pw`, `rm_pw`, `ga`, `rm_ga`, `bec` or `5g`. |
| Method parameters | `beta` from 1 to 4, `design_snr_db` from −20 to 40, or `erasure_probability` strictly between 0 and 1 as applicable. |
| `pac_generator` | Binary array starting with 1, no longer than N. |
| `ebch_distance` | Even integer from 2 to N. K must fit the parent dimension. |
| `crc` | Null or an object with `width` from 1 to 32 and a full polynomial including the constant term. |
| `systematic`, `bit_reversal` | Boolean flags. Optional `systematic_positions` must define an invertible submatrix. |

Use `POST /api/codes/normalize` with `{"code": ...}` to canonicalize an edited object. To add a code, pass the full object under `code` to `POST /api/codes/save`. Supply `original_id` only to replace a specific entry. `GET /api/codes` lists saved codes. Duplicate constructions are rejected. Names, descriptions and UI construction hints do not change the scientific identity.

The generator UI can store `metadata.construction.valid_for_code_hash`. A mismatch indicates that the original method describes a previous construction. An eBCH distance certificate has its own binding. Treat imported metadata as descriptive information.

`POST /api/codes/from-matrix` accepts a full-rank binary K×N `matrix` or supported Z text, plus optional `name`, `crc`, `systematic` and `bit_reversal`. `POST /api/codes/encode` expects a normalized code and exactly K message bits including any CRC supplied by the caller. For IRA-LDPC choose `design="ldpc_ira"` and inspect the designer parameters returned by `GET /api/programs`. The 5g generator selects mother-code positions. A complete NR rate-matching and air-interface chain requires additional processing.

## Preview a classic batch

Create a sequence with `POST /api/sequences` and `{"name": "Trial"}`. Use its returned `id` as `{id}`. Substitute the saved code's `code_hash` in the next body, then send it to `POST /api/sequences/{id}/tasks/preview`.

```json
{
  "code_ids": ["<code_hash>"],
  "list_sizes": [4, 8],
  "config": {
    "snrs": [1.5, 2.0],
    "seed": "9223372036854775807",
    "adaptive": false,
    "max_frames": 128,
    "chunk_size": 64,
    "batch_size": 8
  },
  "start": false
}
```

This preview covers four tasks. To create them, submit the same body to `POST /api/sequences/{id}/tasks/batch`. The example leaves them paused. Pass large seeds as decimal strings to preserve precision in JavaScript. All codes within a sequence share N and payload.

## Live results, budgets and stopping

`GET /api/live/sequences` lists sequence summaries. `GET /api/live/sequences/{id}` returns a sequence, tasks and a revision. Request `?since={revision}` for changes. If `full` is true, replace the cached task set. Otherwise, remove IDs in `removed` and replace or add records in `tasks` by ID.

Use `points[].frames` for committed counts. In-flight work can change independently. Preserve null BER values. A false `ber_complete` on a reported BER indicates partial coverage. Use `GET /api/sequences/{id}/csv` for the result table and `GET /api/sequences/{id}/events` for paged logs.

Pause and resume endpoints are `POST /api/sequences/{id}/pause` and `POST /api/sequences/{id}/resume`. Wait for a paused state before performing operations that require a stopped sequence. A browser disconnect does not pause work.

To alter a budget, send `budget` with the fields to change among `min_frames,max_frames,extended_max_frames,auto_extend,adaptive` to `POST /api/tasks/{task_id}/budget` or `POST /api/sequences/{identity}/budget`. For the latter supply `task_ids` to restrict the update and `expected_revisions` keyed by task ID to detect concurrent edits. Preserve the committed counts and ordered caps. A fixed run stops at `max_frames`. Precision targets apply to adaptive runs. Use `stop_rule=fer_upper` with `fer_target` for the FER upper-bound rule. Fixed comparisons keep shared settings.

For fast all-zero LLR simulations choose a compatible `config.channel` or use top-level `channels` for a classic sweep. The default is BPSK AWGN. Built-in models include Rayleigh, Rician, shadowed Rician, Nakagami and Doppler options. Use program metadata to identify active fields. For a signal waveform use an I/Q channel instead. Retrieve the task snapshot to see effective settings.

## Personal names, seeds and pairing

Open Accounts → Naming rules to insert fields, check examples and save defaults. Explicit names win. An empty sequence name uses the configured rule and adds a suffix if necessary. Empty rules restore built-in names. Add a single-line note of up to 100 characters in the code library, sequence editor, batch form or task details. Changing a library note leaves existing task snapshots intact. Separate search terms with spaces.

Open the used-seed list when creating tasks. Search by seed, note, sequence, code, channel, task or L. Star a seed, add a note, or inspect its jobs. Selecting the number alone reuses only the seed. Choosing a baseline lets you apply its SNR, channel, chunk size and batch size without replacing the code or decoder. Editing the seed clears the baseline. Check the effective seed and stream index in the preview.

In Plots, select filtered curves or track active runs. For paired comparison, select A and find matching streams for B. Length, payload, SNR, channel, seed, stream index and sampler-specific batching must match. Only the aligned prefix counts, with complete episodes for time-varying channels. Restore or rebuild archived frames first. Task detail charts show recent cumulative estimates seen by the current browser with independent Y scales. Unavailable BER stays unknown.

Use `GET /api/naming` for fields, `POST /api/naming` with `rules` and optional `save:true`. Sequence creation accepts `auto_name:true`. Sequence, batch, task creation and code generation accept `note`. Send `note` to `POST /api/codes/{id}/note` or `POST /api/tasks/{id}/note`. `GET /api/seeds` takes `q,starred,order,offset,limit`. Order by `recent,frequent,seed`. `POST /api/seeds/{seed}/preference` accepts `note,starred`. `GET /api/pairing/tasks` supports `q,seed,baseline,compatible,offset,limit`. Pass `limit` for pagination, omit for the original list. Transmit seeds from 0 through 9223372036854775807 as decimal strings.

### Events and downloads

Use `GET /api/events` or `GET /api/sequences/{identity}/events` with `cursor,limit,level,category,q`. Continue while `has_more` with `next_cursor` even when a filtered page has no results. `GET /api/tasks/{task_id}/chunks` pages through committed metadata. For selected jobs use `POST /api/sequences/{identity}/export-selected` with `task_ids` and `format` set to `csv` or `zip`. Respect the filename in Content-Disposition.

For plot exports use `POST /api/plots/export-code` with `language` set to `python` or `matlab`, `data_mode` set to `embedded` or `csv` and the visible `snapshot`. The result is a script or a ZIP containing the script, data and original snapshot. Keep measured zeros distinct from missing data. `axes.xaxis` selects `eb`, `es`, `es_qpsk` or the waveform `sample` axis. Store exact seeds as decimal strings.

## Archive, replay and restore

Open task details and choose **Archive** for completed, failed or paused tasks with committed frames. Compress to keep a downloadable lossless ZIP. Keeping only statistics replays every batch first. Original frame files are permanently deleted only after matching the original bytes. Enter the full task name and acknowledge the irreversible deletion. Both modes keep cumulative and per-batch statistics. Manage archive restores compressed frames or rebuilds missing frames and verifies every original SHA-256 before further simulation. Keep the same program versions, snapshots and numerical environment. Legacy deletions without batch boundaries and hashes cannot be certified. Back up important data first. Frames here mean the stored error flags, bit-error counts and available SCL error records.

POST `action` (compressed, statistics, restore or cleanup) to `/api/tasks/{task_id}/archive/preview`. POST the same action and returned token to `/api/tasks/{task_id}/archive`. For irreversible actions also supply `confirm_name` and `confirm_delete=true`. GET `/api/archives/jobs/{key}` for progress or POST an empty object to its `/cancel` endpoint before commit. GET `/api/tasks/{task_id}/archive/download` for the compressed archive. Backups include frame archives. POST ZIP bytes to `/api/backups/restore?preview=true` to check storage and SHA-256, then POST the token and sha256 to `/api/backups/restore/confirm` within five minutes. Add `cancel=true` to discard the upload. Omitting preview preserves direct restore.

### Backup and maintenance

`POST /api/backups/jobs` accepts `sequence_ids` and optional `rate_mib_s`, default 64 and 0 for unlimited. Poll `GET /api/backups/jobs/{key}`. Download completed jobs from `/download` or POST `{}` to `/cancel` during preparation. For synchronous backups send `sequence_ids` to `POST /api/backups/sequences`. Use `GET /api/backups/codes` and `POST /api/backups/import-codes` for the separate library. Export personal templates independently. Retain program packages, accounts, settings and credentials in a protected full-installation backup after a safe stop.

For old scattered samples, `POST /api/compactions/jobs` with `sequence_ids`. At `awaiting_confirmation` use `/keep-originals` to keep the source files. Only a verified selection with the exact `confirmation_token` and original `sequence_ids` can request `/delete-originals`. Direct legacy chunk deletion has no replay guarantee. For recoverable statistics-only storage use the archive workflow.

Read `GET /api/verification` for startup status. An administrator can pause all work and POST `{"mode":"full"}` to `/api/verification/start` for a complete audit. The administrative update flow uploads a trusted portable ZIP to `POST /api/updates/upload` and uses the returned token at `POST /api/updates/apply`. `POST /api/system/shutdown` drains outstanding work. A browser disconnect leaves the server running.

## Accounts, grants and shared compute

Initialize a new server with the setup token, an email and a password of 10–256 characters. Legacy administrators can leave email blank, sign in with the original password and add an email in **Accounts**. Historical experiments without an owner remain in the original workspace. Email is the login ID. No email service is required.

Registration is closed by default. Administrators may open registration, manage non-administrators, create groups, set weights from 1 to 16 and choose whether to show aggregate running user and task counts. New registrations join the researcher group. Grant imports to a separate group when registration is open. Only administrators or explicitly authorized groups can import. All accounts share the program catalog. Sequences, saved codes, statistics, plots, seeds, logs, backups and program notes are private. Disabling a user safely pauses work after in-flight batches finish.

POST `email` and `password` to `/api/auth/login`. GET `/api/auth/status` for your profile, CSRF and registration status. Public signup uses `POST /api/auth/register`. Administrators list and create accounts at `/api/admin/accounts`, edit non-admins at `/api/admin/accounts/{id}`, set priority, can_run and can_import at `/api/admin/groups/{name}` and update registration and show_activity at `/api/admin/policy`. Keep the session cookie and pass `X-CSRF-Token` on authenticated writes.

## HTTP endpoint directory

Generated from OpenAPI. `read`, `templates`, `run` and `programs` indicate the grant needed for a personal token. A suitably authorized browser session also works on those routes. Session-only operations can require administrator rights. Local control is reserved for the loopback launcher. Replace placeholders such as `{identity}` with returned identifiers.

<!-- generated-routes -->

### Accounts and permissions

| Method | Path | Access |
|---|---|---|
| GET | `/api/admin/accounts` | Session |
| POST | `/api/admin/accounts` | Session |
| POST | `/api/admin/accounts/{identity}` | Session |
| POST | `/api/admin/groups/{name}` | Session |
| POST | `/api/admin/policy` | Session |
| POST | `/api/auth/login` | Public |
| POST | `/api/auth/logout` | Session |
| POST | `/api/auth/profile` | Session |
| POST | `/api/auth/register` | Public |
| POST | `/api/auth/setup` | Public |
| GET | `/api/auth/status` | Public |
| GET | `/api/tokens` | Session |
| POST | `/api/tokens` | Session |
| POST | `/api/tokens/{identity}/revoke` | Session |

### Agents and contracts

| Method | Path | Access |
|---|---|---|
| GET | `/api/agent/context` | read |
| GET | `/api/agent/contract` | read |
| GET | `/api/agent/examples` | read |
| GET | `/api/agent/programs` | read |
| POST | `/api/agent/programs/check` | read |
| POST | `/api/agent/programs/stage` | programs |
| GET | `/api/code-schema` | read |
| GET | `/api/docs` | Session |
| GET | `/api/mcp/guide` | read |
| GET | `/api/openapi.json` | read |

### Programs

| Method | Path | Access |
|---|---|---|
| GET | `/api/programs` | read |
| POST | `/api/programs/availability` | Session |
| GET | `/api/programs/contract` | read |
| POST | `/api/programs/import` | programs |
| POST | `/api/programs/preference` | Session |
| POST | `/api/programs/preview` | run |
| POST | `/api/programs/uninstall` | programs |
| POST | `/api/programs/uninstall/preview` | programs |
| POST | `/api/programs/visual` | read |
| GET | `/api/programs/visual/{key}` | Session |

### Code design

| Method | Path | Access |
|---|---|---|
| GET | `/api/codes` | read |
| POST | `/api/codes` | run |
| POST | `/api/codes/encode` | run |
| POST | `/api/codes/from-matrix` | run |
| POST | `/api/codes/generate` | run |
| POST | `/api/codes/normalize` | read |
| POST | `/api/codes/save` | run |
| GET | `/api/codes/{identity}/export` | Session |
| POST | `/api/codes/{identity}/note` | run |
| GET | `/api/crc-suggestions` | read |

### Templates, experiments and signal previews

| Method | Path | Access |
|---|---|---|
| POST | `/api/comparisons` | run |
| POST | `/api/comparisons/preview` | read |
| GET | `/api/comparisons/{identity}` | read |
| POST | `/api/experiments` | run |
| POST | `/api/experiments/preview` | read |
| POST | `/api/signals/bits` | run |
| POST | `/api/signals/bits.npz` | run |
| GET | `/api/signals/contract` | read |
| POST | `/api/signals/trace` | run |
| POST | `/api/signals/trace.npz` | run |
| GET | `/api/templates` | read |
| POST | `/api/templates` | templates |
| POST | `/api/templates/check` | read |
| POST | `/api/templates/from-sequence` | read |
| GET | `/api/templates/{identity}` | read |
| POST | `/api/templates/{identity}/availability` | templates |
| POST | `/api/templates/{identity}/create` | run |
| POST | `/api/templates/{identity}/preview` | read |

### Sequences, tasks and downloads

| Method | Path | Access |
|---|---|---|
| GET | `/api/live/sequences` | read |
| GET | `/api/live/sequences/{identity}` | read |
| GET | `/api/sequences` | read |
| POST | `/api/sequences` | run |
| GET | `/api/sequences/{identity}` | read |
| POST | `/api/sequences/{identity}/budget` | run |
| GET | `/api/sequences/{identity}/csv` | read |
| GET | `/api/sequences/{identity}/events` | read |
| GET | `/api/sequences/{identity}/export` | Session |
| POST | `/api/sequences/{identity}/export-selected` | Session |
| POST | `/api/sequences/{identity}/pause` | run |
| POST | `/api/sequences/{identity}/resume` | run |
| GET | `/api/sequences/{identity}/statistics.csv` | read |
| POST | `/api/sequences/{identity}/tasks/batch` | run |
| POST | `/api/sequences/{identity}/tasks/preview` | read |
| POST | `/api/sequences/{identity}/update` | run |
| GET | `/api/tasks` | read |
| POST | `/api/tasks` | Session |
| POST | `/api/tasks/{identity}/note` | run |
| GET | `/api/tasks/{task_id}` | read |
| POST | `/api/tasks/{task_id}/archive` | Session |
| GET | `/api/tasks/{task_id}/archive/download` | Session |
| POST | `/api/tasks/{task_id}/archive/preview` | Session |
| POST | `/api/tasks/{task_id}/budget` | run |
| GET | `/api/tasks/{task_id}/chunks` | read |
| GET | `/api/tasks/{task_id}/csv` | read |
| GET | `/api/tasks/{task_id}/export` | Session |
| POST | `/api/tasks/{task_id}/pause` | run |
| POST | `/api/tasks/{task_id}/priority` | run |
| POST | `/api/tasks/{task_id}/resume` | run |
| GET | `/api/tasks/{task_id}/scl-errors.csv` | read |
| GET | `/api/tasks/{task_id}/statistics` | read |
| GET | `/api/tasks/{task_id}/statistics.csv` | read |

### Metrics and plots

| Method | Path | Access |
|---|---|---|
| GET | `/api/plot-curves` | read |
| GET | `/api/plots` | read |
| POST | `/api/plots` | Session |
| POST | `/api/plots/export-code` | Session |
| POST | `/api/plots/import-csv` | Session |
| GET | `/api/statistics` | read |
| GET | `/api/statistics/curves` | read |
| POST | `/api/statistics/curves` | read |

### Seeds, pairing, naming and events

| Method | Path | Access |
|---|---|---|
| GET | `/api/events` | Session |
| GET | `/api/naming` | Session |
| POST | `/api/naming` | Session |
| GET | `/api/pairing/compare` | read |
| GET | `/api/pairing/tasks` | read |
| GET | `/api/seeds` | read |
| POST | `/api/seeds/generate` | run |
| POST | `/api/seeds/{seed}/preference` | run |

### Archives, backups and compaction

| Method | Path | Access |
|---|---|---|
| GET | `/api/archives/jobs` | Session |
| GET | `/api/archives/jobs/{key}` | Session |
| POST | `/api/archives/jobs/{key}/cancel` | Session |
| GET | `/api/backups/codes` | Session |
| POST | `/api/backups/import-codes` | Session |
| GET | `/api/backups/jobs` | Session |
| POST | `/api/backups/jobs` | Session |
| GET | `/api/backups/jobs/{key}` | Session |
| POST | `/api/backups/jobs/{key}/cancel` | Session |
| GET | `/api/backups/jobs/{key}/download` | Session |
| POST | `/api/backups/restore` | Session |
| POST | `/api/backups/restore/confirm` | Session |
| POST | `/api/backups/sequences` | Session |
| GET | `/api/backups/sequences/download/{token}` | Session |
| POST | `/api/backups/sequences/prepare` | Session |
| GET | `/api/compactions/jobs` | Session |
| POST | `/api/compactions/jobs` | Session |
| GET | `/api/compactions/jobs/{key}` | Session |
| POST | `/api/compactions/jobs/{key}/cancel` | Session |
| POST | `/api/compactions/jobs/{key}/delete-originals` | Session |
| POST | `/api/compactions/jobs/{key}/keep-originals` | Session |
| POST | `/api/delete-confirm` | Session |
| POST | `/api/delete-intents` | Session |

### Runtime and maintenance

| Method | Path | Access |
|---|---|---|
| POST | `/api/files/reload` | Session |
| GET | `/api/health` | Public |
| POST | `/api/local/stop` | Local control |
| POST | `/api/resources` | Session |
| GET | `/api/system` | Session |
| POST | `/api/system/shutdown` | Session |
| POST | `/api/updates/apply` | Session |
| POST | `/api/updates/upload` | Session |
| GET | `/api/verification` | Session |
| POST | `/api/verification/start` | Session |
