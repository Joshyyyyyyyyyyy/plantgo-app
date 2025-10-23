# PlantGo Backend (Flask + SQLite)

This is a lightweight Flask backend for PlantGo using SQLite via SQLAlchemy.

## Prerequisites (Windows)

- Python 3.11+ (includes `sqlite3` by default)
- PowerShell

Install Python via winget:

```bash
winget install --id Python.Python.3.12 --source winget --accept-package-agreements --accept-source-agreements
```

Verify installation:

```bash
python --version
pip --version
```

If `python` is not found, try `py -3 --version` or restart your terminal.

## Setup

From the project root directory:

```bash
cd plantgo-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

## Run the server (development)

```bash
$env:FLASK_APP = "app.py"
$env:FLASK_ENV = "development"
# Optional: set your own JWT secret
$env:JWT_SECRET = "your-strong-secret"
flask run --host 0.0.0.0 --port 5000
```

The server will be available at `http://localhost:5000`.

- Health check: `GET /health`
- Auth: `POST /auth/register`, `POST /auth/login`
- Plants: `GET/POST /plants`, `GET/PUT/DELETE /plants/<id>`

## Example requests

```bash
# Register
curl -X POST http://localhost:5000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"password123"}'

# Login
curl -X POST http://localhost:5000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"password123"}'

# Use token
TOKEN=... # paste token from login/register
curl http://localhost:5000/plants -H "Authorization: Bearer $TOKEN"
```

## Database

- Uses a local SQLite file `plantgo.db` in this folder.
- SQLAlchemy handles migrations-light via `create_all()` for demo purposes.

To start fresh, delete `plantgo.db` and run the server again.

## CORS

CORS is enabled for all origins in development to simplify testing with the React Native app.

## Environment variables (optional)

- `DATABASE_URL` — override DB path, e.g. `sqlite:///C:/path/to/plantgo.db`
- `JWT_SECRET` — secret used to sign JWT tokens

If not provided, defaults to `sqlite:///plantgo.db` and a development JWT secret.

## Notes

- Python ships with SQLite support; no separate SQLite install is required for this demo.
- For production, consider using a proper database and migrations tool (e.g. Alembic).
