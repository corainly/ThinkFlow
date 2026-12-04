# -*- coding: utf-8 -*-
"""大模型客户端包：在线客户端（OpenAI 兼容协议）+ 离线 Mock 客户端。"""
from .client import OpenAICompatClient, MockClient, LLMError, build_client

__all__ = ["OpenAICompatClient", "MockClient", "LLMError", "build_client"]
