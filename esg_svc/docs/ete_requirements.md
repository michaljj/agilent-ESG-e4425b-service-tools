# E4425B test equipment requirements

What each of the 46 procedures needs, and what a manual operator must supply
instead. Derived from the shipped DLLs and datapacks, not from documentation.

## The ETE type enum

Every test DLL declares which instruments it needs. The type names are in
`test_lib.dll` segment 6 at 0x5e41-0x5fe7 and are repeated in every test DLL
(e.g. `PAMACCY.DLL` 1004:3bde-1004:3cff). The order is the enum:

| # | Type | devices.ini model | Driver |
|---|------|-------------------|--------|
| 0 | STEP ATTENUATOR DRIVER | HP11713A | DRVATTEN.dll |
| 1 | AUDIO ANALYZER | HP8903A / HP8903B | DRV8903.dll |
| 2 | GCOUNTER | — | — |
| 3 | DIGITAL VOLT METER | HP3458A | DRV3458.dll |
| 4 | NEW SCOPE | HP54750A | DRV54750.dll |
| 5 | FUNCTION GENERATOR | HP33120A | DRV33120.dll |
| 6 | FUNCTION SYNTHESIZER | HP8663A | DRV8663.dll |
| 7 | OSCILLOSCOPE | — | — |
| 8 | MEASURING RECEIVER | HP8902A | DRV8902.dll |
| 9 | SIGNAL GENERATOR | — | — |
| 10 | POWER METER | HP438A / HP437B | DRV438.dll |
| 11 | POWER SENSOR | 8482A | DRVSNSOR.dll |
| 12 | SPECTRUM ANALYZER | HP8563E / HP8560E | DRV8563.dll |
| 13 | VEC. SIG. ANALYZER | HP89441A | DRV89441.dll |
| 14 | UNIVERSAL COUNTER | HP53131A / HP53132A | DRV53131.dll |

The DUT (the E4425B itself) is not in this enum; it is the `DUT` role, address
19, driver `DRV4400B.dll`.

## What the ESG is actually told to do

This is the finding that changes the shape of the port. Counting the SCPI
strings each procedure DLL can emit (see `docs/procedure_surface.md`):

* **16 of 46 procedures emit only two commands**: `:POW:ATT 0dB` and `:COUP `.
  They do not configure the ESG at all beyond that. Everything else is done by
  the *measurement* instrument.
* **21 of 46 carry a WCDMA block** (`:SOURCE:RADIO:WCDMA:...`). That block is
  dead code for E4425B: the model is analog-only (options 1E5/1E6), and the
  block is guarded by a model check. It must not be ported.
* The remaining procedures add a handful of real commands: `:FM:STATE ON`,
  `:FM:EXT:COUP DC`, `:SOUR:LFO:...`, `:FREQ ...`, `:ACQUIRE:POINTS ...`.

So the ESG side of the port is small and fully enumerable. The bulk of the
original software's behaviour is in how it drives the *other* instruments and
how it interprets their readings.

## Per-procedure ETE requirements

`DUT` = E4425B. `PM` = power meter + sensor. `SA` = spectrum analyzer.
`VSA` = vector signal analyzer. `CNT` = universal counter. `DVM` = digital
volt meter. `SCOPE` = oscilloscope. `AA` = audio analyzer.

### Performance tests (18)

