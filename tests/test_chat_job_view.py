"""Build 22 (b22c-H_m1-pycsv-segue): a chat follow-up imitated the job's progress view an earlier answer
carried and claimed «Ha modificato 1 file» with no tool run. The chat filter takes the view out of the
earlier answers and tells the model it has no file tools; a chat without a job view is left as it is."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import context_budget as cb  # noqa: E402

JOB_ANSWER = (
    '<details>\n<summary>Piano · 2 di 2 fatti</summary>\n\n- ✓ Scrivere main.py\n</details>\n\n'
    'Ha modificato 1 file, ha eseguito 2 comandi · 12 s\n\n'
    '<details type="tool_calls" done="true" id="step-2" name="✓ modifica main.py (+6 −0) · 0 s" arguments="{}" result="&quot;--- a/main.py&quot;">\n'
    '<summary>Tool Executed</summary>\n</details>\n\n'
    'Fatto. Il programma somma le spese per categoria.')


class JobViewInTheChat(unittest.TestCase):
    def test_the_job_view_leaves_the_earlier_answer_and_the_model_is_told_it_has_no_file_tools(self):
        body = {'messages': [{'role': 'system', 'content': 'Sei Arc.'}, {'role': 'user', 'content': 'fammi un programma'},
                             {'role': 'assistant', 'content': JOB_ANSWER}, {'role': 'user', 'content': 'se il file manca dimmelo'}]}
        self.assertTrue(cb.drop_job_views(body))
        answer = body['messages'][2]['content']
        self.assertEqual(answer, 'Fatto. Il programma somma le spese per categoria.')
        cb.add_system_note(body, cb.NO_TOOLS_NOTE)
        self.assertIn('non dire di aver modificato', body['messages'][0]['content'])

    def test_the_chat_never_promises_to_change_the_project(self):
        # Live test 2026-11-30, item 7: told «If the person asks to change the program, tell them I do it in
        # the project», the chat answered «I'll make that change in the project» and nothing changed.
        italian = cb.NO_TOOLS_NOTE
        english = cb.ENGLISH[cb.NO_TOOLS_NOTE]
        for note in (italian, english):
            self.assertNotIn('lo faccio nel progetto', note)
            self.assertNotIn('I do it in the project', note)
        self.assertIn('non è stato cambiato', italian)
        self.assertIn('was not changed', english)

    def test_a_chat_without_a_job_view_is_left_as_it_is(self):
        text = 'Ho letto la tabella: hai speso 42 € · in tutto.\n\n<details>\n<summary>Fonti</summary>\n- spese.csv\n</details>'
        body = {'messages': [{'role': 'user', 'content': 'quanto ho speso?'}, {'role': 'assistant', 'content': text}]}
        self.assertFalse(cb.drop_job_views(body))
        self.assertEqual(body['messages'][1]['content'], text)


if __name__ == '__main__':
    unittest.main()
