"""Offline only: compare two linked EC34 ARM images on the same ACK timeline.

Run with Python 3.13 and the dependencies installed by build.py:
    python -B tools/ab_recovery.py --old path/to/223.elf --new path/to/224.elf

One simulated send is one library callback, not one ESB retransmission. A
miss costs two virtual ms and an ACK costs zero. All receiver responses are
synthetic. Counts and elapsed times are for this model, not real RF timings.
"""
import argparse
import ast
import hashlib
import struct
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "ec34-review/uni-review-13/test_arm.py"
CHANNELS = tuple(range(5, 78, 3))
ACK_MISS_MS = 2
RESCAN_MS = 100
OUTAGE_MS = 2500


def harness(path, revision):
    """Use the same Zephyr, allocation and transport hooks for BOTH images."""
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    unit = ROOT / "receiver-dev/four/uni"
    scope = {"__file__": str(unit / "test_arm.py"), "image": path}
    text = HARNESS.read_text(encoding="utf-8")
    prefix, sep, _ = text.partition("\nsetup()\n")
    assert sep and prefix.count('(ROOT/"build/zephyr/zmk.elf")') == 1
    prefix = prefix.replace('(ROOT/"build/zephyr/zmk.elf")', 'image')
    hooks = [node for node in ast.parse(text).body if isinstance(node, ast.FunctionDef)
             and node.name in ("memory_boundary", "rapid_frames")]
    assert len(hooks) == 2
    exec(compile(prefix, str(HARNESS), "exec"), scope)
    exec(compile(ast.Module(hooks, []), str(HARNESS), "exec"), scope)
    marker = f"EC34Q/1 rev={revision}".encode()
    assert any(marker in data for _, data in scope["segments"]), (path, "wrong revision")
    print(f"rev={revision} elf_sha256={hashlib.sha256(path.read_bytes()).hexdigest()}", flush=True)
    return scope


@dataclass(frozen=True)
class Case:
    wired: bool
    anchor: int
    move: int
    blackout: int
    takeover: int = 0  # 0 = idle until ACK, otherwise inject on poll after N failed idle sends
    target: int = 3  # index of interrupted snapshot in 123456 + media burst

    @property
    def group(self):
        if not self.blackout:
            return "clean"
        kind = "input" if self.takeover else "idle"
        if self.blackout == OUTAGE_MS:
            return f"long-{kind}"
        if self.blackout == RESCAN_MS:
            return f"rescan-{kind}"
        return f"{kind}-{'move' if self.move else 'stay'}"


def cases():
    for wired in (False, True):
        for anchor in (5, 41, 77):
            yield Case(wired, anchor, 0, 0)
            for move in (0, 1):
                for n in (3, 4, 5, 6):
                    yield Case(wired, anchor, move, n * ACK_MISS_MS)
                # Input wins the poll at 20/22 ms after the previous ACK.
                # Test a keypad make, last break, volume make and volume break.
                for n in (3, 4):
                    for target in (3, 11, 12, 13):
                        yield Case(wired, anchor, move, n * ACK_MISS_MS, n, target)
                for interruption in (0, 4):
                    yield Case(wired, anchor, move, RESCAN_MS, interruption)
                    yield Case(wired, anchor, move, OUTAGE_MS, interruption)


