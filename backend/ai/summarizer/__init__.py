import json
from groq import Groq
from flask import current_app

SYSTEM_PROMPT = """You analyze meeting transcripts for a meeting-summarization product.

Given a raw transcript, return ONLY a valid JSON object (no markdown, no code fences, no extra text) with exactly these keys:

{
  "summary": "a 3-5 sentence executive summary of the meeting",
  "key_points": ["short bullet point", "..."],
  "decisions": ["decision that was made", "..."],
  "action_items": [{"text": "what needs to be done", "owner": "person's name or null", "due_date": "date mentioned or null"}],
  "risks": ["risk or blocker mentioned", "..."]
}

If a category has nothing relevant, return an empty array for it. Do not invent information not present in the transcript."""


def summarize_transcript(transcript_text):
    client = Groq(api_key=current_app.config["GROQ_API_KEY"])
    response = client.chat.completions.create(
        model=current_app.config["GROQ_CHAT_MODEL"],
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": transcript_text},
        ],
        temperature=0.3,
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content
    return json.loads(content)
