# claude
"""Scripts of the request card put data into the page as text: a check of the
source, there is no browser in the test suite."""

import re

from django.conf import settings
from django.test import SimpleTestCase

JS = settings.BASE_DIR / "crm" / "zetom" / "static" / "zetom" / "js"


class RequestCardScriptsTests(SimpleTestCase):
    def test_duplicate_popup_sets_only_constant_markup(self):
        source = (JS / "requestmain_dupe_check.js").read_text(encoding="utf-8")
        values = re.findall(r"\.innerHTML\s*=\s*(.*?);\n", source + "\n", re.S)
        values = [v.split(";")[0] for v in values]
        self.assertTrue(values)
        for value in values:
            with self.subTest(value):
                self.assertRegex(value, r"""^("[^"]*"|'[^']*')$""")
        self.assertNotIn("insertAdjacentHTML", source)

    def test_client_window_escapes_attribute_values(self):
        source = (JS / "requestmain_client_link.js").read_text(encoding="utf-8")
        # `[data-…="' + pk` is a selector for querySelector, not markup
        inserted = re.findall(r"""(?<!\[data-client-pk)="' \+ ([\w.]+)""", source)
        self.assertTrue(inserted)
        # `type` and `name` are constants of the field() helper, not data
        self.assertEqual(set(inserted) - {"type", "name"}, {"escapeHtml"})
        for char in ("&", "<", ">", '"', "'"):
            self.assertRegex(source, rf"HTML_ESCAPES = {{.*{re.escape(char)}.*}}")

    def test_hints_put_text_and_nothing_fills_the_window_by_itself(self):
        source = (JS / "client_hints.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", source)
        self.assertNotIn("insertAdjacentHTML", source)
        old = "crm/clients/static/clients/js/client_autofill.js"
        source = (settings.BASE_DIR / old).read_text(encoding="utf-8")
        self.assertIn('closest("dialog")) return', source)
