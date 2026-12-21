# About this build

This documentation was built on **2026-12-21 22:08 UTC** from commit 8e38cac on branch main, for **annals 0.0.146** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.146) is ahead of the latest release on PyPI (0.0.145): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 8e38cacce3c12d994218a0baee13f92c9fc06aaf |
| Branch              | main                                     |
| Tags at this commit | 0.0.146                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 50908845177                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | cf63a181a987cad20a61f6ab7d9ca4a88928ee90 (in the history of the built commit) |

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

Latest release: 0.0.145, older than the documented version (0.0.146).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 8e38cacce3c12d994218a0baee13f92c9fc06aaf
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
