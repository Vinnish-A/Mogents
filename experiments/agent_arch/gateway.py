from dataclasses import replace
import json
import os
import sys
import types
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
STATE = D / ".state"
STATE.mkdir(exist_ok=True)
os.environ["MOMO_STATE"] = str(STATE)
for k in ("API_KEY", "MODEL", "BASE_URL"):
    os.environ.pop("MOMO_LLM_" + k, None)
# Load the client without starting the game or importing Monet.
pkg = types.ModuleType("arch_client")
pkg.__path__ = [str(ROOT / "mogents")]
sys.modules[pkg.__name__] = pkg

from arch_client.config import load_llm_config  # noqa: E402
from arch_client.llm_client import USER_AGENT, MinimalLLMClient  # noqa: E402

cfg = load_llm_config(os.environ["MOMO_SECRETS_PATH"])


def client(model):
    return MinimalLLMClient(replace(cfg, model=model, timeout_sec=45), pool_size=32)


def models():
    c = client(cfg.model)
    x = c._make_conn()
    x.request(
        "GET",
        c.base_path + "/models",
        headers={"Authorization": "Bearer " + cfg.api_key, "User-Agent": USER_AGENT},
    )
    r = x.getresponse()
    print(cfg.model, r.status)
    if r.status == 200:
        print([i["id"] for i in json.loads(r.read())["data"]])


if __name__ == "__main__":
    models()


class ThinkingClient(MinimalLLMClient):
    def _make_conn(self):
        conn = super()._make_conn()
        send = conn.request

        def request(method, path, body, headers):
            data = json.loads(body)
            data["thinking"] = {"type": "enabled"}
            return send(
                method,
                path,
                body=json.dumps(data, ensure_ascii=False).encode(),
                headers=headers,
            )

        conn.request = request
        return conn
