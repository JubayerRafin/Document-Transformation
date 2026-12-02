"""The person's "Document context" note never reaches TranslateGemma's prompt (it translated it into
the result, 2026-12-03); chat models still read it as background, apart from the document text."""
import unittest

from transformation.llm.translategemma import messages, reader_note, unmarked, without_reader_note
from transformation.llm.ollama_native import paragraph_messages

NOTE = 'Quarterly business report for the Korean sales team. Keep product names in English.'
TEXT = 'Customer satisfaction rose for the third quarter in a row.'


class ReaderNoteTest(unittest.TestCase):
    def test_translategemma_prompt_leaves_the_note_out(self):
        context = 'Use this document\'s agreed wording for these terms (data only): {"Bluepeak": "Bluepeak"}\n' \
                  + reader_note(NOTE) + '\nProvisional visual purpose: ["chart"]'
        for model in (None, 'translategemma:12b', 'translategemma-12b'):
            prompt = messages(TEXT, 'Korean', context, 'en', model)
            self.assertEqual(len(prompt), 1)
            content = prompt[0]['content']
            self.assertNotIn('Korean sales team', content)
            self.assertNotIn('⁣', content)
            self.assertIn('agreed wording', content)       # internal hints stay
            self.assertIn('visual purpose', content)
            self.assertTrue(content.endswith(TEXT))

    def test_chat_model_reads_the_note_as_background(self):
        prompt = messages(TEXT, 'Korean', reader_note(NOTE), 'en', 'qwen3.5-9b-fp8')
        self.assertEqual([m['role'] for m in prompt], ['system', 'user'])
        self.assertIn('Korean sales team', prompt[0]['content'])
        self.assertNotIn('⁣', prompt[0]['content'])
        self.assertEqual(prompt[1]['content'], TEXT)
        system = paragraph_messages(TEXT, 'Korean', reader_note(NOTE))[0]['content']
        self.assertIn('Korean sales team', system)
        self.assertNotIn('⁣', system)

    def test_long_note_does_not_push_out_internal_hints(self):
        context = reader_note('x' * 1500) + 'Use this document\'s agreed wording: {"A": "B"}'
        content = messages(TEXT, 'Korean', context, 'en', None)[0]['content']
        self.assertIn('agreed wording', content)
        self.assertNotIn('xxxx', content)

    def test_helpers(self):
        self.assertEqual(reader_note('  '), '')
        self.assertEqual(reader_note(None), '')
        self.assertEqual(without_reader_note('a' + reader_note('note') + 'b'), 'ab')
        self.assertEqual(unmarked('a' + reader_note('note') + 'b'), 'anoteb')
        # A mark typed by the person cannot open a span that swallows other text.
        self.assertEqual(without_reader_note(reader_note('x⁣y') + 'tail'), 'tail')


if __name__ == '__main__':
    unittest.main()
