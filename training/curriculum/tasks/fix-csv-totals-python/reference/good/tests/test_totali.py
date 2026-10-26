import io
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import totali  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / 'totali.py'


def esegui(contenuto):
    with tempfile.TemporaryDirectory() as cartella:
        percorso = os.path.join(cartella, 'movimenti.csv')
        with open(percorso, 'w', encoding='utf-8', newline='') as file:
            file.write(contenuto)
        return subprocess.run([sys.executable, str(SCRIPT), percorso], capture_output=True, text=True)


class Totali(unittest.TestCase):
    def test_somma_per_categoria(self):
        righe = io.StringIO('data;descrizione;categoria;importo\n'
                            '2026-01-03;Spesa;alimentari;12,30\n'
                            '2026-01-04;Benzina;auto;50,00\n'
                            '2026-01-05;Pane;alimentari;2,20\n')
        somme = totali.totali(righe)
        self.assertEqual(somme['alimentari'], Decimal('14.50'))
        self.assertEqual(somme['auto'], Decimal('50.00'))

    def test_importi_italiani(self):
        self.assertEqual(totali.leggi_importo('1.234,50'), Decimal('1234.50'))
        self.assertEqual(totali.leggi_importo('-1.234.567,8'), Decimal('-1234567.8'))
        self.assertEqual(totali.leggi_importo('-12,30'), Decimal('-12.30'))
        self.assertEqual(totali.leggi_importo('85'), Decimal('85'))
        for sbagliato in ('abc', '1,2,3', '12.30', '1.23,00', ''):
            with self.assertRaises(ValueError, msg=sbagliato):
                totali.leggi_importo(sbagliato)

    def test_formato_con_virgola(self):
        self.assertEqual(totali.formatta(Decimal('14.5')), '14,50')
        self.assertEqual(totali.formatta(Decimal('1234.5')), '1234,50')
        self.assertEqual(totali.formatta(Decimal('-40')), '-40,00')

    def test_colonne_in_ordine_diverso(self):
        righe = io.StringIO('importo;categoria\n3,00;casa\n1,50;casa\n')
        self.assertEqual(totali.totali(righe)['casa'], Decimal('4.50'))

    def test_esempio_con_virgolette_e_migliaia(self):
        uscita = esegui('data;descrizione;categoria;importo\n'
                        '2026-03-01;"Cena; ristorante Da Mario";svago;85,00\n'
                        '2026-03-02;Affitto marzo;casa;1.234,50\n'
                        '2026-03-05;"Rimborso ""biglietto""";svago;-12,30\n')
        self.assertEqual(uscita.returncode, 0, uscita.stderr)
        self.assertEqual(uscita.stdout, 'casa: 1234,50\nsvago: 72,70\n')

    def test_importo_non_valido_indica_la_riga(self):
        uscita = esegui('categoria;importo\ncasa;1,00\n\ncasa;abc\n')
        self.assertEqual(uscita.returncode, 1)
        self.assertIn('riga 4', uscita.stderr)
        self.assertEqual(uscita.stdout, '')

    def test_solo_intestazione(self):
        uscita = esegui('data;descrizione;categoria;importo\n')
        self.assertEqual((uscita.returncode, uscita.stdout), (0, ''))


if __name__ == '__main__':
    unittest.main()
