"""Swap the three Gemini chat-model nodes of the agentic workflow for OpenAI chat-model nodes.
Usage: python3 to_openai.py <in.json> <out.json> [--model gpt-5.6-luna] [--no-temperature] [--cred-id ID]
Chat Completions API, request timeout 30 s, at most 1 retry (so an API outage falls back within about a minute)."""
import json, sys
a = sys.argv
inp, out = a[1], a[2]
opt = lambda k, d=None: a[a.index(k) + 1] if k in a else d
MODEL = opt("--model", "gpt-5.6-luna"); NOTEMP = "--no-temperature" in a
CRED = {"openAiApi": {"id": opt("--cred-id", "aerisOpenAiCred01"), "name": "OpenAi account"}}
TIMEOUT_MS, RETRIES = int(opt("--timeout", 30000)), int(opt("--retries", 1))
w = json.load(open(inp))
rename = {}
for n in w["nodes"]:
    if n["type"] != "@n8n/n8n-nodes-langchain.lmChatGoogleGemini":
        continue
    old = n["name"]; temp = n["parameters"].get("options", {}).get("temperature")
    new = old.replace("Google Gemini Chat Model", "OpenAI Chat Model")
    rename[old] = new
    options = {"timeout": TIMEOUT_MS, "maxRetries": RETRIES}
    if temp is not None and not NOTEMP:
        options["temperature"] = temp
    n.update({"name": new, "type": "@n8n/n8n-nodes-langchain.lmChatOpenAi", "typeVersion": 1.3, "credentials": CRED,
              "parameters": {"model": {"__rl": True, "mode": "id", "value": MODEL}, "responsesApiEnabled": False, "options": options}})
assert len(rename) == 3, rename
w["connections"] = {rename.get(k, k): v for k, v in w["connections"].items()}
s = json.dumps(w, indent=2, ensure_ascii=False)
for o, nn in rename.items():   # sticky notes / descriptions mentioning the node names
    s = s.replace(f'"{o}"', f'"{nn}"')
json.dump(json.loads(s), open(out, "w"), indent=2, ensure_ascii=False)
print("wrote", out, "model", MODEL, "temperature", "off" if NOTEMP else "kept", "timeout", TIMEOUT_MS, "retries", RETRIES)
