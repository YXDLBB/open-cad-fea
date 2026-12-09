# 纯开源 Docker 无头 CAD + FEA 自动轻量化闭环实战：从 0.2% 解析解对标到 42% 减重

> **开源仓库**：`https://github.com/YXDLBB/open-cad-fea`（Apache-2.0 编排内核 + GPLv2 求解器进程隔离）  
> **技术栈**：`build123d` (OCCT 8.0) + `Gmsh` + `CalculiX (ccx 2.21)` + `Optuna 5.1` + `PyVista` + `Docker`

---

## 为什么传统机械研发很难接入自动化与 AI 闭环？

中小硬件团队、非标自动化集成商和机器人创客每天都在重复同一件事：画一个电机安装座、悬臂传感器夹具或减速器法兰，外发 CNC 打样，装上去要么过重，要么共振或断裂。商业 CAE 动辄数十万授权，且强依赖 GUI 手工点选网格和边界条件——**只要几何参数一改，拓扑 ID 漂移，仿真流程立刻断裂。**

为了把结构设计变成像写软件一样**确定性、可复现、可自动寻优**的工程流水线，我们构建并开源了 `open-cad-fea` 无头 CAD/CAE 内核。在接入任何大模型之前，我们先死磕了 4 件事：**几何硬检查、GPL 合规进程隔离、四大经典力学解析解对标、以及两阶段自动轻量化闭环。**

---

## 一、核心工程设计：踩过的 3 个真坑与解法

### 1. 用“几何语义规则”替代脆弱的面 ID
商业软件里给某个面施加载荷依赖内部拓扑编号，一旦加了个圆角或挖了减重槽，载荷面就会错位。我们在 [schemas.py](../../src/open_cad_fea/schemas.py) 中定义了纯 JSON 可序列化的 `SurfaceRule`（按平面坐标、法向厚度、包围盒范围或圆柱孔轴心/半径匹配），让网格剖分与边界加载完全脱离内部面编号，且能直接跨越进程边界和参数化迭代。

### 2. GPLv2 求解器进程隔离（Open-Core 产业化必备）
`Gmsh` 和 `CalculiX` 都是 GPLv2 协议。如果在商业编排主进程里直接 `import gmsh`，对外分发将面临协议传染风险。`open-cad-fea` 将 `Gmsh` 封装为独立子进程 Worker（`python -m open_cad_fea.cae.mesher_worker`），主进程仅通过 `.step` / `.json` / `.npz` 文件契约通信（单元测试强制断言 `"gmsh" not in sys.modules`），同时天然隔离了网格剖分偶发的底层崩溃与超时。

### 3. 避开薄壁弯曲件的 `C3D4` 剪切自锁（Shear Locking）陷阱
在 L 型电机支架优化实测中，我们亲眼抓到了教科书级的 `C3D4` 剪切自锁现象：同一个 `134.7 g` 的 6 mm 薄板支架，一阶线性四面体 `C3D4`（28,258 单元）算出的最大挠度只有 `0.295 mm`（`SF = 4.16`），而二阶四面体 `C3D10`（14,519 单元）的真实挠度是 `0.492 mm`（`SF = 2.13`）——误差高达 **80%**！  
因此我们对薄板弯扭结构改用**粗网格二阶 `C3D10`** 做 Stage 1 粗筛，再对 Top-K 候选做工作网格 + 加密网格（`+80%` 单元数）两级 `C3D10` 网格无关性终验。

---

## 二、精度先于一切：四大经典力学解析解全部 `< 0.21%`

在让优化器或 AI 接管任何零件前，必须证明无头求解链路没有单位制、节点顺序（Gmsh Tet10 与 CalculiX C3D10 第 8/9 号中节点互换）或耦合方程错误。我们对标准 6061-T6 空心圆管（Ø24×1.5 mm，L=500 mm）跑通了四大物理场闭式解对标：

