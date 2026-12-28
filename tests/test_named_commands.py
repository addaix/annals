"""The commands that the texts name exist: the README, the shipped skill, messages and docstrings."""

import re
from pathlib import Path

import annals
from annals.tools import _dispatch_funcs

PACKAGE = Path(annals.__file__).parent
README = PACKAGE.parent / "README.md"
#: ``annals word`` in backticks: kept for commands, so prose does not write it so
IN_BACKTICKS = re.compile(r"`(?:\w+=\S+ )?annals ([a-z][a-z-]*)")
#: a line of code that runs it: ``$ annals ls``, ``cd x && annals ls``, ``VAR=x annals ls``
IN_CODE = re.compile(r"^\s*(?:\$ )?(?:.*&& )?(?:\w+=\S+ )?annals ([a-z][a-z-]*)", re.M)
FENCED = re.compile(r"^\s*```[^\n`]*\n(.*?)^\s*```", re.M | re.S)
#: the indented lines after a ``::``, as a docstring writes an example
AFTER_COLONS = re.compile(r"::\n\n((?:[ \t]+\S[^\n]*\n|\n)+)")


def _named_in(text: str) -> set[str]:
    code = "\n".join(FENCED.findall(text) + AFTER_COLONS.findall(text))
    return {*IN_BACKTICKS.findall(text), *IN_CODE.findall(code)}


def test_a_command_is_found_however_it_is_written():
    for text in (
        "say `annals go-on`",
        "- so:\n\n  ```bash title=x\n  annals go-on\n  ```\n",
        "```\n$ annals go-on\n```",
        "```\ncd there && annals go-on x\n```",
        "`TO=x annals go-on`",
        'Run it::\n\n    annals go-on\n\n"""',
    ):
        assert _named_in(text) == {"go-on"}, text


def test_each_command_named_in_the_texts_exists():
    commands = {f.__name__.replace("_", "-") for f in _dispatch_funcs}
    docs = PACKAGE.parent / "misc" / "docs"
    texts = [README, *docs.glob("*.md"), *PACKAGE.rglob("*.py"), *PACKAGE.rglob("*.md")]
    named = {
        (p.name, name) for p in texts if p.exists() for name in _named_in(p.read_text())
    }
    assert ("tools.py", "token-new") in named  # they are found at all
    assert {(p, n) for p, n in named if n not in commands} == set()
