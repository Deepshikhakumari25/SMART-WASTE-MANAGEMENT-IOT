I recently finished a project I had wanted to build for a while: a Smart Waste Management & Bin Level Detection System - an end-to-end IoT platform that goes from an ultrasonic sensor all the way to a React dashboard.

The problem: public bins overflow because nobody knows they are full until someone complains, while collection trucks still follow fixed routes. The data that could fix this is noisy, and an invalid sensor echo should never be mistaken for "bin full".

What I built:
- ESP32 + HC-SR04 reference firmware that measures bin level, median-filters samples and publishes MQTT telemetry.
- A Python simulator with five bins, six scenarios and a 72-hour history generator that publishes the same payloads as a physical node, so the whole system can be developed and tested without hardware.
- A FastAPI + PostgreSQL backend that validates and de-duplicates messages, filters noise, detects offline bins, manages threshold/sensor/offline alerts, computes trends and time-to-full estimates, and plans collection routes.
- A React + TypeScript dashboard with live monitoring, alerts, analytics, a Leaflet smart-city map, collection planning and role-based access (ADMIN / OPERATOR / VIEWER).

Main technologies: Python, FastAPI, SQLAlchemy + Alembic, PostgreSQL, Mosquitto MQTT, React 19, TypeScript, Vite, Recharts, Leaflet, Docker Compose, pytest, Vitest and Playwright.

Testing was the part I learned the most from. The suite now has 530 backend tests, 102 frontend tests, 65 simulator tests, 35 Playwright browser tests across three viewports and 8 live system tests that exercise MQTT through the real backend. Writing browser tests also surfaced a real CSS bug - a mobile menu button leaking onto desktop layouts - which was satisfying to fix properly.

What I learned: designing for unreliable sensor data, keeping alert state consistent, writing reversible database migrations, and how much value a disposable end-to-end test environment adds.

Future improvements: validate the firmware on real hardware, add TLS to MQTT, use road-network distances with multi-vehicle route constraints, and replace polling with real-time push updates.

The code, docs and screenshots are public:
https://github.com/Deepshikhakumari25/SMART-WASTE-MANAGEMENT-IOT

Thank you to Umesh sir for the guidance during this project.
