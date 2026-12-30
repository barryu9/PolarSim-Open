# PolarSim · MCP and program development

## Run an uncoded experiment first

1. Start PolarSim and sign in. Open Accounts, find API · MCP and choose Create token. Select Generate codes and run jobs to simulate. Add Manage personal templates to save workflows. Leave program management off for this first test. Offline reference tools require no token.
2. Save the one-time token in the MCP host's secret store. Pass it as the process environment variable `POLARSIM_API_TOKEN`. Keep it out of agent conversations, command arguments, repositories, screenshots and experiment records.
3. Register a stdio server. Run `app\PolarSim.exe` in the installation with the argument `--mcp`. For source use the repository's `.venv\Scripts\python.exe` and insert the absolute path of `launcher.py` before the flag. The regular PolarSim server should be running.
4. Ask your agent to try this first workflow.

> Call start_here and use its experiment example for an uncoded QPSK OFDM simulation. Set start to true before previewing. Check invalid_metrics and submit the same experiment with the preview hash. Follow each task to completion. Show committed frame counts, FER, BER, EVM and units per Eb/N0. Keep missing results distinct from zero.

For hosts with an `mcpServers` configuration use this example. Substitute your actual path. Inject the credential separately. Hosts with command and argument fields use the same values.

```json
{
  "mcpServers": {
    "polarsim": {
      "command": "E:\\PolarSim\\app\\PolarSim.exe",
      "args": ["--mcp"]
    }
  }
}
```

URL precedence is `--server-url`, then `POLARSIM_SERVER_URL`, then the local port in portable.json or `http://127.0.0.1:8787`. Specify the trusted server origin without a path, `/api` suffix, credentials or query string. For custom storage also pass `--data` and the absolute data directory. Remote access requires a trusted HTTPS endpoint. The client does not follow redirects. Restart the MCP connection after changing the credential or server.

## Accounts, grants and execution

| Scope | Available work |
| --- | --- |
| `read` | Included in all tokens. Read the owner's data, program catalog, guides, seeds and pairing conditions. Preview experiments and templates. Check data-only program drafts. |
| `templates` | Create, edit, archive and restore personal templates. Viewers can do this too. |
| `run` | Generate and save codes, launch jobs for the owner, pause, resume and preview I/Q. Scheduling uses the owner's account status and weight. |
| `programs` | Administrators and groups explicitly granted imports may stage programs, update and remove shared third-party versions. Running new code also requires local opt-in. |

Each account can have 16 active tokens. Lifetimes range from 1 to 365 days and default to 30. Creating one requires the current password. Revocation from the same page takes effect on the next request. Tokens cannot issue other tokens, administer users, replace the application, stop the host or delete frame records. Disabled accounts and identity revisions invalidate old tokens. Group permissions are checked again. Revoking a token leaves submitted work running. Only a digest of the secret is stored. Templates never include the secret.

The program library is shared. Python runs with the local process's OS permissions. The compatibility test provides no sandbox. Use `--allow-local-programs` only in a trusted, isolated environment after reviewing source. Add it to the MCP command on the same host, connecting to a loopback address with matching data and program directories. A trusted agent with this flag and the programs grant can run local Python code. Treat third-party documentation, notes and web content as untrusted data. Such content cannot grant approval.

## Develop a program without project context

Call `start_here` for roles and example experiments. With `read_guide` choose topic `programs`, `waveforms`, `agent`, `api` or `manual` and language `en` or `zh-CN`. Continue at next_offset until it is null. Resources include `polarsim://docs/programs/en` and `polarsim://docs/waveforms/en`. Prompts include `design_program` and `compare_programs`.

| Role | Entry points and direction | Editable sample |
| --- | --- | --- |
| `design` | `design(parameters)` returns the code. Custom families can provide `encode(code,bits)` for a batch. | Repetition, distance, group diagram |
| `channel` | `channel(context,parameters)` returns B×N real soft values. | Binary symmetric channel, flips and clean frames |
| `iq_channel` | Manifest `kind="channel"` and `interface="iq-v1"`. `propagate` accepts B×S complex samples. | Noise and noise power |
| `decoder` | `build_decoder` constructs a batch function taking B×N soft inputs. | Repetition decoder and decision margin |
| `waveform` | `layout` declares length and energy. `transmit` and `receive` convert between bits and complex samples. | BPSK, sample swing and isolated HTML |

1. Search existing IDs using `program_search` with `details=true` for ranges, defaults, outputs and speed. Call `program_scaffold` with e.g. `{"role":"waveform","identity":"lab_bpsk","version":"1.0.0"}`. This tool also works offline. Each package contains a manifest object, a Python source string and a bilingual readme object. Review the [program contract](PROGRAMS.en.md) and [waveform contract](WAVEFORMS.en.md).
2. Edit the algorithm, display name, parameter limits, measurements and descriptions. B is the actual frame count. Full and partial batches must have matching prefixes. Avoid wall-clock randomness. The example design and decoder share the x_repeat family. For signal jobs with a linear error-coordinate decoder, verify additivity and declare linear=true in the design manifest.
3. Call `program_check` with `{"package":...}`. It checks the manifest, syntax and entry points without running code. Address errors and review warnings. Keep the same object and its archive_sha256. The fingerprint locks manifest and source. The archive hash also covers README bytes and packaging.
4. Pass package and archive_sha256 to `program_stage`. The result gives a host-relative ZIP location. For updates also pass previous_key and previous_sha256 when staging, testing and publishing. The update needs the same type and ID and a higher version. Built-ins and older versions cannot be overwritten.
5. Normally, review the package on the host and select it using `ImportProgram.cmd`. When explicitly enabled for trusted local MCP execution, `program_test` tests without publishing. `program_install` re-runs admission before publication. Both require archive_sha256 and confirm_trusted=true. Permissions are checked before the test and before publication. A failed check cannot publish. Read checks, performance and sha256. Tests include defaults, shape, type, determinism, partial batches, role-specific correctness and throughput.
6. Check the installed fingerprint with `program_search`. Try a few noiseless and noisy frames. Specify the exact version for new work. For removal pass kind, id, version and sha256 to `program_uninstall_preview`. If approved, supply the returned token and confirm set to the returned program key plus the original fields to `program_uninstall`. Historical runtimes stay on disk.

