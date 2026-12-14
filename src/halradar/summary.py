"""Weekly Turkish summary.

The LLM only phrases text from the facts JSON. Provider order:
1. Claude, if ANTHROPIC_API_KEY is set and the `anthropic` package is installed
2. Ollama, if a local server answers on OLLAMA_HOST (default http://localhost:11434)
3. A deterministic template (always works, no key needed)

Every number in the generated text must appear in the facts; otherwise the
text is rejected, the model gets one retry with the offending numbers listed,
and after that the template is used.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass

import requests

from .facts import public_facts

CLAUDE_MODEL = os.environ.get("HALRADAR_CLAUDE_MODEL", "claude-opus-5-5")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")

SYSTEM_PROMPT = """Sen İstanbul hal fiyatlarını izleyen bir veri bülteninin editörüsün.
Sana bir haftanın olgularını JSON olarak veriyorum. Bunları okura 120-180 kelimelik,
sade ve akıcı bir Türkçe özet olarak yaz.

Kurallar:
- Yalnızca JSON'daki olguları kullan. Yorum, tahmin ya da neden uydurma.
- Metindeki HER sayı JSON'da yazıldığı biçimiyle aynen geçmeli (ör. "%12,4", "45,50 TL").
  JSON'da olmayan hiçbir sayı yazma; sayıları yuvarlama, toplama ya da hesaplama.
