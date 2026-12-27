import sys
import asyncio
from datetime import datetime, UTC

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

import config as cfg
from db import db_init, db_insert_reading
from logger import log, LogLevel
from models import Reading


async def read_once(
    scanner: BleakScanner,
    address: str,
    service_uuid: str,
    timeout: float,
) -> tuple[BLEDevice, AdvertisementData] | None:
    target_addr = address.lower()
    target_uuid = service_uuid.lower()

    async def _wait_for_match() -> tuple[BLEDevice, AdvertisementData]:
        async for device, adv_data in scanner.advertisement_data():
            if (
                device.address.lower() == target_addr
                and target_uuid in adv_data.service_data
            ):
                return device, adv_data
        raise RuntimeError("Advertisement stream ended unexpectedly")

    try:
        return await asyncio.wait_for(_wait_for_match(), timeout=timeout)
    except asyncio.TimeoutError:
        return None


def collect_reading(device_address: str, service_data: bytes) -> Reading | None:
    if len(service_data) < 6:
        log(
            f"Failed to parse service payload : expected at least 6 bytes, got {len(service_data)}",
            LogLevel.WARNING,
        )
        return None

    device_battery_pct = service_data[2] & 0x7F
    if device_battery_pct < 0 or device_battery_pct > 100:
        log(
            f"Invalid device battery percentage : {device_battery_pct}%",
            log_level=LogLevel.WARNING,
        )
        return None

    temperature_fraction = service_data[3] & 0x0F
    if not 0 <= temperature_fraction <= 9:
        log(
            f"Invalid temperature fraction value : {temperature_fraction}",
            log_level=LogLevel.WARNING,
        )
        return None
    temperature_integer = service_data[4] & 0x7F
    temperature_positive = bool(service_data[4] & 0x80)
    temperature_celsius: float = temperature_integer + temperature_fraction / 10
    if not temperature_positive:
        temperature_celsius = -temperature_celsius

    relative_humidity_pct: int = service_data[5] & 0x7F
    if not 0 <= relative_humidity_pct <= 100:
        log(
            f"Invalid relative humidity percentage : {relative_humidity_pct}%",
            log_level=LogLevel.WARNING,
        )
        return None

    return Reading(
        recorded_at=datetime.now(UTC),
        device_address=device_address,
        temperature_celsius=temperature_celsius,
        relative_humidity_pct=relative_humidity_pct,
        device_battery_pct=device_battery_pct,
    )


async def poll_device_loop() -> None:
    _consecutive_fail_count = 0
    _consecutive_parse_fail_count = 0
    _consecutive_db_write_fail_count = 0
    _device_unreachable = False

    loop = asyncio.get_running_loop()
    next_poll_at = loop.time()
    last_successful_read_at = loop.time()

    while True:
        scanner_opened_at = loop.time()

        async with BleakScanner() as scanner:
            log("BLE scanner started.")

            while True:
                await asyncio.sleep(max(0.0, next_poll_at - loop.time()))
                next_poll_at = loop.time() + cfg.DATA_ACQUISITION_PERIOD_SECS

                if loop.time() - last_successful_read_at >= cfg.BLE_STALL_WATCHDOG_SECS:
                    log(
                        "BLE scanner stalled with no valid readings. Restarting.",
                        LogLevel.ERROR,
                    )
                    raise RuntimeError("BLE scanner stall watchdog triggered.")

                if (
                    _consecutive_fail_count
                    >= cfg.DATA_ACQUISITION_MAX_CONSEC_FAIL_COUNT
                ):
                    log(
                        "Recycling BLE scanner due to consecutive acquisition failures."
                    )
                    _consecutive_fail_count = 0
                    break

                if loop.time() - scanner_opened_at >= cfg.BLE_SCANNER_MAX_LIFETIME_SECS:
                    log("Recycling BLE scanner due to maximum lifetime reached.")
                    break

                result = await read_once(
                    scanner,
                    address=cfg.SWITCHBOT_METER_PLUS_BLE_DEVICE_ADDRESS,
                    service_uuid=cfg.SWITCHBOT_METER_PLUS_BLE_TARGET_SERVICE_UUID,
                    timeout=cfg.BLE_SCAN_TIMEOUT_SECS,
                )

                if result is None:
                    _consecutive_fail_count += 1

                    if (
                        _consecutive_fail_count
                        >= cfg.DATA_ACQUISITION_MAX_CONSEC_FAIL_COUNT
                        and not _device_unreachable
                    ):
                        _device_unreachable = True
                        log("Device appears to be unreachable.", LogLevel.ERROR)

                    log(
                        f"No data payload collected within timeout.",
                        log_level=LogLevel.WARNING,
                    )

                    continue

                if _consecutive_fail_count > 0 or _device_unreachable:
                    _consecutive_fail_count = 0
                    _device_unreachable = False
                    log("Device reachable again.")

                device, adv_data = result
                device_address: str = device.address
                service_data: bytes = adv_data.service_data[
                    cfg.SWITCHBOT_METER_PLUS_BLE_TARGET_SERVICE_UUID
                ]

                reading: Reading | None = collect_reading(device_address, service_data)
                if not reading:
                    _consecutive_parse_fail_count += 1

                    if (
                        _consecutive_parse_fail_count
                        >= cfg.DATA_ACQUISITION_MAX_CONSEC_PARSE_FAIL_COUNT
                    ):
                        log(
                            "Max consecutive payload parse fail count reached. Aborting.",
                            LogLevel.ERROR,
                        )
                        raise RuntimeError(
                            "Max consecutive payload parse fails reached."
                        )

                    log(
                        "Failed to parse reading from collected payload.",
                        log_level=LogLevel.WARNING,
                    )

                    continue

                if _consecutive_parse_fail_count > 0:
                    _consecutive_parse_fail_count = 0
                    log("Payload parsing recovered.")

                try:
                    db_insert_reading(
                        reading.recorded_at,
                        reading.device_address,
                        reading.device_battery_pct,
                        reading.temperature_celsius,
                        reading.relative_humidity_pct,
                    )
                except Exception as e:
                    _consecutive_db_write_fail_count += 1

                    if (
                        _consecutive_db_write_fail_count
                        >= cfg.DB_MAX_CONSEC_WRITE_FAIL_COUNT
                    ):
                        log(
                            "Max consecutive DB write fail count reached. Aborting.",
                            LogLevel.ERROR,
                        )
                        raise

                    log(
                        f"Failed to insert reading to DB: {type(e).__name__}",
                        log_level=LogLevel.WARNING,
                    )
                else:
                    if _consecutive_db_write_fail_count > 0:
                        log("DB writes recovered.")
                    _consecutive_db_write_fail_count = 0
                    last_successful_read_at = loop.time()


if __name__ == "__main__":
    try:
        db_init()
    except Exception as e:
        print(f"Failed to init database : {e}")
        sys.exit(1)

    log(f"Monitor initialized. Application version: {cfg.APP_VERSION}.")
    asyncio.run(poll_device_loop())
