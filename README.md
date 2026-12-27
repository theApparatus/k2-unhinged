# K2 Unhinged

My modified version of [K2 Unlocked](https://github.com/carmanspb/k2-unlocked) for the Creality K2 Plus. K2 Unlocked went one way, my printer went another.

It adds:

- Support for older CFS firmware (113), which K2 Unlocked doesn't plan to support
- Color names next to the spools, and a warning when a print's color doesn't match
- A guide for brushing the nozzle by hand, with timers and the heater off while you scrub
- Release filament, for when an unload fails
- Motor fault messages that say what happened and what to check, with a picture of where
- Cancel that stops sooner while a print is getting ready

**Use it at your own risk.** I've only run it on one K2 Plus with one CFS on firmware 113. The newest code is tested in simulation first and may not have been on a printer yet. If you want something supported, use K2 Unlocked.

**There's no K2 Unhinged installer yet.** The installer, docs and website files in this repo are Simon's and still describe K2 Unlocked. Running that installer gives you K2 Unlocked, without the changes above.

The code is on the `unhinged` branch of each part:

- [Klipper](https://github.com/theApparatus/k2-unlocked-klipper/tree/unhinged)
- [Touchscreen](https://github.com/theApparatus/k2-unlocked-touchscreen/tree/unhinged)

This is not an official K2 Unlocked or Creality project. Please don't send its bugs to Simon.

Almost all of this is other people's work: Simon ([carmanspb](https://github.com/carmanspb)) built K2 Unlocked, [Jacob10383](https://github.com/Jacob10383/k2-plus-custom-firmware) did the early CFS and motor work, and it all runs on [Klipper](https://github.com/Klipper3d/klipper). Thank you.

GPL-3.0, same as K2 Unlocked. Each part keeps its own license files and credits. Simon's README lists the [licenses for every component](https://github.com/carmanspb/k2-unlocked#licenses-and-third-party-notices).
