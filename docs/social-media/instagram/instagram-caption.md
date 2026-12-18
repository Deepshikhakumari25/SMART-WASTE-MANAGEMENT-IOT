Smart Waste Management & Bin Level Detection 🗑️📡

An end-to-end IoT platform that turns ultrasonic bin fill levels into alerts, analytics and optimised collection routes.

What it does:
• ESP32 + HC-SR04 sensing with MQTT telemetry (reference firmware)
• FastAPI + PostgreSQL backend: validation, deduplication, median filtering, offline detection and alerts
• Analytics: fill trends, waste-generation estimate and time-to-full predictions
• Collection planning: vehicles, crews, schedules and priority-scored routes
• React dashboard with a Leaflet smart-city map and role-based access (ADMIN / OPERATOR / VIEWER)

Stack: Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Mosquitto MQTT, React, TypeScript, Vite, Recharts, Leaflet, Docker, pytest, Vitest, Playwright.

What I learned: how noisy real sensor data can be, why server-side validation matters, and how much a disposable end-to-end test environment helps.

Verified with 530 backend, 102 frontend, 65 simulator, 35 browser E2E and 8 live system tests. All IoT data shown is simulated - the firmware has not been validated on physical hardware yet.

Code and docs: https://github.com/Deepshikhakumari25/SMART-WASTE-MANAGEMENT-IOT

#IoT #SmartCity #WasteManagement #FastAPI #React #PostgreSQL #MQTT #ESP32 #EmbeddedSystems #FullStack #WebDevelopment #OpenSource #Python #TypeScript #StudentProject
