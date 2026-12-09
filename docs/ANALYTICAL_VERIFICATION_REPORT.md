# 开源无头 FEA 四大经典力学解析解对标报告（`open-cad-fea`）

> 本报告由 `open-cad-fea` 全自动无头流水线生成（`build123d` 参数化 B-Rep → GPL 进程隔离 `Gmsh` 二阶 `C3D10` → 独立子进程 `CalculiX ccx`）。所有算例均与材料力学/弹性力学闭式解析解直接对标，验收红线为相对误差 **`< 5.0%`**。

## 1. 标准试件与网格规模
- **试件几何**：空心圆管 Ø24 × 1.5 mm, 长度 L=500 mm (固支-自由)
- **材料本构**：`AL_6061_T6`（线弹性各向同性，SI-mm 单位制：`mm / N / MPa / tonne`）
- **网格单元**：`C3D10` 二阶四面体，**33,090 节点 / 16,567 单元**
- **B-Rep 四项几何硬检查**：`PASS`
- **综合结论**：**`ALL PASS`**（全项最大相对误差 **`0.209%`**，远低于 `5.0%` 红线）

## 2. 四大经典物理场解析解 vs CalculiX 实测对标表

| 编号 | 验证工况 | CalculiX 求解卡 | 理论解析值 | FEA 实测值 | 相对误差 | 状态 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `C1_BENDING` | 悬臂弯曲端部挠度 (F=200N) | `*STATIC` | 18.0150 mm | 17.9868 mm | **0.157%** | **PASS** |
| `C2_BUCKLING` | 欧拉压杆一阶临界屈曲因子 (P_ref=1000N) | `*BUCKLE` | 4.5829 × | 4.5737 × | **0.201%** | **PASS** |
| `C3A_TORSION_ANGLE` | 空心轴纯扭转角 (T=50 N·m, RBE3) | `*COUPLING+*DISTRIBUTING` | 0.0716 rad | 0.0716 rad | **0.001%** | **PASS** |
| `C3B_TORSION_VM` | 空心轴纯扭转外壁 Mises 应力 (T=50 N·m) | `*COUPLING+*DISTRIBUTING` | 77.1010 MPa | 77.0800 MPa | **0.027%** | **PASS** |
| `C3C_ECCENTRIC_FORCE` | 外伸 100mm 远端偏心弯剪挠度 (F=200N, RBE3) | `*COUPLING+*DISTRIBUTING` | 23.3989 mm | 23.3499 mm | **0.209%** | **PASS** |
| `C4_MODAL_F1` | 悬臂梁一阶固有频率 (无阻尼自由振动) | `*FREQUENCY` | 90.1490 Hz | 89.9620 Hz | **0.207%** | **PASS** |

## 3. 理论闭式公式说明
1. **Timoshenko 悬臂弯曲挠度**：`delta = F*L^3 / (3*E*I) + F*L / (kappa*G*A)`（薄壁圆管剪切修正系数 `kappa = 0.53`）。
2. **欧拉临界屈曲载荷因子**：`P_cr = pi^2 * E * I / (4 * L^2)`，`lambda_1 = P_cr / P_ref`。
3. **空心圆轴纯扭转（RBE3 远端扭矩耦合）**：`theta = T*L / (G*J)`，`tau_max = T*r_o / J`，纯剪等效应力 `sigma_vm = sqrt(3) * tau_max`。
4. **悬臂端偏心外伸远端载荷（RBE3 远端力耦合）**：在悬臂端外伸 `e = 100 mm` 处施加侧向力 `F`，等效弯矩 `M = F*e`，`delta_tip = F*L^3/(3*E*I) + M*L^2/(2*E*I) + F*L/(kappa*G*A)`。
5. **悬臂梁一阶弯曲固有频率**：`f_1 = (1.875104^2 / (2*pi*L^2)) * sqrt(E*I / (rho*A))`。

## 4. 自动渲染验证图集

### 误差总览
![Analytical Verification Errors](assets/analytical_error_summary.png)

### 工况 1：悬臂弯曲 Mises 应力云图（`*STATIC`）
![Case 1 Cantilever Bending](assets/case1_bending_vm.png)

### 工况 2：欧拉临界屈曲一阶模态（`*BUCKLE`）
![Case 2 Euler Buckling](assets/case2_buckling_mode1.png)

### 工况 3：空心轴纯扭转 Mises 应力云图（`*COUPLING + *DISTRIBUTING` RBE3）
![Case 3 Pure Torsion](assets/case3_torsion_vm.png)

### 工况 4：悬臂自由振动一阶固有模态（`*FREQUENCY`）
![Case 4 Modal Mode 1](assets/case4_modal_mode1.png)

