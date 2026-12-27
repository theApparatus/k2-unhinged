# K2 Unhinged

My modified version of [K2 Unlocked](https://github.com/carmanspb/k2-unlocked) for the Creality K2 Plus. K2 Unlocked went one way, my printer went another.

**Colorblind friendly.** I'm colorblind, so this is the part I needed most. You don't have to tell colors apart to use the screen. Spools show the color's name and slot letter, a wrong color at print start gets a warning in words, and the bed map goes from dark to bright with its high and low points labeled.

It adds:

- Support for older CFS firmware (113), which K2 Unlocked doesn't plan to support
- Color names next to the spools, and a warning when a print's color doesn't match
- A guide for brushing the nozzle by hand, with timers and the heater off while you scrub
- Release filament, for when an unload fails
- Motor fault messages that say what happened and what to check, with a picture of where
- Cancel that stops sooner while a print is getting ready
- Pictures of where each fan and sensor is
- A bed map with its lowest and highest points labeled
- A password for the camera's RTSP video, so it can be used on your home network

<table>
<tr>
<td width="50%"><img src="assets/unhinged/color-names.png" alt="Filament page: four similar spools labeled Dark red, Olive, Brown and Dark green"><br>Every spool has its color name</td>
<td width="50%"><img src="assets/unhinged/color-check.png" alt="Print start: two matching colors have a check mark, the third says Different color"><br>A wrong color gets a warning before the print</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/brush.gif" alt="Scrub now page: an animation of the brush, the temperature and the time left"><br>Brushing the nozzle by hand</td>
<td width="50%"><img src="assets/unhinged/release.png" alt="Release filament confirmation: use this if Unload fails"><br>Release, for when Unload fails</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/fault.png" alt="Printer stopped page: a picture with an arrow at the cutter, and three things to check"><br>A fault tells you what happened and where</td>
<td width="50%"><img src="assets/unhinged/parts.png" alt="Printer parts page: a list of fans and a drawing that shows where the selected one is"><br>Where each fan and sensor is</td>
</tr>
<tr>
<td width="50%"><img src="assets/unhinged/mesh.png" alt="Bed mesh page: the map goes from dark blue to bright yellow, with Low and High labels"><br>Bed map with the low and high points labeled</td>
<td></td>
</tr>
</table>

The pictures use demo data.

**Use it at your own risk.** I've only run it on one K2 Plus with one CFS on firmware 113. The newest code is tested in simulation first and may not have been on a printer yet. If you want something supported, use K2 Unlocked.

**There's no K2 Unhinged installer yet.** The installer, docs and website files in this repo are Simon's and still describe K2 Unlocked. Running that installer gives you K2 Unlocked, without the changes above.

The code is on the `unhinged` branch of each part:

- [Klipper](https://github.com/theApparatus/k2-unlocked-klipper/tree/unhinged)
- [Touchscreen](https://github.com/theApparatus/k2-unlocked-touchscreen/tree/unhinged)
- [Camera](https://github.com/theApparatus/k2-unlocked-camera/tree/unhinged)

This is not an official K2 Unlocked or Creality project. Please don't send its bugs to Simon.

Almost all of this is other people's work: Simon ([carmanspb](https://github.com/carmanspb)) built K2 Unlocked, [Jacob10383](https://github.com/Jacob10383/k2-plus-custom-firmware) did the early CFS and motor work, and it all runs on [Klipper](https://github.com/Klipper3d/klipper). Thank you.

GPL-3.0, same as K2 Unlocked. Each part keeps its own license files and credits. Simon's README lists the [licenses for every component](https://github.com/carmanspb/k2-unlocked#licenses-and-third-party-notices).
