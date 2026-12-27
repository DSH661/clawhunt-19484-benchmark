# Third-party dependencies

All dependencies are fetched from PyPI / npm at install time; none are
vendored into this package.

## Backend (`task/initial/requirements.txt`)

| Package | Version pin | Licence | Purpose |
|---------|-------------|---------|---------|
| fastapi | 0.115.6 | MIT | Web framework |
| uvicorn | 0.34.0 | BSD-3-Clause | ASGI server |
| sqlalchemy | 2.0.36 | MIT | ORM |
| psycopg | 3.2.3 | LGPL-3.0 | PostgreSQL driver |
| pydantic | 2.10.4 | MIT | Validation |
| python-multipart | 0.0.20 | Apache-2.0 | Form parsing (reserved) |

## Backend test dependencies (`requirements-dev.txt`)

| Package | Version pin | Licence | Purpose |
|---------|-------------|---------|---------|
| pytest | 8.3.4 | MIT | Test runner |
| httpx | 0.28.1 | BSD-3-Clause | Test HTTP client |

## Frontend (`task/initial/frontend/package.json`)

| Package | Version | Licence | Purpose |
|---------|---------|---------|---------|
| react / react-dom | ^18.3.1 | MIT | UI library |
| vite | ^5.4.11 | MIT | Build tool |
| @vitejs/plugin-react | ^4.3.4 | MIT | Vite React plugin |
| typescript | ~5.6.2 | Apache-2.0 | Type checking |
| @types/react / @types/react-dom | ^18.3.x | MIT | Type definitions |

## Verifier (`verifier/requirements.txt`)

| Package | Version pin | Licence | Purpose |
|---------|-------------|---------|---------|
| psycopg | 3.2.3 | LGPL-3.0 | Database access |
| httpx | 0.28.1 | BSD-3-Clause | HTTP client |
| playwright | 1.49.x | Apache-2.0 | Browser E2E checks |

None of these dependencies imposes restrictions on the use of this package
for AI training, evaluation or rewriting.
