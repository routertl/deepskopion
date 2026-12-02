# Protocol Datalogger Documentation Guide

This document defines the standard documentation required for each protocol datalogger in the Deepskopion project.

## Required Documents

Each datalogger module requires the following documentation:

### 1. RTL Directory (`hw/rtl/datalogger/<protocol>/`)

| Document | Purpose | Example |
|----------|---------|---------|
| `<PROTOCOL>_DATALOGGER_PROTOCOL.md` | Binary message format specification | [I2C_DATALOGGER_PROTOCOL.md](https://github.com/routertl/deepskopion/blob/main/hw/rtl/datalogger/i2c/I2C_DATALOGGER_PROTOCOL.md) |
| `<protocol>_datalogger_protocol.yml` | Machine-readable protocol definition | [i2c_datalogger_protocol.yml](https://github.com/routertl/deepskopion/blob/main/hw/rtl/datalogger/i2c/i2c_datalogger_protocol.yml) |
| `FDD.md` | Design document: interfaces, behaviour, requirements | [FDD.md](https://github.com/routertl/deepskopion/blob/main/hw/rtl/datalogger/i2c/FDD.md) |
| `requirements.yml` | Behavioural contract the tests bind to | [requirements.yml](https://github.com/routertl/deepskopion/blob/main/hw/rtl/datalogger/i2c/requirements.yml) |

### 2. Test Directory (`hw/sim/cocotb/tests/datalogger/<protocol>/`)

| Document | Purpose | Example |
|----------|---------|---------|
| `test_<protocol>_datalogger.py` | Cocotb test implementation | [test_i2c_datalogger.py](https://github.com/routertl/deepskopion/blob/main/hw/sim/cocotb/tests/datalogger/i2c/test_i2c_datalogger.py) |

---

## Document Templates

### PROTOCOL.md Template

```markdown
# <Protocol> Datalogger Protocol

## Message Format

| Field | Bits | Description |
|-------|------|-------------|
| DEVICE_ID | [31:27] | Datalogger instance ID |
| MSG_TYPE | [26:24] | 0b100=Event, 0b000/0b001=Payload |
| TIMESTAMP | [23:8] | 16-bit timestamp |
| DATA | [7:0] | Event code or payload byte |

## Event Codes

| Event | Code | Description |
|-------|------|-------------|
| ... | 0xNN | ... |

## Payload Types

| Type | MSG_TYPE | Description |
|------|----------|-------------|
| ... | 0bNNN | ... |
```

### protocol.yml Template

```yaml
protocol:
  name: "<Protocol> Datalogger"
  version: "1.0"
  message_width: 32

fields:
  device_id:
    bits: [31, 27]
    description: "Datalogger instance ID"
  # ... other fields

events:
  - name: "EVENT_NAME"
    code: 0xNN
    description: "..."
  # ... other events
```

---

## Future Dataloggers Checklist

When adding a new protocol datalogger:

- [ ] Create RTL in `hw/rtl/datalogger/<protocol>/`
- [ ] Write `<PROTOCOL>_DATALOGGER_PROTOCOL.md` - Message format spec
- [ ] Write `<protocol>_datalogger_protocol.yml` - YAML definition
- [ ] Write `FDD.md` - Design document
- [ ] Write `requirements.yml` - Behavioural contract
- [ ] Create test in `hw/sim/cocotb/tests/datalogger/<protocol>/`
- [ ] Write `test_<protocol>_datalogger.py` - Cocotb tests
- [ ] Add SDK components to the routertl package (upstream in `routertl/` repo)
  - [ ] `datalogger/<protocol>/decoder.py`
  - [ ] `datalogger/<protocol>/config.py`
  - [ ] `drivers/<protocol>.py` (if needed)
