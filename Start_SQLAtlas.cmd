@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "if (-not $env:GROQ_API_KEY) { $env:GROQ_API_KEY=[Environment]::GetEnvironmentVariable('GROQ_API_KEY','User') }; $py='.\.venv\Scripts\python.exe'; if (!(Test-Path $py)) { $py='python' }; try { $h=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8517/_stcore/health' -TimeoutSec 2 -ErrorAction Stop; if($h.StatusCode -eq 200){Start-Process 'http://127.0.0.1:8517';exit 0} } catch {}; $env:OMP_NUM_THREADS='2'; & $py -m streamlit run app.py --server.headless=false"
if errorlevel 1 pause
