# 0001 Modular monolith
Single FastAPI process + Postgres. No Kafka/Redis/K8s without measured need (spec §4). SQLite supported for local dev/tests via DATABASE_URL; production uses Postgres (compose). Python 3.10 in this dev environment; code targets >=3.10, production image pins 3.12.
