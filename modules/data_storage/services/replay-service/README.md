# C1 只读回放服务

本包只提供能力、已封存清单和原始样本三个 GET 接口，默认监听 18104。运行账号无需热盘、归档卷、写令牌或引擎 SDK。

使用 Python 3.12 独立环境，在包根目录执行 `python -m pip install -r requirements.txt`。按 [配置样例](config/service.env.example) 向进程注入监听地址、入站客户端 CA、服务端证书及私钥、回放令牌和上游 HTTPS 配置。执行 `python main.py` 启动本服务。

默认 `AW_HIL_REPLAY_TIER=ingest`。若指定 `archive`，必须同时指定对应的 L1 地址、证书与只读令牌。入站和上游令牌必须不同。启动后通过认证的 `GET /internal/v1/capabilities` 核对上游身份、版本及就绪状态。上游不匹配、断网或校验失败时不尝试其他来源。

路由装配位于 `replay/api.py`，来源和权限选择位于 `replay/application.py`。公共只读客户端核对 Run 身份、帧、格式、字节数和 SHA-256。制品不包含摄入写入端或归档文件适配器。

## 模块维护入口

本工程的 API、业务、契约、测试及部署入口由 [module.json](module.json) 定义。API 位于 `replay/api.py`，业务位于 `replay/application.py`，测试归本工程 `tests/`。契约从 `contracts/` 发现，公共网络协议继续引用 `release.json` 中锁定版本和 SHA-256 的 `cluster_runtime`，不得复制修改成另一份协议。原 `main.py`、监听地址、配置和数据归属沿用。

在本工程目录执行：

```sh
python deploy/check.py
python deploy/check.py --test test_*.py
python deploy/package.py --output ../../release/replay-service.zip
```

第一条只读检查本模块文件、Python 语法和公共契约摘要。测试可用精确文件名重复 `--test` 选择本轮受影响类；pytest 函数式契约测试加 `--runner pytest`，无匹配或零 unittest 用例均拒绝。打包入口固定本服务角色，复用原发布器且不会启动其他进程；测试留在源码工程，不进入生产运行包。独立运行包内仍可执行 `python deploy/check.py`，部署沿用本文件原配置及 `python main.py`。


本工程归属功能模块 `modules/data_storage`，作为独立进程保留自己的API、业务、契约、测试和部署入口。旧 `services/replay-service/data` 若已有本机数据仍保持原位置；源码迁移不会自动启动进程或迁移数据。
