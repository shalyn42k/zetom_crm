# claude
# Docs match the code (to-do line 75).
#
# What can be counted in the code is not written by hand in the docs, it is
# checked here (docs/architecture.md, section 15 "Правила документов"):
#   1. every name the Python code reads from the environment is in .env.example,
#      and every name in .env.example is read by the code or a compose file;
#   2. system roles, their levels and the size of the permission catalogue
#      match section 7 of docs/architecture.md;
#   3. every app in crm/ is in the modules table (section 2) and back;
#   4. every manage.py command is listed in section 3 and back;
#   5. every file in docs/ and CLAUDE.md starts with a "checked on code" mark.
# A failure names the document and what to fix there.

import ast
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase

from crm.users.models import Permission, Role

ROOT = Path(settings.BASE_DIR)
ARCH = ROOT / "docs" / "architecture.md"

# claude — names read from the environment that are not settings for .env.
NOT_ENV_SETTINGS = {
    "DJANGO_SETTINGS_MODULE": "set by manage.py, wsgi.py and asgi.py",
    "RUN_MAIN": "set by Django's autoreloader",
    "PATH": "system variable, read by the scheduler script test",
    "SMOKE_DUMP": "switch inside one test",
}

# claude — how section 7 names the system roles in the ladder sentence.
ROLE_WORDS = {
    "админ": "admin",
    "`all_seeing`": "all_seeing",
    "руководитель отдела": "department_head",
    "аудитор": "auditor",
    "специалист": "specialist",
}

CHECKED_MARK = re.compile(
    r"(Проверено на коде|Checked against) `[^`]+` [0-9a-f]{7,40} \([0-9.\-]+\)"
)


# claude
def _section(text, title):
    """Body of '## <n>. <title>' up to the next '## ' heading (found by title)."""
    pattern = rf"^## \d+\. {re.escape(title)}\s*$(.*?)(?=^## |\Z)"
    match = re.search(pattern, text, re.M | re.S)
    assert match, f"docs/architecture.md: no section titled '{title}'"
    return match.group(1)


# claude
def _env_names_in_code():
    """Names read from the environment, and places the test cannot read."""
    names, unreadable = set(), []
    paths = [
        ROOT / "manage.py",
        *ROOT.glob("config/**/*.py"),
        *ROOT.glob("crm/**/*.py"),
    ]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        rel = path.relative_to(ROOT)
        for node in ast.walk(tree):
            name = _env_name(node)
            if name:
                names.add(name)
            elif _reads_env_dynamically(node):
                unreadable.append(f"{rel}:{node.lineno}")
    return names, unreadable


# claude
def _env_name(node):
    """'X' from os.getenv('X'), os.environ.get('X'), .setdefault('X') or os.environ['X']."""
    if isinstance(node, ast.Call) and node.args:
        func, first = node.func, node.args[0]
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            return None
        if isinstance(func, ast.Attribute):
            if func.attr == "getenv" and _is_name(func.value, "os"):
                return first.value
            if func.attr in {"get", "setdefault"} and _is_os_environ(func.value):
                return first.value
    if isinstance(node, ast.Subscript) and _is_os_environ(node.value):
        key = node.slice
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            return key.value
    return None


# claude
def _reads_env_dynamically(node):
    """os.getenv(var) / os.environ.get(var) with a non-literal name, or
    'from os import getenv/environ': the name check would miss these."""
    if isinstance(node, ast.ImportFrom) and node.module == "os":
        return any(a.name in {"getenv", "environ"} for a in node.names)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        func = node.func
        env_call = (func.attr == "getenv" and _is_name(func.value, "os")) or (
            func.attr in {"get", "setdefault"} and _is_os_environ(func.value)
        )
        return env_call and not (
            node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        )
    return False


# claude
def _is_name(node, name):
    return isinstance(node, ast.Name) and node.id == name


# claude
def _is_os_environ(node):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and _is_name(node.value, "os")
    )


