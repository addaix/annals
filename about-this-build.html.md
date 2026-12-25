# About this build

This documentation was built on **2026-12-25 00:20 UTC** from commit 41559ef on branch main, for **annals 0.0.162** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.162) is ahead of the latest release on PyPI (0.0.161): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 41559efe6b96a92f63a823bc931e350726574725 |
| Branch              | main                                     |
| Tags at this commit | 0.0.162                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 51691514679                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 6c1e88c65b938d8f00873072fadc92d95e631c8f (in the history of the built commit) |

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

Latest release: 0.0.161, older than the documented version (0.0.162).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 41559efe6b96a92f63a823bc931e350726574725
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
