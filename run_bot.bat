@echo off
cd /d "%~dp0"
python bot.py run >> logs\task.log 2>&1