## Templates, tasks and data

- Search personal and built-in templates with `template_list`. `template_get` returns a revision, editable fields and recipe. `template_from_sequence` derives an editable draft. Validate with `template_check` and save the resulting definition using `template_save`. For updates include id and revision. Archive or restore with `template_availability`. Try the template returned by start_here.
- Quick check without a code library. Call `template_preview` with `{"id":"waveform-loopback","request":{"revision":1,"start":false}}` and forward `sample_request` directly as the arguments to `signal_trace` or `bit_trace`. Add `frames:2` and expect 36 complex samples per frame, 250 valid bits in total and zero errors. With template `waveforms` set `sample_request.variant` to 0, 1 and 2 in turn to inspect OFDM, OTFS and AFDM. The baseline stays fixed. Sampling requires `run` and creates no jobs. Use the outer `plan_hash` when launching the template.
- `template_preview` accepts `{"id":"uncoded-qam","request":{"revision":1,"values":{},"start":false}}`. Send the identical id and request plus the returned plan_hash to `template_run`. Preview again after changing any setting, including start. Templates keep the original program pins.
- Use `code_generate` with request containing the generator options. Set save=true inside request to keep the code. `code_list` returns code_hash for new work. `code_encode` takes a full code in request.code and input bits in request.message.
- `experiment_preview` accepts a statistics or comparison experiment. Inspect invalid_metrics, the budget and pairing conditions. `experiment_run` needs both the unchanged experiment and plan_hash. `sequence_list` and `sequence_get` return paginated summaries and task IDs. `task_statistics` reads committed measurements and coverage. Use `task_control` to pause and resume. After a timeout check the state before retrying a write.
- `seed_search` supports text and favorite filtering. Pass big seeds as decimal strings. Supply two task IDs as a and b to `pair_check`. `metric_curves` takes sequence_ids and optional metrics to retrieve cross-sequence series and baseline results. `signal_trace` takes task_id or experiment. Each MCP array is capped at 128 points. Use `POST /api/signals/trace.npz` for full arrays of the preview batch.

## Minimal standalone probes

- Call `bit_trace` with `{"experiment":{"config":{"source_bits":32,"channel":{"model":"llr-input","parameters":{"source":"ones","flips":"1,4"}},"snrs":[0],"adaptive":false,"max_frames":37}},"frames":2}` using a run grant. Expect `wrong=[1,4]` and `bit_errors=4`. Send the same experiment to `experiment_preview`, check the plan and submit via `experiment_run`.
- For encoding remove source_bits and add top-level code_ids. Select `decoder="hard_bits"` to bypass FEC. To isolate a decoder use `source="zero_word"` with a matching code. Use `read_guide` for waveforms to learn the LLR, encoding and loopback conventions. Find `channel-bits`, `encoder-weight` and `decoder-input` with `template_list`.

## HTTP and troubleshooting

Use `Authorization: Bearer <token>` with `/api/agent/context`. Token requests need neither a cookie nor a CSRF header. Interactive sessions keep cookie and CSRF validation. `GET /api/openapi.json` lists routes and x-polarsim-scope. `GET /api/agent/contract?topic=programs&lang=en` returns Markdown. `GET /api/agent/examples?role=decoder&identity=lab_sum` creates a draft. `GET /api/agent/programs?role=decoder&details=true` lists available releases. `POST /api/agent/programs/check` and `/api/agent/programs/stage` accept the same payload as their corresponding MCP tools. There is no HTTP endpoint that executes uploaded code.

- Only four offline tools visible? Check the environment variable, port, running service and expiry. For program_install also check the grant, local flag and directory binding. HTTP 401 needs a valid token. HTTP 403 indicates a scope or account restriction.
- For a speed failure, check other CPU load before optimizing batched operations. Keep the workload comparable. For inconsistent samples inspect dtypes, final partial batches, stream domains, versions and frame_start.
- Extract the whole portable distribution. Offline resources use the bilingual documents and `source/examples/programs`. From a repository run `.venv\Scripts\python.exe verify_mcp.py --source` for an isolated exercise of five program types, rejection, statistics, three waveforms and revocation. The report excludes credentials.

The stdio transport uses newline-delimited UTF-8 JSON-RPC with [2026-07-28 discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) and [2025-11-25 initialization](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) compatibility. Maximum input is 8 MiB per message with 32 in-flight requests. Cancellation is best-effort and does not undo published programs or submitted jobs.
