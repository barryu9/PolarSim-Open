# PolarSim v3.1.1 user guide

**Choose the question first.** A statistics task measures error rates, program outputs or time for one configuration. A comparison holds common conditions fixed and compares two or more variants against a baseline. A template saves either workflow, its inputs and the choices left open at launch.

| Goal | Where to start | Inspect first |
| --- | --- | --- |
| Try waveforms without creating a code | Templates → Waveform only · Noiseless loopback | 36 samples/frame, 3 filler bits and zero bit errors |
| Compare three waveforms | Templates → OFDM / OTFS / AFDM | Sample count, energy, PAPR and BER |
| Plot a Polar or PAC FER curve | Generator → Save → Polar SCI Monte Carlo | Interval and coverage |
| Test one component | Channel-only BER, Encoder weights, Decoder with controlled LLR, or New sequence → Custom link | First frame, weights, LLR and bit errors |
| Compare decoder speeds | Decoder timing and errors | Time per frame, throughput and FER |
| Reproduce a paired run | Seeds → Select baseline → Compare plots | Sampling conditions and shared prefix |
| Free disk space | Task details → Archive | Size estimate, replay and backup |
| Integrate programs or an agent | [Programs](PROGRAMS.en.md), [waveforms](WAVEFORMS.en.md), [MCP](MCP.en.md), [HTTP API](API.en.md) | Grants, batching, versions and fingerprints |

## Install, sign in and stop safely

1. Extract `PolarSim-v3.1.1-Portable-Windows-x64.zip` to a writable folder on Windows x64. Run `Install.cmd` and let the self-test finish. This folder is the installation. Open `http://127.0.0.1:8787/` or read `docs/help.en.html` offline. Use a separate data directory for each running server.
2. Read the one-time setup code in `data/first_login.json`. Register the administrator email and a password of at least 10 characters. A legacy administrator can leave email blank, use the previous password and bind an address after login. Both the sign-in page and the workspace offer 中文 and English. A new account starts with an empty code library. Uncoded experiments work immediately.
3. Use `SafeStart.cmd` to start and `OpenWeb.cmd` to open the manager. Closing the tab or signing out leaves the service running. Before moving the installation, use the safe shutdown action under Backups & restore or run `SafeStop.cmd`. Wait for outstanding chunks to commit. After a reboot, start the service again. Paused jobs remain paused.
4. Running simulations requires compute access. Creating, editing and previewing personal templates requires no program import rights. For disabled controls, check the tooltip, group privileges and selected program version.

## Your first experiments

### Uncoded 16-QAM and OFDM

**Quick preview**　Open Templates → Waveform only · Noiseless loopback → Use template. With compute access, choose Inspect bits or Preview I/Q. Each dialog can export the first batch as NPZ. Close the dialog to finish without creating a sequence or committing frames. Choose Create sequence to record statistics. Follow the steps below to build the same link manually and add noise.

1. Open Sequences → New sequence → Custom link. Choose Statistics. Enable only Transceiver and set 125 bits per frame. Choose OFDM, qam16, block size 16 and prefix length 2. Use 128 fixed frames, batch 16, chunk 64 and seed 724.
2. Each 125-bit frame gets three filler bits, yielding 32 symbols and 36 complex samples after two prefixes. Choose Inspect bits and Preview I/Q. With noiseless loopback expect zero hard-decision errors and overlapping constellations. This is sufficient to test the transceiver alone.
3. Enable Channel and choose I/Q · AWGN. Set Eb/N₀ to `0, 2, 4`. Confirm three tasks before creating the experiment. Open task statistics after the first committed chunk or download the preview NPZ. The short run is a functional check. Increase the frame budget before drawing conclusions about low error rates.

### Polar Monte Carlo

1. In Generator, choose Polar, N=128, payload 64 and GA with a design Eb/N₀ of 2 dB. Leave CRC off. Generate, inspect and save. The design point controls position selection. Simulation points are set independently.
2. Use Templates → Polar SCI Monte Carlo. Choose that code, L=8, Eb/N₀ `1.5, 2, 2.5`, frame budget and precision. Check the task count. Choose fixed frames if you want an exact total. Open the sequence for live plots and SCL diagnostics.
3. SCI here names the sequential interval workflow. It uses the existing FER confidence sequence and SCL decoder. A separate SC template sets L=1.

