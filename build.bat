@echo off
echo Installing dependencies...
pip install pyinstaller mss opencv-python numpy pillow

echo Building EXE...
pyinstaller build.spec

echo Done! EXE is in the dist\ folder.
pause
