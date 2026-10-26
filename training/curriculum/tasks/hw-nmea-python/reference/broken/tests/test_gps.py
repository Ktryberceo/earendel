import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gps  # noqa: E402

GGA = '$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47'


class Checksum(unittest.TestCase):
    def test_good_sentence(self):
        self.assertIsNotNone(gps.parse(GGA))

    def test_lowercase_hex_accepted(self):
        self.assertIsNotNone(gps.parse('$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6a'))

    def test_wrong_or_missing_checksum(self):
        self.assertIsNone(gps.parse(GGA[:-1] + '8'))
        self.assertIsNone(gps.parse(GGA[:-3]))
        self.assertIsNone(gps.parse(GGA[:-1]))


class Coordinates(unittest.TestCase):
    def test_north_east(self):
        self.assertAlmostEqual(gps.coordinate('4807.038', 'N', 2), 48.1173)
        self.assertAlmostEqual(gps.coordinate('01131.000', 'E', 3), 11.516666666)

    def test_south_west_are_negative(self):
        self.assertAlmostEqual(gps.coordinate('3352.1200', 'S', 2), -33.868667, places=6)
        self.assertAlmostEqual(gps.coordinate('15112.6000', 'W', 3), -151.21, places=6)


class Decode(unittest.TestCase):
    def test_gga_line(self):
        self.assertEqual(gps.decode(gps.parse(GGA)), 'GGA 12:35:19 48.117300 11.516667 sat 8 alt 545.4')

    def test_void_fixes_are_ignored(self):
        self.assertIsNone(gps.decode('GPGGA,123519,4807.038,N,01131.000,E,0,00,,,M,,M,,'))
        self.assertIsNone(gps.decode('GPRMC,123520,V,4807.040,N,01131.010,E,000.0,000.0,230394,003.1,W'))

    def test_other_talker_ignored(self):
        self.assertIsNone(gps.decode('GNGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,'))


if __name__ == '__main__':
    unittest.main()
