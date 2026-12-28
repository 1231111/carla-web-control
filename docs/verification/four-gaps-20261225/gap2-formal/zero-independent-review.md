# 缺口二正式零接触两轮独立复核

只读核对两轮正式API原件、archive-service本地封存和回放，不改源码、服务、世界或历史。完整机器结果见[独立复核JSON](zero-independent-review.json)。

| 项目 | zero-01 | zero-02 |
|---|---|---|
| Run ID | `7e6563ec-7ef8-4218-94af-d4b8d26fd2ec` | `fad56c5a-d780-4ff8-a93d-5aa5bb526152` |
| 原生帧 | 80帧 | 80帧 |
| 归档/回放/评价API | 全部200 | 全部200 |
| 帧及frozen摘要匹配seal | 全部匹配 | 全部匹配 |
| 回放帧等于同Run归档帧 | 80/80 | 80/80 |
| 0.05秒连续性 | 全部符合 | 全部符合 |
| 原始OBB独立SAT重算 | 80对，0重叠 | 80对，0重叠 |
| end-frame收齐回执 | 80/80完整，每帧3来源 | 80/80完整，每帧3来源 |
| 每participant原生碰撞来源 | 160份完整来源收据，0事件/异常 | 160份完整来源收据，0事件/异常 |
| 候选输入无真值/fixture | 80/80 | 80/80 |
| 原生F+1控制回读匹配 | 80/80 | 80/80 |
| 判卷 | passed，scene collision-zero=0 | passed，scene collision-zero=0 |
| 清理 | confirmed | confirmed |

冻结来源是`collision:ego`、`collision:lead`和`geometry:ego:lead`。每帧收齐数量3、missingSources为空；来源participant与本轮实际native actor/sensor绑定逐条匹配，碰撞sensor仅评价使用。两车辆原始OBB来自同帧snapshot，独立SAT没有复用生产校验函数：重算全部分离轴，结果与归档overlap/signedGap一致，最小分离投影间隙约7.304748m。两路清洁且完整，因此按最新用户规则允许零接触判通过；160份event-only回执本身仍`complete=false`，没有伪造drain watermark，也没有把这项缺省当作几何缺测。

两轮均显式seed `29001`，Python与NumPy种子实际应用回执、CARLA1.0、Python3.12.14、NumPy2.2.6、同步0.05秒证据齐全。仅移除冻结顶层Run ID与Task ID后，全部其余冻结条件规范JSON摘要完全相同：`8854279418105acb71ab947a222e41326e4a6cdcfff835ded6710fade53954df`。逐相对帧，ego与lead原始OBB中心/轴、主车原生位姿/速度、控制值最大差均为0。原生actor/sensor ID随独立spawn变化，未强行要求两轮共用对象句柄。

这只证明本次固定两车清单、80帧离散原生几何及事件通道范围内的零接触与同条件复现。没有声称覆盖冻结清单之外的全部地图静态几何、帧间扫掠、任意场景确定性或生产签收。碰撞/迟到/丢失正式工况由主代理另行运行留证，本文不提前认定。`productionAccepted=false`。
