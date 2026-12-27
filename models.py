from enum import StrEnum
from datetime import datetime
from dataclasses import dataclass


@dataclass
class Reading:
    recorded_at: datetime
    device_address: str
    device_battery_pct: int
    temperature_celsius: float
    relative_humidity_pct: int


class LogLevel(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass
class Log:
    created_at: datetime
    log_level: LogLevel
    message: str


@dataclass
class Stats:
    reading_count: int
    reading_timestamp_oldest: datetime | None
    reading_timestamp_latest: datetime | None
    temp_max: float | None
    temp_avg: float | None
    temp_min: float | None
    humidity_max: int | None
    humidity_avg: float | None
    humidity_min: int | None
