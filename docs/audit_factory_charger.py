"""Offline ZX910 factory charger audit. No serial port or physical I/O.
Requires unicorn==2.1.4 and the original local AP dump.
"""
from pathlib import Path
import hashlib
import struct
import sys
from collections import Counter

ROOT = Path(__file__).resolve().parents[1] / "readback_work"
sys.path.insert(0, str(ROOT / "python_deps"))
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)

ROM = (ROOT / "zx910_original_ap_flash.bin").read_bytes()
if hashlib.sha256(ROM).hexdigest() != "6c190bceb3d0a35fd53332d6d7bf260d51e0b7b1193df240c6658aae7692fe18":
    raise ValueError("Unexpected factory image")


def audit(fault=None, full=False, unplug=False):
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.mem_map(0x800000, 0x400000)
    cpu.mem_write(0x800000, ROM)
    cpu.mem_map(0xc3f0000, 0x10000)
    cpu.reg_write(UC_ARM_REG_SP, 0xc3ff000)
    logger = 0x800100
    cpu.mem_write(0xc3f38b8, struct.pack("<I", logger | 1))
    bank = bytearray.fromhex("C0 48 C2 37 00 04 79 00 00 00 00 2D 31 35 39")
    if fault == "unexpected_id":
        bank[3] = 0xff
    counts = Counter()
    delays = Counter()
    awaiting_high = False
    interrupted = []
    first_cycle = []
    # Model byte storage only. No electrical, reset, lock or timer side effects.
    def intercept(uc, pc, size, data):
        nonlocal awaiting_high
        read = uc.reg_read
        a, b, c = map(read, (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))
        result = 0
        if unplug and pc == 0xa5e24c and a == 10:
            # Run the factory disconnect helper at a simulated service delay.
            # This tests ordering, not concurrent task scheduling.
            interrupted.append("delay")
            uc.reg_write(UC_ARM_REG_PC, 0xa6b4c1)
            return
        if interrupted:
            if pc == 0xa61108 and b == 1 and uc.mem_read(c, 1)[0] & 4:
                interrupted.append("control bit set")
            elif pc == 0xa5e1c0 and a == b == 1:
                interrupted.append("pin high")
            elif pc == 0xa686a4:
                interrupted.append("task exit requested")
        if not counts["service"]:
            if pc == 0xa6216a:
                first_cycle.append(("read", a))
            elif pc == 0xa61108:
                first_cycle.append(("write", b, uc.mem_read(c, 1)[0]))
            elif pc == 0xa5e1c0:
                first_cycle.append(("pin", b))
        if pc == 0xa6216a:
            uc.mem_write(b, bytes([bank[a]]))
        elif pc == 0xa61108:
            assert a == 0x6a
            if fault == "write_failure":
                counts["failed"] += 1
                result = 0xffffffff
            else:
                bank[b] = uc.mem_read(c, 1)[0]
        elif pc == 0xa5e1c0:
            assert a == 1
            if b == 0:
                assert not awaiting_high
                if not fault and not counts["low"]:
                    print("Model before first low request: voltage field, current field,"
                          " termination field, IO_LEVEL", bank[2] >> 2,
                          (bank[4] >> 4) & 7, bank[4] & 7, (bank[5] >> 5) & 1)
                if fault == "write_failure":
                    counts["failed_before_low"] = counts["failed"]
                    assert counts["failed_before_low"] > 0
                counts["low"] += 1
            elif b == 1 and awaiting_high:
                counts["high_after_stop"] += 1
                awaiting_high = False
        elif pc == 0xa5e24c:
            delays[a] += 1
            if a == 2 and not full:
                uc.emu_stop()
                return
        elif pc == 0xa686a4:
            counts["exit"] += 1
            uc.emu_stop()
            return
        elif pc in (0xa6b480, 0xa6b826):
            if pc == 0xa6b480:
                awaiting_high = True
            counts["stop" if pc == 0xa6b480 else "service"] += 1
            return
        uc.reg_write(UC_ARM_REG_R0, result)
        uc.reg_write(UC_ARM_REG_PC, read(UC_ARM_REG_LR))

    for address in (logger, 0xa694c8, 0xa61898, 0xa687d8, 0xa6216a, 0xa61108,
                    0xa5e1c0, 0xa5e24c, 0xa686a4, 0xa6b480, 0xa6b826):
        cpu.hook_add(UC_HOOK_CODE, intercept, begin=address, end=address)
    cpu.emu_start(0xa6b549, 0xa6b87c, count=2000000)
    if unplug:
        assert interrupted == ["delay", "control bit set", "pin high", "task exit requested"]
        assert counts["service"] == counts["stop"] == counts["exit"] == 1
        print("Simulated detach:", interrupted)
        return
    cycles = 241 if full else 1
    print(fault or "nominal", dict(counts), "delay arguments", dict(delays))
    assert counts["low"] == counts["stop"] == cycles
    assert counts["high_after_stop"] == cycles
    assert counts["service"] == cycles * 30
    assert delays == {10: cycles * 30, 2: cycles}
    assert counts["exit"] == int(full)
    assert bool(counts["failed"]) == (fault == "write_failure")
    # Compare control flow only. A real chip may latch, reject or self-clear writes.
    low = first_cycle.index(("pin", 0))
    setup = [e for e in first_cycle[:low] if e[0] == "write"]
    print("Factory charger setup writes (register, value):")
    for entry in setup:
        print("  REG%02X = 0x%02X" % (entry[1], entry[2]))
    print("Full first-cycle sequence:", first_cycle)

    assert len(setup) == 15
    assert first_cycle[low+1:low+3] == [("read", 1), ("write", 1, 0x48)]
    assert first_cycle[low+3:] == [("read", i) for i in range(15)]
    assert not any(e[1] == 0 for e in setup)
    if not fault:
        print("Before low:", len(setup), "writes. After low: control update,"
              " 15 reads, then timer service.")


if __name__ == "__main__":
    audit(full=True)
    audit("unexpected_id")
    audit("write_failure")
    audit(unplug=True)