## Workspace, search and language

Use the sidebar to move between simulations, code design and administration. Open the navigation menu on a phone. The connection indicator shows processor load, memory, scheduler heartbeat and in-flight work. The activity indicator, if enabled by an administrator, shows aggregate users and running tasks.

Press `/` to search all five guides in this language. Separate keywords by spaces, move with arrow keys, press Enter to follow a result or Escape to close. Use Copy example above code blocks. The language switch does not translate names, custom notes or archived log entries. Hover or focus important controls for help. Browser preferences are optional. Clearing Remember settings removes that form’s saved values. Passwords and code documents are excluded.

## Choose or build a template

Twelve built-ins cover waveform loopback, channel only, encoder weights, controlled LLR, adaptive polar simulation, SC, SCL list sweeps, LDPC normalized min-sum, isolated decoder timing, uncoded QAM, paired OFDM / OTFS / AFDM, and coded OFDM. Comparisons use fixed budgets. Review sampling policy and baseline before comparing outputs.

In a comparison template or a custom link experiment, choose Preview variant to inspect any arm. The baseline is selected initially. Changing the preview leaves the baseline unchanged. Sampling uses the first batch at that arm’s first SNR. Statistical sweeps preview the first job. Wait for validation after editing settings. Accounts without compute access can still check the plan and job count.

Choose New template. Connect the blocks with the switches and set programs, channel conditions, sampling and metrics. Comparisons have a variant editor and shared settings. Check the fields that may change at launch. Other settings stay fixed for this revision. For an empty code slot a temporary example tests the recipe. Launch checks the actual codes again. Use More in a sequence or the actions on one task to save settings as a template. For mixed configurations or incomplete sweeps start with one task.

Anyone can create personal templates without administrator approval. Customize a built-in to make your own copy. Details lets you review earlier revisions, export JSON or archive and restore. Template JSON carries parameters and version references only. Provide the matching codes and programs at the destination. Revisions do not change existing tasks. A sequence backup retains the template reference. Export your personal recipes separately. Compute and program installation permissions are independent.

### Build a waveform template

1. Open Templates → New template. Name it “16-QAM loopback” and select Statistics. Enable Transceiver alone. Select single carrier or OFDM and qam16. For a block waveform set width and prefix.
2. Set 125 source bits, fixed frames and seed 724. Highlight BER, EVM and PAPR. Leave source width, sampling budget, seed and waveform settings open to changes. Save and choose Use to inspect the launch form.
3. To compare waveforms, copy the template and select Comparison. Open the variant editor, set common inputs and choose two or more variants. Pick the reference. Check the common metrics, units and sample policy before running.
4. If a template points to a disabled, removed or changed program, restore the original or explicitly select a new revision and preview again. Import any missing codes or choose a compatible replacement.

## Custom links and bit inspection

Open New sequence → Custom link. Select statistics or comparison. Coding, transceiver, propagation and decoding can be switched independently. Follow the preview to check the actual reference, hard decisions and metrics. The template editor uses the same controls.

- For waveform measurements, disable coding and decoding. Set bits per frame. Keep an I/Q channel or switch propagation off for noiseless loopback. Try Uncoded QAM or OFDM / OTFS / AFDM.
- For channel measurements alone, direct LLR channels use an all-zero reference with hard decisions. This fast path uses the selected code length, rate and decoder profile and skips message encoding.
- With both waveform and propagation off, try Encoder weights or Decoder with controlled LLR. Random, all-zero and all-one messages run the selected encoder. A zero word bypasses encoding. Flip indices are zero-based and identical in every frame. Choose a positive LLR magnitude and one point. Use a fixed frame count for deterministic inputs.
- Without FEC decoding, BER uses N transmitted bits and excludes waveform filler. With a decoder it uses net payload bits. Built-in decoders need a compatible code. An extension may support `x_uncoded`. Comparisons reject mixed BER references.

