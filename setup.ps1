# One-time: make the virtual environment and install what the app needs.
Set-Location $PSScriptRoot
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
