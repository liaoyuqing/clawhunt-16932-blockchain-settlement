# Third-party notices

SettleRail task code, the deterministic simulator, the synthetic dataset and all
documentation are original work authored for order 16932 and released under the
MIT license (see the repository root LICENSE). No third-party source code was
copied into this repository.

The container image installs the following permissively licensed packages from
PyPI at build time; their license texts are included in this directory:

| Package | Version | License | File |
| --- | --- | --- | --- |
| FastAPI | 0.115.6 | MIT | MIT.txt |
| Pydantic | 2.10.4 | MIT | MIT.txt |
| uvicorn | 0.32.1 | BSD-3-Clause | BSD-3-Clause.txt |
| psycopg (binary) | 3.2.3 | LGPL-3.0 | LGPL-3.0.txt |
| httpx | 0.28.1 | BSD-3-Clause | BSD-3-Clause.txt |
| pytest | 8.3.4 | MIT | MIT.txt |
| Python | 3.11 | PSF-2.0 | PSF-2.0.txt |
| PostgreSQL | 16 | PostgreSQL License | PostgreSQL.txt |

Apache-2.0.txt is included for completeness of the bundled license set; no
Apache-2.0 component is required by the task. Dependency versions are pinned
in `environment/requirements.txt`; `SOURCES.csv` records the upstream sources.
