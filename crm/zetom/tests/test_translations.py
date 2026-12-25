# claude — translations live in every module (crm/<module>/locale), but Django
# shows one text per string for the whole site. `locale_overrides` is left out:
# it is there to win over the others.
import gettext
import re
from collections import defaultdict

from django.conf import settings
from django.test import SimpleTestCase


class TranslationFilesTests(SimpleTestCase):
    def test_a_string_reads_the_same_in_every_file(self):
        for language in ("pl", "en"):
            texts = defaultdict(dict)
            for folder in settings.LOCALE_PATHS:
                if folder.name == "locale_overrides":
                    continue
                path = folder / language / "LC_MESSAGES" / "django.mo"
                if not path.exists():
                    continue
                with path.open("rb") as mo:
                    catalog = gettext.GNUTranslations(mo)._catalog
                for msgid, text in catalog.items():
                    if msgid:
                        texts[msgid][str(folder.relative_to(settings.BASE_DIR))] = text
            self.assertTrue(texts, "no .mo files: run compilemessages first")
            different = {k: v for k, v in texts.items() if len(set(v.values())) > 1}
            self.assertEqual(
                different, {}, f"{language}: the same string is translated differently"
            )

    def test_every_module_with_translations_is_read(self):
        folders = {
            path.parent.name
            for path in settings.LOCALE_PATHS
            if path.parent.parent.name == "crm"
        }
        self.assertEqual(
            folders, {"clients", "notification", "status_manager", "users", "zetom"}
        )

    def test_no_polish_text_is_missing(self):
        # Read from the .po: an empty or fuzzy string never gets into the .mo.
        for folder in settings.LOCALE_PATHS:
            text = (folder / "pl" / "LC_MESSAGES" / "django.po").read_text(
                encoding="utf-8"
            )
            entries = [
                e
                for e in text.split("\n\n")[1:]
                if "msgid" in e and not e.startswith("#~")
            ]
            self.assertTrue(entries, folder)
            missing = [
                e
                for e in entries
                if re.search(r'^msgstr(\[\d\])? ""(?!\n")', e, re.MULTILINE)
                or re.search(r"^#,.*\bfuzzy\b", e, re.MULTILINE)
            ]
            self.assertEqual(
                missing, [], f"{folder}: strings without a Polish translation"
            )
