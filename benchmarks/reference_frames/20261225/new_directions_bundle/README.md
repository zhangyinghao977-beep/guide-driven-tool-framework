# 三项新方向独立最小原型包 (2026-12-25) · Shu Ying

纯 Python 标准库、零外部依赖、全合成脱敏数据，供放大实验与整合参考。不含任何内部业务代号、真实账号或生产服务。

## 一键复现

```bash
python3 run_all.py
```

也可以单独运行：

```bash
python3 exp_a_tuple_auth.py
python3 exp_b_policy_arbitration.py
python3 exp_c_write_recovery.py
```

## 包含实验与已验证结果

1. **实验 A：`exp_a_tuple_auth.py`（`company × action` 元组绑定 + 预检后撤权防竞态）**
   - 朴素拆开求并集（`{A, B} × {summary, detail}`）会产生 `1/1` 越权泄漏（放行 `CompanyA × detail`）。
   - 元组绑定 `(company, action)` 为 `0/1` 泄漏，显式返回 `AUTH_DENIED`。
   - 撤销 `(CompanyB, detail)`（`epoch: 1 -> 2`）后，信任旧预检回执会泄漏 1 行，执行期实时复查显式返回 `REVOKED`（绝不伪装成空列表 `[]`）。
   - **已知边界（供放大时留意）**：全局自增 `epoch` 会让未受影响权限也需重新预检，规模放大后可改为按 `(user, company, action)` 或行级版本管理。

2. **实验 B：`exp_b_policy_arbitration.py`（多合同冲突仲裁 + 顺序无关性验证）**
   - 兼容策略正常合并为 `READY`；命中禁用链返回 `EXPLICIT_CHAIN_PROHIBITION`。
   - 同键异值（`refund=0` vs `refund=1`）或同谓词既要又禁（`active=1`）显式返回 `POLICY_CONFLICT` 并列出双方 ID，绝不静默返回 0 行。
   - 4 条竞争策略全排列（`24` 种顺序）输出签名 `0/24` 不一致；冲突与禁用并存时固定优先暴露 `POLICY_CONFLICT`。
   - **已知边界（供放大时留意）**：当前谓词为扁平 `key=value` 等式集合，放大到复杂范围表达式、OR 逻辑或优先级分层时需升级求解与冲突解释器。

3. **实验 C：`exp_c_write_recovery.py`（外部写入结果未知 + 读回幂等恢复，200 次随机故障）**
   - 朴素盲目重试在 200 次（正常/提交前超时/提交后超时）中产生 `72` 次重复挂接。
   - 先独立读回再决定在 200 次（含第 4 类远端哈希冲突）中实现 `0` 重复、`0` 静默丢单，并将远端哈希冲突全部显式拦成 `KEY_CONFLICT`。
   - **已知边界（供放大时留意）**：模拟器假设读回接口权威强一致；若真实远端为最终一致，读回 `ABSENT` 不能直接等同于确定未写入，必须依赖远端原生幂等键去重或明确的未派发回执。

## 集成复核补充 / Review boundaries

- A：原始并发采样的500次均为 OK，说明未强制跨越撤权时点，不能据此称500次竞态已验证。另增 `test_boundaries.py`，利用事件强制预检、撤权、执行顺序，核对旧回执拒绝且不返回数据。本实验为进程内锁和模拟身份。
- B：24种排列只验证这组扁平谓词仲裁顺序无关；尚未实现通用逻辑求解，也未展示 READY 状态下跨部门标志在执行层的强制落实。
- C：两个200次队列的故障类型不同，72与0不能当成同条件效果差；后者57个 KEY_CONFLICT 为明确拦截，不是57份正确写入。模拟的 read-back 是强一致且串行，`attach_with_idem_check` 并不提供远端原生原子去重。若读回可能延迟，应保留 UNKNOWN，必须依赖远端原生幂等键或权威未派发证据。

## 文件列表

- `run_all.py`: 依次运行三项实验并生成 `results.json`
- `exp_a_tuple_auth.py`: 实验 A
- `exp_b_policy_arbitration.py`: 实验 B
- `exp_c_write_recovery.py`: 实验 C
- `results.json`: 打包前实测输出快照
- `test_boundaries.py`: 独立确定性撤权边界回归
