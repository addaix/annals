# About this build

This documentation was built on **2026-12-21 19:09 UTC** from commit 95a0b1c on branch main, for **annals 0.0.141** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.141) is behind the latest release on PyPI (0.0.142): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 95a0b1c4afbce22c6719627bf470e1c26c99ba87 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 50875358616                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 95a0b1c4afbce22c6719627bf470e1c26c99ba87 (in the history of the built commit) |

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

Latest release: 0.0.142, newer than the documented version (0.0.141).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 95a0b1c4afbce22c6719627bf470e1c26c99ba87
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
