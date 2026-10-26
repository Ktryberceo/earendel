"""Totali per categoria da un export CSV (separatore ';', prima riga di intestazione).

Uso: python totali.py <file.csv>
Stampa una riga `categoria: totale` per categoria, in ordine alfabetico, con il totale
a due decimali e la virgola decimale. Gli importi sono in formato italiano: `1.234,50`,
`-12,30`, `85`. I campi seguono le regole CSV (virgolette, `;` e `""` dentro i campi).
"""
import csv
import re
import sys
from decimal import Decimal

IMPORTO = re.compile(r'-?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?')


class ErroreDati(Exception):
    pass


def leggi_importo(testo):
    """'1.234,50' -> Decimal('1234.50'); solleva ValueError se non è un importo italiano."""
    testo = testo.strip()
    if not IMPORTO.fullmatch(testo):
        raise ValueError(testo)
    return Decimal(testo.replace('.', '').replace(',', '.'))


def formatta(totale):
    return f'{totale:.2f}'.replace('.', ',')


def totali(righe):
    """Somma la colonna `importo` per `categoria`; `righe` è un iterabile di righe del file."""
    lettore = csv.reader(righe, delimiter=';', quotechar='"')
    intestazione = next(lettore, None)
    if intestazione is None:
        raise ErroreDati('file vuoto: manca l\'intestazione')
    nomi = [nome.strip() for nome in intestazione]
    if 'categoria' not in nomi or 'importo' not in nomi:
        raise ErroreDati('l\'intestazione deve contenere le colonne categoria e importo')
    i_categoria, i_importo = nomi.index('categoria'), nomi.index('importo')
    somme = {}
    for campi in lettore:
        if not campi or all(not campo.strip() for campo in campi):
            continue
        riga = lettore.line_num
        if len(campi) <= max(i_categoria, i_importo):
            raise ErroreDati(f'riga {riga}: mancano delle colonne')
        try:
            importo = leggi_importo(campi[i_importo])
        except ValueError:
            raise ErroreDati(f'riga {riga}: importo non valido {campi[i_importo]!r}') from None
        categoria = campi[i_categoria].strip()
        somme[categoria] = somme.get(categoria, Decimal('0')) + importo
    return somme


def main(argv):
    if len(argv) != 2:
        print('uso: python totali.py <file.csv>', file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding='utf-8-sig', newline='') as file:
            somme = totali(file)
    except OSError as errore:
        print(f'impossibile leggere {argv[1]}: {errore.strerror}', file=sys.stderr)
        return 1
    except (ErroreDati, csv.Error) as errore:
        print(errore, file=sys.stderr)
        return 1
    for categoria in sorted(somme):
        print(f'{categoria}: {formatta(somme[categoria])}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