class Trial:
    def __init__(self, s, frames, case, revision):
        self.s, self.frames, self.case, self.revision = s, frames, case, revision
        self.get = s["get"]
        self.dst_channel = CHANNELS[(CHANNELS.index(case.anchor) + case.move) % len(CHANNELS)]
        self.sent = self.fresh = self.wake = self.attempts = 0
        self.last_ack = None
        self.fade = self.recovered = self.expected = self.pending = None
        self.stale = self.stale_injected = self.closing = False
        self.idle = []
        self.max_attempts = 0
        self.neutral = set()

    def wait_for_ack(self, ticks):
        assert 0 <= ticks <= 328
        self.t["ms"] += (ticks * 1000 + 16384) // 32768
        return -1

    def poll(self, dst, ticks, session):
        assert self.expected is None or session == 2
        if session == 2:
            # After an outage, nothing from the old queue can be replayed.
            assert 2 in self.neutral and not self.t["queue"]
            if not self.stale_injected:
                self.recovered = self.t["ms"]
                self.expected = self.pending = None
                # A delayed producer from session 1 can finish after purge.
                self.cpu.mem_write(dst, self.frames[5])
                self.stale_injected = True
                return 0
            if self.fresh < 2:
                raw = self.frames[(0, 11)[self.fresh]]
                return self.issue(dst, raw[:8] + struct.pack("<I", session))
        else:
            assert session == 1 and 1 in self.neutral
            if self.sent == self.case.target and self.recovered is None:
                if not self.case.takeover or len(self.idle) < self.case.takeover:
                    return self.wait_for_ack(ticks)
                assert len(self.idle) == self.case.takeover
                assert self.t["ms"] - self.last_ack == 14 + self.case.takeover * ACK_MISS_MS
            elif self.sent < len(self.frames):
                assert not self.t["allocated"], "old keepalive survived input ACK"
                self.t["ms"] += 6
            if self.sent < len(self.frames):
                return self.issue(dst, self.frames[self.sent])
        self.closing = True
        self.s["put"]("park_requested", 1)
        self.s["put"]("command", 3)
        return -1

    def issue(self, dst, frame):
        assert self.expected is None
        self.expected = frame
        self.attempts = 0
        self.cpu.mem_write(dst, frame)
        return 0

    def keyboard(self, uc, addr, size, context):
        # Check the real worker's frame before encryption, including releases.
        _, ptr, mods = (uc.reg_read(r) for r in self.s["regs"][:3])
        plain = bytes(uc.mem_read(ptr, 6))
        if self.get("phase") == self.s["ONLINE"]:
            assert self.expected and not self.expected[7]
            assert (plain, mods) == (self.expected[:6], self.expected[6])
        else:
            assert plain == bytes(6) and not mods, "non-neutral across a reconnect"

    def ack(self):
        if self.fade is None:
            return self.t["channel"] == self.case.anchor
        return (self.t["ms"] - self.fade >= self.case.blackout and
                self.t["channel"] == self.dst_channel)

    def miss(self):
        self.t["ms"] += ACK_MISS_MS
        assert self.fade is None or self.t["ms"] - self.fade < self.case.blackout + 1200
        return 1

    def send(self, message):
        phase = self.get("phase")
        session = self.get("uni_sessions")
        if phase == self.s["SEARCHING"]:
            if len(message) == 10 and message[1] == 0x50:
                if session:
                    self.wake += 1
                return 0 if self.ack() else self.miss()
            # Initial/reconnect neutral and final neutral when parking.
            assert self.ack()
            if len(message) == 22:
                if not self.closing:
                    self.neutral.add(session + 1)
            else:
                assert len(message) == 10 and message[1] == 0xc3 and message[2:6] == bytes(4)
            return 0
        assert phase == self.s["ONLINE"]
        if len(message) == 5:
            assert self.expected is None and self.recovered is None and session == 1
            if self.fade is None:
                self.fade = self.t["ms"]
                assert self.fade - self.last_ack == 14
            self.idle.append(self.t["channel"])
            assert len(self.idle) <= (5 if self.revision == 223 else 8)
            if not self.ack():
                # Model one queued key while the receiver is unplugged. Inject
                # only after the final allowed attempt, before teardown.
                if (self.case.blackout >= RESCAN_MS and not self.case.takeover and
                        len(self.idle) == (5 if self.revision == 223 else 8)):
                    self.t["queue"].append(self.frames[5])
                    self.stale = True
                return self.miss()
            self.recovered = self.t["ms"]
            return 0

        assert self.expected is not None, "stale snapshot was transmitted"
        if self.expected[7]:
            assert len(message) == 10 and message[1] == 0xc3 and message[2:6] == self.expected[:4]
        else:
            assert len(message) == 22
        if self.pending is not None:
            assert message == self.pending, "report mutated on retry"
        self.pending = message
        self.attempts += 1
        self.max_attempts = max(self.max_attempts, self.attempts)
        assert self.attempts <= 5
        if not self.ack():
            if self.case.blackout >= RESCAN_MS and self.attempts == 5:
                self.t["queue"].append(self.frames[5])
                self.stale = True
            return self.miss()
        if self.fade is not None and self.recovered is None:
            self.recovered = self.t["ms"]
        self.last_ack = self.t["ms"]
        self.pending = self.expected = None
        if session == 1:
            self.sent += 1
        else:
            assert session == 2 and self.stale_injected
            self.fresh += 1
        return 0

    def run(self):
        s = self.s
        s["rapid_poll"], s["rapid_send"] = self.poll, self.send
        # Place every fade around the low-word uptime rollover.
        start = (1 << 32) - (CHANNELS.index(self.case.anchor) * ACK_MISS_MS +
                             self.case.target * 6 + 18)
        s["setup"](integrated=True, bound=True, usb=self.case.wired, heap=0x20020000,
                   allocated=set(), reply=b"", step=0, ms=start, rapid=self.frames)
        self.cpu, self.t = s["cpu"], s["t"]
        for i, name in enumerate(("send", "read", "available", "size", "address", "channel", "ms")):
            p = s["STUB"] + 0x100 + 4*i
            self.cpu.hook_add(s["UC_HOOK_CODE"], s["memory_boundary"], name, p, p)
        for name in ("malloc", "free", "ec34_radio_init"):
            p = s["sym"][name] & ~1
            self.cpu.hook_add(s["UC_HOOK_CODE"], s["memory_boundary"], name, p, p)
        p = s["sym"]["unifying_encrypted_keystroke"] & ~1
        self.cpu.hook_add(s["UC_HOOK_CODE"], self.keyboard, None, p, p)
        s["run"]("worker", 0, 0, 0)
        get = self.get
        loss = get("uni_losses")
        assert get("parked") and not get("attempts") and not self.t["usb_calls"]
        assert not self.t["allocated"] and not self.t["queue"]
        assert self.recovered is not None and self.recovered - self.fade >= self.case.blackout
        assert loss in (0, 1) and get("uni_recoveries") == loss
        assert get("reports") == self.sent + self.fresh
        if loss:
            assert self.sent == self.case.target and self.fresh == 2
            assert self.stale_injected and self.wake and self.neutral == {1, 2}
        else:
            assert self.sent == 14 and self.fresh == self.wake == 0
        if self.case.blackout >= RESCAN_MS:
            assert loss and self.stale, "outage did not exercise purge"
            if self.case.blackout == RESCAN_MS:
                # 100 ms outlasts the first complete sweep at 2 ms per miss.
                assert self.wake > 25
                elapsed = self.recovered - self.fade
                assert (elapsed < 300 if self.revision == 224 else elapsed >= 500), elapsed
        if self.case.takeover:
            assert len(self.idle) == self.case.takeover
        return (1 - loss, self.recovered - self.fade, len(self.idle), self.max_attempts, self.wake)


