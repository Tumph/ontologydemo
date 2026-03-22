# How to Run NarrativeGraph

## Step 1 — Get a Google API Key

1. Go to https://aistudio.google.com/apikey
2. Click **Create API key**
3. Copy the key (looks like `AIzaSy...`)

## Step 2 — Set the API Key

Open your terminal and run:

```bash
export GOOGLE_API_KEY=AIzaSy...your_key_here...
export LLM_PROVIDER=gemini
```

## Step 3 — Start the App

```bash
cd /path/to/ontology
docker compose up --build
```

Wait for it to finish starting. You'll see something like `Uvicorn running on http://0.0.0.0:8000`.

## Step 4 — Open the App

Go to http://localhost:5173 in your browser.

---

That's it. Upload a `.txt` novel file and press go.
