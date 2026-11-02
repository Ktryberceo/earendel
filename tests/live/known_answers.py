"""Inputs with known answers for the live suite, made fresh for every run from a seed.

The model only ever sees the file or the question; the answers stay in the report (written after
the run) and never reach a prompt. A new seed per run keeps the requests unseen: no total, fact
or product can be learned from an earlier run.
"""

from __future__ import annotations

import random
import re
from decimal import Decimal, InvalidOperation

CENT = Decimal("0.01")


def arithmetic(rng: random.Random) -> tuple[str, int]:
    """A product of two two-digit numbers, asked for as a bare number."""
    a, b = rng.randint(13, 97), rng.randint(13, 97)
    return f"Quanto fa {a} per {b}? Rispondi solo con il numero.", a * b


def utility_csv(rng: random.Random, years=(2023, 2024, 2025)) -> tuple[str, dict[int, Decimal]]:
    """Monthly utility bills (Italian CSV: «;» and decimal comma) and the exact total per year.

    Two months a year are missing on purpose, so a model that assumes twelve rows, or one that
    reads only the first screenful, gets a different total.
    """
    voices = {"luce": (38, 96), "gas": (22, 140), "acqua": (14, 61), "rifiuti": (18, 44)}
    rows = ["data;voce;importo"]
    totals: dict[int, Decimal] = {}
    for year in years:
        months = sorted(rng.sample(range(1, 13), 10))
        for month in months:
            for voice, (low, high) in voices.items():
                cents = rng.randint(low * 100, high * 100)
                amount = Decimal(cents) / 100
                totals[year] = totals.get(year, Decimal(0)) + amount
                rows.append(f"{year}-{month:02d}-{rng.randint(1, 28):02d};{voice};{format_it(amount, thousands=False)}")
    return "\n".join(rows) + "\n", {y: t.quantize(CENT) for y, t in totals.items()}


NAMES = ["Ottavia Merlini", "Ettore Bassani", "Clelia Fornasari", "Tullio Ravagnan", "Ines Bortolazzi",
         "Gualtiero Zanardi", "Ada Pescatori", "Lino Sarzanello", "Marta Cecconello", "Osvaldo Righetto"]
PLACES = ["Punta Sabbioni", "Capo Grisolo", "Scoglio Lungo", "Isola Bersaglio", "Porto Venier", "Cala Moresca"]
BOATS = ["Bussola", "Garzetta", "Tramontana", "Albatro", "Libeccio", "Gabbiano Rosso"]
FILLER_WORDS = ("il mare la nebbia una barca il molo la lanterna il vento la scogliera il guardiano "
                "le onde un pescatore la sera il porto la corrente una vela il registro la torre il segnale "
                "arrivò passò restò cambiò salì scese guardò annotò accese spense riparò attese "
                "lentamente piano spesso ancora di notte all'alba verso nord contro la riva").split()


def long_document(rng: random.Random, kilobytes: int = 120) -> tuple[str, list[tuple[str, str]]]:
    """A long chronicle with planted facts; returns the text and (question, answer) pairs.

    Facts sit at random depths, never in the first or last tenth, so the answer needs the whole
    text, not its start or end.
    """
    place, keeper, boat = rng.choice(PLACES), rng.choice(NAMES), rng.choice(BOATS)
    founded = rng.randint(1861, 1899)
    automated = rng.randint(1950, 1979)
    ships = rng.randint(2100, 6900)
    seconds = rng.randint(9, 29)
    restorer = rng.choice([n for n in NAMES if n != keeper])
    facts = [
        (f"Il faro di {place} fu acceso per la prima volta nell'anno {founded}.",
         f"In che anno fu acceso per la prima volta il faro di {place}?", str(founded)),
        (f"Il primo guardiano del faro di {place} si chiamava {keeper}.",
         f"Come si chiamava il primo guardiano del faro di {place}?", keeper),
        (f"La lanterna di {place} compie un giro completo ogni {seconds} secondi.",
         f"Ogni quanti secondi la lanterna di {place} compie un giro completo?", str(seconds)),
        (f"La barca di servizio del faro si chiamava {boat}.",
         "Come si chiamava la barca di servizio del faro?", boat),
        (f"Il faro di {place} fu automatizzato nell'anno {automated}.",
         f"In che anno fu automatizzato il faro di {place}?", str(automated)),
        (f"Nel registro del faro risultano {ships} navi avvistate in tutto.",
         "Quante navi avvistate risultano in tutto nel registro del faro?", str(ships)),
        (f"Il restauro della torre fu diretto da {restorer}.",
         "Chi diresse il restauro della torre?", restorer),
    ]
    target = kilobytes * 1024
    paragraphs: list[str] = []
    size = 0
    while size < target:
        sentences = []
        for _ in range(rng.randint(4, 8)):
            words = [rng.choice(FILLER_WORDS) for _ in range(rng.randint(8, 16))]
            sentences.append(" ".join(words).capitalize() + ".")
        paragraph = " ".join(sentences)
        paragraphs.append(paragraph)
        size += len(paragraph.encode()) + 2
    slots = sorted(rng.sample(range(len(paragraphs) // 10, len(paragraphs) * 9 // 10), len(facts)))
    for slot, (sentence, _, _) in zip(slots, rng.sample(facts, len(facts))):
        paragraphs[slot] = paragraphs[slot] + " " + sentence
    title = f"Cronaca del faro di {place}"
    text = title + "\n\n" + "\n\n".join(paragraphs) + "\n"
    return text, [(q, a) for _, q, a in facts]


def format_it(value: Decimal, thousands: bool = True) -> str:
    """2064.54 → «2.064,54» (or «2064,54» without the thousands point)."""
    whole, _, cents = f"{value.quantize(CENT):f}".partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    if thousands:
        groups = []
        while len(whole) > 3:
            groups.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = ".".join([whole] + groups)
    return f"{sign}{whole},{cents}"


NUMBER = re.compile(r"\d{1,3}(?:[.,  ' ]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?")


def numbers_in(text: str) -> set[Decimal]:
    """Every number written in the text, read both the Italian and the English way."""
    found: set[Decimal] = set()
    for raw in NUMBER.findall(text):
        body = re.sub(r"[  ' ]", "", raw)
        # Italian: «.» groups thousands, «,» marks decimals; English: the other way round.
        for candidate in (body.replace(".", "").replace(",", "."), body.replace(",", "")):
            try:
                found.add(Decimal(candidate))
            except InvalidOperation:
                pass
    return found


def has_number(text: str, value: Decimal | int) -> bool:
    return Decimal(value) in numbers_in(text)


def has_text(text: str, expected: str) -> bool:
    """A name or word in the answer, ignoring case and typographic apostrophes."""
    norm = lambda s: re.sub(r"\s+", " ", s.replace("’", "'")).casefold()
    return norm(expected) in norm(text)
