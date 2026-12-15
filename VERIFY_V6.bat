@echo off
setlocal
python -m py_compile bot.py bot_editorial_pro.py editorial_formats.py editorial_vision.py test_bot_editorial_pro.py
if errorlevel 1 goto :fail
python -m unittest -v test_bot_editorial_pro.py
if errorlevel 1 goto :fail
echo.
echo Verification passed. Run "python bot.py doctor" next.
exit /b 0
:fail
echo.
echo Verification failed. Read the error above; do not launch production.
exit /b 1
