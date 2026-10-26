"""Totali per categoria da un export CSV (separatore ';', prima riga di intestazione).

Uso: python totali.py <file.csv>
Stampa una riga `categoria: totale` per categoria, in ordine alfabetico, con il totale
a due decimali e la virgola decimale.
"""
import sys


def leggi_importo(testo):
    """'12,30' -> 12.3"""
    return float(testo.strip().replace(',', '.'))


def formatta(totale):
    return f'{totale:.2f}'.replace('.', ',')


def totali(righe):
    """Somma la colonna `importo` per `categoria`; `righe` sono le righe del file."""
    intestazione = [nome.strip() for nome in righe[0].rstrip('\n').split(';')]
    i_categoria = intestazione.index('categoria')
    i_importo = intestazione.index('importo')
    somme = {}
    for riga in righe[1:]:
        riga = riga.rstrip('\n')
        if not riga.strip():
            continue
        campi = riga.split(';')
        categoria = campi[i_categoria].strip()
        somme[categoria] = somme.get(categoria, 0.0) + leggi_importo(campi[i_importo])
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
    except ValueError:
        print('l\'intestazione deve contenere le colonne categoria e importo', file=sys.stderr)
        return 1
    for categoria in sorted(somme):
        print(f'{categoria}: {formatta(somme[categoria])}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
