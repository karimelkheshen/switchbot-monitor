import asyncio
from enum import StrEnum
from datetime import datetime, UTC
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Query, BackgroundTasks
from fastapi.responses import FileResponse

import config as cfg
from logger import log
from models import Reading, Log, LogLevel, Stats
from export import generate_readings_export_file, export_cleanup_loop
from db import (
    db_init,
    db_get_latest_reading,
    db_get_readings,
    db_get_logs,
    db_get_stats,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db_init()
    log(f"API started. Application version: {cfg.APP_VERSION}.")

    cleanup_task = asyncio.create_task(export_cleanup_loop())

    try:
        yield
    finally:
        cleanup_task.cancel()

        with suppress(asyncio.CancelledError):
            await cleanup_task

        log("API shutting down.")


app = FastAPI(lifespan=lifespan)


class AppStatus(StrEnum):
    OK = "ok"
    STALE = "stale"
    NO_DATA = "no_data"


def _validate_datetimes(start_date: datetime | None, end_date: datetime | None) -> None:
    if (start_date is not None and start_date.utcoffset() is None) or (
        end_date is not None and end_date.utcoffset() is None
    ):
        raise HTTPException(422, "Dates must include a timezone.")
    if start_date is not None and end_date is not None:
        if start_date >= end_date:
            raise HTTPException(422, "Start date must be precede end date.")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/status")
def status():
    reading = db_get_latest_reading()

    if not reading:
        return {"app_version": cfg.APP_VERSION, "status": AppStatus.NO_DATA}

    seconds_since_last_reading = (
        datetime.now(UTC) - reading.recorded_at
    ).total_seconds()

    return {
        "app_version": cfg.APP_VERSION,
        "status": (
            AppStatus.OK
            if seconds_since_last_reading < cfg.APP_STALENESS_THRESHOLD_SECS
            else AppStatus.STALE
        ),
        "device_address": reading.device_address,
        "last_reading_at": reading.recorded_at,
        "seconds_since_last_reading": seconds_since_last_reading,
        "acquisition_period_secs": cfg.DATA_ACQUISITION_PERIOD_SECS,
        "device_battery_pct": reading.device_battery_pct,
    }


@app.get("/readings/latest")
def latest_reading() -> Reading:
    reading = db_get_latest_reading()
    if not reading:
        raise HTTPException(404, "No readings available.")
    return reading


@app.get("/readings")
def readings(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int = Query(
        default=cfg.GET_READINGS_PER_PAGE_DEFAULT,
        ge=1,
        le=cfg.GET_READINGS_PER_PAGE_MAX,
    ),
    offset: int = Query(default=0, ge=0),
) -> list[Reading]:
    _validate_datetimes(start_date, end_date)
    return db_get_readings(start_date, end_date, limit, offset)


@app.get("/logs")
def get_logs(
    log_level_filter: LogLevel | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    limit: int = Query(
        default=cfg.GET_LOGS_PER_PAGE_DEFAULT,
        ge=1,
        le=cfg.GET_LOGS_PER_PAGE_MAX,
    ),
    offset: int = Query(default=0, ge=0),
) -> list[Log]:
    _validate_datetimes(start_date, end_date)
    return db_get_logs(log_level_filter, start_date, end_date, limit, offset)


@app.get("/stats")
def get_stats(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> Stats:
    _validate_datetimes(start_date, end_date)
    return db_get_stats(start_date, end_date)


@app.get("/config")
def get_config() -> dict[str, str | int | float]:
    return {
        "device_address": cfg.SWITCHBOT_METER_PLUS_BLE_DEVICE_ADDRESS,
        "service_uuid": cfg.SWITCHBOT_METER_PLUS_BLE_TARGET_SERVICE_UUID,
        "ble_scan_timeout_secs": cfg.BLE_SCAN_TIMEOUT_SECS,
        "ble_scanner_max_lifetime_secs": cfg.BLE_SCANNER_MAX_LIFETIME_SECS,
        "ble_stall_watchdog_secs": cfg.BLE_STALL_WATCHDOG_SECS,
        "data_acquisition_period_secs": cfg.DATA_ACQUISITION_PERIOD_SECS,
        "app_staleness_threshold_secs": cfg.APP_STALENESS_THRESHOLD_SECS,
        "readings_per_page_default": cfg.GET_READINGS_PER_PAGE_DEFAULT,
        "readings_per_page_max": cfg.GET_READINGS_PER_PAGE_MAX,
        "logs_per_page_default": cfg.GET_LOGS_PER_PAGE_DEFAULT,
        "logs_per_page_max": cfg.GET_LOGS_PER_PAGE_MAX,
    }


@app.get("/export")
def export_readings_csv(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> FileResponse:
    _validate_datetimes(start_date, end_date)
    export_file = generate_readings_export_file(start_date, end_date)
    if not export_file:
        raise HTTPException(404, "No readings to export.")
    log(f"Readings export generated: {export_file.name}.")
    tasks = BackgroundTasks()
    tasks.add_task(export_file.unlink, missing_ok=True)
    return FileResponse(
        path=export_file,
        filename=export_file.name,
        media_type="text/csv",
        background=tasks,
    )
