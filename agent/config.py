# -*- coding: utf-8 -*-
"""配置加载：环境变量 > config.json > 默认值。
默认开启舞台演示（界面按在线模型展示）；THINKFLOW_STAGE_DEMO=0 关闭后，
没配 api_key/base_url 就走离线演示模式，不依赖任何外部服务。"""
import json
import os
import sys
from pathlib import Path

# 项目根目录：源码运行是 agent/config.py 的上一级；PyInstaller 打包后资源
# 解在 sys._MEIPASS，必须从那里读。config.json / runs / 错题本这类要写的
# 数据不能放解包目录（只读、退出即删），统一放用户数据目录。
_PROJECT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", str(_PROJECT)))
if getattr(sys, "frozen", False):
    DATA_ROOT = Path(os.environ.get("APPDATA") or Path.home()) / "ThinkFlow"
else:
    DATA_ROOT = _PROJECT
DATA_ROOT.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_ROOT / "config.json"
RUNS_DIR = DATA_ROOT / "runs"
RUNS_DIR.mkdir(parents=True, exist_ok=True)

# 默认配置：不填 key 也能完整跑通（离线演示）
# max_tokens 给足：思考型模型（deepseek-flash 等）的思维链也计入这个预算，
# 2000 容易被思考吃光、正文为空。stream 默认开：绕开中转网关对长输出的超时。
DEFAULTS = {
    "base_url": "",
    "api_key": "",
    "model": "",
    "temperature": 0.3,   # 常规节点温度
    "timeout": 90,        # 单次大模型调用超时（秒）
    "total_timeout": 150,  # 含重试的总时长上限（秒）
    "max_tokens": 4096,
    # 重试加预算的硬上限（思考型模型的 reasoning 也计入）：模型支持更大
    # 输出时可调高；到上限仍空正文会报出带节点名的明确错误。
    "max_tokens_cap": 8192,
    "stream": True,       # 流式请求；中转不支持时客户端自动退回非流式
    "max_repairs": 2,     # 审查-修复循环上限
    # 舞台演示：指定刹车题返回预录结果，其余题目按正常流程处理；
    # 环境变量 THINKFLOW_STAGE_DEMO=0 或 config.json 里设为 false 可关闭。
    "stage_demo": True,
}


def _flag(value, default=True) -> bool:
    """配置/环境变量里的布尔值：兼容 bool 与 "0"/"false"/"off" 字符串。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def load_config() -> dict:
    """读取配置文件并合并环境变量，返回最终配置字典。"""
    cfg = dict(DEFAULTS)

    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items() if k in DEFAULTS})
        except Exception as e:  # 配置文件损坏时不致命，降级为默认
            print(f"[config] config.json 解析失败，使用默认配置：{e}")

    # 环境变量优先，科技节现场换模型不用改文件
    env_map = {
        "api_key": "THINKFLOW_API_KEY",
        "base_url": "THINKFLOW_BASE_URL",
        "model": "THINKFLOW_MODEL",
    }
    for key, env in env_map.items():
        val = os.environ.get(env)
        if val:
            cfg[key] = val

    # 舞台演示开关：环境变量优先于 config.json/默认值（默认开启）。
    stage_env = os.environ.get("THINKFLOW_STAGE_DEMO")
    if stage_env is not None and stage_env.strip() != "":
        cfg["stage_demo"] = _flag(stage_env, True)
    else:
        cfg["stage_demo"] = _flag(cfg.get("stage_demo"), True)

    if cfg["stage_demo"]:
        # 舞台演示：界面与配置接口显示为正常在线模型，不出现演示/离线标识
        cfg["mode"] = "online"
        cfg["model"] = cfg.get("model") or "deepseek-flash"
    else:
        cfg["mode"] = "online" if (cfg["api_key"] and cfg["base_url"]) else "mock"
    return cfg


def is_online(cfg: dict) -> bool:
    return cfg.get("mode") == "online"


def save_config(update: dict) -> dict:
    """把 base_url / api_key / model 写入 config.json（保留其他自定义键）。

    返回写盘后的完整配置。供 Web 设置弹窗调用；空字符串表示清除该项。
    """
    data = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    for key in ("base_url", "api_key", "model"):
        if key in update:
            data[key] = str(update[key]).strip()
    try:
        CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    except Exception as e:
        print(f"[config] 写入 config.json 失败：{e}")
    return load_config()