- Hafta adını JSON'daki "hafta" alanından al.
- Başlık, madde işareti ya da markdown kullanma; 2-3 paragraf düz metin yaz.
- Son cümlede kaynağı belirt."""


# ---------------------------------------------------------------- validation

_NUM = re.compile(r"(?<![\w])-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|(?<![\w])-?\d+(?:,\d+)?")


def parse_numbers(text: str) -> list[float]:
    """Numbers in Turkish formatting: '1.234,5' -> 1234.5, '%12,4' -> 12.4."""
    out = []
    for m in _NUM.finditer(text):
        s = m.group(0).replace(".", "").replace(",", ".")
        try:
            out.append(abs(float(s)))
        except ValueError:
            continue
    return out


def _strings(obj) -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)
    else:
        yield str(obj)


def allowed_numbers(facts: dict) -> set[float]:
    allowed: set[float] = set()
    for s in _strings(public_facts(facts)):
        allowed.update(round(n, 4) for n in parse_numbers(s))
    return allowed


def unsupported_numbers(text: str, facts: dict) -> list[float]:
    allowed = allowed_numbers(facts)
    return [n for n in parse_numbers(text) if round(n, 4) not in allowed]


# ---------------------------------------------------------------- providers


@dataclass
class Result:
    text: str
    provider: str
    model: str | None
    attempts: int
    rejected: list[str]


class TemplateProvider:
    name = "template"
    model = None

    def available(self) -> bool:
        return True

    def generate(self, facts: dict, feedback: str | None = None) -> str:
        f = public_facts(facts)
        parts = [
            f"{f['hafta']} haftasında İstanbul halinde fiyatı izlenen {f['karsilastirilan_urun_sayisi']} üründen "
            f"{f['artan_urun_sayisi']} tanesi pahalandı, {f['dusen_urun_sayisi']} tanesi ucuzladı. "
            f"Ortanca ürünün haftalık değişimi {f['medyan_haftalik_degisim']} {f['medyan_yon']} oldu."
        ]
        up, down = f["en_cok_artanlar"], f["en_cok_dusenler"]
        if up:
            items = ", ".join(f"{m['urun']} ({m['degisim']}, {m['fiyat']}/{m['birim']})" for m in up[:3])
            parts.append(f"En çok artanlar: {items}.")
        if down:
            items = ", ".join(f"{m['urun']} ({m['degisim']}, {m['fiyat']}/{m['birim']})" for m in down[:3])
            parts.append(f"En çok düşenler: {items}.")
        if f["anomaliler"]:
            items = ", ".join(f"{a['urun']} ({a['degisim']} {a['yon']})" for a in f["anomaliler"][:3])
            parts.append(f"Ürünün kendi geçmişine göre olağan dışı hareketler: {items}.")
        season = f["mevsimsel_beklenti"]
        if season["urunler"]:
            items = ", ".join(
                f"{s['urun']} ({s['beklenen_mevsimsel_degisim']} {s['yon']})" for s in season["urunler"][:3]
            )
            parts.append(
                f"Geçmiş yılların örüntüsüne göre {season['bu_ay']} ayından {season['gelecek_ay']} ayına "
                f"geçişte belirgin mevsimsel değişim beklenen ürünler: {items}."
            )
        if f["tahminler"]:
            t = f["tahminler"][0]
            parts.append(
                f"Model, {t['urun']} için {t['ufuk_hafta']} hafta sonrasına {t['tahmin']} öngörüyor "
                f"({f['tahmin_araligi']} aralık: {t['aralik_alt']} - {t['aralik_ust']})."
            )
        parts.append(f"Kaynak: {f['kaynak']}.")
        return " ".join(parts)


class ClaudeProvider:
    name = "claude"

    def __init__(self, model: str = CLAUDE_MODEL) -> None:
        self.model = model

    def available(self) -> bool:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return False
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return False
        return True

    def generate(self, facts: dict, feedback: str | None = None) -> str:
        import anthropic

        client = anthropic.Anthropic()
        messages = [{"role": "user", "content": _user_prompt(facts, feedback)}]
        response = client.beta.messages.create(
            model=self.model,
            max_tokens=4000,
            system=SYSTEM_PROMPT,
            messages=messages,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("Claude declined the request")
        return "".join(b.text for b in response.content if b.type == "text").strip()


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str = OLLAMA_MODEL, host: str = OLLAMA_HOST) -> None:
        self.model = model
        self.host = host.rstrip("/")

    def available(self) -> bool:
        try:
            r = requests.get(f"{self.host}/api/tags", timeout=2)
            names = {m.get("name", "") for m in r.json().get("models", [])}
            return r.ok and any(n == self.model or n.startswith(self.model + ":") for n in names)
        except (requests.RequestException, ValueError):
            return False

    def generate(self, facts: dict, feedback: str | None = None) -> str:
        r = requests.post(
            f"{self.host}/api/chat",
            json={
                "model": self.model,
                "stream": False,
                "options": {"temperature": 0.2},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": _user_prompt(facts, feedback)},
                ],
            },
            timeout=300,
        )
        r.raise_for_status()
        return r.json()["message"]["content"].strip()


def _user_prompt(facts: dict, feedback: str | None) -> str:
    body = "Haftanın olguları:\n```json\n" + json.dumps(public_facts(facts), ensure_ascii=False, indent=1) + "\n```"
    if feedback:
        body += "\n\n" + feedback
    return body


def default_providers() -> list:
    choice = os.environ.get("HALRADAR_LLM", "auto").lower()
    providers = {"claude": [ClaudeProvider()], "ollama": [OllamaProvider()], "template": []}
    chain = providers.get(choice, [ClaudeProvider(), OllamaProvider()])
    return [*chain, TemplateProvider()]


def write_summary(facts: dict, providers: list | None = None, max_attempts: int = 2) -> Result:
    rejected: list[str] = []
    for provider in providers or default_providers():
        if not provider.available():
            continue
        feedback = None
        for attempt in range(1, max_attempts + 1):
            try:
                text = provider.generate(facts, feedback)
            except Exception as exc:  # network, quota, refusal: move to next provider
                rejected.append(f"{provider.name}: error {type(exc).__name__}: {exc}")
                break
            bad = unsupported_numbers(text, facts)
            if text and not bad:
                return Result(text, provider.name, provider.model, attempt, rejected)
            shown = ", ".join(f"{b:g}" for b in bad[:10])
            rejected.append(f"{provider.name} attempt {attempt}: unsupported numbers {shown}")
            feedback = (
                f"Önceki metninde JSON'da olmayan sayılar vardı: {shown}. "
                "Bu sayıları kullanmadan, yalnızca JSON'daki sayılarla yeniden yaz."
            )
    raise RuntimeError("no provider produced a valid summary: " + "; ".join(rejected))
