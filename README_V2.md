# Dashboard generator (v2)
1. Copy your existing backend/.env into this project. Set GEMINI_API_KEY, BLUEPRINT_GEMINI_MODEL=gemini-3.8-flash,
   GROQ_API_KEY= (empty) and LLM_SEND_SAMPLE_ROWS=false (recommended on the free tier).
2. cd backend && pip install -r requirements.txt && python main.py
3. Open /docs on the address the server prints, run POST /api/v2/dashboard.pptx with {"model_ids":["YOUR_VIEW"]}
   and use "Download file". One CDS view gives one slide (up to 10).

# CDS dashboard workflow
1. Start the API (`cd backend && python main.py`) and the web app (`cd frontend && npm install && npm run dev`).
2. Pick a CDS view, then choose Analyze. The API reads up to 20 actual records and creates 80 synthetic
   records from them: 40 for the current year and 40 for the prior year, over the same months.
3. The LLM gets the model metadata (dimensions and measures) and the 80 synthetic records with neutral codes
   (V1, V2...). Actual SAP records are never sent. It returns 5-6 KPIs, 5 charts and the input filters.
   If it returns fewer, or no key is set, metadata rules fill the gap, and the dashboard footer says how many.
4. The dashboard compares the current year with the prior year on every KPI and chart. All figures are
   illustrative. "Download PPT" saves the same view as a slide with native, editable charts.

Tests: `cd backend && python -m pytest -q` and `cd frontend && npm test`.
