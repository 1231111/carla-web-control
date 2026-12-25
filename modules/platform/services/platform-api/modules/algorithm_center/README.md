# 平台内算法目录

本目录是 `platform-api` 进程内的算法注册、版本、契约、目录持久化和已冻结快照实现。生产入口由 `modules/platform/services/platform-api/app/main.py` 装配到既有 8000 API；真实相机/制动推理仍由独立的 `services/algorithm-service` 执行，两者职责不同。

`main.py` 和 `deploy/Dockerfile` 保留原独立契约试验入口（18110），不属于注册的生产部署进程，不由现场启动器启动。生产检查和发布使用 `deploy/check.py` 与 `deploy/package.py`，后者只生成本平台宿主包。

源码移动不迁移现有算法目录数据。源码检出时保留原 `modules/algorithm_center/data/algorithms` 数据位置；显式 `AW_HIL_ALGORITHM_CENTER_DIR`、私有管理测试目录及扁平发行包按原规则定位。过程算法示例随源码归本服务 `modules/algorithm_center/examples`；外部授权包仍由 `AW_HIL_ALGORITHM_PACKAGES` 明确指定。
