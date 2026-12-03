import unittest

from firmware.scripts.publish_sensor_serial import make_payload, parse_sensor_line


class SerialMqttPayloadTest(unittest.TestCase):
    def test_parses_both_real_sensor_log_formats(self):
        self.assertEqual(parse_sensor_line('@1796170000000\tSDS011 PM2.5=28.4 PM10=70.2 ug/m3'),
                         (1796170000000, 'sds', (28.4, 70.2)))
        self.assertEqual(parse_sensor_line('@1796170001000\tSCD40 CO2=1000 ppm T=27.50 C RH=80.25 %'),
                         (1796170001000, 'scd', (1000.0, 27.5, 80.25)))
        self.assertIsNone(parse_sensor_line('SGP40 not responding at 0x59 or invalid CRC'))

    def test_missing_sgp40_stays_null_and_payload_matches_backend_model(self):
        from backend.app.schemas.telemetry import TelemetryPayload

        payload = make_payload(
            boot_id='Btest', seq=0, uptime_ms=5000,
            pm=(28.4, 70.2), scd=(1000.0, 27.5, 80.25),
            timestamp='2026-12-02T03:00:00.000Z',
        )
        self.assertIsNone(payload['voc_raw'])
        self.assertIsNone(payload['nox_raw'])
        self.assertEqual(payload['sensor_flags']['sgp41'], 'error')
        TelemetryPayload.model_validate(payload)


if __name__ == '__main__':
    unittest.main()
