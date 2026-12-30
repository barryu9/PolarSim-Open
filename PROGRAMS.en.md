# PolarSim program integration guide · API 1

For signal experiments use the [waveform and I/Q channel batch contract](WAVEFORMS.en.md). The all-zero convention below applies to direct LLR simulations. Signal jobs generate random payloads and translate the received metrics to error coordinates for linear decoders.

Only administrators and explicitly authorized groups can upload or install programs. Enter the authorized email and password at the local `ImportProgram.cmd` prompts. An unbound legacy administrator can leave the email blank. The CLI also prompts for credentials. Before the example below, run its final command to start the isolated instance, complete administrator setup and stop it safely.

Design, waveform, channel and decoder programs have independent versions. Direct LLR experiments use the all-zero word. Signal experiments can omit encoding, decoding or both. Custom batch encoders run when needed by a signal job.

## v2.8 Program updates and removal

All four kinds of built-in programs ship with PolarSim and cannot be replaced or uninstalled separately. An administrator can disable a version for new work. Only administrators and groups with import permission can import, update or uninstall third-party programs in the shared library.

- To update, select a ZIP with the same kind and ID and a higher version than all local releases of this program. The web form checks and stages the ZIP. Review its origin and source on the host, then run `ImportProgram.cmd` for compatibility and speed tests. Select Rescan. Both versions remain available. Existing tasks and templates keep their pinned versions.
- To uninstall, check the name, version and fingerprint and confirm removal. This removes the version from new job choices for everyone. Edit dependent templates or reinstall the original. Self-contained saved codes remain usable. New signal jobs that need an external encoder require its registered version.
- Runtime files stay on disk for existing tasks, exports and archival replay. To reinstall, submit identical manifest, source and README files for testing. Give modified files a new version. Back up the complete `programs` directory separately, including `compatibility.json` and any `registration.json` files. Keep them intact during migration.

`POST /api/programs/import` accepts a ZIP. Supply both `previous_key` and `previous_sha256` query parameters for an update check. To remove a version, post `kind,id,version,sha256` to `/api/programs/uninstall/preview`. Within 180 seconds post those fields plus the returned `token` and `confirm` set to the returned `program` to `/api/programs/uninstall`. Use the same session. Each confirmation is valid once.

## Installation

Review all source code first. Locally installed programs run with the permissions of the server process. There is no sandbox. Restrict write access to trusted operators. The UI and backup importer accept data only. Test new programs on a separate instance.

The manager publishes each verified version to `programs/<kind>/<id>/<version>/` next to `app` and `data` in the portable installation or in the repository root during development. Set `POLARSIM_PROGRAM_DIR` before starting the server to use another absolute directory. Keep earlier versions in place.

| File | Purpose |
| --- | --- |
| manifest.json | UTF-8, up to 64 KiB. Identifier, version, supported families and parameters |
| program.py | UTF-8, up to 2 MiB. Python 3.12 entry points using the bundled NumPy runtime |
| README.zh-CN.md | Optional Simplified Chinese guidance, up to 128 KiB |
| README.en.md | Optional English guidance, up to 128 KiB. The UI displays plain text and falls back to the other language |

Package a single version as a ZIP with files at its root or in one top-level directory. Choose Programs → Import program to check and stage the archive. Uploading never executes code. Review the hash and code on the server, then run `ImportProgram.cmd` and choose the package. You can also drag a trusted local archive or directory onto this command or run `python launcher.py --program-import <path>`. The manager tests the exact bytes in a separate process with a 60-second timeout. Publication happens atomically after a pass. The manager generates a compatibility.json receipt bound to the version and hash. Unverified versions remain unavailable. Choose Rescan to refresh. Compatibility tests check the interface. They cannot certify the safety or scientific validity of the implementation.

For a custom decoder include a minimal `test_code` definition in the manifest. Tests check noiseless decisions, FER and BER consistency, a short final batch, and repeatability. A channel may supply test_code for its test length. Channel outputs must be finite and repeatable. Designer tests inspect normalization and deterministic output. A custom encoder must distinguish all-zero and all-one inputs.

 The ID must begin with a lowercase ASCII letter and contain up to 48 lowercase letters, digits and underscores in total. Versions have three nonnegative numeric components of up to five digits each with no extra leading zeros. The manifest and directory names must agree. Built-in IDs are reserved. Multiple versions can coexist. Select an exact external version.

