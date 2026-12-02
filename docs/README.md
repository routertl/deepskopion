# Deepskopion Documentation

Documentation index for the Deepskopion FPGA-accelerated protocol datalogger and logic analyzer.

## Getting Deepskopion running

| Doc | Description |
|-----|-------------|
| [SUPPORTED_ENVIRONMENT.md](SUPPORTED_ENVIRONMENT.md) | Supported host, toolchain, board, JTAG, network, power, PMOD, traffic source |
| [DEPLOYMENT_CONTRACT.md](DEPLOYMENT_CONTRACT.md) | How the capture daemon reaches a board and starts there — the autostart mechanism, what is tracked vs staged |

## Architecture

| Doc | Description |
|-----|-------------|
| [SYSTEM_OVERVIEW.md](SYSTEM_OVERVIEW.md) | System architecture and data flow; the starting point for the design |
| [hardware/fpga_design.md](hardware/fpga_design.md) | FPGA design and datalogger blocks |
| [software/README.md](software/README.md) | Software architecture overview |
| [hardware/datalogger_builder_flow.md](hardware/datalogger_builder_flow.md) | YAML → VHDL code generation |

## Datalogger Standards

| Doc | Description |
|-----|-------------|
| [datalogger_documentation_guide.md](standards/datalogger_documentation_guide.md) | Templates and requirements |
| [datalogger_compliance_checklist.md](standards/datalogger_compliance_checklist.md) | 9-category validation matrix |

## Conventions

| Scope | Convention | Example |
|-------|-----------|---------|
| Top-level reference docs | `SCREAMING_SNAKE.md` | `SYSTEM_OVERVIEW.md` |
| Subdirectory content docs | `lower_snake.md` | `hardware/fpga_design.md` |
| Directory index files | `README.md` | `software/README.md` |

**Top-level** = files directly in `docs/` (guides, standards, reports).
**Subdirectory** = files under `docs/*/` (architecture details, flows, specs).

## See Also

- Protocol datalogger docs: [hw/rtl/datalogger/README.md](https://github.com/routertl/deepskopion/blob/main/hw/rtl/datalogger/README.md)
- RouteRTL: [routertl.dev](https://routertl.dev) (installed with pip; `rr sdk-path` prints its location)
