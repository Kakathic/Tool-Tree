"""MẪU công cụ mới - tệp bắt đầu bằng _ nên chưa được nạp.

Cách thêm: sao chép thành tools/ten_cong_cu.py (tên tệp KHÔNG bắt đầu bằng _).
DESC là thứ model đọc để biết khi nào dùng công cụ: viết bằng tiếng Anh, ngắn gọn.
PARAMS là JSON schema các đối số (model gọi công cụ theo schema này); run(args) nhận đúng dict đó.
READ_ONLY = True nếu công cụ chỉ đọc: nhiều lời gọi liền nhau sẽ chạy song song.
Công cụ không gọi API và không phải thành viên.
"""

NAME = "demo"
DESC = "Returns exactly the text it receives."
PARAMS = {
    "type": "object",
    "properties": {"text": {"type": "string", "description": "Text to return."}},
    "required": ["text"],
}
READ_ONLY = True


def run(args):
    return str(args["text"])