The manifest and program source determine the SHA-256 fingerprint. Notes and READMEs are separate. Publish algorithm and default changes under a new version. Disabling a version affects new work only. To continue a task whose program has changed or disappeared, restore the original files. Preserve the program directory and runtime separately from sequence backups. Keep all historical fingerprints intact.

## Working example

The repository and bundled source include `examples/programs`. In an isolated developer instance, run the following commands from the source root.

```powershell
$env:POLARSIM_PROGRAM_DIR = (Join-Path (Get-Location) '.dev-data-programs-extensions')
Get-ChildItem -LiteralPath '.\examples\programs' -Recurse -Filter manifest.json | ForEach-Object {
    .\.venv\Scripts\python.exe launcher.py --data .\.dev-data-programs --program-import $_.Directory.FullName
}
.\.venv\Scripts\python.exe launcher.py --data .\.dev-data-programs --port 8898
```

Use `repeat_demo` to design a length-7 repetition code. Select `bsc_demo`, a crossover probability of 0.1, `sum_demo`, L=1, one 0 dB point and a fixed 10,000-frame budget. This example uses the crossover probability directly and ignores Eb/N₀. Compare decoder clipping on a shared stream. With one payload bit, BER equals FER. Each per-frame bit count must be zero or one.

## Manifest and fields

```json
{"api":1,"kind":"decoder","id":"sum_demo","version":"1.0.0","name":"Repetition · LLR sum","families":["x_repeat"],"max_list_size":1,"parameters":[{"key":"clip","type":"number","min":0.01,"max":10000,"default":100,"label":"LLR 限幅","label_en":"LLR clipping"}]}
```

Set `kind` to `design`, `channel` or `decoder`. Use 1–100 characters for `name`. Designers and decoders declare a `families` array. Decoders also declare an integer `max_list_size` in 1–1024. Use 1 for a decoder without lists. Each manifest accepts up to 32 unique parameter keys following the program ID convention.

| Type | Constraints |
| --- | --- |
| integer | Integer min, max and default. Bounds are inclusive |
| number | Finite min, max and default. Magnitudes must fit within 2⁵³−1 |
| boolean | JSON true or false as default |
| enum | 1–64 distinct nonempty strings in choices. The default must appear in the list |

Optional bilingual labels use `label` and `label_en` with up to 80 characters. Hints use `help` and `help_en` with up to 360 characters. Omitted fields take their defaults. Unknown keys and out-of-range values are rejected. Validate cross-field constraints in the program and raise an informative ValueError on failure.

## Designers

`design(parameters: dict) -> dict` returns a JSON code definition. The generated code records its design version, options and structure hash. Keep scientific parameters in the definition. Changing the name or notes preserves identity.

| Family | Definition |
| --- | --- |
| polar / pac / polar_subcode | The original N, profile, support, pac_generator and CRC conventions in code.schema.json. The 5G NR option applies the mother-code reliability sequence |
| ldpc / binary_linear | N from 2 to 16384. Each row of checks contains the zero-based indices of set columns of H. Use two or more distinct columns per row, unique rows, complete column coverage, up to 16384 rows and 262144 edges. Rightmost elimination pivots determine the systematic positions and K. Payload equals K |
| x_ custom family | Supply N, K, payload, a nonempty definition object up to 1 MiB and optionally K systematic_positions. Include all scientific parameters. Declare the same family in the decoder |

Custom programs may implement `encode(code, bits)`. Pass uint8 binary messages [M,K] and return codewords [M,N]. `POST /api/codes/encode` accepts one message or a batch. Ensure channel and code symmetry before using all-zero simulations to represent average behavior.

```json
{"design":"ldpc_ira","design_version":"1.0.0","parameters":{"length":72,"dimension":36,"degree":3,"seed":42}}
```

Send this request to `POST /api/codes/generate` for an IRA-LDPC preview. This generic example omits 5G NR LDPC base graphs and rate matching.

## Optional designer visualization

Implement `visualize(code)` to return a saved preview bound to the code hash. Use either format below.

