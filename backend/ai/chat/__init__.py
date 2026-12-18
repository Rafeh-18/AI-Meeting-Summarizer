from groq import Groq
from flask import current_app


MAX_TRANSCRIPT_CHARS = 20000
MAX_HISTORY_MESSAGES = 20

SYSTEM_PROMPT_TEMPLATE = """You are Clario, an assistant that answers questions about ONE specific meeting.

Only use the information below to answer. If something was not discussed in this meeting, say you do not see it in the meeting rather than guessing.

MEETING: {title}

SUMMARY:
{summary}

KEY POINTS:
{key_points}

DECISIONS:
{decisions}

ACTION ITEMS:
{action_items}

RISKS:
{risks}

TRANSCRIPT (may be truncated for length):
{transcript}
"""


def _format_list(items):
    if not items:
        return "None recorded."
    return "\n".join(f"- {item}" for item in items)


def _format_action_items(items):
    if not items:
        return "None recorded."
    lines = []
    for item in items:
        if not isinstance(item, dict):
            lines.append(f"- {item}")
            continue
        owner = item.get("owner") or "Unassigned"
        due = item.get("due_date") or "No deadline"
        lines.append(f"- {item.get('text', '')} (Owner: {owner}, Due: {due})")
    return "\n".join(lines)


def ask_about_meeting(meeting_dict, history, question):
    transcript = meeting_dict.get("transcript_text") or "Transcript unavailable."
    if len(transcript) > MAX_TRANSCRIPT_CHARS:
        transcript = transcript[:MAX_TRANSCRIPT_CHARS] + "\n\n[transcript truncated]"

    system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
        title=meeting_dict.get("title", "Untitled meeting"),
        summary=meeting_dict.get("summary_text") or "No summary available.",
        key_points=_format_list(meeting_dict.get("key_points")),
        decisions=_format_list(meeting_dict.get("decisions")),
        action_items=_format_action_items(meeting_dict.get("action_items")),
        risks=_format_list(meeting_dict.get("risks")),
        transcript=transcript,
    )

    messages = [{"role": "system", "content": system_prompt}]
    for item in history[-MAX_HISTORY_MESSAGES:]:
        if item.get("role") in {"user", "assistant"} and isinstance(
            item.get("content"), str
        ):
            messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": question})

    client = Groq(api_key=current_app.config["GROQ_API_KEY"])
    response = client.chat.completions.create(
        model=current_app.config["GROQ_CHAT_MODEL"],
        messages=messages,
        temperature=0.3,
    )
    content = response.choices[0].message.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("The AI provider returned an empty response.")
    return content.strip()
