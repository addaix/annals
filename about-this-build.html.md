# About this build

This documentation was built on **2026-12-20 12:57 UTC** from commit 065063b on branch main, for **annals 0.0.130** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.130) is behind the latest release on PyPI (0.0.131): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 065063b40f5ac7ba58d8235341fa7a4ce23593c3 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 50627137018                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 065063b40f5ac7ba58d8235341fa7a4ce23593c3 (in the history of the built commit) |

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

Latest release: 0.0.131, newer than the documented version (0.0.130).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 065063b40f5ac7ba58d8235341fa7a4ce23593c3
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
