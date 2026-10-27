import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from converti import ConversionError, process_line  # noqa: E402


class ConvertiTest(unittest.TestCase):
    def test_length(self):
        self.assertEqual(process_line('12.5 km in mi'), '7.7671 mi')

    def test_mass(self):
        self.assertEqual(process_line('3.5 lb in g'), '1587.5733 g')

    def test_temperatures(self):
        self.assertEqual(process_line('100 C in F'), '212.0000 F')
        self.assertEqual(process_line('0 C in K'), '273.1500 K')
        self.assertEqual(process_line('-40 °F in °C'), '-40.0000 °C')
        self.assertEqual(process_line('300 K in F'), '80.3300 F')

    def test_decimal_comma(self):
        self.assertEqual(process_line('12,5 km in mi'), process_line('12.5 km in mi'))

    def test_errors(self):
        for line in ('2 kg in m', '1 parsec in m', 'abc km in m', '1 km m', '1 C in kg'):
            with self.assertRaises(ConversionError):
                process_line(line)


if __name__ == '__main__':
    unittest.main()
