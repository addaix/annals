# About this build

This documentation was built on **2026-12-21 14:26 UTC** from commit 2061863 on branch main, for **annals 0.0.136** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.136) is behind the latest release on PyPI (0.0.137): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 2061863d63f4f650256bf87e9a48a00a460c2dbb |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 50820208477                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 2061863d63f4f650256bf87e9a48a00a460c2dbb (in the history of the built commit) |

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

Latest release: 0.0.137, newer than the documented version (0.0.136).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 2061863d63f4f650256bf87e9a48a00a460c2dbb
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
