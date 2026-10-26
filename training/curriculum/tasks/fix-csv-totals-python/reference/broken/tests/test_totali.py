import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import totali  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / 'totali.py'


class Totali(unittest.TestCase):
    def test_somma_per_categoria(self):
        righe = ['data;descrizione;categoria;importo\n',
                 '2026-01-03;Spesa;alimentari;12,30\n',
                 '2026-01-04;Benzina;auto;50,00\n',
                 '2026-01-05;Pane;alimentari;2,20\n']
        somme = totali.totali(righe)
        self.assertAlmostEqual(somme['alimentari'], 14.5)
        self.assertAlmostEqual(somme['auto'], 50.0)

    def test_formato_con_virgola(self):
        self.assertEqual(totali.formatta(14.5), '14,50')
        self.assertEqual(totali.formatta(1234.5), '1234,50')

    def test_colonne_in_ordine_diverso(self):
        righe = ['importo;categoria\n', '3,00;casa\n', '1,50;casa\n']
        self.assertAlmostEqual(totali.totali(righe)['casa'], 4.5)

    def test_riga_di_comando(self):
        with tempfile.TemporaryDirectory() as cartella:
            percorso = os.path.join(cartella, 'movimenti.csv')
            with open(percorso, 'w', encoding='utf-8') as file:
                file.write('data;descrizione;categoria;importo\n'
                           '2026-01-03;Spesa;alimentari;12,30\n'
                           '2026-01-04;Benzina;auto;50,00\n')
            uscita = subprocess.run([sys.executable, str(SCRIPT), percorso], capture_output=True, text=True)
        self.assertEqual(uscita.returncode, 0)
        self.assertEqual(uscita.stdout, 'alimentari: 12,30\nauto: 50,00\n')


if __name__ == '__main__':
    unittest.main()
