# K2 Unhinged

A modified version of [K2 Unlocked](https://github.com/carmanspb/k2-unlocked) for the Creality K2 Plus. I had my own private firmware going for this printer and decided to start porting it into this.

<table>
<tr>
<td width="50%"><img src="assets/unhinged/home.png" alt="Home"><br>Home</td>
<td width="50%"><img src="assets/unhinged/printing.png" alt="Printing"><br>Printing</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/files.png" alt="Files"><br>Files</td>
<td width="50%"><img src="assets/unhinged/filament.png" alt="Filament"><br>Filament</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/color-check.png" alt="Color check before a print"><br>Color check before a print</td>
<td width="50%"><img src="assets/unhinged/skip.png" alt="Skip an object"><br>Skip an object</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/brush.png" alt="Clean nozzle by hand"><br>Clean nozzle by hand</td>
<td width="50%"><img src="assets/unhinged/fault.png" alt="Printer stopped"><br>Printer stopped</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/fans.png" alt="Fans"><br>Fans</td>
<td width="50%"><img src="assets/unhinged/keyboard.png" alt="Keyboard with caps lock"><br>Keyboard with caps lock</td>
</tr>
</table>

The screenshots use demo data.

- New touchscreen design
- Works with older CFS firmware (113)
- Large picture of the model on Home and Files
- Color names on every spool, and a warning when a print's color doesn't match
- Skip one object during a print, picked by number
- Guided nozzle brushing by hand, with the heater off while you scrub
- Release filament when an unload fails
- Motor faults say what stopped, where, and what to check
- Password for the camera's RTSP video

There's no installer yet. The installer and docs in this repo are still for K2 Unlocked. I run this on one K2 Plus with one CFS, so use it at your own risk.

Code: [Klipper](https://github.com/theApparatus/k2-unlocked-klipper/tree/unhinged), [touchscreen](https://github.com/theApparatus/k2-unlocked-touchscreen/tree/unhinged), [camera](https://github.com/theApparatus/k2-unlocked-camera/tree/unhinged)

Built on K2 Unlocked by [Simon](https://github.com/carmanspb), early CFS and motor work by [Jacob10383](https://github.com/Jacob10383/k2-plus-custom-firmware), and [Klipper](https://github.com/Klipper3d/klipper). This isn't an official K2 Unlocked or Creality project, so please don't send its bugs to Simon.

GPL-3.0. Component licenses are listed in the [K2 Unlocked README](https://github.com/carmanspb/k2-unlocked#licenses-and-third-party-notices).
