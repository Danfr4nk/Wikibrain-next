import unittest

from wikibrain.legacy_public import Redactor, Terms


class LegacyPublicTest(unittest.TestCase):
    def test_sanitizer_preserves_editorial_prose_and_removes_private_values(self):
        redact = Redactor(["Example Privateperson", "Other Alias"])
        text = ('Example **Privateperson** met her on Tuesday.\n'
                'Call (202) 555-0184 or mail test@example.com.\n'
                'She took a photograph at 120 Fictional Avenue.\n'
                'Read [this note](https://example.com/raw/message.md).\n'
                '”Short text” is preserved.\n'
                '“' + 'long text ' * 50 + '”')
        rendered = redact.clean(text, narrative=True)
        self.assertNotIn("Privateperson", rendered)
        self.assertNotIn("555-0184", rendered)
        self.assertNotIn("Fictional Avenue", rendered)
        self.assertNotIn("example.com", rendered)
        self.assertIn("met her on Tuesday", rendered)
        self.assertIn("Read this note", rendered)
        self.assertIn("Short text", rendered)
        self.assertIn("[Excerpt shortened]", rendered)

    def test_term_resolution_preserves_aliases_and_avoids_ambiguous_assignments(self):
        terms = Terms(Redactor(["Example Privateperson"]))
        first = terms.add("person", "Sample One", ["Sample"])
        second = terms.add("person", "Sample Two", ["Sample"])
        self.assertEqual(terms.match_people("Sample answered.", terms.person_pattern()), set())
        self.assertEqual(terms.match_people("Sample Two answered.", terms.person_pattern()), {second})
        self.assertEqual(terms.match_people("Sample One answered.", terms.person_pattern()), {first})
        self.assertIsNone(terms.add("person", "Example Privateperson"))
