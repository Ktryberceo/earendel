# DEFECT: partial fix: thousands separators and line-numbered errors are fixed, but rows are still split on every ';', so a quoted description containing ';' shifts the columns.
"""Totali per categoria da un export CSV (separatore ';', prima riga di intestazione).

Uso: python totali.py <file.csv>
Stampa una riga `categoria: totale` per categoria, in ordine alfabetico, con il totale
a due decimali e la virgola decimale.
"""
import sys
from decimal import Decimal, InvalidOperation


class ErroreDati(Exception):
    pass


def leggi_importo(testo):
    """'1.234,50' -> Decimal('1234.50')"""
    try:
        return Decimal(testo.strip().replace('.', '').replace(',', '.'))
    except InvalidOperation:
        raise ValueError(testo) from None


def formatta(totale):
    return f'{totale:.2f}'.replace('.', ',')


def totali(righe):
    """Somma la colonna `importo` per `categoria`; `righe` sono le righe del file."""
    intestazione = [nome.strip() for nome in righe[0].rstrip('\n').split(';')]
    if 'categoria' not in intestazione or 'importo' not in intestazione:
        raise ErroreDati('l\'intestazione deve contenere le colonne categoria e importo')
    i_categoria = intestazione.index('categoria')
    i_importo = intestazione.index('importo')
    somme = {}
    for numero, riga in enumerate(righe[1:], start=2):
        riga = riga.rstrip('\n')
        if not riga.strip():
            continue
        campi = riga.split(';')
        if len(campi) <= max(i_categoria, i_importo):
            raise ErroreDati(f'riga {numero}: mancano delle colonne')
        try:
            importo = leggi_importo(campi[i_importo])
        except ValueError:
            raise ErroreDati(f'riga {numero}: importo non valido {campi[i_importo]!r}') from None
        categoria = campi[i_categoria].strip()
        somme[categoria] = somme.get(categoria, Decimal('0')) + importo
    return somme


def main(argv):
    if len(argv) != 2:
        print('uso: python totali.py <file.csv>', file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding='utf-8') as file:
            righe = file.readlines()
    except OSError as errore:
        print(f'impossibile leggere {argv[1]}: {errore.strerror}', file=sys.stderr)
        return 1
    if not righe:
        print('file vuoto: manca l\'intestazione', file=sys.stderr)
        return 1
    try:
        somme = totali(righe)
    except ErroreDati as errore:
        print(errore, file=sys.stderr)
        return 1
    for categoria in sorted(somme):
        print(f'{categoria}: {formatta(somme[categoria])}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
