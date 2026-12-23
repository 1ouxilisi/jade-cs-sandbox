"""公开数据加载：JDDC 意图基准 + 七日无理由退货暂行办法。

数据来源与许可见 data/public/README.md；这里只做本地加载，不联网。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT / "data" / "public"
JDDC_INTENT_PATH = PUBLIC_DIR / "jddc_intent_v1" / "intent_test.jsonl"
REGULATION_PATH = PUBLIC_DIR / "regulations" / "seven_day_return_2020.json"
JDDC_INTENT_SHA256 = "5c682f3ba96877cb81720b251caf2a14b974a6650c74fd08ff4c64fdc0680b4c"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jddc_intent(path: Path | str = JDDC_INTENT_PATH) -> list[dict]:
    p = Path(path)
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return rows


def load_regulation(path: Path | str = REGULATION_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))