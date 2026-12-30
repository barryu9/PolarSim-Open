# Third-party software and references

[English overview](README.md) · [项目介绍](README.zh-CN.md) · [PolarSim license](LICENSE)

## Scope

The MIT license in this repository applies to PolarSim's own code. Third-party libraries, runtime components, standards and publications retain their respective terms. The [locked environment](requirements-win312.lock) lists the exact package versions used to build and test this release.

| Component | Where to find its terms or source |
| --- | --- |
| CPython 3.12 | `licenses/Python-LICENSE.txt` in the portable ZIP and [Python's license](https://docs.python.org/3.12/license.html) |
| NumPy, SciPy and their binary dependencies | The distribution notices under `licenses/numpy/` and `licenses/scipy/` include notices for libraries supplied with the wheels. |
| HTTP, API and monitoring libraries | The portable ZIP carries package notices under `licenses/` for FastAPI, Starlette, Uvicorn, HTTPX, Pydantic, psutil and their dependencies. |
| Freezing the Windows distribution | [PyInstaller](https://github.com/pyinstaller/pyinstaller) and its bootloader exception are described in the bundled PyInstaller license. See also `licenses/pyinstaller-hooks-contrib/`. |
| Windows runtime | The portable release omits the separate Microsoft runtime installer. If required, obtain the [Visual C++ x64 Redistributable from Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist). |

## Technical references

- The [5G NR reliability order](polar_sim/nr_reliability.json) identifies [3GPP TS 38.212 V17.2.0, Table 5.3.1.2-1](https://www.etsi.org/deliver/etsi_ts/138200_138299/138212/17.02.00_60/ts_138212v170200p.pdf) and the checked reference document's digest. The ordering alone does not establish conformance of a complete radio link.
- [Numerical provenance](provenance.json) records the native extensions, frozen samplers, channel references, the conventions used for reported rates and the [eBCH construction reference](https://doi.org/10.1109/JSAC.2015.2504269).
- Programs installed by an operator can have their own authors, dependencies and terms. Check their contents before executing or redistributing them.

## 第三方软件和参考资料

本仓库的 MIT 许可证适用于 PolarSim 自有代码。第三方库、运行时、标准和文献各自沿用其原有条款。版本可查[依赖锁定文件](requirements-win312.lock)。便携 ZIP 的 `licenses/` 目录保留了 Python、数值计算库、网络服务组件及打包工具的许可与声明。包中未附带单独的微软运行库安装程序，如有需要可到[微软官网](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist)安装 x64 版。

[5G NR 可靠性顺序](polar_sim/nr_reliability.json)记录了 3GPP 标准版本、表号和核对依据。使用这一顺序不能证明整条无线链路符合标准。[数值来源记录](provenance.json)包含采样器与原生内核指纹、信道模型和 eBCH 构造参考文献。自行安装第三方程序时，请另行核查作者、代码、依赖与许可。
