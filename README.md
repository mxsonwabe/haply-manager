# halpy-manager

A collection of Python scripts for managing and interacting with [Haply Inverse](https://www.haply.co/) and [Versegrip](https://www.haply.co/) devices.

---

## Requirements

- [uv](https://github.com/astral-sh/uv) — Python package and environment manager
- [Git](https://git-scm.com/downloads)
- Python 3.8+ (uv will manage this for you)

---

## Getting Started

### 1. Install `uv`

**Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```
Restart your terminal after installation.

**Linux / macOS:**
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

---

### 2. Clone the repository

```bash
git clone https://github.com/your-username/halpy-manager.git
cd halpy-manager
```

> Replace `your-username` with your actual GitHub username.

---

### 3. Set up the virtual environment

```bash
uv venv
uv sync
```

This creates an isolated Python environment and installs all required dependencies automatically.

---

### 4. Activate the virtual environment

**Windows (PowerShell):**
```powershell
.venv\Scripts\activate
```

**Linux / macOS:**
```bash
source .venv/bin/activate
```

You'll know it's active when you see `(.venv)` at the start of your terminal prompt.

---

### 5. Run a script

```bash
python script_name.py
```

> Replace `script_name.py` with the name of the script you want to run.

---

## Project Structure

```
halpy-manager/
├── .venv/              # Virtual environment (auto-generated, not committed to git)
├── pyproject.toml      # Project configuration and dependencies
├── README.md
└── *.py                # Scripts for device interaction
```

---

## Contributing

Pull requests are welcome. For major changes, please open an issue first to discuss what you would like to change.

---

## License

[MIT](https://choosealicense.com/licenses/mit/)
