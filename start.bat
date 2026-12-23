@echo off
cd /d "%~dp0"
set /p FOLDER=Movie folder (for example D:\Movies): 
py movie_streamer.py "%FOLDER%"
pause
