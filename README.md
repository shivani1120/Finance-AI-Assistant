# Finance AI Assistant

A portfolio project that lets you upload a financial report and ask questions about it. The app searches the report for relevant passages and uses an AI model to write an answer with sources.

This repository includes a web app and a backend API. Sign in, upload financial reports, ask questions, and inspect the report passages used to answer them. The API's interactive page is still available at `/docs`.

## What it can do

- Create accounts and sign in with a password.
- Upload text-based PDF reports.
- Find relevant report passages using semantic search.
- Answer questions using retrieved passages and show the sources.
- Compare 2–5 of your reports for key figures, operating margin, and year-over-year revenue growth.
- Show a source quote and report page for each extracted figure.
- Keep each user's documents and chat history separate.
- Apply basic checks to questions, documents, and answers.

## Screenshots

These screenshots show a local browser run using fictional Demo Holdings reports. All company figures are made up for demonstration; they are not real financial data.

| Sign in | Upload a PDF | Import a public report link |
| --- | --- | --- |
| ![Sign in screen](docs/screenshots/01-sign-in.png) | ![Upload a PDF](docs/screenshots/02-upload-file.png) | ![Import a report by link](docs/screenshots/03-upload-link.png) |

| Ask a question and inspect its cited sources | Search report passages | Compare two annual reports |
| --- | --- | --- |
| ![Grounded answer with source excerpts](docs/screenshots/04-grounded-chat.png) | ![Matching report passages](docs/screenshots/05-search-passages.png) | ![Financial report comparison](docs/screenshots/06-report-comparison.png) |

## Feature status

| Feature | Status |
| --- | --- |
| Register, sign in, and keep each account's reports and history private | Implemented |
| Upload text-based PDF reports or import supported public Reliance PDF links | Implemented |
| Search report passages and ask questions with page references and source excerpts | Implemented |
| Compare 2–5 reports, with source quotes and selected calculated metrics | Implemented; check extracted figures against the report |
| Admin role management | Implemented in the protected API; there is no admin screen in the website |
| Hybrid retrieval and optional reranking | Available as configuration; vector search is the default |
| Share a report with selected users or teams | Not implemented |
| Read scanned PDFs with OCR or interpret charts and images | Not implemented |
| Continue multi-turn conversations with memory | Not implemented; saved questions are separate items |
| Measured retrieval, answer, and extraction quality | Not yet measured; the checked-in labeled evaluation files are empty |

## How it works

1. Upload a PDF and add details such as company and year.
2. The API extracts the text and splits it into smaller pieces.
3. FastEmbed turns each piece into a vector, which Chroma stores for search.
4. Ask a question. Chroma finds related passages and the chat model uses them to write an answer.
5. The API returns the answer and its sources.

Use **Compare reports** in the website to select two to five of your reports. The app tries to extract revenue, operating profit, net income, operating cash flow, and total debt. It calculates operating margin and, for annual reports from the same company with matching currency and units, year-over-year revenue growth. Each extracted number is shown with a quote and page from its report. Figures that cannot be matched back to clear source text are left blank.

PostgreSQL stores accounts and chat history. Docker Compose starts the API, PostgreSQL, and Chroma together.

## Run it on your computer

You need Docker Desktop and a Groq API key. The default embedding model runs locally through FastEmbed, so you do not need an OpenAI key for embeddings. Docker builds the website and API together.

1. Copy the example settings file:

   ```bash
   cp .env.example .env
   ```

2. Generate a private key for signing login tokens:

   ```bash
   openssl rand -hex 32
   ```

   Copy the result into `JWT_SECRET_KEY` in `.env`. Add your Groq key to `GROQ_API_KEY` in that same file. Keep `.env` private; it is excluded from Git.

3. Build and start the services:

   ```bash
   docker compose up --build
   ```

   FastEmbed downloads its model the first time you upload a document or search. This can make that first request take longer.

