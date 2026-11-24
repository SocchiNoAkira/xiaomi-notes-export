"""dispatch — 分发层适配器集合。"""
from .base import BaseAdapter
from .library import LibraryAdapter

# 已实装的适配器；tencent_docs/ima/notion 为 v0.2 占位
ADAPTERS = {"library": LibraryAdapter}
PLANNED = {"tencent_docs", "ima", "notion"}
