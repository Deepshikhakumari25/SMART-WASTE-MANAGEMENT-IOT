I recently completed a Smart Waste Management & Bin Level Detection System - an end-to-end IoT platform that goes from an ultrasonic sensor to a React operations dashboard.

The problem: public bins overflow because nobody knows they are full until someone complains, while collection trucks still follow fixed routes. The data that could fix this is noisy, and an invalid sensor echo must never be mistaken for "bin full".

What I built:
- ESP32 + HC-SR04 node logic (reference firmware) with median-filtered sampling and MQTT telemetry.
- A Wokwi virtual-hardware simulation of the ESP32 and HC-SR04 circuit, used to verify the firmware in the browser without physical hardware.
- A Python simulator with five bins, six scenarios and a 72-hour history generator that publishes the same wire format.
- A FastAPI + PostgreSQL backend: validation, deduplication, median filtering, offline detection, threshold/sensor/offline alerts, fill analytics, time-to-full estimates and collection planning with vehicle/crew assignment.
- A React + TypeScript dashboard with live monitoring, alerts, a Leaflet smart-city map, collection planning and role-based access (ADMIN / OPERATOR / VIEWER).

Main technologies: Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Mosquitto MQTT, ESP32, HC-SR04, Wokwi, React 19, TypeScript, Vite, Recharts, Leaflet, Docker Compose, pytest, Vitest and Playwright.

Testing: 530 backend tests, 102 frontend tests, 134 simulator tests, 35 Playwright browser tests across three viewports, 8 live system tests, plus the Wokwi virtual-hardware runs covering all four fill bands and the invalid-reading paths. All IoT data is simulated; the firmware has not been validated on physical hardware.

What I learned: designing for unreliable sensor data, keeping alert state consistent, writing reversible migrations, and how much a disposable end-to-end test environment helps.

Future improvements: validate on real ESP32 hardware, add TLS to MQTT, road-network routing with multi-vehicle constraints, and push updates instead of polling.

Code, documentation and screenshots:
https://github.com/Deepshikhakumari25/SMART-WASTE-MANAGEMENT-IOT

Thank you to Umesh Sir for the guidance throughout this project.
