# switchbot-monitor

ble poller + fastapi over sqlite for a switchbot meter plus on raspberry pi.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
export SWITCHBOT_METER_PLUS_BLE_DEVICE_ADDRESS=AA:BB:CC:DD:EE:FF
```

add units in `systemd/system`

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now switchbot-monitor switchbot-api
```