| Procedure | Datapack | ETE needed | Manual substitute |
|-----------|----------|-----------|-------------------|
| PFMACCY | pfmaccy.000 | PM, CNT | SA + counter, or SA marker |
| PFMDIST | pfmdist.017 | PM, AA | SA + audio analyzer, or SA demod |
| PAMACCY | pamaccy.014 | PM, AA | SA + audio analyzer |
| PAMDIST | pamdist.014 | PM, AA | SA + audio analyzer |
| PPMACCY | ppmaccy.000 | PM, AA | SA + audio analyzer |
| PPMDIS | ppmdis.017 | PM, AA | SA + audio analyzer |
| PFMFRSP | pfmfrsp.000 | PM, AA | SA + audio analyzer |
| PAMFRSP | pamfrsp.014 | PM, AA | SA + audio analyzer |
| PPMFRSP | ppmfrsp.000 | PM, AA | SA + audio analyzer |
| PDCFM | pdcfm.014 | PM, CNT | SA + counter |
| PHAR | phar.014 | SA | SA (you have this) |
| PNHAR | pnhar.014 | SA | SA (you have this) |
| PPLA_VSA | ppla_vsa.014 | PM, VSA | SA + power meter |
| PPLS | ppls.003 | SA | SA (you have this) |
| PRSEFALL | prsefall.003 | SCOPE | SA in zero-span, or scope |
| PSAMYO | psamyo.000 | DVM | DVM or bench multimeter |
| PFRACN | pfracn.000 | DVM | DVM or bench multimeter |
| UABUS | uabus.000 | DVM | DVM or bench multimeter |

### Adjustments (28)

| Procedure | Datapack | ETE needed | Manual substitute |
|-----------|----------|-----------|-------------------|
| AABUSCAL | aabuscal.000 | DVM | DVM |
| APRETUNE | apretune.000 | DVM, CNT | DVM + counter |
| AVCOBIAS | avcobias.000 | DVM | DVM |
| AINTSRC | aintsrc.000 | DVM | DVM |
| AKVFRQ | akvfrq.000 | DVM, CNT | DVM + counter |
| ATBASE | atbase.000 | DVM, CNT | DVM + counter |
| AFMOFS | afmofs.000 | PM, AA | SA + audio analyzer |
| AFMPATH | afmpath.000 | PM, AA | SA + audio analyzer |
| AFMBNDOF | afmbndof.000 | PM, AA | SA + audio analyzer |
| AFMINV | afminv.000 | PM, AA | SA + audio analyzer |
| AFMRTO | afmrto.000 | PM, AA | SA + audio analyzer |
| AMDSRCGN | amdsrcgn.000 | PM, AA | SA + audio analyzer |
| AFMLORTE | afmlorte.000 | PM, AA | SA + audio analyzer |
| AYOFREQ | ayofreq.000 | PM, CNT | SA + counter |
| ADCFM | adcfm.000 | PM, CNT | SA + counter |
| ALFOUT | alfoot.000 | DVM, AA | DVM + audio analyzer |
| APKDET | apkdet.000 | DVM | DVM |
| AAUDPTH | aaudpth.000 | DVM | DVM |
| ABRSTMD | abrstmd.000 | PM, SCOPE | SA + scope |
| AVBLOMX | avblomx.000 | DVM | DVM |
| AGAIN | again.000 | DVM | DVM |
| ALNFGAIN | alnfgain.000 | PM, AA | SA + audio analyzer |
| AALCBIAS | aalcbias.000 | DVM | DVM |
| AALCADJ | aalcadj.000 | PM, SA | SA + power meter |
| APLA_VSA | apla_vsa.000 | PM, VSA | SA + power meter |
| ALVLMTR | alvlmtr.000 | DVM | DVM |
| AALCFLT | aalcfilt.000 | PM, SA | SA + power meter |
| AAMGN | aamgn.000 | DVM | DVM |

## What this means for the port

The provider abstraction is the right shape, but it needs to be finer than
"one provider per run". A single procedure can need two different instruments
at once (e.g. PFMACCY needs a power meter *and* a counter). So:

* A provider is asked for a value **per datapoint**, and the datapoint's
  datapack columns say which quantity is wanted.
* The manual provider must therefore render a prompt that names the quantity
  and the instrument, not just the datapoint name.
* A procedure declares its ETE requirements so the runner can refuse to start
  when a required provider is missing, instead of failing halfway through.

## Instruments the user has

Spectrum analyzer, plus the ability to take manual readings. That covers
PHAR, PNHAR, PPLS directly, and PRSEFALL via zero-span. Everything else needs
either a second instrument or a manual reading typed in.

The manual provider is therefore the primary path, not a fallback.
