"""DAC and latch access.

The ESG exposes its internal DACs and latches through a two-command SCPI pair.
Both forms appear verbatim in the shipped binaries:

* write: ``DIAG:LATCH:SEL "<name>";DIAG:LATCH:VAL <n>;``
  (``test_lib.dll`` 1005:41d9 and 1005:41ef, ``PSAMYO.DLL`` 1006:1d43 and
  1006:1d59, ``PHAR.DLL`` 1006:2bb7 and 1006:2bcd)
* read:  ``DIAG:LATCH:SEL "<name>"`` then ``DIAG:LATCH:VAL?``
  (``test_lib.dll`` 1005:4235 and 1005:424a, ``PSAMYO.DLL`` 1006:1d9f and
  1006:1db4)

The two commands of a write are joined with ``;`` and sent as one message, so
the instrument applies the select and the value atomically.  The read is two
separate messages because the value must be queried after the select.

:data:`LATCH_NAMES` is generated from the name table in ``test_lib.dll``
segment 6, offsets 0x42ef-0x50b2 (188 entries, one duplicate, one ``NONE``
sentinel).  A name that is not in that table is rejected rather than sent,
because a wrong latch name on a real instrument writes to an unknown register.
"""

from __future__ import annotations

from ..transport.base import Transport

#: Every latch/DAC name the shipped software can address, verbatim and in
#: table order.  Generated from ``test_lib.dll`` seg6 0x42ef-0x50b2.
LATCH_NAMES: tuple[str, ...] = (
    'ROM Baseband I cal DAC',
    'ROM Baseband Q cal DAC',
    'ALC MOD DRIVER BIAS DAC',
    'ALC REF DAC',
    'ALT ALC REF DAC',
    'BURST GAIN DAC',
    'BURST MOD DRIVER BIAS DAC',
    'BURST MOD OFFSET DAC',
    'DETECTOR OFFSET DAC',
    'GAIN ADJUST DAC',
    'I GAIN DAC',
    'I OFFSET DAC',
    'LOG OFFSET DAC',
    'PRE LEVEL REF DAC',
    'Q GAIN DAC',
    'Q OFFSET DAC',
    'QUAD DAC',
    'VBLO DAC',
    'AM1 DAC',
    'AM2 DAC',
    'FM OFFSET DAC 1',
    'FM OFFSET DAC 2',
    'FM SCALE DAC',
    'LF OUT DAC',
    'EXT1 MOD COMP DAC',
    'EXT2 MOD COMP DAC',
    'ref fine DAC',
    'ref coarse DAC',
    'synth FM out-band level DAC',
    'SDFM in-band gain control',
    'synth FM in-band offset DAC',
    'synth gain control',
    'swp or abus out',
    'Step Attn Select Latch',
    'Step Attn Alt Select Latch',
    'Attn Switch Ctrl',
    'RPP Reset Latch',
    'ROM Baseband DAC LPF',
    'ROM Baseband EEPROM',
    'ROM Baseband abus control',
    'ROM Baseband Diff Encode',
    'ROM Baseband Lock select',
    'ROM Baseband format select',
    'ROM Baseband PMF select',
    'ROM Baseband prescale',
    'ROM Baseband Oversample',
    'ROM Baseband Mod Invert',
    'ROM Baseband FSK filter',
    'ROM Baseband IQ',
    'ROM Baseband aux IQ',
    'ROM Baseband FM select',
    'ROM Baseband burst tc',
    'ROM Baseband burst delay',
    'ROM Baseband adjacent delay',
    'ROM Baseband burst select',
    'ROM Baseband burst cntl',
    'ROM Baseband burst rise delay',
    'ROM Baseband burst fall delay',
    'DSP Strobe Latch',
    'DSP Reset 1 Latch',
    'DSP Reset 2 Latch',
    'DSP Data 1 Latch',
    'DSP Data 2 Latch',
    'ALC BW SELECT',
    'L ALT INT OFF',
    'L ALT PWR',
    'L BURST MODE',
    'L READ ALT INT',
    'DET BW SEL',
    'L EN UNLEV DET',
    'HET SW BW',
    'HET SELECT L',
    'L HOLD ALC',
    'I CAL SEL',
    'IQ SEL MUX',
    'I GAIN SEL',
    'Q GAIN SEL',
    'L EN LIN AM',
    'L EN LIN/LOG BURST',
    'MOD L BW',
    'L OPEN LOOP',
    'OUTPUT ABUS CONTROL',
    'OUTPUT LP FILTER SELECT',
    'Q CAL SEL',
    'L RF OFF ALC MOD',
    'L RF OFF BURST MOD',
    'MID SELECT',
    'SPK SEL 1',
    'SPK SEL 2',
    'AM mux 1',
    'AM mux 2',
    'external override',
    'ext mod1 ac',
    'ext mod2 ac',
    'FM mux 1',
    'FM mux 2',
    'mod intr control',
    'modulation mux',
    'pulse mux',
    'reference abus control',
    'ref tune cntl',
    '1GHz VCO control',
    'config register',
    'diag config register',
    'diag data register',
    'ext sig ctrl register',
    'filter coef register',
    'filter status register',
    'filter timer register',
    'FM Invert Latch',
    'synth FM out-band atten bank',
    'Sigma Delta ADC',
    'Synth wide BW',
    'SDFM control',
    'CardCage SDFM control',
    'load CW freq strobe register',
    'load filter timer register',
    'load mod test data register',
    'mod config register',
    'mod deviation register',
    'mod test data: low 16',
    'mod test data: mid 16',
    'mod test data: high 16',
    'output band select',
    'Paren reset control',
    'prescaler register',
    'quiet time register',
    'run control register',
    'step delta register: F high 16',
    'step delta register: F low 16',
    'step delta register: F mid 16',
    'step delta register: N',
    'step sweep strobe register',
    'step sweep read/reset register',
    'step sweep run/pause register',
    'step sweep start register: F high 16',
    'step sweep start register: F low 16',
    'step sweep start register: F mid 16',
    'sweep start register: N',
    'sweep status register',
    'sweep stop register: F high 16',
    'sweep stop register: F low 16',
    'sweep stop register: F mid 16',
    'sweep stop register: N',
    'synth FM in-band atten/fc bank',
    'ARB: I Offset',
    'ARB: Q Offset',
    'ARB: I Gain',
    'ARB: Q Gain',
    'Burst Shape RAM high',
    'Burst Shape RAM low',
    'Burst Shape RAM control',
    'ARB: I DAC',
    'ARB: Q DAC',
    'ARB: I OFFSET',
    'ARB: Q OFFSET',
    'ARB: I GAIN',
    'ARB: Q GAIN',
    'ARB: IQ recon filt',
    'ARB: IQ bus sel',
    'MG_SYNTH: H_FM_INV',
    'MG_SYNTH: INCREMENT',
    'MG_SYNTH: UP_DOWN',
    'MG_SYNTH: L_SELECT_E_POT',
    'MG_SYNTH: L_FM',
    'MG_SMP: YOLGAIN',
    'MG_SMP: FM_MODE',
    'MG_YO: PRETUNE_DAC',
    'MG_SMP: MULTR',
    'MG_YO: FM_ATTEN_L',
    'MG_YO: FM_ATTEN_H',
    'FB: I Offset',
    'FB: Q Offset',
    'FB: I/Q Calibration DAC Load',
    'FB: I Gain',
    'MG_YO: FM_GAIN_DAC',
    'MG_SYNTH: ATTEN_CONTROL',
    'MG_YO: FM_ATTEN',
    'MG_SMP: PRESET_EN',
    'MG_SMP: L_YOPLL_OPEN',
    'MG_SMP: YO_PREDAC',
    'MG_YO: FM_FREQ_COMP_L',
    'MG_YO: FM_FREQ_COMP_H',
)

