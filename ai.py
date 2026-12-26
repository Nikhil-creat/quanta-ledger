"""LLM router: tries each configured provider in order until one answers."""
import json, os, urllib.request

def _post(url, headers, body):
    req = urllib.request.Request(url, json.dumps(body).encode(),
        {"Content-Type": "application/json", "User-Agent": "quanta-ledger/1.0", **headers})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def groq(key, model, system, user):
    d = _post("https://api.groq.com/openai/v1/chat/completions", {"Authorization": f"Bearer {key}"},
        {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
    return d["choices"][0]["message"]["content"]

def gemini(key, model, system, user):
    d = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key},
        {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": user}]}]})
    return "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])

def anthropic(key, model, system, user):
    d = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"},
        {"model": model, "max_tokens": 1024, "system": system, "messages": [{"role": "user", "content": user}]})
    return "".join(b.get("text", "") for b in d["content"] if b["type"] == "text")

PROVIDERS = {"GROQ": groq, "GEMINI": gemini, "ANTHROPIC": anthropic}

def configured():
    return [(n, f, os.getenv(f"{n}_API_KEY"), os.getenv(f"{n}_MODEL")) for n, f in PROVIDERS.items()
            if os.getenv(f"{n}_API_KEY") and os.getenv(f"{n}_MODEL")]

def complete(system, user):
    for name, call, key, model in configured():
        try:
            text = call(key, model, system, user)
            if text:
                return {"answer": text, "provider": name.lower()}
        except Exception as e:
            print(f"{name} failed:", type(e).__name__, getattr(e, "code", ""))
    return None