Use the same request for `POST /api/experiments/preview` and `POST /api/experiments`. Use `source_bits` or a nonempty `code_ids` list. Omit `waveform` for direct LLR input. Omitting the channel still defaults to AWGN. Select `iq_loopback` with a waveform or `llr-input` without one to skip propagation. For example `{"config":{"source_bits":32,"channel":{"model":"llr-input","parameters":{"source":"ones","strength":12,"flips":"1,4"}},"snrs":[0],"max_frames":37,"adaptive":false},"start":false}` produces two sign errors per frame. After 37 frames the count is 74 / 1184, BER 0.0625.

`POST /api/signals/bits` and MCP `bit_trace` accept `task_id` or `experiment` and optional `frames` from 1 to 64. Inspect the first 256 bits of frame one, received LLR, per-frame weights and pre-decoder error counts. `POST /api/signals/bits.npz` exports all bits of the previewed frames without committing samples.

| Input | Path | Output |
| --- | --- | --- |
| 2–16384 source bits | Waveform with an I/Q channel or loopback | Hard decisions or a compatible x_uncoded program |
| Stored code | Waveform with an I/Q channel or loopback | Real encoded messages with either FEC decoding or transmitted-bit decisions |
| Raw width or code profile | Direct LLR channel | Fast all-zero reference with the chosen rate and optional decoder |
| Random, zero or one messages | No waveform and no propagation | Optional encoder, weights and controlled decoder input |
| Zero word | Controlled LLR sign changes | Bypass encoding and test the decoder |

SCL requires Polar, PAC or a compatible subcode profile. Normalized min-sum needs LDPC or binary linear parity checks. The decoder switch is disabled for raw bits when no compatible extension is installed. Correct the program choices or parameters indicated by the preview before publishing jobs.

## Waveforms, constellations and energy

Open New sequence → Custom link. Enable the transceiver, then choose coding and decoding as needed. Pair single carrier, OFDM, OTFS or AFDM with BPSK, QPSK or 16/64/256-QAM. Use noiseless loopback, complex AWGN, flat fading or two paths with frequency offset. Preview the constellation and transmitted and received samples, then download the first batch as NPZ. Uncoded experiments require only a bit count. Jobs without a waveform retain the original fast path.

Select FER, BER, pre-decoder BER, SER, EVM, PAPR, sample count, channel powers and timing. Compare variants against one baseline. The FER and BER plots offer an I/Q SNR axis based on payload bits per transmitted sample. Eb includes prefix and filler. Loopback has no sample SNR. The built-in models assume independent frames, ideal synchronization and known CSI.

QPSK and 16/64/256-QAM select the constellation. Combine them with single carrier, OFDM, OTFS or AFDM. The transmitter pads to a whole block or grid using random bits. OTFS has a Doppler bin count. AFDM has c₁ and c₂. For two paths the delay must fit the prefix. Reduce oversized grids or batches if the preflight exceeds a limit.

I/Q preview uses the first point and first batch. Check samples, noise, constellations and hard decisions. Download the preview as NPZ. A third-party transceiver may expose different plots. A direct LLR source has bits and soft information only.

Built-in models simulate independent complex-baseband frames under ideal synchronization and known channel conditions. Loopback adds no noise. Flat fading supports a normalized frequency offset. Two paths uses one direct path plus a delayed echo. For practical timing recovery, channel estimation or RF impairments, provide a corresponding implementation. For waveform comparisons hold message width, constellation, sample count, frame energy, channel and batch size constant. See [the signal contract](WAVEFORMS.en.md) for units, transforms and restrictions.

## Direct LLR channels and Doppler

Under Add tasks, select one channel or add several to the channel set. A nonempty set is used as the submitted list. Inspect it before confirmation. Choose BPSK or Gray QPSK. QPSK requires even N and shares a gain between adjacent coded bits. The legacy fast path uses unit mean power, an all-zero reference and known channel state.

| Channel | Settings |
| --- | --- |
| AWGN | No fading. Original BPSK jobs retain their random stream |
| Rayleigh | Complex Gaussian scatter without a dominant line of sight |
| Rician | K_dB ranges from −60 to 60 dB and compares mean line-of-sight and scattered powers |
| Shadowed Rician | Gamma-distributed line-of-sight power, K_dB as above and m from 0.01 to 1000 |
| Nakagami-m | m from 0.5 to 1000. Unit mean power with Gamma(m, 1/m) gain power |

