# K2 Unhinged

K2 Unhinged is a fork of [K2 Unlocked](https://github.com/carmanspb/k2-unlocked) for the **Creality K2 Plus**. It builds on earlier work decoding the printer’s motor and filament protocols and testing replacement software on a virtual K2 Plus. The fork brings that work to the Klipper driver, touchscreen and camera service.

**Source only.** K2 Unhinged has no installer or OTA release yet. The installer and release files in this repository still target K2 Unlocked. Hardware testing has focused on one K2 Plus with a CFS.

[45 screen comparisons](docs/unhinged/screens.md) · [Printer behavior](#printer-behavior) · [Calibration results](#k2-plus-test-results) · [Reverse engineering](#previous-k2-work) · [Virtual printer](#virtual-k2-plus) · [Porting status](#k2-unhinged-integration) · [Development roadmap](#development-roadmap)

## Touchscreen comparison

### Fan controls during a print

Both screens show the same demo print. The second row shows what opens when you tap the fan reading on **Home**.

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — A job at layer 100 of 250](assets/unhinged/original/printing.png) | ![K2 Unhinged — A job at layer 100 of 250](assets/unhinged/printing.png) |
| ![K2 Unlocked — Tapping the fan reading on Home opens the full Fans page](assets/unhinged/original/home-fans.png) | ![K2 Unhinged — Home fan editor with Part, Side and Exhaust tabs next to print progress, Stop and Pause](assets/unhinged/home-fans.png) |

K2 Unhinged keeps **Stop**, **Skip**, **Light** and **Pause** visible while you adjust a fan. Tap **Part**, **Side** or **Exhaust** to change channels. The [standalone Fans page](docs/unhinged/screens.md#full-fans-page) still has three sliders.

### Filament and object selection

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — The file requests orange PLA and slot A holds purple PLA](assets/unhinged/original/color-check.png) | ![K2 Unhinged — The file requests orange PLA and slot A holds purple PLA](assets/unhinged/color-check.png) |
| ![K2 Unlocked — Three separate parts on the build plate](assets/unhinged/original/skip.png) | ![K2 Unhinged — Three separate parts on the build plate](assets/unhinged/skip.png) |

The first example flags **orange PLA** in the file and **purple PLA** on the selected spool. The second labels each object by number so you can skip a failed part while the rest of the print continues.

### More screen comparisons

Expand a section below or [open the full gallery](docs/unhinged/screens.md). The left column shows K2 Unlocked Touchscreen v1.12.1. The right shows the K2 Unhinged development build, including features ahead of the public component branches.

<details>
<summary>Choosing a print (5)</summary>

**Home**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Ready screen with one CFS and four spools](assets/unhinged/original/home.png) | ![K2 Unhinged — Ready screen with one CFS and four spools](assets/unhinged/home.png) |

**File browser**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Three sample jobs in printer storage](assets/unhinged/original/files.png) | ![K2 Unhinged — Three sample jobs in printer storage](assets/unhinged/files.png) |

**Selected file**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Model preview, print time, layers and filament weight](assets/unhinged/original/file.png) | ![K2 Unhinged — Model preview, print time, layers and filament weight](assets/unhinged/file.png) |

**Spool mapping**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — A three-material job mapped to three spools](assets/unhinged/original/mapping.png) | ![K2 Unhinged — A three-material job mapped to three spools](assets/unhinged/mapping.png) |

**Recordings**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Sample time-lapse recordings](assets/unhinged/original/videos.png) | ![K2 Unhinged — Sample time-lapse recordings](assets/unhinged/videos.png) |

</details>

<details>
<summary>During a print (6)</summary>

**Preparing the printer**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Home during calibration](assets/unhinged/original/status.png) | ![K2 Unhinged — Home during calibration](assets/unhinged/status.png) |

**Nozzle temperature during a print**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Nozzle temperature dialog over the print screen](assets/unhinged/original/home-nozzle.png) | ![K2 Unhinged — Nozzle temperature editor beside the print controls](assets/unhinged/home-nozzle.png) |

