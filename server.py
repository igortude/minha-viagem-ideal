"""Servidor local: API JSON + interface web, tudo em Python puro."""

from __future__ import annotations

import base64
import hmac
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"

from core import chat, data, export, itinerary, llm, ollama, places, service, settings as settings_store, storage  # noqa: E402

MAX_AUDIO_BYTES = 24 * 1024 * 1024


def parse_multipart(body: bytes, content_type: str) -> dict:
    match = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not match:
        raise service.QueryError("Envio de áudio inválido.")
    boundary = b"--" + match.group(1).encode()
    fields: dict = {}
    for chunk in body.split(boundary):
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        if not chunk or chunk in (b"--", b""):
            continue
        if b"\r\n\r\n" not in chunk:
            continue
        head, data = chunk.split(b"\r\n\r\n", 1)
        head_text = head.decode("latin-1")
        name = re.search(r'name="([^"]+)"', head_text)
        if not name:
            continue
        filename = re.search(r'filename="([^"]*)"', head_text)
        ctype = re.search(r"Content-Type:\s*([^\r\n]+)", head_text, re.I)
        fields[name.group(1)] = {
            "data": data,
            "filename": filename.group(1) if filename else "",
            "content_type": ctype.group(1).strip() if ctype else "",
        }
    return fields


def _ollama_payload(store: dict) -> dict:
    return ollama.status(store.get("ollama_host"))


def _maybe_start_ollama() -> None:
    store = settings_store.load()
    if not store.get("auto_start_ollama") or os.environ.get("MINHAVIAGEM_NO_OLLAMA"):
        return
    if not ollama.installed():
        return
    if ollama.is_running(store.get("ollama_host")):
        models = ollama.tags(store.get("ollama_host")) or []
        print(f"  Ollama: em execução · {len(models)} modelo(s) local(is)")
        return
    result = ollama.start(store.get("ollama_host"), wait_seconds=15)
    print(f"  Ollama: {result['message']}")