| 验证工况 | CalculiX 求解卡 | 理论解析值 | FEA 实测值 | 相对误差 |
| :--- | :--- | :---: | :---: | :---: |
| 悬臂弯曲端部挠度（200 N） | `*STATIC` | `18.0150 mm` | `17.9868 mm` | **0.157%** |
| 欧拉压杆一阶临界屈曲因子 | `*BUCKLE` | `4.5829 ×` | `4.5737 ×` | **0.201%** |
| 空心轴纯扭转角（50 N·m） | `*COUPLING + *DISTRIBUTING` | `0.0716 rad` | `0.0716 rad` | **0.001%** |
| 空心轴纯扭转外壁 Mises 应力 | `*COUPLING + *DISTRIBUTING` | `77.1010 MPa` | `77.0800 MPa` | **0.027%** |
| 外伸 100 mm 偏心远端力挠度 | `*COUPLING + *DISTRIBUTING` | `23.3989 mm` | `23.3499 mm` | **0.209%** |
| 悬臂梁一阶固有频率 | `*FREQUENCY` | `90.1490 Hz` | `89.9620 Hz` | **0.207%** |

![Analytical Verification Error Summary](../assets/analytical_error_summary.png)

---

## 三、实战案例：L 型伺服电机座 50 轮自动减重 **42.05%**

针对 6061-T6 铝合金伺服电机支架（轴伸外悬 `45 mm` 处施加 `-1400 N` 拉载 + `-900 N` 悬臂力 + `42 N·m` RBE3 堵转反扭矩），约束 `SF(p99.5) ≥ 2.50`、`max_disp ≤ 0.35 mm`、`f1 ≥ 2500 Hz`：

- **Baseline 初版（`C3D10`）**：`189.02 g`、`SF = 7.92`、`disp = 0.1047 mm`、`f1 = 4657.5 Hz`
- **50 轮 Optuna 约束 TPE 最优解（Trial #46，`C3D10`）**：**`109.54 g`（减重 `-42.05%`）**、`SF = 3.17`、`disp = 0.3212 mm`、`f1 = 3035.9 Hz`
- **Stage 3 加密网格无关性终验**：单元数从 `21,910` 加密至 `39,548`（`+80.5%`），p99.5 应力偏差 **`2.98%`**（`< 3.0%` PASS），位移偏差仅 **`0.38%`**。

最有意思的是优化器自动“悟出”的力学规律：它把直接贴地固支的底板大幅减薄到 `3.5 mm`，把两侧三角形加强筋减薄到 `3.0 mm` 却把高度拉满到 `50.0 mm`（最大化抗弯截面模量），同时把承受 42 N·m 扭矩的竖直电机法兰保留在 `6.0 mm`。

![W3 Pareto Front and Convergence](../assets/w3_pareto_and_convergence.png)

---

## 四、扩展至三类高频工业件模板（一键跑通）

目前仓库已内置三类高频机电/机器人结构件，均通过 4 项 B-Rep 硬检查（单件构建 `< 0.8 s`）、RBE3 远端扭矩静力学与 `*FREQUENCY` 模态求解：

1. **L 型伺服电机安装座（`l-bracket`）** — `161.3 g`（优化后 `109.5 g`）
2. **工字变截面挖槽悬臂传感器/抓取支架（`cantilever-fixture`）** — `225.4 g`、`SF = 7.80`、`f1 = 637.7 Hz`
3. **机器人行星/谐波减速器输出法兰（`reducer-flange`）** — `182.2 g`、`SF = 32.64`、`f1 = 34,096 Hz`

![Cantilever Fixture Stress](../assets/cantilever_fixture_stress.png)

![Reducer Flange Stress](../assets/reducer_flange_stress.png)

---

## 一条命令本地复现

```bash
git clone https://github.com/YXDLBB/open-cad-fea.git
cd open-cad-fea
docker compose run --rm ocf ocf build-example all --solve
docker compose run --rm ocf ocf benchmark --suite full
```

下一步，我们将进入第二阶段：**先建物理可验证的考场（`cad-fea-bench` 15 题 JSONL 基准），再把整套仿真内核封装成标准 MCP Server 与受控闭环自愈 Agent**。欢迎提 Issue 讨论或提交你手头的真实非标件工况！
