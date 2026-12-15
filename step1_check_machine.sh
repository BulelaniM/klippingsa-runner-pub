#!/usr/bin/env bash
# KlippingSA Editorial Pro — Step 1 diagnostics for Windows Git Bash.
# This script DOES NOT install packages. It sets environment variables for this run,
# tests write access before making directories, then reports prerequisites.
export PYTHONUTF8=1
export HF_HUB_DISABLE_SYMLINKS=1
set +e

printf '\n=== KLIPPINGSA EDITORIAL PRO — STEP 1 MACHINE CHECK ===\n'
printf 'Working directory: %s\n' "$PWD"
printf 'PYTHONUTF8=%s\nHF_HUB_DISABLE_SYMLINKS=%s\n' "$PYTHONUTF8" "$HF_HUB_DISABLE_SYMLINKS"
printf '\nNo software will be installed.\n'

# Diagnose common wrong shells without changing anything.
printf '\n--- Shell / OS ---\n'
printf 'uname: '; uname -a 2>&1
printf 'MSYSTEM: %s\n' "${MSYSTEM:-not set}"
if [ -n "${WSL_DISTRO_NAME:-}" ] || (grep -qi microsoft /proc/version 2>/dev/null); then
  printf '[WARNING] This appears to be WSL. Close it and run the script in Git Bash on Windows.\n'
elif [ -n "${MSYSTEM:-}" ]; then
  printf '[PASS] Git Bash / MSYS environment detected.\n'
else
  printf '[WARNING] Git Bash was not positively detected. Run this script from Git Bash, not WSL.\n'
fi

# Required write test MUST happen before creating project folders or recommending installs.
probe=".video_editor_write_test_$$.tmp"
if ! (umask 077; printf 'write test ok\n' > "$probe") 2>/dev/null; then
  printf '\n[FAIL] Could not write a test file in this folder. No project folders were created.\n'
  printf 'Windows: check Windows Security > Virus & threat protection > Ransomware protection > Controlled folder access; allow Git Bash, or move this project to a writable folder. Then rerun.\n'
  exit 2
fi
rm -f -- "$probe"
printf '\n[PASS] Folder write test succeeded.\n'

for d in raw transcript scripts vendor; do
  if mkdir -p -- "$d"; then printf '[PASS] Folder ready: %s/\n' "$d"; else printf '[FAIL] Could not create folder: %s/\n' "$d"; fi
done

report='transcript/machine_check_report.txt'
{
  printf 'KlippingSA Editorial Pro — Step 1 Machine Check\n'
  printf 'Date: %s\n' "$(date '+%Y-%m-%d %H:%M:%S %Z' 2>/dev/null)"
  printf 'Working directory: %s\n' "$PWD"
  printf 'PYTHONUTF8=%s\nHF_HUB_DISABLE_SYMLINKS=%s\n' "$PYTHONUTF8" "$HF_HUB_DISABLE_SYMLINKS"
  printf 'MSYSTEM=%s\nWSL_DISTRO_NAME=%s\n' "${MSYSTEM:-not set}" "${WSL_DISTRO_NAME:-not set}"
} > "$report"

check_command() {
  local name="$1" install_cmd="$2" version_cmd="$3"
  printf '\n--- %s ---\n' "$name" | tee -a "$report"
  if command -v "$name" >/dev/null 2>&1; then
    printf '[PASS] Found: %s\n' "$(command -v "$name")" | tee -a "$report"
    if [ -n "$version_cmd" ]; then
      eval "$version_cmd" 2>&1 | head -n 2 | tee -a "$report"
    fi
  else
    printf '[MISSING] %s not found.\n' "$name" | tee -a "$report"
    printf 'Suggested command (NOT RUN): %s\n' "$install_cmd" | tee -a "$report"
  fi
}

check_command ffmpeg 'winget install -e --id Gyan.FFmpeg' 'ffmpeg -version'
check_command ffprobe 'winget install -e --id Gyan.FFmpeg  (FFmpeg package normally includes ffprobe)' 'ffprobe -version'
check_command uv 'winget install -e --id astral-sh.uv' 'uv --version'
check_command git 'winget install -e --id Git.Git' 'git --version'

printf '\n--- Python 3.11 managed by uv ---\n' | tee -a "$report"
if command -v uv >/dev/null 2>&1; then
  uv_result="$(uv python find 3.11 2>&1)"
  uv_status=$?
  printf '%s\n' "$uv_result" | tee -a "$report"
  if [ "$uv_status" -eq 0 ]; then
    printf '[PASS] uv can find Python 3.11.\n' | tee -a "$report"
  else
    printf '[MISSING] uv could not find Python 3.11.\n' | tee -a "$report"
    printf 'Suggested command (NOT RUN): uv python install 3.11\n' | tee -a "$report"
  fi
else
  printf '[SKIPPED] Cannot check Python 3.11 managed by uv until uv is available.\n' | tee -a "$report"
fi

if [ "${1:-}" = '--premiere' ] || [ "${CHECK_PREMIERE:-0}" = '1' ]; then
  printf '\n--- Node.js (Premiere bridge only) ---\n' | tee -a "$report"
  if command -v node >/dev/null 2>&1; then
    node_version="$(node --version 2>&1)"
    printf '%s\n' "$node_version" | tee -a "$report"
    node_major="$(printf '%s' "$node_version" | sed -E 's/^v([0-9]+).*/\1/')"
    if [ "$node_major" -ge 22 ] 2>/dev/null; then
      printf '[PASS] Node.js 22 or newer.\n' | tee -a "$report"
    else
      printf '[MISSING/OLD] Premiere option needs Node.js 22+.\n' | tee -a "$report"
      printf 'Suggested command (NOT RUN): winget install -e --id OpenJS.NodeJS.LTS\n' | tee -a "$report"
    fi
  else
    printf '[MISSING] Node.js not found.\n' | tee -a "$report"
    printf 'Suggested command (NOT RUN): winget install -e --id OpenJS.NodeJS.LTS\n' | tee -a "$report"
  fi
else
  printf '\nNode.js check skipped; only needed if you choose Premiere.\n' | tee -a "$report"
fi

printf '\n--- Project script ---\n' | tee -a "$report"
if [ -f bot.py ]; then printf '[PASS] bot.py found in current directory.\n' | tee -a "$report"; else printf '[INFO] bot.py not found here; run from C:/Users/Bulel/sa_viral_bot.\n' | tee -a "$report"; fi
printf '\n=== END OF REPORT ===\nReport saved to %s\n' "$report"
printf 'Review the report and share its contents. Nothing was installed.\n'