def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class Handler(BaseHTTPRequestHandler):
    server_version = "MinhaViagemIdeal/1.0"

    # -- utilidades --------------------------------------------------------
    def _authorized(self) -> bool:
        password = os.environ.get("APP_PASSWORD", "")
        if not password:
            return True
        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(header[6:]).decode("utf-8")
        except Exception:
            return False
        user, _, given = decoded.partition(":")
        expected_user = os.environ.get("APP_USER", "familia")
        return hmac.compare_digest(given, password) and hmac.compare_digest(user, expected_user)

    def _deny(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Passagens da Familia", charset="UTF-8"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self._send_json({"error": "não encontrado"}, 404)
            return

        try:
            size = path.stat().st_size
        except OSError:
            self._send_json({"error": "não encontrado"}, 404)
            return

        mime, _ = mimetypes.guess_type(path.name)
        if path.suffix in (".js", ".mjs"):
            mime = "text/javascript"
        elif path.suffix == ".webmanifest":
            mime = "application/manifest+json"
        mime = mime or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json", "image/svg+xml"):
            mime += "; charset=utf-8"

        is_media = path.parent == WEB / "media"
        cache = "public, max-age=604800, immutable" if is_media else "no-cache"

        start, end = 0, size - 1
        status = 200
        header = (self.headers.get("Range") or "").strip()
        if header.startswith("bytes=") and "," not in header:
            raw = header[6:].split("-", 1)
            try:
                if raw[0]:
                    start = int(raw[0])
                    end = int(raw[1]) if len(raw) > 1 and raw[1] else size - 1
                elif len(raw) > 1 and raw[1]:
                    start = max(size - int(raw[1]), 0)
                else:
                    start = 0
            except ValueError:
                start, end = 0, size - 1
            else:
                end = min(end, size - 1)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206

        length = max(end - start + 1, 0)
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache)
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()

        if self.command == "HEAD":
            return
        try:
            with path.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            raise service.QueryError("Corpo da requisição inválido.")

    def log_message(self, fmt: str, *args) -> None:
        if args and str(args[1]).startswith(("4", "5")):
            sys.stderr.write(f"[{datetime.now():%H:%M:%S}] {fmt % args}\n")

    # -- rotas -------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        if not self._authorized():
            self._deny()
            return
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        try:
            if path == "/api/health":
                self._send_json({"ok": True, "time": datetime.now().isoformat(timespec="seconds")})
                return
            if path == "/api/meta":
                self._send_json(service.meta())
                return
            if path == "/api/settings":
                store = settings_store.load()
                self._send_json({"settings": settings_store.public(store), "ollama": _ollama_payload(store)})
                return
            if path == "/api/ollama/models":
                store = settings_store.load()
                models = ollama.tags(store.get("ollama_host"))
                self._send_json({"running": models is not None, "models": models or []})
                return
            if path == "/api/history":
                origin = (query.get("origin") or [""])[0]
                destination = (query.get("destination") or [""])[0]
                self._send_json({"history": storage.history(origin, destination)})
                return
            if path == "/api/watches":
                self._send_json({"watches": storage.list_watches()})
                return
            if path == "/api/geocode":
                term = (query.get("q") or [""])[0].strip()
                city_id = (query.get("city") or [""])[0]
                near = None
                city = data.BY_ID.get(city_id) if city_id else None
                if city:
                    near = (city["lat"], city["lon"])
                found = places.geocode(term, near) if term else None
                self._send_json({"result": found})
                return
            if path == "/api/itineraries":
                self._send_json({"itineraries": storage.list_itineraries()})
                return
            if path.startswith("/api/itinerary/"):
                rest = path[len("/api/itinerary/"):]
                if rest.endswith("/export.pdf"):
                    itin_id = rest[: -len("/export.pdf")]
                    itin = storage.get_itinerary(itin_id)
                    if not itin:
                        self._send_json({"error": "roteiro não encontrado"}, 404)
                        return
                    try:
                        pdf = export.to_pdf(itin)
                    except RuntimeError as exc:
                        self._send_json({"error": str(exc), "fallback": "print"}, 501)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header(
                        "Content-Disposition",
                        f'attachment; filename="roteiro-{itin["city"]["name"]}-{itin["arrive"]}.pdf"',
                    )
                    self.send_header("Content-Length", str(len(pdf)))
                    self.end_headers()
                    self.wfile.write(pdf)
                    return
                if rest.endswith("/export.html"):
                    itin_id = rest[: -len("/export.html")]
                    itin = storage.get_itinerary(itin_id)
                    if not itin:
                        self._send_json({"error": "roteiro não encontrado"}, 404)
                        return
                    body = export.to_html(itin).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header(
                        "Content-Disposition",
                        f'attachment; filename="roteiro-{itin["city"]["name"]}-{itin["arrive"]}.html"',
                    )
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                itin = storage.get_itinerary(rest)
                if not itin:
                    self._send_json({"error": "roteiro não encontrado"}, 404)
                    return
                self._send_json({"itinerary": itin})
                return
            if path == "/api/export/pdf":
                self._send_json({"available": export.pdf_available()})
                return
            if path in ("/", "/index.html"):
                self._send_file(WEB / "index.html")
                return
            if path.startswith("/api/"):
                self._send_json({"error": "rota não encontrada"}, 404)
                return

            safe = (WEB / path.lstrip("/")).resolve()
            if not str(safe).startswith(str(WEB.resolve())):
                self._send_json({"error": "caminho inválido"}, 403)
                return
            self._send_file(safe)
        except (service.QueryError, itinerary.ItineraryError, places.PlacesError) as exc:
            self._send_json({"error": str(exc)}, 400)
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            self._send_json({"error": f"erro interno: {exc}"}, 500)

    def do_HEAD(self) -> None:  # noqa: N802
        if not self._authorized():
            self._deny()
            return
        path = urlparse(self.path).path
        target = WEB / "index.html" if path in ("/", "/index.html") else (WEB / path.lstrip("/")).resolve()
        if not str(target).startswith(str(WEB.resolve())):
            self._send_json({"error": "caminho inválido"}, 403)
            return
        self._send_file(target)

    def do_POST(self) -> None:  # noqa: N802
        if not self._authorized():
            self._deny()
            return
        path = urlparse(self.path).path
        try:
            if path == "/api/search":
                payload = self._body()
                self._send_json(service.run_search(payload))
                return
            if path == "/api/compare":
                payload = self._body()
                self._send_json(service.compare_search(payload))
                return
            if path == "/api/bus":
                payload = self._body()
                self._send_json(service.bus_search(payload))
                return
            if path == "/api/flex":
                payload = self._body()
                window = payload.get("window", 3)
                self._send_json(service.flex_search(payload, window))
                return
            if path == "/api/watches":
                payload = self._body()
                try:
                    payload.setdefault("last_price", None)
                    watch = storage.add_watch(payload)
                except KeyError as exc:
                    raise service.QueryError(f"Campo obrigatório ausente: {exc}")
                self._send_json({"watch": watch}, 201)
                return
            if path == "/api/trip":
                payload = self._body()
                trip = service.set_trip(payload)
                self._send_json({"trip": trip, "meta": service.meta()})
                return
            if path == "/api/settings":
                payload = self._body()
                saved = settings_store.save(payload)
                self._send_json(
                    {
                        "settings": settings_store.public(saved),
                        "ollama": _ollama_payload(saved),
                    }
                )
                return
            if path == "/api/ollama/start":
                store = settings_store.load()
                result = ollama.start(store.get("ollama_host"), wait_seconds=20)
                self._send_json(result)
                return
            if path == "/api/llm/test":
                payload = self._body()
                saved = settings_store.save(payload)
                provider = settings_store.provider(saved)
                if provider == "openai":
                    result = llm.openai_ping(saved)
                elif provider == "ollama":
                    models = ollama.tags(saved.get("ollama_host"))
                    result = {
                        "ok": models is not None,
                        "message": f"Ollama respondendo · {len(models)} modelo(s)."
                        if models is not None
                        else "Ollama não está respondendo. Clique em “Iniciar Ollama”.",
                    }
                else:
                    result = {"ok": False, "message": "Nenhum provedor de IA selecionado."}
                result["provider"] = provider
                self._send_json(result)
                return
            if path == "/api/itinerary":
                payload = self._body()
                lang = (payload.get("lang") or settings_store.load().get("language") or "pt").lower()
                result = itinerary.build(payload, lang)
                self._send_json({"itinerary": result}, 201)
                return
            if path.startswith("/api/itinerary/") and path.endswith("/refine"):
                itin_id = path[len("/api/itinerary/"): -len("/refine")]
                payload = self._body()
                result = itinerary.refine(itin_id, payload.get("instruction", ""), payload.get("lang"))
                self._send_json({"itinerary": result})
                return
            if path == "/api/chat":
                payload = self._body()
                result = chat.handle(
                    payload.get("message", ""),
                    payload.get("history") or [],
                    payload.get("last_query"),
                )
                self._send_json(result)
                return
            if path == "/api/transcribe":
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0:
                    raise service.QueryError("Nenhum áudio recebido.")
                if length > MAX_AUDIO_BYTES:
                    self._send_json({"error": "Áudio maior que 24 MB."}, 413)
                    return
                body = self.rfile.read(length)
                fields = parse_multipart(body, self.headers.get("Content-Type", ""))
                audio = fields.get("audio")
                if not audio or not audio["data"]:
                    raise service.QueryError("Arquivo de áudio não encontrado no envio.")
                store = settings_store.load()
                provider = settings_store.stt_provider(store)
                if provider == "none":
                    raise service.QueryError(
                        "Transcrição não configurada. Adicione a chave da OpenAI nas configurações ou instale o Whisper local."
                    )
                text = llm.transcribe(
                    store,
                    provider,
                    audio["data"],
                    audio["filename"] or "audio.webm",
                    audio["content_type"],
                )
                self._send_json({"text": text, "provider": provider})
                return
            if path.startswith("/api/watches/") and path.endswith("/check"):
                watch_id = int(path.split("/")[3])
                watches = {w["id"]: w for w in storage.list_watches()}
                watch = watches.get(watch_id)
                if not watch:
                    self._send_json({"error": "alerta não encontrado"}, 404)
                    return
                result = service.run_search(
                    {
                        "origin": watch["origin_id"],
                        "destination": watch["destination_id"],
                        "depart": watch["depart"],
                        "ret": watch["ret"],
                        "adults": watch["adults"],
                        "children": watch["children"],
                        "infants": watch["infants"],
                        "modes": (watch["modes"] or "air").split(","),
                        "cabin": watch["cabin"],
                    }
                )
                storage.update_watch(watch_id, result["summary"]["cheapest"], result["offers"][0]["mode"])
                self._send_json({"watch_id": watch_id, "result": result["summary"]})
                return
            self._send_json({"error": "rota não encontrada"}, 404)
        except llm.LLMError as exc:
            self._send_json({"error": str(exc), "kind": "llm"}, 502)
        except (service.QueryError, itinerary.ItineraryError, places.PlacesError) as exc:
            self._send_json({"error": str(exc)}, 400)
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            self._send_json({"error": f"erro interno: {exc}"}, 500)

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._authorized():
            self._deny()
            return
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/watches/"):
                watch_id = int(path.rsplit("/", 1)[-1])
                removed = storage.delete_watch(watch_id)
                self._send_json({"removed": removed})
                return
            self._send_json({"error": "rota não encontrada"}, 404)
        except ValueError:
            self._send_json({"error": "id inválido"}, 400)
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover
            traceback.print_exc()
            self._send_json({"error": f"erro interno: {exc}"}, 500)


