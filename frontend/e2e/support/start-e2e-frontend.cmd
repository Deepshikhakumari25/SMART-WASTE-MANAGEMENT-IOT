@echo off
rem Starts the Vite dev server for the Playwright suite on port 5181,
rem proxying /api to the isolated E2E backend on 8012.
set VITE_API_PROXY_TARGET=http://127.0.0.1:8012
set VITE_DEV_PORT=5181
rem --bypass-lock: the development server for this project is already running on
rem port 5180; the E2E instance is a second, isolated server on port 5181.
rem --strictPort: fail loudly instead of silently moving to another port.
call npm run dev -- --bypass-lock --port 5181 --strictPort
