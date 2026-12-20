# C1 只读回放服务

本包只提供能力、已封存清单和原始样本三个 GET 接口，默认监听 18104。运行账号无需热盘、归档卷、写令牌或引擎 SDK。

使用 Python 3.12 独立环境，在包根目录执行 `python -m pip install -r requirements.txt`。按 [配置样例](config/service.env.example) 向进程注入监听地址、入站客户端 CA、服务端证书及私钥、回放令牌和上游 HTTPS 配置。执行 `python main.py` 启动本服务。

默认 `AW_HIL_REPLAY_TIER=ingest`。若指定 `archive`，必须同时指定对应的 L1 地址、证书与只读令牌。入站和上游令牌必须不同。启动后通过认证的 `GET /internal/v1/capabilities` 核对上游身份、版本及就绪状态。上游不匹配、断网或校验失败时不尝试其他来源。

路由装配位于 `replay/api.py`，来源和权限选择位于 `replay/application.py`。公共只读客户端核对 Run 身份、帧、格式、字节数和 SHA-256。制品不包含摄入写入端或归档文件适配器。
