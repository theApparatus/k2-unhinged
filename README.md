# K2 Unhinged

K2 Unhinged is my fork of [K2 Unlocked](https://github.com/carmanspb/k2-unlocked) for the **Creality K2 Plus**. I’m porting features from my own K2 firmware to the Klipper driver and touchscreen. My main changes are in filament handling, bed calibration and recovery after a failed load.

**Source only.** There’s no K2 Unhinged installer or OTA release yet. The installer and release files in this repository still target K2 Unlocked. I test on one K2 Plus with a CFS.

[Printer behavior](#printer-behavior) · [41 screen comparisons](docs/unhinged/screens.md) · [Calibration results](#k2-plus-test-results) · [Previous K2 work](#previous-k2-work) · [Development roadmap](#development-roadmap)

## Touchscreen comparison

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![Original print status with model and progress bar](assets/unhinged/original/printing.png) | ![Larger model preview with layer count, active spool and print controls](assets/unhinged/printing.png) |
| ![Original mapping with orange and purple swatches](assets/unhinged/original/color-check.png) | ![Orange requested, purple selected, with a different color warning](assets/unhinged/color-check.png) |

The second example shows a file that calls for **orange PLA** with **purple PLA** selected. K2 Unhinged labels both colors and flags the mismatch before printing, even when the material types match.

- **Before printing**, preview the model and check which spool each part of the job will use.
- **During a print**, see the active spool, change fan speeds or pick a failed object by number and skip it.
- **Fault messages** identify the affected part and suggest checks.

[See the full comparison gallery](docs/unhinged/screens.md) for filament, motion, heating, calibration, maintenance and settings. The original views come from K2 Unlocked Touchscreen v1.12.1. Both columns use the same demo data. The right column shows work in development, including features ahead of the public component branches.

## Printer behavior

- **Manual filament loading.** The driver checks the selected material and nozzle temperature before feeding. **Stop loading** targets the manual load that started on the screen. The driver stops at a checkpoint, rejects late retries and requires recovery before a paused print can resume after an interrupted load.
- **Chamber control.** Manual light changes take effect during print preparation. After a heated chamber calibration, the wizard restores the previous exhaust target or the configured idle target while preserving the manual fan setting.
- **Bed calibration.** The nozzle probe checks what a turn actually changed. The planner uses those measurements to decide which knob to adjust next and whether another turn is worthwhile.

## Bed screw calibration

[K2 Unlocked Touchscreen v1.12.1](https://github.com/carmanspb/k2-unlocked-touchscreen/blob/v1.12.1/features/bed_screw_adjust/README.md) already includes an experimental screw wizard. I added a separate adjustment algorithm for the K2 Unlocked driver that uses the nozzle as the probe.

1. **Establish a baseline.** Start with a full scan or check the last mesh against the four screw positions and the center. If any screw’s height relative to the center differs from the saved mesh by more than 0.040 mm, the printer takes a fresh scan.
2. **Check each turn.** An initial ⅛ turn establishes which direction raises the corner. The printer checks that screw first, then measures all four corners and the center. If the center moves differently than the corner readings predict, the wizard can request another full scan.
3. **Recalculate the plan.** The planner accounts for the left-to-right tilt that the two Z motors correct. It estimates the effect of possible screw turns across the bed and stops when the expected improvement is too small. **Finish now** skips further turns and starts final verification after confirmation.

| Level | Maximum checked adjustments | Minimum predicted improvement across the plan |
| --- | ---: | ---: |
| Quick | 4 | 0.060 mm |
| Standard | 12 | 0.030 mm |
| Precision | 12 | 0.020 mm |

Measurement noise can raise these thresholds. They describe the smallest improvement worth attempting. The final bed may still have some curvature.

| Adjust one corner · demo | Estimated surface · demo |
| --- | --- |
| ![Rear-left knob with direction, amount and a hands-clear button](assets/unhinged/turn.png) | ![Estimated mesh after two checks, with access to measurement history](assets/unhinged/current.png) |

[View the simulated walkthrough](docs/unhinged/screens.md#bed-screw-walkthrough) for the setup, chamber soak, Live adjustment and final verification screens.

**Experimental.** The wizard requires a special build. It heats and moves the printer. Stay with it and keep hands clear during probing.

## K2 Plus test results

On December 27, 2026, I ran **Standard** on my K2 Plus with the bed at **60°C**. After nine checked adjustments, the height range across the full bed fell from **1.335 mm to 0.360 mm**, a **73% reduction**. The planner stopped because it predicted too little improvement from another adjustment.

![Measured 11 × 11 bed maps on a shared scale. The initial front-to-rear slope largely disappeared, leaving a raised center.](assets/unhinged/bed-height.png)

Each scan measured 121 points. Both maps use the same color scale, with heights relative to the center of each scan. The difference between the front and rear row averages dropped from **0.970 mm to 0.027 mm**. A shallow rise remained in the middle.

![Average height across each row from front to rear. The dashed line shows the initial slope and the solid line shows the final profile.](assets/unhinged/bed-profile.png)

The spread across the four screw positions fell from 0.9525 mm to 0.1875 mm. It rose slightly on the last adjustment. The full scan also measures the surface between the screws, including the center.

![Measured spread at the four screws after each adjustment. It reached 0.1725 mm after eight adjustments and ended at 0.1875 mm after nine.](assets/unhinged/screw-spread.png)

**First-layer print.** I printed nine single-layer PLA patches in a 3 × 3 pattern using the final mesh, a 0.2 mm nozzle at 220°C and a 60°C bed. All nine looked good on visual inspection.

**Separate heated scan.** With the bed at 100°C and the chamber at 50°C, the measured range was 0.7925 mm. I saved that mesh separately. The two temperature settings changed together, so this scan cannot isolate the effect of chamber heating.

These results cover one printer using the regular parking sequence. The short-retract **Live adjustment** fix still needs a complete hardware run.

## Previous K2 work

I wrote tools to decode RS485 messages between the K2 Plus, its motors and the Creality Filament System (CFS). I used those tools to develop and test my own motor and filament control modules on the printer. I also built a native LVGL touchscreen with a spool editor and a live view from the chamber camera.

I used the camera to verify tool changes. In one early test, the printed part was entirely orange despite a scheduled switch to yellow. On the next run, the footage showed the nozzle depositing yellow filament on the orange base.

K2 Unlocked has also merged four of my contributions. They cover [purge amounts when slicer settings conflict](https://github.com/carmanspb/k2-unlocked-klipper/pull/170), [an optional shake during nozzle cleaning](https://github.com/carmanspb/k2-unlocked-klipper/pull/175), [keeping a filament load running during a status check](https://github.com/carmanspb/k2-unlocked-klipper/pull/178) and [logging a bed soak just once](https://github.com/carmanspb/k2-unlocked-touchscreen/pull/220).

## Development roadmap

| Area | Next step |
| --- | --- |
| Touchscreen and CFS | Keep testing the calibration and load recovery screens on the printer, including older CFS firmware. |
| Remote access | Pair trusted clients through a printer MCP service, starting with read-only access. |
| Updates | Verify and roll back a matched set of touchscreen, controller and camera software without rebuilding the whole firmware image. |

The MCP service and [component updater](https://github.com/theApparatus/k2-unhinged/tree/feat/component-updater) passed integration tests with simulated printer hardware. Both still need secure setup and testing on the printer.

## Source and credits

[Distribution](https://github.com/theApparatus/k2-unhinged/tree/develop) · [Touchscreen](https://github.com/theApparatus/k2-unlocked-touchscreen/tree/unhinged) · [Klipper](https://github.com/theApparatus/k2-unlocked-klipper/tree/unhinged) · [Camera](https://github.com/theApparatus/k2-unlocked-camera/tree/unhinged)

The camera fork supports password protection for RTSP video. The filament work includes support for older CFS firmware 113.

Built on K2 Unlocked by [Simon](https://github.com/carmanspb), early CFS and motor work by [Jacob10383](https://github.com/Jacob10383/k2-plus-custom-firmware), and [Klipper](https://github.com/Klipper3d/klipper). K2 Unhinged is independent of Creality and K2 Unlocked. Please don’t send fork-specific bugs to the upstream maintainers.

GPL-3.0. Component licenses are listed in the [K2 Unlocked README](https://github.com/carmanspb/k2-unlocked#licenses-and-third-party-notices).
