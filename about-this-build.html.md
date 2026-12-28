# About this build

This documentation was built on **2026-12-28 03:59 UTC** from commit ea63a18 on branch main, for **annals 0.0.176** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.176) is behind the latest release on PyPI (0.0.177): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | ea63a18181188fc4a631174ffab626b1b612d612 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 52219209447                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | ea63a18181188fc4a631174ffab626b1b612d612 (in the history of the built commit) |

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

Latest release: 0.0.177, newer than the documented version (0.0.176).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout ea63a18181188fc4a631174ffab626b1b612d612
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