4. Open [http://localhost:8000](http://localhost:8000) to use the website. Open [http://localhost:8000/docs](http://localhost:8000/docs) to try the API directly, or [http://localhost:8000/health](http://localhost:8000/health) to check the API.

Press `Control+C` to stop the services. Run `docker compose down` to stop and remove their containers while keeping saved data. **`docker compose down -v` also deletes the local database, Chroma vectors, and uploaded PDFs.**

## Use the website

1. Open the site at `http://localhost:8000`.
2. Register an account and sign in.
3. Upload a text-based PDF report and add its company and year, or paste a public PDF link from `www.ril.com`. For Reliance links, the app fills in the company and detects the year from the filename.
4. Ask a question. The answer can show matching report pages and passages when available.
5. Use **Recent questions** to reopen a previous saved question and answer.

The site talks to the same FastAPI backend and uses its existing authentication and data. The backend stores individual question-and-answer records, not multi-turn conversation threads.

## Try the API

In `/docs`:

1. Use `POST /auth/register` to create an account.
2. Click **Authorize** and sign in with that email and password.
3. Use `POST /documents/upload` to upload a PDF and add its company and year.
   Or use `POST /documents/import-url` with a public Reliance PDF URL. Company, year, and report type are optional; defaults are supplied when they can be inferred.
4. Use `POST /chat` to ask a question about your report, or `POST /retrieval/search` to see matching passages without an AI-generated answer.

Protected endpoints require you to sign in. Each account can search only its own uploaded documents.

## Main endpoints

| Endpoint | What it does |
| --- | --- |
| `GET /health` | Checks the API. Returns a status. |
| `POST /auth/register` | Creates an account from email and password. Returns `id`, `email`, and `role`. |
| `POST /auth/token` | Signs in using form fields `username` (email) and `password`. Returns `access_token`, `token_type`, and `expires_in`. |
| `GET /auth/me` | Returns the signed-in user's `id`, `email`, and `role`. |
| `POST /documents/upload` | Uploads a PDF plus `company`, `document_type`, and optional `reporting_year`. Returns document details and `chunk_count`. |
| `POST /documents/import-url` | Downloads and indexes a public HTTPS PDF from `www.ril.com`. Only `url` is required; company, year, and report type can be provided to override the inferred defaults. |
| `POST /retrieval/search` | Accepts `question`, optional filters and `top_k`. Returns matching passage records including `content`, filename, page, and ranking scores. |
| `POST /chat` | Accepts the same question format. Returns `answer` and source references (`filename`, page, and chunk IDs). |
| `GET /analysis/documents` | Lists reports available to the signed-in user for comparison. |
| `POST /analysis/compare` | Extracts and compares figures from 2–5 owned reports, with source quotes and pages. |
| `GET /history` | Returns saved question-and-answer items with timestamps and sources. |
| `/admin/users` | Lets an administrator view accounts and change roles. |

Requests to protected endpoints use `Authorization: Bearer <access_token>`. Chat responses do not include passage excerpts; the UI looks them up through `/retrieval/search` when possible. The backend does not currently provide conversation IDs, ticket escalation, or feedback endpoints, so those are not represented as working features in this UI.

## Models and settings

- **Embeddings:** FastEmbed with `BAAI/bge-small-en-v1.5` by default. It runs locally and needs no embedding API key.
- **Chat:** Groq by default. Set `GROQ_API_KEY` in `.env`.
- **Other embedding options:** Jina and OpenAI are available. Their APIs receive the text being embedded and may have usage limits or charges. Configure their keys in the server environment; do not put secrets in GitHub.

Settings such as chunk size, upload size, and model provider are in `.env.example`. Make local changes in `.env`, which is ignored by Git.

## Evaluation

The evaluation data must be labeled by a person against the source reports. The checked-in `eval/questions.csv` and `eval/extraction_labels.csv` contain headers only; `eval/questions.sample.csv` shows five explicitly marked placeholders and is not an evaluation dataset. No accuracy or latency benchmark has been measured yet.

After adding hand-checked labels, run the scripts from the repository root:

```bash
python -m eval.run_retrieval_eval --user-id YOUR_USER_ID
python -m eval.run_answer_eval --user-id YOUR_USER_ID
python -m eval.run_extraction_eval --user-id YOUR_USER_ID
```

Answer evaluation invokes the configured chat model for answers and judge calls, which can use provider quota or incur cost. Retrieval evaluation measures hit rate at 1, 3, 5, and 10 only for answerable questions, requiring both the expected report filename and a labeled page. MRR uses the first result matching that report and page. Average retrieval latency includes all questions. Answer evaluation checks citation IDs and performs a simple figure/term support check, then asks the configured model for a strict correctness label. It exports up to 20 seeded judge results to `eval/results/answer/manual_review.csv`; fill in `manual_label` and rerun answer evaluation to calculate judge/human agreement. The script preserves manual labels and notes. These automatic checks are signals for review, not proof that a passage entails a claim. Extraction evaluation uses a default relative numeric tolerance of 1% and separately reports blanks and wrong confident values.

Current results:

| Configuration | hit@1 | hit@5 | MRR | Answer correctness | Refusal accuracy | p50 latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured | not yet measured |

To compare configurations, copy `eval/experiments.sample.yaml` to `eval/experiments.yaml`, replace the owner ID, and list the configurations you want to run. Before each chunk-size configuration, re-index the labeled reports with those chunk settings; the runner searches the corresponding separate Chroma collection but does not silently rebuild report vectors.

```bash
python -m eval.run_experiments --config eval/experiments.yaml
```

Real run artifacts, including the shared `eval/results/results.md` table, are written under `eval/results/`. They are ignored by Git so generated outputs and report data are not committed. The table is written only after running the experiment script against labeled data; until then all results are **not yet measured**.

## Design decisions

- **Chroma** stores and searches the chunk vectors already used by the application. The current collection remains in use for the current default embedding and chunk settings.
- **Hybrid retrieval** combines vector and BM25 rankings with Reciprocal Rank Fusion. A small BM25Okapi-style scorer runs over the already user-filtered Chroma chunks, avoiding a second search database or an additional runtime dependency. Vector-only remains the default. Set `RETRIEVAL_MODE=hybrid` to enable it.
- **Optional reranking** uses FastEmbed's cross-encoder support. Set `RERANKER=none` (default) or a supported model name, and adjust `RERANK_TOP_N`.
- **Chunk experiments use separate Chroma collections** named from the configured collection, embedding provider/model, chunk size, and overlap. The current default uses the existing collection name to preserve indexed vectors. Re-index documents after changing chunks or embedding models.
- **User isolation** is applied in Chroma filters before vector lookup and before BM25 loads its candidate text. The evaluation scripts also require the owner user ID for the same reason.
- **LangGraph is used** to orchestrate chat input checks, intent classification, retrieval, document safety, context construction, answer generation, and output validation. It is part of the running chat flow, not a planned feature.

The CI workflow runs backend pytest checks and frontend tests/build on pushes to `main` and pull requests. Tests mock model calls and do not call external AI APIs.

## Current limitations

- Only PDFs with selectable text are supported. Scanned PDFs need OCR, which is not included.
- Complex financial tables may not extract cleanly.
- Financial figure extraction is an early feature. Report layouts vary, so review the shown source quote and page; blank values mean the app could not verify a clear figure.
- The app does not yet include email verification, password reset, or request rate limiting.
- Registration checks the email format and domain's mail DNS records, but it does not verify mailbox ownership with a confirmation email.
- Use public or sample reports for a portfolio demo. Do not expose the API publicly with real financial documents until access limits, HTTPS, data retention, and backups are configured.
- If you change the embedding model, use a new Chroma collection and upload the PDFs again. Vectors from different models cannot be mixed.
- Retrieval, answer, and extraction quality are not yet measured because no manually labeled evaluation dataset has been supplied.

## Frontend development

The React, TypeScript, and Tailwind source is in `frontend/`. `frontend/.env.example` shows the optional API origin setting. You need Node.js 22 or newer to run the frontend development server outside Docker.

```bash
cd frontend
npm install
npm run dev
```

The Vite server runs at `http://localhost:5173` and forwards API requests to FastAPI at `http://localhost:8000`. Start the backend separately with `docker compose up` from the repository root. To run frontend checks and create production assets, use `npm test` and `npm run build` from `frontend/`; Docker runs these checks when building the production image.

## Tech used

React, TypeScript, Tailwind CSS, Vite, Python, FastAPI, LangChain, FastEmbed, Groq, Chroma, PostgreSQL, SQLAlchemy, LangGraph, and Docker Compose.