# claude
class DocsMatchCodeTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.arch = ARCH.read_text(encoding="utf-8")

    def test_env_example_lists_every_setting(self):
        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        in_example = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)\s*=", example, re.M))
        names, unreadable = _env_names_in_code()
        self.assertEqual(
            unreadable,
            [],
            "the environment is read with a non-literal name or via 'from os import'; "
            "use os.getenv('NAME') so this test can see it",
        )
        in_code = names - set(NOT_ENV_SETTINGS)

        missing = sorted(in_code - in_example)
        self.assertEqual(
            missing, [], f".env.example: add these names (read by the code): {missing}"
        )

        compose = "".join(
            p.read_text(encoding="utf-8") for p in ROOT.glob("docker-compose*.yml")
        )
        # claude — a compose file reads a name only as ${NAME…} or in environment:
        unused = sorted(
            n
            for n in in_example - in_code
            if not re.search(rf"\$\{{{n}[}}:\-?]|^\s+{n}:|^\s+- {n}=", compose, re.M)
        )
        self.assertEqual(
            unused,
            [],
            f".env.example: nothing reads these names, remove them: {unused}",
        )

    def test_roles_levels_and_permission_count_match_section_7(self):
        text = _section(self.arch, "Права, роли, лестница")

        count = re.search(r"Прав в каталоге (\d+)", text)
        self.assertIsNotNone(count, "docs/architecture.md §7: no 'Прав в каталоге N'")
        self.assertEqual(
            int(count.group(1)),
            Permission.objects.count(),
            "docs/architecture.md §7: 'Прав в каталоге N' differs from permissions_data",
        )

        ladder = re.search(r"`Role\.level` — (.+?)\.\n", text)
        self.assertIsNotNone(ladder, "docs/architecture.md §7: no ladder sentence")
        in_doc = {}
        for part in ladder.group(1).split(", "):
            words, level = part.rsplit(" ", 1)
            for word in words.split(" и "):
                self.assertIn(
                    word,
                    ROLE_WORDS,
                    f"docs/architecture.md §7: unknown role '{word}' in the ladder "
                    "(add it to ROLE_WORDS in this test)",
                )
                in_doc[ROLE_WORDS[word]] = int(level)

        in_code = dict(Role.objects.filter(is_system=True).values_list("code", "level"))
        self.assertEqual(
            in_doc,
            in_code,
            "docs/architecture.md §7: the ladder sentence differs from the system roles",
        )

    def test_modules_table_lists_every_app(self):
        apps = {p.parent.name for p in (ROOT / "crm").glob("*/apps.py")}
        in_doc = set(
            re.findall(
                r"^\| `crm/([a-z_]+)` \|",
                _section(self.arch, "Модули и кто ведёт"),
                re.M,
            )
        )
        self.assertEqual(
            in_doc,
            apps,
            "docs/architecture.md §2: the modules table differs from crm/*",
        )

    def test_manage_py_commands_listed(self):
        commands = {
            p.stem
            for p in (ROOT / "crm").glob("*/management/commands/*.py")
            if not p.stem.startswith("_")
        }
        line = re.search(
            r"^Команды: (.+)$", _section(self.arch, "Куда класть новое"), re.M
        )
        self.assertIsNotNone(line, "docs/architecture.md §3: no 'Команды: …' line")
        in_doc = set(re.findall(r"`([a-z_]+)`", line.group(1).split("(")[0]))
        self.assertEqual(
            in_doc,
            commands,
            "docs/architecture.md §3: the 'Команды:' line differs from management/commands",
        )

    def test_every_doc_has_checked_on_mark(self):
        docs = sorted((ROOT / "docs").glob("*.md")) + [ROOT / "CLAUDE.md"]
        names = {p.name for p in docs}
        self.assertTrue(
            {"architecture.md", "to-do.md", "CLAUDE.md"} <= names,
            f"docs/: architecture.md, to-do.md or CLAUDE.md not found ({sorted(names)})",
        )
        without = [
            str(p.relative_to(ROOT))
            for p in docs
            if not CHECKED_MARK.search(
                "".join(p.read_text(encoding="utf-8").splitlines(True)[:5])
            )
        ]
        self.assertEqual(
            without,
            [],
            f"add 'Проверено на коде `<branch>` <hash> (<date>)' near the top of: {without}",
        )
