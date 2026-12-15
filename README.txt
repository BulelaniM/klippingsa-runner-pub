KLIPPINGSA EDITORIAL PRO — STEP 1 WINDOWS DIAGNOSTICS

No software is installed by this script.

1. Extract step1_check_machine.sh into C:\Users\Bulel\sa_viral_bot
2. Open Git Bash (not WSL).
3. Run:
   cd /c/Users/Bulel/sa_viral_bot
   bash step1_check_machine.sh
4. Share transcript/machine_check_report.txt.

The script first tests whether this folder can be written to. If that fails, it stops before creating raw/, transcript/, scripts/ or vendor/. After the write test passes, it creates those folders and checks ffmpeg, ffprobe, uv, git, and Python 3.11 as uv sees it. It does not install any dependencies.

If you later choose Premiere Pro, run bash step1_check_machine.sh --premiere to add the Node.js 22+ check. Node is not checked for other editing apps.
