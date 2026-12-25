# About this build

This documentation was built on **2026-12-25 00:01 UTC** from commit 258e948 on branch main, for **annals 0.0.161** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.161) is ahead of the latest release on PyPI (0.0.160): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 258e94831ff46cda6a4aa3bb393ef87b351788ef |
| Branch              | main                                     |
| Tags at this commit | 0.0.161                                  |
| Working tree        | clean                                    |
| Remote              | https://github.com/addaix/annals         |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | addaix/annals                                                                 |
| Run          | 51689214268                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | c9e295b13edb7ad0d5d6ad42c22c4307a9a5634d (in the history of the built commit) |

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

Latest release: 0.0.160, older than the documented version (0.0.161).

## Reproduce

```bash
git clone https://github.com/addaix/annals && cd annals
git checkout 258e94831ff46cda6a4aa3bb393ef87b351788ef
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
