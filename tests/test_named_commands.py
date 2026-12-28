"""The commands that the texts name exist: the README, the shipped skill, messages and docstrings."""

import re
from pathlib import Path

import annals
from annals.tools import _dispatch_funcs

PACKAGE = Path(annals.__file__).parent
README = PACKAGE.parent / "README.md"
#: `annals word` in backticks, and a line of a code block that starts with it
NAMED = re.compile(r"(?:`|^\s*)annals ([a-z][a-z-]*)", re.MULTILINE)
IN_BACKTICKS = re.compile(r"`annals ([a-z][a-z-]*)")
CODE_BLOCK = re.compile(r"^```\w*\n(.*?)^```", re.MULTILINE | re.DOTALL)


def _named_in(path: Path) -> set[str]:
    text = path.read_text()
    blocks = "\n".join(CODE_BLOCK.findall(text)) if path.suffix == ".md" else ""
    return {*IN_BACKTICKS.findall(text), *NAMED.findall(blocks)}


def test_each_command_named_in_the_texts_exists():
    commands = {f.__name__.replace("_", "-") for f in _dispatch_funcs}
    texts = [README, *PACKAGE.rglob("*.py"), *PACKAGE.rglob("*.md")]
    named = {(p.name, name) for p in texts if p.exists() for name in _named_in(p)}
    assert ("tools.py", "token-new") in named  # they are found at all
    assert {(p, n) for p, n in named if n not in commands} == set()