def compare(path, rev):
    s = harness(path, rev)
    frames = {wired: s["rapid_frames"](wired) for wired in (False, True)}
    groups = defaultdict(list)
    for c in cases():
        trial = Trial(s, frames[c.wired], c, rev)
        try:
            groups[c.group].append(trial.run())
        except Exception:
            print("FAILED", c, "idle_channels", trial.idle, "sent", trial.sent, flush=True)
            raise
    for key, data in groups.items():
        ok, elapsed, ticks, inputs, probes = zip(*data)
        print(f"  {key:12} uninterrupted={sum(ok):2}/{len(ok):2} "
              f"max_ms={max(elapsed):4} max_idle_attempts={max(ticks)} "
              f"max_input_attempts={max(inputs)} max_reconnect_probes={max(probes)}")
    assert all(r[0] for r in groups["clean"])
    short = [r for key in ("idle-stay", "idle-move", "input-stay", "input-move") for r in groups[key]]
    print(f"  selected short fades: uninterrupted={sum(r[0] for r in short)}/{len(short)}")
    if rev == 224:
        assert all(r[0] for r in short), "still dropping some selected short fades"
    else:
        assert not any(r[0] for r in short), "baseline no longer reproduces the selected failure"
    print(f"PASS {rev}: bounded sends, clean handover, all-up before resume, "
          "stale queue and delayed prior-session report discarded, no USB output.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path)
    parser.add_argument("--new", type=Path)
    args = parser.parse_args()
    if not (args.old or args.new):
        parser.error("Provide --old, --new or both")
    if args.old:
        compare(args.old, 223)
    if args.new:
        compare(args.new, 224)
