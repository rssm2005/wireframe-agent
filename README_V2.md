# Dashboard generator (v2)
1. Copy your existing backend/.env into this project. Set GEMINI_API_KEY, BLUEPRINT_GEMINI_MODEL=gemini-3.8-flash,
   GROQ_API_KEY= (empty) and LLM_SEND_SAMPLE_ROWS=false (recommended on the free tier).
2. cd backend && pip install -r requirements.txt && python main.py
3. Open /docs on the address the server prints, run POST /api/v2/dashboard.pptx with {"model_ids":["YOUR_VIEW"]}
   and use "Download file". One CDS view gives one slide (up to 10).
