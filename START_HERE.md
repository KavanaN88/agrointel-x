# Start here (Windows, PowerShell)

## 0. Install once
Python 3.12+, Node.js 20+, PostgreSQL 18 **with PostGIS** (Stack Builder > Spatial Extensions), optional Tesseract OCR (for report images).

## 1. Database (pgAdmin)
1. pgAdmin > connect to your server > open the `postgres` database > Query Tool > open and run `database/01_create_database.sql`.
2. Refresh Databases, open the new `agriagent` database > Query Tool > open and run `database/02_schema_complete.sql` (as the postgres user). The last line lists the 37 tables.

## 2. Backend (terminal 1)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python scripts/init_db.py
uvicorn app.main:app --port 8000
```
Check: http://localhost:8000/api/health  (docs: http://localhost:8000/docs)
If `.env` has a different PostgreSQL user/password, edit `DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/agriagent`.

## 3. Frontend (terminal 2)
```powershell
cd frontend
npm install
npm run dev
```
Open http://localhost:5173 and register an account.

## Or everything with Docker
```powershell
docker compose up --build      # site http://localhost:8080
```
