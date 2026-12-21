# About this build

This documentation was built on **2026-12-21 13:53 UTC** from commit e22014c on branch main, for **annals 0.0.135** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.135) is behind the latest release on PyPI (0.0.136): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | e22014cdf971ee6f6d1f8e36f185e5b318fe1cf6 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 50814142154                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | e22014cdf971ee6f6d1f8e36f185e5b318fe1cf6 (in the history of the built commit) |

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

Latest release: 0.0.136, newer than the documented version (0.0.135).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout e22014cdf971ee6f6d1f8e36f185e5b318fe1cf6
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
