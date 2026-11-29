import os
os.environ.setdefault("EARENDEL_AGENT_OFF", "1")  # never reach a live model from tests
import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reasoning
from reasoning import CANCELLED, EXPIRED, UNVERIFIED, choose, model_answer_passes, resolution

import importlib.util



ROOT = Path(__file__).resolve().parents[1]
MEASURED_EXPRESSION = "(8 + 14) * 5 / 2"


class PolicyTests(unittest.TestCase):
    def test_representative_set(self):
        reasoning.check()

    def test_rules_are_not_the_measured_sentences(self):
        for name in ("reasoning.py", "calculator.py", "context_budget.py"):
            text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            self.assertNotIn("48291", text)
            self.assertNotIn(MEASURED_EXPRESSION, text)
            self.assertNotIn("8 + 14", text)

    def test_copy_instructions_share_one_choice(self):
        short = choose("Rispondi soltanto con 42.")
        sibling = choose("Rispondi soltanto con 7.")
        self.assertEqual(short.kind, sibling.kind)
        self.assertEqual(short.kind, "extraction")
        self.assertFalse(short.think)
        self.assertFalse(sibling.think)

    def test_attached_file_is_not_one_policy(self):
        lookup = choose("Qual è il codice riportato nel documento?", has_files=True)
        summary = choose("Riassumi il contratto e spiega quale clausola pesa di più.", has_files=True)
        self.assertEqual(lookup.kind, "extraction")
        self.assertFalse(lookup.think)
        self.assertEqual(summary.kind, "analysis")
        self.assertTrue(summary.think)

    def test_a_question_about_code_that_computes_is_not_a_calculation(self):
        """Live final27s, 2026-11-03: «…in quali righe si calcola la media dei voti…» became a calculation."""
        for text in ("Nel progetto trova in quali file e in quali righe si calcola la media dei voti, e mostrami quelle righe senza cambiare nulla.",
                     "In quale funzione si calcola il totale?", "Which function computes the average in the script?"):
            self.assertNotEqual(choose(text, routed=True).kind, reasoning.CALCULATION, text)
        self.assertEqual(choose("calcola 17 * 23", routed=True).kind, reasoning.CALCULATION)

    def test_a_request_to_compute_with_no_arithmetic_is_the_models_to_answer(self):
        """Audit 2026-11-29: «calcola / calculate / quanto vale» with nothing the calculator can work out
        was still a calculation, and the model's answer was replaced by «Non ho un calcolo verificato»."""
        for text in ("Calcola l'area di un cerchio di raggio 5", "Quanto vale un Bitcoin oggi?",
                     "Calculate the monthly payment on a 200,000 loan at 3% over 20 years",
                     "Compute how many litres a tank of 3 by 2 by 1.5 metres holds", "Quanto fa 10 diviso 0?",
                     "Calcola la media di 4, 6 e 8", "Calcola quanto spendo in un anno a 40 euro al mese"):
            decided = choose(text, routed=True)
            self.assertEqual((decided.kind, decided.think, decided.verified), (reasoning.ANALYSIS, True, ""), text)
            body = {"messages": [{"role": "user", "content": text}], "tool_ids": ["web_search"],
                    "features": {"web_search": True, "memory": True}}
            reasoning.apply_request(body)
            self.assertEqual(body["tool_ids"], ["web_search"], text)
            self.assertEqual(body["features"], {"web_search": True, "memory": True}, text)
            self.assertNotIn(reasoning.UNVERIFIED_MARK, str(body["messages"]), text)
        for text, value in (("Quanto fa 6 × 7?", "42"), ("calcola 17 * 23", "391")):
            decided = choose(text, routed=True)
            self.assertEqual((decided.kind, decided.verified), (reasoning.CALCULATION, value), text)

    def test_an_explicit_web_search_thinks(self):
        # Live final27 (2026-11-02): a request to look something up on the web was an extraction,
        # so thinking was off; Heavy answered from memory with a source it never opened.
        for text in ("Controlla online l'orario del prossimo treno per Bologna.",
                     "Cerca su internet la ricetta del pesto e dimmela in breve.",
                     "Guarda sul web quanto costa un abbonamento annuale al museo.",
                     "Look it up online: when does the library open on Sunday.",
                     "Search the web for the latest stable Rust release, in one line."):
            decision = choose(text, routed=True)
            self.assertEqual(decision.kind, "analysis", text)
            self.assertTrue(decision.think, text)
        for text in ("Il mio negozio vende online.", "Correggi questa frase: lavoro online da casa."):
            self.assertFalse(choose(text, routed=True).think, text)

    def test_fast_wrong_answer_does_not_pass(self):
        sibling = "(3 + 9) * 4 / 2"
        self.assertEqual(choose(sibling).verified, "24")
        self.assertEqual(choose(MEASURED_EXPRESSION).kind, "calculation")
        self.assertEqual(choose(MEASURED_EXPRESSION).verified, "55")
        self.assertFalse(choose(MEASURED_EXPRESSION).think)
        self.assertFalse(model_answer_passes(MEASURED_EXPRESSION, "105"))
        self.assertTrue(model_answer_passes(MEASURED_EXPRESSION, "55"))
        self.assertFalse(model_answer_passes("Calcola il totale.", "10"))
        self.assertFalse(model_answer_passes("1 / 0", "0"))
        sent = {
            "messages": [{"role": "system", "content": "Sei Arc su questo Mac."}],
            "user_message": {"role": "user", "content": "17 × 23?"},
        }
        from reasoning import latest_user_text

        question = latest_user_text(sent)
        self.assertEqual(choose(question).verified, "391")
        self.assertFalse(model_answer_passes(question, "403"))
        late = resolution(
            {"kind": "calculation", "verified": "55", "deadline": time.monotonic() - 1},
            "",
            False,
            time.monotonic(),
        )
        self.assertEqual(late["text"], "55")
        self.assertFalse(late["accept"])
        early = resolution(
            {"kind": "calculation", "verified": "24", "deadline": time.monotonic() + 20},
            "",
            False,
            time.monotonic(),
        )
        self.assertEqual(early["text"], "")
        self.assertTrue(early["wait"])

    def test_worded_calculation_with_other_words_is_verified_with_its_steps(self):
        # S4 row 7 (2026-10-29): a calculation asked with words and "show me the steps" was
        # refused as unverified because the extra words were not wrapper words.
        text = "Calcola 12 per 4 meno 30 diviso 5 e spiegami ogni passaggio, grazie"
        decided = choose(text)
        self.assertEqual(decided.kind, "calculation")
        self.assertEqual(decided.verified, "42")
        turn = {}
        reasoning.attach_decision(turn, {"messages": [{"role": "user", "content": text}]}, time.monotonic())
        self.assertEqual(turn["verified"], "42")
        shown = resolution(turn, "", True, time.monotonic())["text"]
        self.assertIn("12 × 4 = 48", shown)
        self.assertIn("30 ÷ 5 = 6", shown)
        self.assertIn("48 − 6 = 42", shown)
        self.assertTrue(shown.rstrip().endswith("42"))
        self.assertEqual(choose("Quanto fa 6 × 7?").verified, "42")
        self.assertEqual(choose("Quanto fa 6 × 7?").shown, "42")

    def test_words_around_a_number_that_is_not_arithmetic_stay_unverified(self):
        for text in ("Calcola quanti giorni mancano al 2026-12-25", "Come si calcola l'IVA su 100 euro?",
                     "Calcola 3 per 4 e poi 5 per 6"):
            self.assertEqual(choose(text).verified, "", text)
            self.assertNotEqual(choose(text).kind, reasoning.CALCULATION, text)

    def test_unverified_calculation_is_a_failure(self):
        turn = {"kind": "calculation", "verified": "", "deadline": time.monotonic() + 20}
        decided = resolution(turn, "10", True, time.monotonic())
        self.assertEqual(decided["outcome"], "fallita")
        self.assertEqual(decided["text"], UNVERIFIED)
        self.assertFalse(decided["accept"])

    def test_expired_analysis_is_declared(self):
        # What streamed stays visible, but it is declared incomplete, never accepted.
        turn = {"kind": "analysis", "verified": "", "deadline": time.monotonic() - 1,
                "started_at": time.monotonic() - 130}
        decided = resolution(turn, "bozza", False, time.monotonic())
        self.assertEqual(decided["outcome"], "scaduta")
        self.assertTrue(decided["text"].startswith("bozza"))
        self.assertIn("Risposta incompleta", decided["text"])
        self.assertIn("130 s", decided["text"])
        self.assertFalse(decided["accept"])

    def test_expired_turn_without_a_streamed_answer_shows_nothing_partial(self):
        for kind in ("tool", "analysis"):
            with self.subTest(kind=kind):
                turn = {"kind": kind, "verified": "", "deadline": time.monotonic() - 1}
                decided = resolution(turn, "" if kind == "analysis" else "bozza", False, time.monotonic())
                self.assertEqual(decided["text"], EXPIRED)
                self.assertFalse(decided["accept"])

    def test_reasoning_without_an_answer_says_so(self):
        # 2026-10-24 17:01: Heavy reasoned 7,458 tokens for 120 s and never wrote visible text.
        turn = {"kind": "analysis", "verified": "", "deadline": time.monotonic() - 1,
                "started_at": time.monotonic() - 121, "thought_seen": True}
        decided = resolution(turn, "", False, time.monotonic())
        self.assertEqual(decided["outcome"], "scaduta")
        self.assertIn("ragionando", decided["text"])
        self.assertIn("121 s", decided["text"])
        self.assertFalse(decided["accept"])

    def test_partial_inside_a_code_block_closes_it_before_the_notice(self):
        turn = {"kind": "analysis", "deadline": time.monotonic() - 1, "started_at": time.monotonic() - 50,
                "shown": "Ecco:\n\n```python\nprint(1)\n"}
        text = resolution(turn, "Ecco: ```python print(1)", False, time.monotonic())["text"]
        self.assertTrue(text.startswith("Ecco:\n\n```python\nprint(1)\n```"))
        self.assertEqual(text.count("```") % 2, 0)
        self.assertTrue(text.rstrip().endswith("non è completo."))

class ReadingTime(unittest.TestCase):
    def test_a_long_attachment_gets_its_reading_time(self):
        # rc1 trial 2026-10-29: a 212 KB register was cut on the 120 s limit while still being read.
        item = {"type": "file", "id": "f1", "size": 212_806, "file": {"id": "f1", "meta": {"size": 212_806}}}
        body = {"files": [item], "user_message": {"files": [item]},
                "messages": [{"role": "user", "content": "chi è oggi l'amministratore?"}]}
        self.assertEqual(reasoning.read_s(body), 1065)
        turn = {}
        decision = reasoning.attach_decision(turn, body, 100.0)
        self.assertEqual((decision.kind, turn["read_s"], turn["limit_s"]), (reasoning.ANALYSIS, 1065, 120 + 1065))
        image = {"type": "file", "id": "i1", "size": 9_000_000, "content_type": "image/png"}
        self.assertEqual(reasoning.attachment_bytes({"files": [image]}), 0)


if __name__ == "__main__":
    unittest.main()
