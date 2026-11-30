from __future__ import annotations

from bootstrap import app


# 后端唯一启动入口。
# PyCharm 直接运行本文件，命令行可以使用 `uvicorn main:app`。
if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8001, reload=False)