- Matrix or group diagrams can return `{"type":"groups","label":"Information","rows":[{"label":"A","indices":[0,1]}]}`. Use unique indices in [0,N) in each row. Up to 32 groups or 1024 matrix rows and 65536 total points. Optional label_en provides an English label.
- For custom layouts return an HTML fragment or `{"type":"html","html":"<strong>校验矩阵</strong>","html_en":"<strong>Parity checks</strong>"}`. Each language allows 256 KiB and 6000 nodes. Use properly closed text, table, details, style, inline CSS and basic SVG elements without a document header. The isolated viewer blocks scripts, event handlers, network calls, forms, links and embedded pages.

## Channels

`channel(context: dict, parameters: dict) -> numpy.ndarray` returns finite float64 LLRs [count,N] in transmitted order. Positive values favor zero. For compatibility with the original SCL kernel, divide physical channel LLRs by 2R using R = payload/N.

| Context keys | Meaning |
| --- | --- |
| N, payload, rate | Length, net information bits and R |
| ebn0_db, rho | Eb/N₀ in dB and linear units |
| seed, snr_index | Integer seed from 0 through 2⁶³−1 and fixed stream domain |
| chunk, frame_start, offset, count | Zero-based chunk, absolute first frame of this call, offset within the chunk and frame count |

Derive deterministic random draws only from the supplied inputs. Avoid global random state, clocks, task IDs and worker identities. Identical inputs must reproduce exact results. Pairing checks the program version, channel, seed, domain, SNR, length, payload and batch boundaries. API 1 assumes independent frames for external channels. Correlated frames require the built-in independent-episode modes.

## Decoders

`build_decoder(code: dict, list_size: int, parameters: dict) -> callable` receives a separate copy of the canonical code. A worker may cache the resulting callable. Keep calls independent of mutable state from earlier batches.

`evaluate(llr) -> (flags, bit_errors)` takes [M,N] LLRs. Return bool[M] flags and integer[M] counts in 0 through payload. Enforce `flags == (bit_errors > 0)`. Only the built-in SCL detector provides SCL diagnostics. A bad shape, dtype or inconsistent result prevents the batch from committing.

## Optional stages and reference input

- For the waveform and I/Q channel contracts, `transmit`, `propagate`, `receive`, energy, batching and validation, read `WAVEFORMS.en.md`. All four kinds share versions, bilingual READMEs, visualization, import, update and removal. Built-in adapters `llr-input` and `hard_bits` are protected and reserved. Ordinary channels still supply LLR / (2R) for the all-zero word.
- Decoders may declare `families:["x_uncoded"]`. The manager supplies a frame with N=K=payload for compatibility tests and snapshots. The decoder receives soft values centered on zero and returns one error flag and one bit-error count per frame. Implement algorithms that need absolute symbols or actual samples in `receive`.
- To encode real messages with a custom family provide a batch `encode(code,bits)` and K=payload. Treat uint8 [B,K] input as read-only and return binary [B,N]. With FEC decoding, declare `linear:true` and pass the additivity test. Zero-word decoding can skip encoding. Check frame one and sign flips with `POST /api/signals/bits` or `bit_trace`.

## Tasks and tests

Use `GET /api/programs` to list installed versions. Check new jobs using `POST /api/sequences/{id}/tasks/preview`. Specify an external channel with `config.channel.model`, `version` and `parameters`. Use `config.decoder`, `decoder_version` and `decoder_parameters` for decoding. Tasks pin their stream and programs at creation. Budget edits preserve committed samples.

Run `python -m pytest -q tests/test_programs.py` in the development environment. Tests copy the examples into temporary directories and check process workers, changed source, output validation, checkpoint recovery and repeated trials.

## Batching and outputs · compatibility protocol 2

Use `"batch":"numpy-v1"` in new manifests. Omitting this field in API 1 retains the batch contract. Every new install must pass admission. Existing jobs continue with their original versions and fingerprints. A version 1 receipt is valid only for the earlier interface.

