@echo off
call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvarsall.bat" x64 >> C:\tda\build_log.txt 2>&1
if errorlevel 1 (
    echo ERROR: vcvarsall.bat failed >> C:\tda\build_log.txt
    exit /b 1
)
echo VS environment initialised. >> C:\tda\build_log.txt

set CMAKE_ARGS=-DGGML_CUDA=on -G Ninja
set FORCE_CMAKE=1

echo Installing llama-cpp-python with CUDA... >> C:\tda\build_log.txt
C:\tda\.venv\Scripts\python.exe -m pip install llama-cpp-python --upgrade --force-reinstall --no-cache-dir >> C:\tda\build_log.txt 2>&1
if errorlevel 1 (
    echo ERROR: pip install failed >> C:\tda\build_log.txt
    exit /b 1
)
echo DONE >> C:\tda\build_log.txt
