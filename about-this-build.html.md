# About this build

This documentation was built on **2026-12-28 04:15 UTC** from commit 52d2a75 on branch main, for **annals 0.0.177** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.177) is behind the latest release on PyPI (0.0.178): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 52d2a75b2c5ec37748893df673ad22bd1cb7b6d8 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 52221044856                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 52d2a75b2c5ec37748893df673ad22bd1cb7b6d8 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.36  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                             |
|---------------|-----------------------------|
| theme         | auto (Sphinx theme shibuya) |
| accent        | #624496                     |
| api_generator | autosummary                 |
| ignore        | tests/, scrap/, examples/   |
| agent_outputs | true                        |
| aggregates    | md                          |
| ai_artifacts  | true                        |

## Package on PyPI

Latest release: 0.0.178, newer than the documented version (0.0.177).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 52d2a75b2c5ec37748893df673ad22bd1cb7b6d8
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