Use one gain per frame, per symbol, per block of B symbols or a time-varying episode. B cannot exceed the symbol count per frame. Fs ranges from 1 to 10⁹ symbols/s. Maximum Doppler lies between zero and Fs/4. A line-of-sight offset can range from −Fs/4 to Fs/4. Choose an even 8–128 sinusoids and 1–1024 frames per independent episode. Common frequency offset is ideally compensated. The simulation settings are custom parameters, without a measured environment preset.

For time-correlated experiments the unit used for FER precision is a complete independent episode. An incomplete tail contributes to overall error totals but cannot provide a complete independent episode. Check the number of confidence frames in task details. For comparisons set a fixed frame budget divisible by all episode lengths. BPSK, QPSK and Doppler samplers retain their respective historical streams.

## Code design and validation

Open **Generator**. For a small example, choose **Polar** with zero freezing, **PW**, length `64` and payload `32`. Leave CRC off. Select **Generate preview**, inspect the resulting bit map, then **Save to library**. You can also download the JSON or open the result as a new draft in the editor.

The preview reports the construction's dimension `K = payload + CRC width` and net rate `R = payload / N`. Changing a parameter invalidates the old preview. The server validates the full construction before you can save it. An identical code under a different name cannot be added twice.

| Choice | How it selects positions |
| --- | --- |
| PW | Rank by polarization weight, using β from 1 to 4. |
| RM-PW | Prefer larger Hamming weight, then apply PW. |
| BEC | Prefer smaller recursively computed erasure probabilities. Enter a probability strictly between 0 and 1. |
| GA | Rank by mean LLR for BI-AWGN using the net rate. The design Eb/N₀ may range from −20 to 40 dB. |
| RM-GA | Prefer larger Hamming weight, then use the GA ranking. |
| 5G NR | Use the mother-code reliability order for powers of two from 32 to 1024. The full NR encoding chain is outside this option. |

Length `N` must be a power of two from 2 to 16384. For a conventional Polar code, freeze all remaining inputs to zero. For PAC, supply at most `N` binary taps starting with 1, separated by spaces or commas. For dynamic freezing, assign a frozen position from earlier positions only, for example `u[6] = u[1] ^ u[3]`. Omitted frozen positions are zero.

An eBCH construction first enforces the parent checks, then selects free positions. Choose an even distance from 2 to N. The parent dimension limits K. Leave the primitive polynomial blank for automatic selection or supply it in decimal or hexadecimal. A distance certificate supplies a lower bound for its associated code. Editing the construction can invalidate that association.

CRC uses a full polynomial including the leading and constant terms. For width 8, `0x107` and `x^8+x^2+x+1` are equivalent. The width may be 1–32. A suggested polynomial replaces your input only when you apply it. Systematic output requires K independent positions. Leave the positions blank to select them automatically.

### LDPC and external designs

Select IRA-LDPC in Generator to inspect parity checks and matrix density. Use ldpc_minsum with L=1, an iteration budget and a normalization factor. The polar code workflow remains available.

The IRA design combines sparse message connections with a dual-diagonal accumulator. Require 0 < K < N. The message degree cannot exceed N−K. The construction seed fixes the checks. A separate simulation seed controls channel draws. This is a generic IRA construction. Extension families prefixed with x_ provide their own definitions, validation and optional HTML or structured diagrams.

### Edit a code

Open **Code library** and filter by method, family, dimensions or CRC. Search also matches names, descriptions and identifiers. Choose a name to edit it. Expand **Rules & identifiers** to inspect the recorded construction and hashes. The bit map runs from input 0 on the left to N − 1 on the right. A column can represent several positions for a long code. Blue is information, green is dynamic freezing and grey is zero freezing. In the generator preview and editor, point or tap on the map to inspect a position. With keyboard focus on the map, use the arrow keys to move one bit at a time, or Home and End to reach the boundaries.

