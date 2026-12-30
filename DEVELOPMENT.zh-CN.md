# PolarSim 开发与测试

[English](DEVELOPMENT.md) · **简体中文** · [项目主页](README.zh-CN.md)

## 独立开发环境

使用 **Windows x64 和 64 位 CPython 3.12**。建议把仓库放在较短的本地路径下。四个 `.pyd` 已随源码提供，普通开发无须安装编译器。锁定文件包括服务端、数值库、测试与打包依赖。

在仓库根目录打开 PowerShell，依次执行以下命令。

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -c "import struct, sys; assert sys.version_info[:2] == (3,12) and struct.calcsize('P') == 8"
& $python -m pip install -r requirements-win312.lock
& $python -m pip check
& $python verify_baseline.py
& $python launcher.py --self-test
& $python launcher.py --host 127.0.0.1 --port 8799 --data .dev-data
```

打开[开发实例](http://127.0.0.1:8799/)，从 `.dev-data/first_login.json` 读取一次性初始化码。数据、令牌、备份、第三方程序和本机配置请留在仓库外或忽略目录内。开发、测试、验收都应避开生产数据目录。打包前请先停掉开发实例。

## 从哪里开始

| 目标 | 文件与操作 |
| --- | --- |
| 界面与文档 | 修改 `polar_sim/static/` 及 `HELP`、`API`、`MCP`、`PROGRAMS`、`WAVEFORMS` 中英文文档。运行 `& $python generate_docs.py`，检查生成文件的差异。 |
| 开发新算法 | 先读 [MCP](MCP.zh-CN.md)、[程序接入规范](PROGRAMS.zh-CN.md)、[波形规范](WAVEFORMS.zh-CN.md)，再看[五个可运行示例](examples/programs)。仅对已审查的代码运行本机兼容性测试。 |
| 数值计算 | 查看[数值来源与指纹](provenance.json)、`polar_sim/native/` 和各版采样器。改变随机流时保留旧版采样器及其原始文件字节。 |
| 发布 | 查看 `install/`、`package_installers.py`、`build_release.py` 和 `seal_release.py`。每次用空白目录做便携版验收。 |

## 检查改动

前端测试需要自带 WebSocket 客户端的 Node.js。发布验收使用 Node 24 及安装在 Windows 常规位置的 Chrome 或 Edge，无须安装 npm 包。

```powershell
& $python run_tests.py --tb=short
node tests/test_frontend.cjs
node tests/test_plotting.cjs
& $python verify_mcp.py --source
& $python verify_ui.py --source
```

MCP 和浏览器验收会启动隔离的本机实例，创建临时账户和合成数据，实际调用接口并进行交互。MCP 验收会执行仓库里的示例程序，请先核实源码。验收报告和截图使用 `v311_` 等版本前缀。

在空闲机器上用 `& $python benchmark_links.py --repeats 5` 和 `& $python benchmark_programs.py` 测量性能。比较时固定硬件、进程参数、批量及能量口径。`benchmark_manager.py` 用于历史版本对照，需要另外提供本次快照之外的旧 Git 引用。

## 保持数值兼容

`verify_baseline.py` 对照 `provenance.json` 校验 13 项 SHA-256。重编译后即使源代码相同，二进制指纹也可能不同。如需研究编译器或内核变化，请在单独的临时克隆中安装支持 C++17 的 MSVC 和 Windows SDK，再运行以下命令。

```powershell
& $python setup_native.py build_ext --inplace --force
& $python setup_extended.py build_ext --inplace --force
& $python setup_metrics.py build_ext --inplace --force
& $python setup_diagnostics.py build_ext --inplace --force
```

旧任务需要保留对应的二进制文件、码定义、原程序版本、种子和已提交的样本。切勿通过改写指纹绕过续跑检查。请先用合成数据验证新内核，包括尾批和断点续跑，再为其建立独立的版本标识。

## 打包与验收

在独立的干净克隆中操作，构建会写入 `.freeze/` 和 `release/`。请另行保管已发布文件。首次构建的候选包尚未验收，以下各项检查通过后再附上报告封包。

```powershell
& $python verify_baseline.py
& $python build_release.py
& $python verify_release.py
& $python verify_ui.py
& $python verify_mcp.py
& $python -c "from pathlib import Path; from seal_release import seal; seal(Path('release/PolarSim-v3.1.1-Portable-Windows-x64'), ['v311_release_verification.json','v311_ui_verification.json','v311_mcp_verification.json'])"
Get-FileHash -Algorithm SHA256 -LiteralPath '.\release\PolarSim-v3.1.1-Portable-Windows-x64.zip'
```

包内包含文件校验清单及 `VALIDATION.json`。核对独立的 SHA-256 文件，解压到空目录，运行 `Install.cmd`。测试升级时，请自行准备原版便携 ZIP 及对应的校验文件，与新包共同放到 `release/`，再运行 `& $python verify_upgrade.py --from-version 3.1.0`。详见[验收记录](VALIDATION.md)与[升级和备份说明](OPERATIONS.zh-CN.md)。

反馈问题时请提供版本号、程序标识、最小合成配置、期望和实际结果。请先移除访问令牌、初始化文件、个人信息、本地路径及科研数据。