def _free_port(preferred: int) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 20)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("Não encontrei porta livre entre 8765 e 8785.")


def main(argv: list[str] | None = None) -> None:
    argv = argv or sys.argv[1:]
    no_browser = "--no-browser" in argv
    preferred = int(os.environ.get("PORT", "8765"))
    for i, arg in enumerate(argv):
        if arg == "--port" and i + 1 < len(argv):
            preferred = int(argv[i + 1])

    load_env()
    storage.init()
    port = _free_port(preferred)

    bind_host = os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
    if bind_host == "0.0.0.0" and not os.environ.get("APP_PASSWORD") and os.environ.get("ALLOW_INSECURE") != "1":
        print("  ⚠️  HOST=0.0.0.0 sem APP_PASSWORD definido — mantendo em 127.0.0.1 por segurança.")
        print("      Defina APP_PASSWORD no .env para expor na rede/VPS.")
        bind_host = "127.0.0.1"

    server = ThreadingHTTPServer((bind_host, port), Handler)
    url = f"http://localhost:{port}"

    store = settings_store.load()
    provider = settings_store.provider(store)
    stt = settings_store.stt_provider(store)
    model = store.get("ollama_model") if provider == "ollama" else store.get("openai_model")
    print()
    print("  ✈️  Minha Viagem Ideal")
    print(f"  Aberto em: {url}")
    print(f"  IA: {provider or 'desligada'}{f' ({model})' if model and provider != 'none' else ''} · voz: {stt}")
    print("  (Ctrl+C para encerrar)")
    print()

    threading.Thread(target=_maybe_start_ollama, daemon=True).start()

    if not no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Encerrado.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