Use **Define manually** for a new code. Supply exactly K distinct information positions, indexed from zero. Edit the structured fields or the raw JSON. If both have changed, explicitly synchronize in the direction you want before saving. Matrix import checks the binary matrix and derives causal constraints.

**Validate and save** updates the selected library entry. A draft opened from the generator or the copy icon saves separately once it has a distinct construction. Existing tasks retain the code snapshot used for sampling.

For Polar designs, K positions are free, with the rest frozen or determined by earlier positions. In an expression such as `u[6] = u[1] ^ u[3]` duplicate terms cancel. Cycles, nonlinear terms, constant 1 and assignments to free positions are invalid. PAC shorthand expands to the causal constraints. Output bit reversal permutes codeword positions. For the supplied CRC polynomial the initial value is zero with no reflection or final XOR. A saved code retains its structural identity when only its name or notes change.

## Sequences, task budgets and stopping

Open **Sequences** and create a sequence. In **Add tasks**, select one or more codes with the same N and payload. Set list sizes, channel configurations and Eb/N₀ points. For a short trial, use a single list size, AWGN and a small fixed frame count. Review the combinations and seed before creating tasks. The review step does not launch any work.

Each combination of code, list size, channel and Eb/N₀ is a task. Groups in the sequence can be collapsed. Search by code, channel, SNR, seed or task ID. The list shows up to 60 rows per page. **Select matching tasks** applies across all pages, and existing selections outside the current filters are counted separately. Group actions include matching rows on other pages. Clear the selection before starting an unrelated batch edit.

The frame bar shows committed frames against the current stage budget. In-flight frames are still being processed. Adaptive tasks can finish before the bar reaches 100%. A task that reached its limit without meeting the precision target is marked separately. Fixed runs stop at the specified frame count. Use the details button for confidence information, SCL diagnostics, chunks, parameter copying and exports.

Pause a task or the entire sequence to stop new dispatches. Work already in flight can still commit. Resume continues at the committed checkpoint. A reduced budget must cover already committed frames. Use **Edit selected budgets** for a subset. Changing a sampling parameter requires a new task.

Choose a range or specific Eb/N₀ points in the conventional batch form. Supply at most 200 distinct points in −20 to 40 dB. The experiment limit is 2000 tasks per sequence. For another seed under identical code, channel, decoder and point settings, create a new sequence. Preview the task details before publication.

Chunks are commit units. Batches are program call units. Smaller chunks update the interface sooner and increase write frequency. Large batches need more memory. A useful starting point is 1024 frames per chunk and 128 per batch. Use smaller batches for large N, list sizes or two-path equalization.

For adaptive tasks choose a relative FER precision or a target FER upper bound. Set minimum frames, initial cap and optional extended cumulative cap in ascending order. Reaching a cap does not imply convergence. Changing a budget leaves committed samples and the seed unchanged. An increase can requeue unconverged jobs. Raising the minimum is necessary if you want an already precise point to run longer. BER, PAPR and other statistics have no implied precision guarantee. Use fixed frames for timing and controlled tests.

## Compute, dispatch and resume

Under Compute resources, choose a thread or process pool, worker count, logical cores, concurrent sequences and reserved free disk space. Recommended values account for memory and available cores. Resource changes drain the previous pool. The server can wait for free disk space or a scheduled time. Investigate integrity errors before resuming.

Group and personal weights guide allocation across accounts. Task and sequence priorities order work within an account. A weight gives opportunities to dispatch work, without guaranteeing a dedicated core or equal completion times. Different lists may have widely different costs. The balanced point strategy considers both committed and in-flight frames and gives waiting points opportunities to run. Check the last dispatch, in-flight frames and first-stage blockers.

A sequence extends its unconverged points once the initial phase finishes. Paused or failed points can hold up that transition. Other sequences can proceed. A pause stops new dispatches. The service may still commit outstanding work. Resume verifies program and sample identities and continues at the first missing frame.

## Statistics, FER, BER and timing