**Bed temperature during a print**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Bed temperature dialog over the print screen](assets/unhinged/original/home-bed.png) | ![K2 Unhinged — Bed temperature editor beside the print controls](assets/unhinged/home-bed.png) |

**Chamber temperature during a print**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Chamber temperature dialog over the print screen](assets/unhinged/original/home-chamber.png) | ![K2 Unhinged — Chamber temperature editor beside the print controls](assets/unhinged/home-chamber.png) |

**Tune**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Print speed, flow and Z offset](assets/unhinged/original/tune.png) | ![K2 Unhinged — Print speed, flow and Z offset](assets/unhinged/tune.png) |

**Stop confirmation**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — The confirmation dialog for stopping a print](assets/unhinged/original/cancel.png) | ![K2 Unhinged — The confirmation dialog for stopping a print](assets/unhinged/cancel.png) |

</details>

<details>
<summary>Filament and CFS (10)</summary>

**Filament**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Four PLA spools and an external holder](assets/unhinged/original/filament.png) | ![K2 Unhinged — Four PLA spools and an external holder](assets/unhinged/filament.png) |

**Manual load**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Slot B feeding filament during a manual load](assets/unhinged/original/loading.png) | ![K2 Unhinged — Slot B feeding filament during a manual load](assets/unhinged/loading.png) |

**Edit a spool**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Material, color and nozzle temperature for slot A](assets/unhinged/original/edit.png) | ![K2 Unhinged — Material, color and nozzle temperature for slot A](assets/unhinged/edit.png) |

**Choose a color**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Color selection with purple selected](assets/unhinged/original/colors.png) | ![K2 Unhinged — Color selection with purple selected](assets/unhinged/colors.png) |

**Choose a material**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Material filtering and a sample PLA profile](assets/unhinged/original/materials.png) | ![K2 Unhinged — Material filtering and a sample PLA profile](assets/unhinged/materials.png) |

**Multiple CFS units**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — The first of four simulated CFS units](assets/unhinged/original/multi.png) | ![K2 Unhinged — The first of four simulated CFS units](assets/unhinged/multi.png) |

**External spool**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Empty spool holder without a CFS](assets/unhinged/original/no-cfs.png) | ![K2 Unhinged — Empty spool holder without a CFS](assets/unhinged/no-cfs.png) |

**Automatic refill**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Auto refill sequence setting](assets/unhinged/original/refill.png) | ![K2 Unhinged — Auto refill sequence setting](assets/unhinged/refill.png) |

**Refill order**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — No matching spools for automatic refill](assets/unhinged/original/refill-order.png) | ![K2 Unhinged — No matching spools for automatic refill](assets/unhinged/refill-order.png) |

**Load failure**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Message after a simulated load failure](assets/unhinged/original/error.png) | ![K2 Unhinged — Message after a simulated load failure](assets/unhinged/error.png) |

</details>

<details>
<summary>Movement and calibration (6)</summary>

**Move**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — XY and Z movement controls](assets/unhinged/original/move.png) | ![K2 Unhinged — XY and Z movement controls](assets/unhinged/move.png) |

**Heat**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Nozzle, bed and chamber readings and targets](assets/unhinged/original/heat.png) | ![K2 Unhinged — Nozzle, bed and chamber readings and targets](assets/unhinged/heat.png) |

**Set a temperature**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Nozzle controls opened from Home](assets/unhinged/original/temperature.png) | ![K2 Unhinged — Nozzle controls opened from Home](assets/unhinged/temperature.png) |

**Full Fans page**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Part cooling, side fan and chamber exhaust](assets/unhinged/original/fans.png) | ![K2 Unhinged — Part cooling, side fan and chamber exhaust](assets/unhinged/fans.png) |

**Calibrate**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Homing, Z alignment and calibration tools](assets/unhinged/original/calibration.png) | ![K2 Unhinged — Homing, Z alignment and calibration tools](assets/unhinged/calibration.png) |

