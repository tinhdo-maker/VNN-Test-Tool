@echo off
REM Build thử trên máy Windows (CI cũng build y hệt khi push tag vX.Y.Z)
pip install -r requirements.txt
pyinstaller --noconfirm --clean --onefile --windowed --name OutboundMasterPicking --icon assets\icon.ico --add-data "assets;assets" --collect-all playwright main.py
echo Xong: dist\OutboundMasterPicking.exe
