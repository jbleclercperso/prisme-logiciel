"""Serveur MCP de Jarvis : ses outils offerts à Hermes Agent (protocole MCP, transport HTTP, machine seule).

Hermes le déclare dans son config.yaml (mcp_servers.jarvis.url) et voit les outils sous le nom mcp_jarvis_<outil>.
Seuls les outils listés dans hermes.outils sont offerts ; un outil délicat (supprimer, e-mail, PowerShell…)
demande toujours l'accord de l'utilisateur par la voix ou l'écran de Jarvis ; sans personne pour répondre, refus."""
from __future__ import annotations

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .tools import registry

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
# jamais offerts à Hermes : ils le rappelleraient lui-même, changent Jarvis, ou lui retireraient son modèle
JAMAIS = {"confier_a_hermes", "hermes", "renfort_claude", "lancer_mission", "lancer_travail", "travaux",
          "creer_extension", "extensions", "planifier", "regle", "apprendre_procedure", "proposition_procedure",
          "reglages", "oublier", "profil_modele", "liberer_carte_graphique", "alimentation", "projet"}
DEFAUT = ["ouvrir_application", "fermer_application", "ouvrir_fichier", "ouvrir_url", "volume", "media",
          "chercher_index", "chercher_fichiers", "chercher_web", "repondre_web", "lire_page_web", "meteo", "se_souvenir",
          "memoriser", "agenda", "contacts", "taches", "lire_emails", "envoyer_email", "capture_ecran",
          "interface", "afficher", "infos_systeme", "refaire", "blender"]

_server: ThreadingHTTPServer | None = None
_lock = threading.Lock()
calls: list[dict] = []          # derniers appels reçus (suivi, essais)


def offered(config: dict) -> list[registry.Tool]:
    """Les outils offerts à Hermes : hermes.outils (liste de noms, ou « tous »), moins ceux qui ne le sont jamais."""
    wanted = (config.get("hermes") or {}).get("outils") or DEFAUT
    if isinstance(wanted, str):
        names = list(registry.TOOLS) if wanted.strip().lower() in ("tous", "tout", "all", "*") else \
            [n.strip() for n in wanted.split(",")]
    else:
        names = [str(n) for n in wanted]
    return [registry.TOOLS[n] for n in sorted(set(names)) if n in registry.TOOLS and n not in JAMAIS]


def sensitive(t: registry.Tool) -> bool:
    from .tools.travaux import SENSIBLES
    return t.name in SENSIBLES


def call(config: dict, name: str, args: dict | None) -> tuple[list[dict], bool]:
    """Exécute un outil pour Hermes. Renvoie (contenu MCP, erreur)."""
    allowed = {t.name: t for t in offered(config)}
    t = allowed.get(name)
    if t is None:
        return [{"type": "text", "text": f"ERREUR : outil inconnu ou non offert : {name}."}], True
    args = dict(args or {})
    with _lock:
        calls.append({"outil": name, "arguments": args})
        del calls[:-50]
    core = registry.runtime.core
    if core is not None:
        try:
            core._on_tool(name, args)
        except Exception:
            pass
    if sensitive(t) and not t.confirm:          # délicat sans question propre : accord demandé ici
        short = ", ".join(f"{k} = {str(v)[:60]}" for k, v in args.items())
        try:
            yes = bool(registry.runtime.confirm(f"Hermes veut utiliser {name} ({short}). D'accord ?"))
        except Exception:
            yes = False
        if not yes:
            return [{"type": "text", "text": "Action annulée : il a refusé."}], True
    registry.forcer.on = True                   # les questions prévues par l'outil sont posées, même réglées « coupées »
    try:
        result = registry.execute(name, args)
    finally:
        registry.forcer.on = False
    if isinstance(result, dict):
        content = [{"type": "text", "text": str(result.get("text") or "OK")}]
        if result.get("image_b64"):
            content.append({"type": "image", "data": result["image_b64"],
                            "mimeType": result.get("media_type") or "image/png"})
        text = content[0]["text"]
    else:
        text = str(result)
        content = [{"type": "text", "text": text}]
    return content, text.startswith(("ERREUR", "Action annulée"))


def handle(config: dict, msg: dict) -> dict | None:
    """Une requête JSON-RPC du protocole MCP. None pour une notification (pas de réponse)."""
    method, mid = msg.get("method"), msg.get("id")
    if mid is None or not isinstance(method, str):
        return None

    def ok(result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    params = msg.get("params") or {}
    if method == "initialize":
        asked = str(params.get("protocolVersion") or "")
        return ok({"protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "jarvis", "version": __version__},
                   "instructions": "Outils de Jarvis sur ce PC : logiciels, volume, documents indexés, mémoire, "
                                   "agenda, e-mails, recherche web."})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [{"name": t.name, "description": t.description, "inputSchema": registry.schema(t)}
                             for t in offered(config)]})
    if method == "tools/call":
        content, error = call(config, str(params.get("name") or ""), params.get("arguments"))
        return ok({"content": content, "isError": error})
    if method in ("resources/list", "prompts/list", "resources/templates/list"):
        return ok({method.split("/")[0] if "templates" not in method else "resourceTemplates": []})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"méthode inconnue : {method}"}}


def _handler(config: dict, secret: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a) -> None:
            pass

        def _send(self, code: int, body: bytes = b"", kind: str = "application/json") -> None:
            self.send_response(code)
            if body:
                self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _allowed(self) -> bool:
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                return False
            origin = self.headers.get("Origin")
            if origin and not origin.startswith(("http://127.0.0.1", "http://localhost")):
                return False                    # une page web ne doit pas pouvoir appeler les outils
            given = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
            return bool(secret) and hmac.compare_digest(given.encode(), secret.encode())

        def do_POST(self) -> None:
            if not self._allowed():
                return self._send(401, b'{"error":"cle refusee"}')
            try:
                msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
            except ValueError:
                return self._send(400, b'{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"JSON invalide"}}')
            batch = msg if isinstance(msg, list) else [msg]
            answers = [a for a in (handle(config, m) for m in batch if isinstance(m, dict)) if a is not None]
            if not answers:
                return self._send(202)
            out = answers if isinstance(msg, list) else answers[0]
            self._send(200, json.dumps(out, ensure_ascii=False).encode("utf-8"))

        def do_GET(self) -> None:               # pas de flux poussé par le serveur
            self._send(405 if self._allowed() else 401)

        def do_DELETE(self) -> None:
            self._send(200 if self._allowed() else 401)
    return Handler


def port(config: dict) -> int:
    return int((config.get("hermes") or {}).get("mcp_port") or 8765)


def url(config: dict) -> str:
    return f"http://127.0.0.1:{port(config)}/mcp"


def start(config: dict, secret: str | None = None) -> bool:
    """Lance le serveur (fil de fond). Sans clé locale (Hermes pas installé), il ne démarre pas."""
    global _server
    if _server is not None:
        return True
    if secret is None:
        from . import hermes
        secret = hermes.key()
    if not secret:
        return False
    try:
        _server = ThreadingHTTPServer(("127.0.0.1", port(config)), _handler(config, secret))
    except OSError as e:
        print(f"[mcp] port {port(config)} indisponible : {e}")
        return False
    _server.daemon_threads = True
    threading.Thread(target=_server.serve_forever, daemon=True, name="mcp-jarvis").start()
    return True


def stop() -> None:
    global _server
    if _server is not None:
        _server.shutdown()
        _server.server_close()
        _server = None
