# UGV-Teleoperation-UI
Android app for controlling the UGV

<p align="center">
  <a href="https://github.com/adeirman46/UGV-Teleoperation-UI/raw/main/release/Pindad-UGV-v1.3.apk">
    <img src="https://img.shields.io/badge/Download-APK%20v1.3-3DDC84?style=for-the-badge&logo=android&logoColor=white" alt="Download APK v1.3">
  </a>
</p>

**Pindad-UGV v1.3** · 740 KB · Android 8.0 or newer

## Install
1. Tap **Download APK** above (you must be signed in to GitHub, because the repo is private).
2. Open the downloaded `Pindad-UGV-v1.3.apk` on the phone.
3. If asked, allow **Install unknown apps**, then tap **Install**.

## Desktop version (NVIDIA DGX Spark, Qt)
The same UI as a Qt (PySide6) desktop app lives in [`qt/`](qt/). Start it with:

```bash
./run-qt-dgx-spark.sh                 # options: --fullscreen, --ip <addr> --connect, --help
```

The first run sets up `qt/.venv` (about 250 MB download, no sudo); later runs start straight away.
Use the mouse instead of touch: drag the joystick, and in virtual mode drag on the video to pan/tilt the camera.
In remote mode a USB RC transmitter (e.g. RadioMaster TX16S) is read from `/dev/input/js*`.