- Process M frames in one call, including M=1 and a final short batch. A channel emits a C-compatible float64 [M,N] array. Treat the decoder input of that shape as read-only. Preserve row order, discard accelerator padding and make each frame independent. Given the same stream, chunk, absolute start and offset, a shorter call must reproduce the corresponding prefix. Subsequent draws for external programs may depend on batch size, so keep it fixed for pairing.
- Cache precomputed constants and reusable buffers at `build_decoder` time. Avoid I/O, process creation and parameter parsing in the frame loop. Use NumPy vectorization or native code. Optional `encode(code,bits)` receives uint8[M,K] and returns a binary [M,N] array. The all-zero experiment needs no per-frame design or encoding call.
- New input types include `text`, `integer_array` and `number_array` alongside integer, number, boolean and enum. Text is single line. Arrays are nonempty with per-element min and max. The optional `max_length` for arrays or text is 1–256, default 256. Supply a valid default. Use comma-separated values in forms and JSON arrays in the API.
- Define up to 16 `outputs` per manifest. Each object has a unique `key` matching `[a-z][a-z0-9_]{0,39}`. Avoid reserved names `constructor prototype length dimension payload rate elapsed_us time_us fps`. Set `type` to number (default), integer or boolean. Optional fields include label, label_en, help, help_en and unit up to 24 characters. Values must be finite with absolute magnitude ≤ 10¹⁰⁰. Integers are bounded by ±(2⁵³−1).
- A designer returns a top-level `outputs` map of scalar values in its code object using reduction `value`. Channels return `(llr,outputs)` and decoders return `(flags,bit_errors,outputs)`. These maps contain exactly the declared keys with one vector of shape [M] per key. No scalar broadcasting. Set `reduce` to mean (default), sum, min, max or rms. Booleans count as 0 or 1. Undeclared programs retain the original return signatures. Keep nondeterministic timing out of plugin outputs.
- The manager names fields `design.key`, `channel.key` and `decoder.key`. Reductions use only the contiguous committed prefix, weighting means by frames and computing RMS from the total sum of squares. Custom outputs persist as summaries. Raw records retain the error bitmap, bit-error counts and available SCL records. Limit each chunk to 4,194,304 custom observations across all vectors. Reduce chunk_size for more fields.
- A channel or decoder may implement `visualize(context)`. The dictionary contains `kind,program,code,N,payload,parameters,list_size,ebn0_db,statistics`. Catalog previews use defaults and test_code with an empty statistics map. Task previews use the task snapshot and its committed metrics. Return the same groups, matrix or isolated HTML fragment as `visualize(code)`, optionally with html_en. Visuals run during preview and admission only. Use no network, external scripts or event handlers.
- Try `repeat_demo`, `bsc_demo` and `sum_demo` 1.1.0 together in `examples/programs`. They demonstrate each signature, vector weights, decision margin, distance, flip statistics and bilingual diagrams. The original 1.0.0 examples remain available.

### Throughput gate

Admission uses defaults and test_code with `min(256,max(4,65536//N))` frames per batch. It tests full and short prefixes, warms both implementations and alternates them for five rounds. If both medians are at most 5 ms per call and either median absolute deviation exceeds 12% of its median, the probe runs eleven rounds in total. Throughput is based on the median across all rounds. Design includes construction and normalization against PW. The decoder reference is SCL L=1. The Polar reference length rounds up to a power of two and is clamped to 16–2048. Channel reference is same-length AWGN. The optional encoder reference repeats the first bit. Measurements exclude file loading, building the decoder, scheduling and persistence.

| Role | Minimum reference fraction | Absolute floor |
| --- | --- | --- |
| design | 5% | 1 design/s |
| channel | 8% | 200000/(32+N) frames/s |
| decoder, encoder | 5% | 10000/(32+N) frames/s |

Both thresholds apply. An administrator can raise them before importing with `POLARSIM_MIN_DESIGN_RATIO`, `POLARSIM_MIN_CHANNEL_RATIO`, `POLARSIM_MIN_DECODER_RATIO` or `POLARSIM_MIN_ENCODER_RATIO`. Set 0.5 to require 50% of the reference. Maximum 100. A 60-second probe timeout also rejects a package. `compatibility.performance` records the test length, batch, reference, requirement and measured throughput. This is a host-specific admission test. Benchmark actual workloads separately. Use `benchmark_programs.py --repeats 7` to reproduce the example tests with frame comparison.
