"""Tự tìm các thành viên: mọi tệp .py trong thư mục này (tên không bắt đầu bằng _)
có NAME và ROLE được đăng ký. ROLE: maker | checker | keeper.

  maker   (team/maker.py)    Maker: làm việc bằng công cụ, trả lời người dùng
  checker (team/checker.py)  Checker: sai thì bảo Maker làm lại; duyệt việc rủi ro
  keeper  (team/keeper.py)   Keeper: lưu và xem lịch sử

CHECKER_OFF=1 tắt việc kiểm tra kết quả (việc rủi ro cho công cụ chỉ kiểm tra cơ bản; STRICT_APPROVE=1 để Checker duyệt).
"""
import importlib
import os
import pkgutil

from core.config import flag


def is_off(name):
    """<TÊN>_OFF=1 (hiện dùng cho CHECKER_OFF=1: bỏ bước kiểm tra kết quả)."""
    return flag(f"{name.upper()}_OFF")


def load():
    found = {}
    for m in pkgutil.iter_modules([os.path.dirname(__file__)]):
        if m.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{m.name}")
        if hasattr(mod, "NAME") and hasattr(mod, "ROLE"):
            found[mod.NAME] = mod
    return dict(sorted(found.items()))
