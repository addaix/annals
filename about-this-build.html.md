# About this build

This documentation was built on **2026-12-24 11:26 UTC** from commit 21b6c77 on branch main, for **annals 0.0.155** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.155) is behind the latest release on PyPI (0.0.156): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 21b6c77721cf95e5ae29cb6b7fd5569cf441a72d |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 51573285369                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 21b6c77721cf95e5ae29cb6b7fd5569cf441a72d (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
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

Latest release: 0.0.156, newer than the documented version (0.0.155).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 21b6c77721cf95e5ae29cb6b7fd5569cf441a72d
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
