# W3 自动轻量化两阶段优化报告 — `L-Bracket Servo Mount (AL_6061_T6)`

> 优化框架：`open-cad-fea v0.2.0` 通用两阶段约束 TPE 寻优（Stage 0 几何剪枝 → Stage 1 `50` 轮粗网格 `C3D10` 筛选 → Stage 2 Top-2 工作 `C3D10` 精校 → Stage 3 加密 `C3D10` 网格无关性终验）。完整可复现日志见 [`assets/w3_optimization_summary.json`](assets/w3_optimization_summary.json)。

## 1. 工况与硬约束定义
- **材料**：`AL_6061_T6`（$E = 68.9\text{ GPa}$，$\sigma_y = 276\text{ MPa}$，$\rho = 2700\text{ kg/m}^3$）
- **远端电机载荷（RBE3 `*COUPLING + *DISTRIBUTING`，轴伸外悬 `45 mm`）**：轴向拉载 `Fx = -1400 N` + 悬臂径向重力 `Fz = -900 N` + 峰值堵转反扭矩 `Mx = 42 N·m`
- **硬约束**：`SF(p99.5) ≥ 2.50`、`max_disp ≤ 0.35 mm`、`f1 ≥ 2500 Hz`、四项 B-Rep `hard_checks` 全过

## 2. 优化前后核心指标对比（二阶 `C3D10` 精校实测）

| 指标 | Baseline 初版 (`C3D10`) | 最优解 Trial #46 (`C3D10`) | 变化 / 结论 |
| :--- | :---: | :---: | :---: |
| **零件质量** | `189.02 g` | **`109.54 g`** | **`-42.05%`**（目标 `≥ 20%` **PASS**） |
| **静力学安全系数 (`SF p99.5`)** | `7.92` | **`3.17`** | 满足 `≥ 2.50` **PASS** |
| **最大挠度** | `0.1047 mm` | **`0.3212 mm`** | 满足 `≤ 0.35 mm` **PASS** |
| **一阶固有频率 (`*FREQUENCY`)** | `4657.5 Hz` | **`3035.9 Hz`** | 满足 `≥ 2500 Hz` **PASS** |

## 3. 加密网格无关性终验（Mesh Independence Audit）

| 对比项 | Stage 2 工作网格 (`C3D10`) | Stage 3 加密网格 (`C3D10`) | 偏差 | 验收红线 |
| :--- | :---: | :---: | :---: | :---: |
| **单元数量** | `21,910` | `39,548` | `+80.5%` | 显著加密 |
| **p99.5 von Mises 应力** | `87.16 MPa` | `84.64 MPa` | **`2.98%`** | **`< 3.0%` PASS** |
| **最大位移** | `0.3212 mm` | `0.3225 mm` | **`0.38%`** | 高度一致 |

## 4. 最优参数向量（Optuna 自动发现的力学规律）
```yaml
base_len_mm: 66.0
flange_thick_mm: 6.0     # 保留电机端法兰刚度抵抗 42 N·m 扭矩
base_thick_mm: 3.5       # 大幅减薄贴地安装底板（直接固支区域）
gusset_thick_mm: 3.0     # 减薄加强筋厚度
gusset_len_mm: 38.0
gusset_height_mm: 50.0   # 拉满加强筋高度最大化抗弯截面模量
root_fillet_r_mm: 3.5
```

## 5. 帕累托前沿与最优解云图

![Pareto Front and Convergence Curve](assets/w3_pareto_and_convergence.png)

![Optimized 109.5g L-Bracket von Mises Stress](assets/w3_winner_stress.png)
