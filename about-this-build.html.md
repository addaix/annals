# About this build

This documentation was built on **2026-12-21 13:11 UTC** from commit 38d495a on branch main, for **annals 0.0.133** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.133) is behind the latest release on PyPI (0.0.134): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 38d495af5712336ca24c5a6fb1da31d1c11d4be1 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 50806736836                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 38d495af5712336ca24c5a6fb1da31d1c11d4be1 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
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

Latest release: 0.0.134, newer than the documented version (0.0.133).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 38d495af5712336ca24c5a6fb1da31d1c11d4be1
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
