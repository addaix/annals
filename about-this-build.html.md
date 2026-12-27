# About this build

This documentation was built on **2026-12-27 10:43 UTC** from commit c757ef0 on branch main, for **annals 0.0.174** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | c757ef0ad5544a85c4456df6658ae126836d82cc |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 52095115721                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | c757ef0ad5544a85c4456df6658ae126836d82cc (in the history of the built commit) |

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

Latest release: 0.0.174, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout c757ef0ad5544a85c4456df6658ae126836d82cc
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
