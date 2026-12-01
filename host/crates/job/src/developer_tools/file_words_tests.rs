use super::file_words;

#[test]
fn only_a_request_about_tables_or_exports_gets_the_data_helper() {
    // Live final26: «dato un file di testo, stampa le cinque parole più frequenti» got a 10 KB
    // leggi_dati.py nobody asked for: the bare word «file» counted as a table.
    assert!(!file_words("Crea un programma Python che, dato un file di testo, stampa le cinque parole più frequenti."));
    assert!(!file_words("Write a CLI that reads a text file and counts its lines."));
    // «Dati» as a participle and «log» as the logarithm are not data either.
    assert!(!file_words("Dati due numeri interi, stampa il loro massimo comune divisore."));
    assert!(!file_words("Dati n punti nel piano, trova la coppia più vicina."));
    assert!(!file_words("Scrivi una funzione che calcola il log in base 2 di un intero."));
    assert!(!file_words("Calcola il log naturale e il log(x) con la serie di Taylor."));
    for request in ["Leggi il CSV delle spese e somma per mese", "l'export della banca in xlsx", "analizza il log del server",
                    "una tabella con le misure di temperatura", "i dati delle presenze", "the dataset of sales"] {
        assert!(file_words(request), "{request}");
    }
}
