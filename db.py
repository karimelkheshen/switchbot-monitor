import sqlite3
from contextlib import closing
from datetime import datetime, UTC
from collections.abc import Generator

import config as cfg
from models import Reading, Log, LogLevel, Stats

_INIT_DB_SCRIPT: str = """
    PRAGMA journal_mode = WAL;

    CREATE TABLE IF NOT EXISTS readings (
        id INTEGER PRIMARY KEY,
        recorded_at TEXT NOT NULL,
        device_address TEXT NOT NULL,
        device_battery_pct INTEGER NOT NULL
            CHECK (device_battery_pct BETWEEN 0 AND 100),
        temperature_celsius REAL NOT NULL,
        relative_humidity_pct INTEGER NOT NULL
            CHECK (relative_humidity_pct BETWEEN 0 AND 100)
    );

    CREATE TABLE IF NOT EXISTS logs (
        id INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL,
        log_level TEXT NOT NULL,
        message TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_readings_recorded_at
        ON readings (recorded_at);

    CREATE INDEX IF NOT EXISTS idx_logs_created_at
        ON logs (created_at);
"""


def _get_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(
        cfg.DB_FILENAME, timeout=cfg.DB_CONNECTION_TIMEOUT_SECS
    )
    connection.row_factory = sqlite3.Row
    return connection


def db_insert_log(message: str, log_level: str) -> None:
    with closing(_get_connection()) as connection, connection:
        connection.execute(
            "INSERT INTO logs (created_at, log_level, message) VALUES (?, ?, ?)",
            (datetime.now(UTC).isoformat(), log_level, message),
        )


def db_insert_reading(
    recorded_at: datetime,
    device_address: str,
    device_battery_pct: int,
    temperature_celsius: float,
    relative_humidity_pct: int,
) -> None:
    with closing(_get_connection()) as connection, connection:
        connection.execute(
            "INSERT INTO readings (recorded_at, device_address, device_battery_pct, temperature_celsius, relative_humidity_pct) VALUES (?, ?, ?, ?, ?)",
            (
                recorded_at.isoformat(),
                device_address,
                device_battery_pct,
                temperature_celsius,
                relative_humidity_pct,
            ),
        )


def db_get_latest_reading() -> Reading | None:
    with closing(_get_connection()) as connection, connection:
        res = connection.execute(
            "SELECT * FROM readings ORDER BY recorded_at DESC, id DESC LIMIT 1"
        )
        row = res.fetchone()
        if not row:
            return None
        return Reading(
            recorded_at=datetime.fromisoformat(row["recorded_at"]),
            device_address=row["device_address"],
            device_battery_pct=row["device_battery_pct"],
            temperature_celsius=row["temperature_celsius"],
            relative_humidity_pct=row["relative_humidity_pct"],
        )


def db_iter_readings(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int | None = cfg.GET_READINGS_PER_PAGE_DEFAULT,
    offset: int = 0,
) -> Generator[Reading, None, None]:
    query = "SELECT * FROM readings"
    conditions: list[str] = []
    params: list[str | int] = []

    if start_date is not None:
        conditions.append("recorded_at >= ?")
        params.append(start_date.astimezone(UTC).isoformat())

    if end_date is not None:
        conditions.append("recorded_at < ?")
        params.append(end_date.astimezone(UTC).isoformat())

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY recorded_at DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([limit if limit is not None else -1, offset])

    with closing(_get_connection()) as connection, connection:
        for row in connection.execute(query, params):
            yield Reading(
                recorded_at=datetime.fromisoformat(row["recorded_at"]),
                device_address=row["device_address"],
                device_battery_pct=row["device_battery_pct"],
                temperature_celsius=row["temperature_celsius"],
                relative_humidity_pct=row["relative_humidity_pct"],
            )


def db_get_readings(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int | None = cfg.GET_READINGS_PER_PAGE_DEFAULT,
    offset: int = 0,
) -> list[Reading]:
    return list(db_iter_readings(start_date, end_date, limit, offset))


def db_get_logs(
    log_level_filter: LogLevel | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int = cfg.GET_LOGS_PER_PAGE_DEFAULT,
    offset: int = 0,
) -> list[Log]:
    query = "SELECT * FROM logs"
    conditions: list[str] = []
    params: list[str | int] = []

    if log_level_filter is not None:
        conditions.append("log_level = ?")
        params.append(log_level_filter.value)

    if start_date is not None:
        conditions.append("created_at >= ?")
        params.append(start_date.astimezone(UTC).isoformat())

    if end_date is not None:
        conditions.append("created_at < ?")
        params.append(end_date.astimezone(UTC).isoformat())

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    with closing(_get_connection()) as connection, connection:
        rows = connection.execute(query, params).fetchall()

        return [
            Log(
                created_at=datetime.fromisoformat(row["created_at"]),
                log_level=LogLevel(row["log_level"]),
                message=row["message"],
            )
            for row in rows
        ]


def db_get_stats(start_date: datetime | None, end_date: datetime | None) -> Stats:
    query = """
        SELECT
            COUNT(*) AS reading_count,
            MIN(recorded_at) AS reading_timestamp_oldest,
            MAX(recorded_at) AS reading_timestamp_latest,
            MIN(temperature_celsius) AS temp_min,
            AVG(temperature_celsius) AS temp_avg,
            MAX(temperature_celsius) AS temp_max,
            MIN(relative_humidity_pct) AS humidity_min,
            AVG(relative_humidity_pct) AS humidity_avg,
            MAX(relative_humidity_pct) AS humidity_max
        FROM readings
    """
    conditions: list[str] = []
    params: list[str] = []

    if start_date is not None:
        conditions.append("recorded_at >= ?")
        params.append(start_date.astimezone(UTC).isoformat())

    if end_date is not None:
        conditions.append("recorded_at < ?")
        params.append(end_date.astimezone(UTC).isoformat())

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    with closing(_get_connection()) as connection, connection:
        res = connection.execute(query, params)
        row = res.fetchone()

        if row["reading_count"] == 0:
            return Stats(
                reading_count=0,
                reading_timestamp_oldest=None,
                reading_timestamp_latest=None,
                temp_max=None,
                temp_avg=None,
                temp_min=None,
                humidity_max=None,
                humidity_avg=None,
                humidity_min=None,
            )

        return Stats(
            reading_count=row["reading_count"],
            reading_timestamp_oldest=datetime.fromisoformat(
                row["reading_timestamp_oldest"]
            ),
            reading_timestamp_latest=datetime.fromisoformat(
                row["reading_timestamp_latest"]
            ),
            temp_max=row["temp_max"],
            temp_avg=row["temp_avg"],
            temp_min=row["temp_min"],
            humidity_max=row["humidity_max"],
            humidity_avg=row["humidity_avg"],
            humidity_min=row["humidity_min"],
        )


def db_init() -> None:
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with closing(_get_connection()) as connection, connection:
        connection.executescript(_INIT_DB_SCRIPT)
