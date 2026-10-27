import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import logstats  # noqa: E402


class LogStatsTest(unittest.TestCase):
    def test_valid_line(self):
        line = '10.0.0.2 - mario [12/Mar/2026:10:15:40 +0100] "GET /logo.png HTTP/1.1" 304 -'
        self.assertEqual(logstats.parse_line(line), ('/logo.png', 304, 0))

    def test_malformed_lines(self):
        for line in ('questa riga non è un log',
                     '10.0.0.1 - - [12/Mar/2026:10:15:32 +0100] "GET /index.html" 200 5120',
                     '10.0.0.1 - - [12/Mar/2026:10:15:32 +0100] "GET / HTTP/1.1" 2000 5',
                     '10.0.0.1 - - [12/Mar/2026:10:15:32 +0100] "GET / HTTP/1.1" 200 12kb'):
            self.assertIsNone(logstats.parse_line(line), line)

    def test_ties_are_alphabetical(self):
        counts = Counter({'/z': 2, '/b': 1, '/a': 1, '/c': 1})
        self.assertEqual(logstats.top_paths(counts), [('/z', 2), ('/a', 1), ('/b', 1)])

    def test_empty(self):
        self.assertEqual(logstats.summarize([]), ['richieste: 0', 'byte: 0', 'scartate: 0'])


if __name__ == '__main__':
    unittest.main()
