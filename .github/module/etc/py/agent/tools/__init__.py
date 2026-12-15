"""Công cụ (KHÔNG phải model). Mọi tệp .py trong thư mục này (tên không bắt đầu
bằng _) có NAME, DESC, PARAMS (JSON schema đối số) và hàm run(args) -> str đều được model dùng được.
"""
import importlib
import os
import pkgutil


def load():
    found = {}
    for m in pkgutil.iter_modules([os.path.dirname(__file__)]):
        if m.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        if hasattr(mod, "NAME") and hasattr(mod, "run"):
            found[mod.NAME] = mod
    return dict(sorted(found.items()))