Ordinary jobs are statistics tasks. Open Statistics in task details to filter by keyword and source, export a metrics CSV or inspect program diagrams. The catalog covers FER, BER, FER confidence intervals, code properties, custom outputs and SCL diagnostics. Missing observations and zero denominators appear as a dash. SCL shares divide by SCL error frames. Some flags overlap. The detailed SCL view and frame export retain locations, path metrics and likelihoods. Built-in constellation views show ideal symbols.

Expand Outputs and timing in the batch form. Timing is off by default. When enabled, choose 0–10 decoder warm-ups on the first batch of each chunk and 1–20 measured calls on each batch. A monotonic clock measures worker-side calls including adapter validation and custom outputs. Scheduling, initial construction, warm-up, repeat comparisons, sparse-record conversion, persistence and plotting are excluded. The channel runs once and frame counts stay unchanged. Timing counts only full calls when a prefix is truncated. Microseconds per frame account for covered frames and repeats. Hardware, contention and caches affect wall time. Concurrent tasks provide indicative measurements. Archives, backup and frame rebuild retain original timing.

FER divides error frames by committed frames. For FEC, BER divides net message bit errors by the total covered net payload bits, excluding CRC. With no valid CRC candidate the frame is a failure and the lowest-metric candidate supplies bit errors. Without a decoder, one or more wrong transmitted bits make a frame error. The denominator is N times covered frames and excludes waveform padding. Controlled input time includes input preparation and optional encoding.

### SCL diagnostics

The two main outcomes, first loss of the transmitted path and terminal competition, sum to the number of errors covered by SCL diagnostics. Pruning positions are zero-based u indices. Waveform runs center on the actual word before decoding. Other attributes may overlap, including ties and a list with no valid CRC candidate. Inspect coverage before using shares. A historical frame without diagnostics stays unknown. Check the SCL detail view and export per-error records for list and likelihood analysis.

## Fair comparisons and plots

Select New sequence → Comparison. Compare decoders including L, channels, code designs or full pipelines. Add 2–16 variants, choose the baseline and enter common SNRs, seed, fixed frames, chunk size and batch size once. Identical streams requires matching block length, payload, channel and randomness. Use Same seed only for different channels or rates. This does not imply identical noise. Choose an integer number of Doppler episodes. Each sequence supports up to 2000 points. Pause, resume, back up or archive as usual. Adding or deleting individual points and changing budgets is disabled.

For timing, start with one warm-up and three measured calls. Isolated rotation drains concurrent jobs, then uses one dedicated worker per chunk, rotating the first variant by chunk and SNR index. Process mode pins one logical CPU. Thread mode uses the same thread. Other users may run between chunks. Keep hardware, resource mode and batch sizes fixed, limit external load and repeat the experiment. Ordinary statistics retain parallel execution.

Open Compare results or More → Metric plots. Across sequences, choose stored curves and click Compare metrics. Switch metric, baseline, difference, ratio, line, bars at a selected SNR, log scale and live updates. Common fields share key, unit and reduction. Raw values show committed coverage. Differences and ratios require matched, finished points with the same frame count and full coverage. Design attributes are available immediately. A dash indicates missing data or a zero denominator. Log axes omit non-positive values. Exploratory plots across sequences do not enforce pairing. Export CSV, SVG, PNG, Python or MATLAB. The FER / BER plot and paired-frame view remain available.

### Reading charts

**Overview** shows committed frames, throughput, active sequences and resources. The rate display uses recent snapshots and needs time to populate. The connection indicator opens scheduler details. The sequence log provides a searchable history.

Use the sequence plots or **Compare plots**. For comparison, choose sequences, load their curves, then select curves. FER and BER have independent axes, zoom, legends, PNG downloads and script exports. Hover over a point or focus a canvas and use the arrow keys. Escape dismisses the point information.

Missing BER stays unknown. A partial value covers only chunks with recorded bit statistics. On a logarithmic axis, a zero-error FER point is placed at the upper confidence bound. A zero BER point is placed at the lower display limit. The two conventions differ.

The original Eb/N₀ axis is unchanged by a plotting conversion. With R=payload/N the BPSK Es/N₀ offset is 10 log₁₀(R) and the QPSK offset is 10 log₁₀(2R). The waveform sample SNR offset is 10 log₁₀(payload / samples), including filler and prefix overhead. Inapplicable conversions are unavailable. A zero-noise point uses a label. For comparisons of single-point measurements use the bar chart.

