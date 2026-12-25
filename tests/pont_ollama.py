"""Pont d'essai : fait parler l'API d'Ollama (/api/chat, /api/tags, /api/ps, /api/generate, /api/version) à un
llama-server de llama.cpp. Sert à mesurer de VRAIS modèles locaux là où Ollama ne s'installe pas (conteneur sans
carte graphique). La justesse est comparable (même modèle, même gabarit de conversation) ; la VITESSE ne l'est pas.

    llama-server -m modele.gguf --jinja -c 8192 --port 8081 &
    python tests/pont_ollama.py [port_llama=8081] [port_ollama=11434] [nom=modele]
"""
from __future__ import annotations

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

LLAMA = f"http://127.0.0.1:{sys.argv[1] if len(sys.argv) > 1 else 8081}"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 11434
NOM = sys.argv[3] if len(sys.argv) > 3 else "modele"
OPTIONS = {"temperature": "temperature", "top_p": "top_p", "top_k": "top_k", "min_p": "min_p", "num_predict": "max_tokens",
           "presence_penalty": "presence_penalty", "repeat_penalty": "repeat_penalty", "seed": "seed"}


def vers_openai(body: dict) -> dict:
    """Messages et réglages d'Ollama -> /v1/chat/completions."""
    messages, attente, n = [], [], 0
    for m in body.get("messages") or []:
        m2 = {"role": m["role"], "content": m.get("content") or ""}
        if m.get("tool_calls"):
            attente = []
            m2["tool_calls"] = []
            for c in m["tool_calls"]:
                n += 1
                attente.append(f"c{n}")
                m2["tool_calls"].append({"id": f"c{n}", "type": "function", "function": {
                    "name": c["function"]["name"],
                    "arguments": json.dumps(c["function"].get("arguments") or {}, ensure_ascii=False)}})
        if m.get("thinking"):
            m2["reasoning_content"] = m["thinking"]
        if m["role"] == "tool":
            m2["tool_call_id"] = attente.pop(0) if attente else "c0"
        messages.append(m2)
    out = {"messages": messages, "stream": bool(body.get("stream", True)), "cache_prompt": True}
    if body.get("tools"):
        out["tools"] = body["tools"]
    think = body.get("think")
    if think is not None:
        out["chat_template_kwargs"] = {"enable_thinking": bool(think)}
        if isinstance(think, str):
            out["chat_template_kwargs"]["reasoning_effort"] = think
    for k, v in (body.get("options") or {}).items():
        if k in OPTIONS:
            out[OPTIONS[k]] = v
    if body.get("format") == "json":
        out["response_format"] = {"type": "json_object"}
    elif isinstance(body.get("format"), dict):
        out["response_format"] = {"type": "json_schema", "json_schema": {"name": "r", "schema": body["format"]}}
    if out["stream"]:
        out["stream_options"] = {"include_usage": True}
    return out


def outils(calls: dict | list) -> list:
    rendu = []
    for c in (calls.values() if isinstance(calls, dict) else calls):
        f = c["function"]
        try:
            a = json.loads(f.get("arguments") or "{}")
        except ValueError:
            a = {}
        rendu.append({"function": {"name": f["name"], "arguments": a}})
    return rendu


def mesures(t: dict, t0: float) -> dict:
    return {"done": True, "total_duration": int((time.time() - t0) * 1e9), "load_duration": 0,
            "prompt_eval_count": int(t.get("prompt_n") or 0) + int(t.get("cache_n") or 0),
            "prompt_eval_duration": int(float(t.get("prompt_ms") or 0) * 1e6),
            "eval_count": int(t.get("predicted_n") or 0),
            "eval_duration": int(float(t.get("predicted_ms") or 0) * 1e6)}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        m = [{"name": NOM, "model": NOM, "size": 1, "size_vram": 1, "details": {}}]
        self._json({"version": "0.40.0"} if self.path == "/api/version" else {"models": m})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            return self._json({"capabilities": ["completion", "tools", "thinking"], "details": {}, "model_info": {}})
        if self.path == "/api/generate":
            return self._json({"response": "", "done": True})
        if self.path != "/api/chat":
            return self._json({"error": "inconnu"}, 404)
        t0, req = time.time(), vers_openai(body)
        r = requests.post(LLAMA + "/v1/chat/completions", json=req, stream=req["stream"], timeout=3600)
        if r.status_code >= 400:
            return self._json({"error": r.text[:500]}, r.status_code)
        if not req["stream"]:
            d = r.json()
            m = d["choices"][0]["message"]
            msg = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("reasoning_content"):
                msg["thinking"] = m["reasoning_content"]
            if m.get("tool_calls"):
                msg["tool_calls"] = outils(m["tool_calls"])
            return self._json({"model": NOM, "message": msg, **mesures(d.get("timings") or {}, t0)})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()

        def ligne(d):
            self.wfile.write((json.dumps({"model": NOM, **d}, ensure_ascii=False) + "\n").encode())
            self.wfile.flush()
        calls, temps = {}, {}
        for raw in r.iter_lines():
            if not raw.startswith(b"data: ") or raw == b"data: [DONE]":
                continue
            d = json.loads(raw[6:])
            if d.get("error"):
                return ligne({"error": str(d["error"])})
            temps = d.get("timings") or temps
            for ch in d.get("choices") or []:
                de = ch.get("delta") or {}
                if de.get("reasoning_content"):
                    ligne({"message": {"role": "assistant", "content": "", "thinking": de["reasoning_content"]}, "done": False})
                if de.get("content"):
                    ligne({"message": {"role": "assistant", "content": de["content"]}, "done": False})
                for c in de.get("tool_calls") or []:
                    e = calls.setdefault(c.get("index", 0), {"function": {"name": "", "arguments": ""}})
                    f = c.get("function") or {}
                    e["function"]["name"] += f.get("name") or ""
                    e["function"]["arguments"] += f.get("arguments") or ""
        fin = {"role": "assistant", "content": ""}
        if calls:
            fin["tool_calls"] = outils(calls)
        ligne({"message": fin, **mesures(temps, t0)})


if __name__ == "__main__":
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
