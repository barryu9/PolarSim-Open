# <img src="polar_sim/static/polarsim.svg" width="37" alt=""> PolarSim

**English** · [简体中文](README.zh-CN.md)　|　[Download v3.1.1 for Windows x64](https://github.com/barryu9/PolarSim-Open/releases/download/v3.1.1/PolarSim-v3.1.1-Portable-Windows-x64.zip) · [SHA-256](https://github.com/barryu9/PolarSim-Open/releases/download/v3.1.1/PolarSim-v3.1.1-Portable-Windows-x64.zip.sha256) · [Release notes](https://github.com/barryu9/PolarSim-Open/releases/tag/v3.1.1)

PolarSim is a self-hosted experiment manager for **channel coding and digital communications**. Install it on a Windows x64 compute server in your lab, then use a browser to submit Monte Carlo sweeps, share CPU time, and compare results as frames arrive. The same package runs on a personal PC. You can close the browser and leave experiments running on the host.

A researcher can build a link in the web interface, a script can repeat it through HTTP, and an AI agent can use the Model Context Protocol (MCP) to develop a new channel, waveform, code design or decoder. They all work with the same program catalog, scheduler and results.

[First experiment](#your-first-experiment) · [Server setup](#deploy-on-a-server-or-pc) · [Agent integration](#use-an-agent-with-mcp) · [Program interfaces](#extend-the-simulator) · [Build from source](#run-from-source)

![PolarSim dashboard showing live simulation throughput, server load and experiment queues](docs/images/dashboard-en.png)

## What can I run?

| Research question | Starting point | What to check |
| --- | --- | --- |
| Does my receiver recover the transmitted symbols? | **Waveform only · Noiseless loopback** | Source bits, filler, I/Q, constellation, pre-decoder BER |
| How do OFDM, OTFS and AFDM compare? | **OFDM / OTFS / AFDM** | Paired streams, frame energy, BER, EVM and PAPR |
| How much does a larger SCL list cost? | **Decoder timing and errors** | Fixed frame counts, isolated rotation, time per frame, FER and BER |
| How often is the correct path pruned? | **SCL list sweep** | First pruning position, terminal competition and error statistics |
| How does an LDPC decoder behave? | **LDPC normalized min-sum** | Iteration limit, scaling factor and error curves |
| How does a custom algorithm perform? | **Custom link** or a personal template | Versioned parameters, custom measurements and a chosen baseline |

A **sequence** groups related tasks. A statistical experiment measures one configuration or sweeps several settings. A comparison holds common conditions fixed and evaluates alternative programs or parameter sets. Choose a baseline, check which random streams match, then plot values, differences or ratios. Cross-sequence plots let you revisit results from separate runs.

## Deploy on a server or PC

Use the [portable Windows x64 release](https://github.com/barryu9/PolarSim-Open/releases/latest). It includes the application, Python runtime, native decoders, web interface, sample programs and searchable offline guides. GitHub's automatic **Source code** archives are for development.

1. Download the portable ZIP and its `.sha256` file to the host. Compare the hash with the first field of the checksum file.
2. Extract the entire ZIP into its own writable local folder. Run `Install.cmd`. If a Microsoft runtime is missing, install the [Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) and retry.
3. Open [http://127.0.0.1:8787/](http://127.0.0.1:8787/) on the host. Read the one-time `setup_token` in `data/first_login.json` locally. Register the first administrator with an email and password, then sign in. Choose English or 中文 on the sign-in page or in the workspace.
4. Open **Resources** to set CPU workers and concurrent sequences. Use `SafeStart.cmd` after a restart, `OpenWeb.cmd` to reopen the browser, and `SafeStop.cmd` before moving, backing up or upgrading the whole installation.

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '.\PolarSim-v3.1.1-Portable-Windows-x64.zip'
```

**Shared compute server.** One host runs the web service, CPU workers and local data store. Keep the default loopback listener and put an access-controlled HTTPS endpoint in front of it for remote users. Complete administrator setup locally first. Keep the installation directory, tokens and backups private. Each server instance needs its own port and data directory.

Use **Accounts** to control registration, assign groups and scheduling weights, and choose whether to show aggregate activity. Researchers work in their own accounts. The program catalog is shared. Only administrators and explicitly authorized groups can import programs.

**Personal PC.** Keep the default address and open the browser on the same machine. Start with a small worker count and a short run. You can try the waveform template with an empty code library.

## Your first experiment

Open **Templates → Waveform only · Noiseless loopback → Use template**. Select **Inspect bits** and **Preview I/Q**. You can download the first batch as NPZ before creating any tasks.

The default frame has 125 source bits. Three filler bits complete 32 symbols of 16-QAM. Two 16-point OFDM blocks each add a two-sample prefix, giving **36 complex samples per frame**. In noiseless loopback the received points should coincide with the transmitted symbols and the bit error count should be zero. Only the 125 source bits count toward BER.

![16-QAM OFDM loopback with transmit and receive samples and overlapping constellation points](docs/images/waveform-en.png)

Choose **Create sequence** to record statistics. For a noisy experiment, open **Sequences → New sequence → Custom link**, enable the transceiver and I/Q AWGN channel, leave coding and decoding off, and sweep Eb/N₀ over `0, 2, 4` dB. Increase the frame budget before interpreting rare errors.

For a coded run, save a GA polar code with N = 128 and payload = 64 in **Generator**. Select **Polar SCI Monte Carlo**, choose the saved code and L = 8, and set your simulation points and precision. This template uses a sequential FER confidence interval with SCL decoding. **SC quick check** uses one path.

## Build a link and compare results

The four program types are optional. A waveform program supplies both the transmitter and receiver, with the physical channel between them.

```text
Source bits → [Encoder] → [Waveform TX] → [Channel] → [Waveform RX] → [Decoder] → Metrics
```

| Stage | Built-in choices and conventions |
| --- | --- |
| Code design and encoding | Polar, PAC, causal polar subcodes, CRC-aided polar codes, 5G NR reliability ordering, eBCH constructions and IRA-LDPC |
| Waveform | BPSK, QPSK, 16/64/256-QAM with single carrier, OFDM, OTFS or AFDM |
| Channel | I/Q loopback, AWGN, flat fading and a two-path model. The direct soft-input path also supports Rayleigh, Rician, shadowed Rician and Nakagami models |
| Decoder | SC/SCL, normalized min-sum, a compatible extension, or hard decisions without FEC |

- **Skip coding** to send raw source bits. **Skip propagation** to test a waveform in loopback. A controlled LLR input can inject known sign flips for a decoder test.
- **Check the reference.** Direct Monte Carlo LLR channels use an all-zero reference. With FEC, BER uses the net payload. Without FEC decoding it uses transmitted bits, excluding waveform filler. The built-in I/Q models assume independent frames, ideal synchronization and known channel state.
- **Keep comparisons fair.** Match the energy convention, payload, frame budget, batch size and channel. A common seed alone does not guarantee identical samples. Check the pairing report. Select any variant for preview without changing the baseline.
- **Reuse workflows.** Start from 12 built-in templates, copy one, or save an experiment as a personal template. Choose which fields stay fixed and which are editable at launch. Creating a personal template needs no program-import permission.

[Browse the templates](docs/images/templates-en.png) · [User guide](HELP.en.md) · [Signal conventions](WAVEFORMS.en.md)

## Use an agent with MCP

A new agent can start with **`start_here`**. PolarSim serves bilingual guides, editable examples, parameter definitions and tool descriptions. The agent can discover the installation, preview a plan, start work with the user's grants, follow progress and retrieve curves. It does not need a copy of this repository.

1. Start the regular PolarSim server. Under **Accounts → API · MCP**, create a token with the scopes you need. Use `run` for sampling and jobs, `templates` for personal workflows, and `programs` only for authorized program management.
2. Use your MCP host's secret store to inject `POLARSIM_API_TOKEN` into the stdio process. Keep the token out of prompts and configuration committed to Git.
3. Register a local stdio command. Adjust the path to your installation. For a remote compute host, add `"--server-url", "https://sim.example.org"` to the arguments and use your trusted HTTPS origin.

```json
{
  "mcpServers": {
    "polarsim": {
      "command": "D:\\PolarSim\\app\\PolarSim.exe",
      "args": ["--mcp"]
    }
  }
}
```

**Try a read-and-preview task** with the `run` grant.

> Call `start_here`. Use `template_preview` with ID `waveform-loopback` and request `{"revision":1,"start":false}`. Forward `sample_request` to `bit_trace` and `signal_trace` with two frames. Check for 250 valid bits, 36 samples per frame and zero errors. Explain the filler bits. Do not create a sequence.

**Ask the agent to develop a program.**

> Read the waveform contract. Scaffold a waveform called `lab_bpsk` at version `1.0.0`. Add a per-frame peak-power output and describe its units. Include English and Chinese instructions. Run the static checks, show the source and report the archive hash. Stop before staging or executing code.

## Extend the simulator

Each program has a manifest, Python entry points, versioned parameters and optional measurements, visualizations and bilingual instructions. The five examples cover four program types because a channel may operate on LLRs or complex I/Q samples.

| Extension | Entry points | Working example |
| --- | --- | --- |
| Code design | `design`, optional batch `encode` | [Repetition code](examples/programs/design/repeat_demo/1.1.0) |
| Direct channel | `channel` | [Binary symmetric channel](examples/programs/channel/bsc_demo/1.1.0) |
| I/Q channel | `propagate` | [Complex additive noise](examples/programs/channel/iq_noise_demo/1.0.0) |
| Waveform | `layout`, `transmit`, `receive` | [BPSK transceiver](examples/programs/waveform/bpsk_iq_demo/1.0.0) |
| Decoder | `build_decoder` returning a batch function | [Soft sum decoder](examples/programs/decoder/sum_demo/1.1.0) |

Use `program_search` and `program_scaffold` to start. `program_check` checks a draft without executing it. After review, an authorized user can stage the exact package with `program_stage` and its `archive_sha256`. On the server, use `ImportProgram.cmd` or explicitly enable trusted local MCP testing and installation. Admission checks cover the interface, reproducibility, partial batches, correctness and throughput. Existing tasks retain their pinned program versions. Built-ins are protected.

> **Running third-party code**
>
> Compatibility tests and installed Python programs run with the host process's OS permissions. They run outside a sandbox. Review the full package first. Leave `--allow-local-programs` off unless a trusted local operator has approved code execution. Remote HTTP clients can stage packages but cannot execute an uploaded package directly.

[Agent setup and permissions](MCP.en.md) · [Program contract](PROGRAMS.en.md) · [Waveform and I/Q contract](WAVEFORMS.en.md) · [Program catalog](docs/images/programs-en.png)

## Script a preview with HTTP

With a running local server and `POLARSIM_API_TOKEN` set to a token with `run` access, this Python example checks the same loopback without creating jobs.

```python
import json
import os
from urllib.request import Request, urlopen

def post(path, body):
    request = Request(
        "http://127.0.0.1:8787/api/" + path,
        data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["POLARSIM_API_TOKEN"],
                 "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        return json.load(response)

plan = post("templates/waveform-loopback/preview", {"revision": 1, "start": False})
sample = dict(plan["sample_request"], frames=2)
bits = post("signals/bits", sample)
iq = post("signals/trace", sample)
assert (bits["bit_total"], bits["bit_errors"], iq["geometry"]["samples"]) == (250, 0, 36)
```

To launch, send the unchanged template request with its outer `plan_hash` to the matching create endpoint. After editing settings, preview again. See the [HTTP API](API.en.md) and [OpenAPI document](polar_sim/static/openapi.json).

## Keep experiments reproducible

PolarSim records program versions, sampling settings and seeds. Pause or resume jobs, extend a completed run's frame budget and inspect metric coverage. Export curves as CSV, SVG or PNG, or export plotting code for Python and MATLAB.

For completed or stopped work, compress and export frame records or keep statistics only. **Deleting originals is irreversible.** Reconstruction replays and verifies recorded frame errors and diagnostics using the matching runtime and sampling metadata. Keep the program versions and a separate backup. Download preview I/Q arrays separately if needed.

## Run from source

Use Windows x64 and CPython 3.12 x64. The repository includes the C++ sources and four pinned native extensions. For development, use a separate data directory.

```powershell
git clone https://github.com/barryu9/PolarSim-Open.git
Set-Location PolarSim-Open
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-win312.lock
.\.venv\Scripts\python.exe verify_baseline.py
.\.venv\Scripts\python.exe launcher.py --self-test
.\.venv\Scripts\python.exe launcher.py --host 127.0.0.1 --port 8799 --data .dev-data
```

Open [http://127.0.0.1:8799/](http://127.0.0.1:8799/) and use `.dev-data/first_login.json` for this instance. See [development and testing](DEVELOPMENT.md), [v3.1.1 validation](VALIDATION.md) and the [release notes](RELEASE-v3.1.1.md).

## License

PolarSim's own code is available under the [MIT License](LICENSE). Third-party components retain their own licenses. See [third-party notices](THIRD_PARTY.md).
