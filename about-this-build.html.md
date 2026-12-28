# About this build

This documentation was built on **2026-12-28 05:17 UTC** from commit c830c4c on branch main, for **annals 0.0.181** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.181) is behind the latest release on PyPI (0.0.182): `pip install annals` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | c830c4c539d3b5e096c921902494d551ad754962 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 52228880408                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | c830c4c539d3b5e096c921902494d551ad754962 (in the history of the built commit) |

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

Latest release: 0.0.182, newer than the documented version (0.0.181).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout c830c4c539d3b5e096c921902494d551ad754962
pip install "epythet==0.2.36"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