The current rate reflects recent commits. Average throughput uses active time. The ETA is an estimate and depends on convergence and scheduling. On a logarithmic axis, use task details or CSV to distinguish actual zero counts from display bounds.

## Names, notes, seeds and pairing

Open Accounts → Naming rules to insert fields, check examples and save defaults. Explicit names win. An empty sequence name uses the configured rule and adds a suffix if necessary. Empty rules restore built-in names. Add a single-line note of up to 100 characters in the code library, sequence editor, batch form or task details. Changing a library note leaves existing task snapshots intact. Separate search terms with spaces.

Open the used-seed list when creating tasks. Search by seed, note, sequence, code, channel, task or L. Star a seed, add a note, or inspect its jobs. Selecting the number alone reuses only the seed. Choosing a baseline lets you apply its SNR, channel, chunk size and batch size without replacing the code or decoder. Editing the seed clears the baseline. Check the effective seed and stream index in the preview.

In Plots, select filtered curves or track active runs. For paired comparison, select A and find matching streams for B. Length, payload, SNR, channel, seed, stream index and sampler-specific batching must match. Only the aligned prefix counts, with complete episodes for time-varying channels. Restore or rebuild archived frames first. Task detail charts show recent cumulative estimates seen by the current browser with independent Y scales. Unavailable BER stays unknown.

For a proper paired experiment reuse the baseline stream and check the SNR index, sampler, channel settings, N, net payload, batch and chunk rules. Matched waveform runs also require identical sample counts and energy. If frame details were archived, restore them before a frame-level comparison.

## Programs, updates and removal

All four kinds of built-in programs ship with PolarSim and cannot be replaced or uninstalled separately. An administrator can disable a version for new work. Only administrators and groups with import permission can import, update or uninstall third-party programs in the shared library.

- To update, select a ZIP with the same kind and ID and a higher version than all local releases of this program. The web form checks and stages the ZIP. Review its origin and source on the host, then run `ImportProgram.cmd` for compatibility and speed tests. Select Rescan. Both versions remain available. Existing tasks and templates keep their pinned versions.
- To uninstall, check the name, version and fingerprint and confirm removal. This removes the version from new job choices for everyone. Edit dependent templates or reinstall the original. Self-contained saved codes remain usable. New signal jobs that need an external encoder require its registered version.
- Runtime files stay on disk for existing tasks, exports and archival replay. To reinstall, submit identical manifest, source and README files for testing. Give modified files a new version. Back up the complete `programs` directory separately, including `compatibility.json` and any `registration.json` files. Keep them intact during migration.

Find programs by name, ID, version, parameter or output. Read the bilingual README and check the input ranges, output units and diagram. Programs run local code. Review each package from a trusted source before executing it, including after a successful compatibility or performance test. See the [program contract](PROGRAMS.en.md) and [waveform contract](WAVEFORMS.en.md).

## Accounts, grants and global activity

Initialize a new server with the setup token, an email and a password of 10–256 characters. Legacy administrators can leave email blank, sign in with the original password and add an email in **Accounts**. Historical experiments without an owner remain in the original workspace. Email is the login ID. No email service is required.

Registration is closed by default. Administrators may open registration, manage non-administrators, create groups, set weights from 1 to 16 and choose whether to show aggregate running user and task counts. New registrations join the researcher group. Grant imports to a separate group when registration is open. Only administrators or explicitly authorized groups can import. All accounts share the program catalog. Sequences, saved codes, statistics, plots, seeds, logs, backups and program notes are private. Disabling a user safely pauses work after in-flight batches finish.

## Agents, MCP and HTTP

In Accounts open API · MCP and create an expiring token. Set `POLARSIM_API_TOKEN` in the MCP host's secret environment and launch `app\PolarSim.exe --mcp`. Start with `start_here`. From source run `.venv\Scripts\python.exe launcher.py --mcp`. Keep the manager running separately. Offline tools can read contracts, generate examples and check drafts.

