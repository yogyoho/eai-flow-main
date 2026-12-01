"""各业务模块：trace / eval / gen / rel / repro / aiu / value / ops / notify / files / agent。

每个模块包含 `routers.py`（暴露 APIRouter `router`，前缀 /api/v1/<模块>），
由 app.main 自动发现并挂载。
"""
