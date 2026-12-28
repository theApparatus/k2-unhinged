# K2 Unhinged

K2 Unhinged is my fork of [K2 Unlocked](https://github.com/carmanspb/k2-unlocked) for the **Creality K2 Plus**. I’m porting features from my own K2 firmware, starting with the touchscreen, filament handling and bed calibration.

**Source only.** There’s no K2 Unhinged installer or OTA release yet. The installer and release files in this repository still target K2 Unlocked. I test on one K2 Plus with a CFS.

[Touchscreen comparisons](docs/unhinged/screens.md) · [Bed screw calibration](#bed-screw-calibration) · [Previous K2 work](#previous-k2-work) · [Development roadmap](#development-roadmap)

## Touchscreen comparison

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![Original print status with model and progress bar](assets/unhinged/original/printing.png) | ![Larger model preview with layer count, active spool and print controls](assets/unhinged/printing.png) |
| ![Original mapping with orange and purple swatches](assets/unhinged/original/color-check.png) | ![Orange requested, purple selected, with a different color warning](assets/unhinged/color-check.png) |

The second example shows a file that calls for **orange PLA** with **purple PLA** selected. K2 Unhinged labels both colors and flags the mismatch before printing, even when the material types match.

- **Before printing**, preview the model and check which spool each part of the job will use.
- **During a print**, see the active spool, change fan speeds or pick a failed object by number and skip it.
- **Fault messages** identify the affected part and suggest checks. During a manual load, **Stop loading** asks the feeder to stop at the next checkpoint.

[See the full comparison gallery](docs/unhinged/screens.md) for filament, motion, heating, calibration, maintenance and settings. The original views come from K2 Unlocked Touchscreen v1.12.1. Both columns use the same demo data. The right column shows work in development, including features ahead of the public component branches.

## Bed screw calibration

The experimental bed screw wizard shows which corner to adjust, when to let the bed settle and how the measurements have changed so far.

| Adjust one corner | Check the estimated surface |
| --- | --- |
| ![Rear-left knob with direction, amount and a hands-clear button](assets/unhinged/turn.png) | ![Estimated mesh after two checks, with access to measurement history](assets/unhinged/current.png) |

Choose **Quick** for up to four adjustments. **Standard** and **Precision** allow up to twelve, with Precision pursuing smaller improvements. Start fresh or let the printer check the last mesh. **Finish now** asks for a final scan without another turn. The result uses one height scale for both maps, so a flatter bed looks flatter.

| Starting mesh | Final mesh |
| --- | --- |
| ![Example starting mesh with a 0.480 mm range](assets/unhinged/before.png) | ![Example final mesh with a 0.109 mm range on the same scale](assets/unhinged/after.png) |

These are simulated measurements. [See the full sequence](docs/unhinged/screens.md#bed-screw-walkthrough), including the optional chamber soak, Live adjustment and final verification.

**Experimental.** Bed screw adjustment requires a special build and heats and moves the printer. Stay with it. Live adjustment waits for a hands-clear confirmation between turns and measurements. Physical testing is still in progress.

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
