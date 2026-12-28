# About this build

This documentation was built on **2026-12-28 04:30 UTC** from commit 57d2e15 on branch main, for **annals 0.0.178** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.178) is behind the latest release on PyPI (0.0.179): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 57d2e150c471133f5d3723589835d9232d9b8324 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 52222998398                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 57d2e150c471133f5d3723589835d9232d9b8324 (in the history of the built commit) |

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

Latest release: 0.0.179, newer than the documented version (0.0.178).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 57d2e150c471133f5d3723589835d9232d9b8324
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