**Bed map**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — The same simulated 9 × 9 mesh and saved profiles](assets/unhinged/original/mesh.png) | ![K2 Unhinged — The same simulated 9 × 9 mesh and saved profiles](assets/unhinged/mesh.png) |

</details>

<details>
<summary>Settings and diagnostics (14)</summary>

**Settings**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — General display, timer and time-lapse settings](assets/unhinged/original/settings.png) | ![K2 Unhinged — General display, timer and time-lapse settings](assets/unhinged/settings.png) |

**Display**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Brightness and highlight color choices](assets/unhinged/original/display.png) | ![K2 Unhinged — Brightness and highlight color choices](assets/unhinged/display.png) |

**Idle timers**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Screen timeout and idle shutdown](assets/unhinged/original/timers.png) | ![K2 Unhinged — Screen timeout and idle shutdown](assets/unhinged/timers.png) |

**Keyboard**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Empty password field for a fictitious Wi-Fi network](assets/unhinged/original/keyboard.png) | ![K2 Unhinged — Empty password field for a fictitious Wi-Fi network](assets/unhinged/keyboard.png) |

**Hardware**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — CFS and accessory settings](assets/unhinged/original/hardware.png) | ![K2 Unhinged — CFS and accessory settings](assets/unhinged/hardware.png) |

**Print Watch**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Print monitoring options](assets/unhinged/original/watch.png) | ![K2 Unhinged — Print monitoring options](assets/unhinged/watch.png) |

**Storage**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Printer storage and USB drive](assets/unhinged/original/storage.png) | ![K2 Unhinged — Printer storage and USB drive](assets/unhinged/storage.png) |

**System**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Software, boot and machine settings](assets/unhinged/original/system.png) | ![K2 Unhinged — Software, boot and machine settings](assets/unhinged/system.png) |

**Language**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — English language setting](assets/unhinged/original/language.png) | ![K2 Unhinged — English language setting](assets/unhinged/language.png) |

**Time zone**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Time zone list](assets/unhinged/original/clock.png) | ![K2 Unhinged — Time zone list](assets/unhinged/clock.png) |

**Recent events**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Two sample printer events](assets/unhinged/original/history.png) | ![K2 Unhinged — Two sample printer events](assets/unhinged/history.png) |

**Bed motor fault**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Z motor stopped during bed travel](assets/unhinged/original/fault.png) | ![K2 Unhinged — Z motor stopped during bed travel](assets/unhinged/fault.png) |

**Connection fault**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Toolhead communication interrupted](assets/unhinged/original/power.png) | ![K2 Unhinged — Toolhead communication interrupted](assets/unhinged/power.png) |

**Firmware restart**

| K2 Unlocked | K2 Unhinged |
| --- | --- |
| ![K2 Unlocked — Confirmation before restarting the controller](assets/unhinged/original/stop.png) | ![K2 Unhinged — Confirmation before restarting the controller](assets/unhinged/stop.png) |

</details>

## Printer behavior

- **Manual filament loading.** The driver checks the selected material and nozzle temperature before feeding. **Stop loading** targets the manual load that started on the screen. The driver stops at a checkpoint, rejects late retries and requires recovery before a paused print can resume after an interrupted load.
- **Chamber control.** Manual light changes take effect during print preparation. After a heated chamber calibration, the wizard restores the previous exhaust target or the configured idle target while preserving the manual fan setting.
- **Bed calibration.** The nozzle probe checks what a turn actually changed. The planner uses those measurements to decide which knob to adjust next and whether another turn is worthwhile.

## Bed screw calibration