_LATCH_SET = frozenset(LATCH_NAMES)


class UnknownLatch(KeyError):
    """Raised when a latch name is not in the shipped name table."""


def check_latch(name: str) -> str:
    """Return ``name`` if it is a known latch, else raise :class:`UnknownLatch`."""
    if name not in _LATCH_SET:
        raise UnknownLatch(
            f"{name!r} is not a latch name in the shipped name table"
        )
    return name


class Latch:
    """Read and write instrument DACs and latches.

    Every call records its SCPI on the transport trace with the disassembly
    address that justifies the command, so a run can be audited.
    """

    #: ``test_lib.dll`` 1005:41d9 / 1005:41ef
    WRITE_SOURCE = "test_lib.dll 1028:41d9+41ef"
    #: ``test_lib.dll`` 1028:4235 / 1028:424a
    READ_SOURCE = "test_lib.dll 1028:4235+424a"

    def __init__(self, transport: Transport) -> None:
        self.transport = transport

    def write(self, name: str, value: int) -> None:
        """Select a latch and set its value in one message."""
        check_latch(name)
        self.transport.write(
            f'DIAG:LATCH:SEL "{name}";DIAG:LATCH:VAL {int(value)};',
            source=self.WRITE_SOURCE,
        )

    def read(self, name: str) -> int:
        """Select a latch and query its value."""
        check_latch(name)
        self.transport.write(f'DIAG:LATCH:SEL "{name}"', source=self.READ_SOURCE)
        raw = self.transport.query("DIAG:LATCH:VAL?", source=self.READ_SOURCE)
        try:
            return int(float(raw))
        except ValueError:
            raise ValueError(
                f"latch {name!r} returned a non-numeric value: {raw!r}"
            ) from None
