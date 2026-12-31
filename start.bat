@echo off
rem Double-click to open AURION. The first start installs the packages it needs.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python was not found. Install version 3.10 or newer from python.org and tick "Add python.exe to PATH". & pause & exit /b 1)
echo Starting AURION...
python -c "import specgpt.app, rapidocr_onnxruntime" 2>nul && goto run
echo Installing the packages, only needed once...
python -m pip install -r requirements.txt && goto test
python -m pip install openpyxl pymupdf numpy opencv-python-headless pillow onnxruntime pyclipper shapely pyyaml six
python -m pip install --ignore-requires-python --no-deps rapidocr_onnxruntime
:test
python -c "import specgpt.app, rapidocr_onnxruntime" || (echo. & echo It could not be started. The lines above say why. & pause & exit /b 1)
:run
python -m aurion
if errorlevel 1 pause
