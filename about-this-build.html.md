# About this build

This documentation was built on **2026-12-28 17:37 UTC** from commit 7de1440 on branch main, for **annals 0.0.183** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.183) is behind the latest release on PyPI (0.0.184): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 7de14406197825912c18587302420ac7510c98ee |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 52347030772                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 7de14406197825912c18587302420ac7510c98ee (in the history of the built commit) |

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

Latest release: 0.0.184, newer than the documented version (0.0.183).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 7de14406197825912c18587302420ac7510c98ee
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