[K2 Unlocked Touchscreen v1.12.1](https://github.com/carmanspb/k2-unlocked-touchscreen/blob/v1.12.1/features/bed_screw_adjust/README.md) includes an experimental screw wizard. K2 Unhinged adds a separate adjustment algorithm that uses the nozzle probe with the K2 Unlocked driver.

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

The December 27, 2026 test used **Standard** mode on a K2 Plus with the bed at **60°C**. After nine checked adjustments, the height range across the full bed fell from **1.335 mm to 0.360 mm**, a **73% reduction**. The planner stopped because it predicted too little improvement from another adjustment.

![Measured 11 × 11 bed maps on a shared scale. The initial front-to-rear slope largely disappeared, leaving a raised center.](assets/unhinged/bed-height.png)

Each scan measured 121 points. Both maps use the same color scale, with heights relative to the center of each scan. The difference between the front and rear row averages dropped from **0.970 mm to 0.027 mm**. A shallow rise remained in the middle.

![Average height across each row from front to rear. The dashed line shows the initial slope and the solid line shows the final profile.](assets/unhinged/bed-profile.png)

The spread across the four screw positions fell from 0.9525 mm to 0.1875 mm. It rose slightly on the last adjustment. The full scan also measures the surface between the screws, including the center.

![Measured spread at the four screws after each adjustment. It reached 0.1725 mm after eight adjustments and ended at 0.1875 mm after nine.](assets/unhinged/screw-spread.png)

**First-layer print.** The test used the final mesh to print nine single-layer PLA patches in a 3 × 3 pattern with a 0.2 mm nozzle at 220°C and a 60°C bed. All nine passed visual inspection.

**Separate heated scan.** With the bed at 100°C and the chamber at 50°C, the measured range was 0.7925 mm. That mesh is saved separately. Both temperatures changed, so the difference cannot be attributed to chamber heating alone.

These results cover one printer using the regular parking sequence. The short-retract **Live adjustment** fix still needs a complete hardware run.

## Previous K2 work

K2 Unhinged grew out of a private K2 Plus firmware project by theApparatus. That project investigated the stock printer, built replacement software for several of its subsystems and tested those replacements first in software and then on a K2 Plus.

### Reverse engineering the printer

The motors and the Creality Filament System (CFS) share an RS485 bus. If the printer stops hearing from one motor, a fault on the shared cable can look like a failed motor. To tell those cases apart, the project recorded traffic during startup, homing and filament changes, then compared requests with replies from each device.

- **Motors and communications.** Decoders identified device addresses, startup messages, periodic status checks and error responses. Replaying recorded exchanges made it possible to test how the host handled a late reply or a missing device.
- **Filament handling.** The project traced how the printer cuts and retracts one filament, selects another spool, feeds the new filament and purges the old color. It compared the CFS slot state with the filament sensor at the toolhead. A spool can be present at the inlet while the nozzle is still empty.
- **Nozzle probing.** Work on the PRTouch pressure sensor separated reading pressure samples from using them to stop motion. A repeatable pressure reading alone cannot establish where a moving nozzle will make contact.

The physical K2 Plus ran replacement host software for serial communication, motor control and filament handling. The motor controllers retained their own firmware. A native LVGL touchscreen added a spool editor and a live chamber view. A local camera service also delivered video to a browser and an RTSP player at the same time.

### Virtual K2 Plus

The virtual printer made failures reproducible without heating the nozzle, moving the bed or consuming filament. Klipper opened virtual serial ports. Software models on the other end answered as the mainboard, toolhead, motors and CFS.

![Moonraker queries Klipper through a local socket. Klipper talks to simulated mainboard, toolhead and RS485 devices over virtual serial ports.](assets/unhinged/virtual-printer.svg)

- **Host tests** ran the printer’s Klipper code with substitutes for device-specific components. Tests simulated endstop triggers during homing, replayed pressure samples and checked whether replacement modules could start, communicate and roll back.
- **ARM tests** used QEMU to run the printer’s own ARM builds of Klipper and Moonraker offline. In one run, Moonraker reported the printer ready, listed 128 printer objects and returned nozzle and bed temperatures supplied by the simulated controllers.

One physical test showed why both kinds of evidence matter. The job called for an orange base followed by yellow, but the finished part was entirely orange. On the repeat, chamber footage showed the nozzle laying down yellow on the base. The virtual printer could check the command sequence. The camera and the printed part showed whether filament actually reached the bed.

## K2 Unhinged integration

K2 Unhinged adapts the earlier work to K2 Unlocked’s drivers and services. The virtual printer remains a separate development tool. The original printer image and raw captures remain private.

| Area | Changes in K2 Unhinged |
| --- | --- |
| Motors and RS485 | The [Klipper driver](https://github.com/theApparatus/k2-unlocked-klipper/commit/dbdfc0474873c0b19684cba40ac811f027068261) distinguishes a shared communication failure from a single unresponsive motor. The [touchscreen](https://github.com/theApparatus/k2-unlocked-touchscreen/commit/72263fab35d64164c2c0642544d609ea754d1325) explains which connection to check. |
| CFS | The fork supports [older CFS firmware 113](https://github.com/theApparatus/k2-unlocked-klipper/commit/ee4b7dc084ea8659df6924081628c8eabb1a3f2f) and [checks that filament service moves completed](https://github.com/theApparatus/k2-unlocked-klipper/commit/7a2324193066d905ec433574fd5612686fe0ba5a). The development build adds [manual load cancellation and recovery](#printer-behavior). |
| Bed calibration | The [screw planner](#bed-screw-calibration) uses the K2 Unlocked nozzle probe. It measures the effect of each turn and checks the final result with a full scan. The [hardware results](#k2-plus-test-results) cover the regular parking sequence. |
| Touchscreen and camera | The [touchscreen](#touchscreen-comparison) keeps print controls visible during adjustments. The [camera fork](https://github.com/theApparatus/k2-unlocked-camera/commit/3a03814da3a56bca183fc7b73b88e2bcd36a7399) adds optional password protection for local RTSP viewers. |
| Testing and recovery | Offline tests pair the touchscreen with the Klipper filament driver and simulate lost replies and interrupted loads. Separate update tests simulate a failed startup and check that the previous software set comes back. |

### Contributions to K2 Unlocked

One CFS bug came down to timing. A background check could return a newer status while a load command was waiting for its own reply. The load then failed even though the feeder was still connected. The [merged fix](https://github.com/carmanspb/k2-unlocked-klipper/pull/178) retries the status read while holding off the background check. A fault or a change in the connection still stops the command.

K2 Unlocked also merged contributions from theApparatus covering [purge amounts when slicer settings conflict](https://github.com/carmanspb/k2-unlocked-klipper/pull/170), [an optional shake during nozzle cleaning](https://github.com/carmanspb/k2-unlocked-klipper/pull/175) and [logging a bed soak just once](https://github.com/carmanspb/k2-unlocked-touchscreen/pull/220).

## Development roadmap

| Area | Next step |
| --- | --- |
| Touchscreen and CFS | Keep testing the calibration and load recovery screens on the printer, including older CFS firmware. |
| Remote access | Pair trusted clients through a printer MCP service, starting with read-only access. |
| Updates | Verify and roll back a matched set of touchscreen, controller and camera software without rebuilding the whole firmware image. |

The MCP service and [component updater](https://github.com/theApparatus/k2-unhinged/tree/feat/component-updater) passed integration tests with simulated printer hardware. Both still need secure setup and testing on the printer.

## Source and credits

[Distribution](https://github.com/theApparatus/k2-unhinged/tree/develop) · [Touchscreen](https://github.com/theApparatus/k2-unlocked-touchscreen/tree/unhinged) · [Klipper](https://github.com/theApparatus/k2-unlocked-klipper/tree/unhinged) · [Camera](https://github.com/theApparatus/k2-unlocked-camera/tree/unhinged)

Built on K2 Unlocked by [Simon](https://github.com/carmanspb), early CFS and motor work by [Jacob10383](https://github.com/Jacob10383/k2-plus-custom-firmware), and [Klipper](https://github.com/Klipper3d/klipper). K2 Unhinged is independent of Creality and K2 Unlocked. Please don’t send fork-specific bugs to the upstream maintainers.

GPL-3.0. Component licenses are listed in the [K2 Unlocked README](https://github.com/carmanspb/k2-unlocked#licenses-and-third-party-notices).