Grant read, personal templates, simulation and program management independently. The HTTP interface only inspects and stages drafts. Use `--allow-local-programs` solely for trusted local execution with program permissions. `GET /api/agent/context` returns effective grants. See [MCP setup, five program examples and troubleshooting](MCP.en.md).

Start with `start_here` and `read_guide`. Use `program_scaffold`, `program_check` and `program_stage` before local review. Only run `program_test` and `program_install` when authorized for trusted local programs. Preview the experiment and verify committed coverage. See [MCP](MCP.en.md) and the [API reference](API.en.md).

## Archives, backups, upgrades and migration

Open task details and choose **Archive** for completed, failed or paused tasks with committed frames. Compress to keep a downloadable lossless ZIP. Keeping only statistics replays every batch first. Original frame files are permanently deleted only after matching the original bytes. Enter the full task name and acknowledge the irreversible deletion. Both modes keep cumulative and per-batch statistics. Manage archive restores compressed frames or rebuilds missing frames and verifies every original SHA-256 before further simulation. Keep the same program versions, snapshots and numerical environment. Legacy deletions without batch boundaries and hashes cannot be certified. Back up important data first. Frames here mean the stored error flags, bit-error counts and available SCL error records.

Statistics-only mode removes the original files permanently. Replay checks fresh records against each saved digest. Original wall-clock timing measurements are retained. I/Q arrays for the full experiment are outside the frame records. Download the preview separately when needed.

### Sequence backups

Search for and select one or more sequences. Set the rate limit and start the background backup. It captures committed samples and a fixed log boundary and can run while simulation continues. Download completed work within the displayed retention window. Inspect the checksum and space estimate before confirming restore. Restored sequences have new IDs and preserve the random stream. Finished jobs stay finished and other jobs return paused. Check the new sequence before resuming. The internal raw frame descriptor does not create a code in the library.

### Whole installation

Export the code library and personal templates separately. Sequence backups include code snapshots and the origin template reference. They cannot recover server administration settings or program packages. For a full migration stop safely and copy the complete installation to a separate location. Retain `data`, `portable.json`, `programs`, any custom program path and the original installers. Protect copies containing credentials. Do not overwrite an existing backup or an active dataset.

For v1.1.0 and later, run `Install.cmd -UpgradeZip "D:\Downloads\PolarSim-v3.1.1-Portable-Windows-x64.zip"` in the existing installation. The installer verifies the application and preserves data and local settings. Check the result and task state before starting new work. The old installation files in `versions` are separate from the data backup.

For **v1.0.0**, make a full backup and stop the old server safely. Extract the new ZIP separately and keep the ZIP. In the new folder containing `Install.cmd`, run `.\Install.cmd -UpgradeZip 'D:\Downloads\PolarSim-v3.1.1-Portable-Windows-x64.zip' -TargetDirectory 'D:\PolarSim-old'` in PowerShell. Replace the paths with the ZIP and the old installation root. Check frame counts and task state after the upgrade.

On startup unfinished jobs are checked in the background. Cached checks are incremental. Pause all sequences before running full verification from Maintenance, or use `VerifyData.cmd` with the service stopped. For legacy chunk packing, reserve enough disk space for both representations. Confirm the verification result before deciding whether to remove originals. Keep a backup and do not edit sample digests.

## Logs, exports and troubleshooting

Search sequence logs by level, category or text. Return to the newest page for live updates. The global overview links to each affected sequence. Use CSV for result analysis, ZIP for selected exports and a sequence backup for restoration. Deleting a task or sequence is different from archiving its frame data. Check the selection and full name before confirming deletion.

| Symptom | What to check |
| --- | --- |
| No committed frames yet | Queue, scheduled time, first-stage blockers, free space and in-flight chunks |
| Controls unavailable | Group grants, template locks, enabled program versions and archive state |
| Missing BER or program outputs | Check coverage. Historical unknown values are never replaced by zero |
| Paired run rejected | Compare stream domain, seed, channel, chunk and batch rules, layouts and BER reference |
| Verification or replay fails | Preserve the task ID and original files. Restore the required program and snapshots in an isolated copy. Never replace the stored fingerprint to force continuation |
