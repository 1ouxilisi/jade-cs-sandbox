"""本地 LLM 后端（Ollama /api/chat，OpenAI 兼容接口可另扩展）。

只依赖标准库 urllib，不引入额外包；每次调用记录 token 与耗时，方便在报告里如实写成本。
密钥/地址只从环境变量或参数读，不写进仓库。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

DEFAULT_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
DEFAULT_MODEL = os.environ.get("JADE_LLM_MODEL", "qwen3-8b-16k:latest")


@dataclass
class ChatResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    seconds: float


class OllamaBackend:
    """调用本机 Ollama 的 /api/chat。temperature=0 + 固定 seed，尽量可复跑。"""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, model: str = DEFAULT_MODEL,
                 temperature: float = 0.0, seed: int = 42, num_ctx: int = 16384,
                 num_predict: int = 400, think: bool = False, keep_alive: str = "30m",
                 timeout: int = 240):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.seed = seed
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.think = think
        self.keep_alive = keep_alive
        self.timeout = timeout
        # 会话级统计
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.seconds = 0.0

    # ---------- 基础 ----------
    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def health(self) -> dict:
        """返回 {ok, models, error}。"""
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=10) as r:
                data = json.loads(r.read().decode("utf-8"))
            names = [m.get("name") for m in data.get("models", [])]
            return {"ok": self.model in names, "models": names, "error": ""}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "models": [], "error": str(e)}

    def model_info(self) -> dict:
        """尽量拿到参数量/量化/上下文信息，拿不到就返回空。"""
        out: dict = {}
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=10) as r:
                tags = json.loads(r.read().decode("utf-8"))
            for m in tags.get("models", []):
                if m.get("name") == self.model or m.get("model") == self.model:
                    d = m.get("details") or {}
                    out.update({
                        "parameter_size": d.get("parameter_size"),
                        "quantization_level": d.get("quantization_level"),
                        "family": d.get("family"),
                        "context_length": d.get("context_length"),
                    })
                    break
        except Exception:  # noqa: BLE001
            pass
        try:
            data = self._post("/api/show", {"name": self.model})
            d = data.get("details") or {}
            for k, v in (("parameter_size", d.get("parameter_size")),
                         ("quantization_level", d.get("quantization_level")),
                         ("family", d.get("family"))):
                if v and not out.get(k):
                    out[k] = v
        except Exception:  # noqa: BLE001
            pass
        return out

    # ---------- 对话 ----------
    def chat(self, messages: list[dict], fmt: str | None = None) -> ChatResult:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "think": self.think,
            "options": {
                "temperature": self.temperature,
                "seed": self.seed,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
            },
        }
        if fmt:
            payload["format"] = fmt
        t0 = time.time()
        try:
            data = self._post("/api/chat", payload)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"ollama HTTP {e.code}: {body}") from e
        dt = time.time() - t0
        content = ((data.get("message") or {}).get("content") or "").strip()
        pt = int(data.get("prompt_eval_count") or 0)
        ct = int(data.get("eval_count") or 0)
        self.calls += 1
        self.prompt_tokens += pt
        self.completion_tokens += ct
        self.seconds += dt
        return ChatResult(content=content, prompt_tokens=pt, completion_tokens=ct, seconds=dt)

    def stats(self) -> dict:
        return {
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "seconds": round(self.seconds, 1),
        }


def parse_json_object(text: str) -> dict:
    """容错解析：去掉 ```json 包裹，截取第一个 { 到最后一个 }。解析失败返回 {}。"""
    if not text:
        return {}
    s = text.strip()
    if s.startswith("```"):
        s = s.strip("`")
        if s.lower().startswith("json"):
            s = s[4:]
        s = s.strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except Exception:  # noqa: BLE001
        i, j = s.find("{"), s.rfind("}")
        if i != -1 and j > i:
            try:
                obj = json.loads(s[i:j + 1])
                return obj if isinstance(obj, dict) else {}
            except Exception:  # noqa: BLE001
                return {}
        return {}