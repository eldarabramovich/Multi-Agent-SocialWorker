from dotenv import load_dotenv
import anthropic
import time
import emoji
from core.utils import output_path
from core.logger import init_db, log_call, log_error, new_run_id

load_dotenv()
client = anthropic.Anthropic(max_retries=3, timeout=180)  # שניות. ברירת המחדל היא 10 דקות
init_db()

MAX_ROUNDS = 5


def run_agent(artist_id, agent_name, model, system, user_message, tools, tool_functions,
              max_tokens=1500, run_id=None, collect=None):
    # collect: רשימה אופציונלית שמקבלת את התוכן של כל סבב, כולל תוצאות חיפוש מסבבים קודמים (pause_turn)
    if run_id is None:
        run_id = new_run_id()
    print(f"run_id: {run_id}")

    messages = [{"role": "user", "content": user_message}]

    for round_num in range(1, MAX_ROUNDS + 1):
        start = time.time()
        try:
            response = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                tools=tools,
                messages=messages,
            )
        except anthropic.APIError as e:
            duration_ms = int((time.time() - start) * 1000)
            log_error(artist_id, agent_name, model, duration_ms, e, run_id)
            print(f"  ERROR: {type(e).__name__}: {e}")
            raise
        duration_ms = int((time.time() - start) * 1000)
        log_call(artist_id, agent_name, model, response, duration_ms, True, run_id)
        print(f"Round {round_num}: stop_reason = {response.stop_reason}")

        if response.stop_reason == "max_tokens":
            print("  WARNING: response was cut off. Consider raising max_tokens")

        messages.append({"role": "assistant", "content": response.content})
        if collect is not None:
            collect.extend(response.content)

        for block in response.content:
            if block.type == "server_tool_use":
                print(f"  Server searched: {block.input.get('query')}")

        if response.stop_reason == "pause_turn":
            continue

        if response.stop_reason != "tool_use":
            return response

        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                print(f"  Model requested tool {block.name}")
                func = tool_functions[block.name]
                result = func(**block.input)
                print(f"  Tool returned: {result}")
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": str(result),
                })

        messages.append({"role": "user", "content": tool_results})

    raise RuntimeError(f"Agent did not finish after {MAX_ROUNDS} rounds")


def count_emojis(text):
    return emoji.emoji_count(text)


COUNT_EMOJIS_TOOL = {
    "name": "count_emojis",
    "description": "סופר כמה אימוג'ים יש בטקסט. השתמש בזה כדי לבדוק טיוטה לפני שאתה מחזיר אותה.",
    "input_schema": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "הטקסט לבדיקה"}
        },
        "required": ["text"],
    },
}


if __name__ == "__main__":
    system = (
        "אתה כותב פוסטים קצרים לאינסטגרם של ראפר ישראלי. "
        "מותר לכל היותר 2 אימוג'ים בפוסט. "
        "לפני שאתה מחזיר פוסט, בדוק אותו עם הכלי count_emojis, ותקן אם צריך."
    )
    response = run_agent(
        artist_id="bason",
        agent_name="loop_demo",
        model="claude-haiku-5-5",
        system=system,
        user_message="כתוב פוסט קצר על הופעה ביום חמישי בתל אביב.",
        tools=[COUNT_EMOJIS_TOOL],
        tool_functions={"count_emojis": count_emojis},
    )
    final_text = "".join(b.text for b in response.content if b.type == "text")
    with open(output_path("output.txt"), "w", encoding="utf-8") as f:
        f.write(final_text)
    print("Final post saved to outputs/output.txt")