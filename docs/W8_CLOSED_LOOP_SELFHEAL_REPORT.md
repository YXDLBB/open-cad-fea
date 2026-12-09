# W8 物理反馈闭环自愈评测报告（`cad-fea-bench v1.0`，15 题全测）

> 策略：`physics_diagnostic_v1` | 熔断上限：`max_iters = 4` | 总耗时：`465.9 s` | 底层：GPL 隔离 `Gmsh` + `CalculiX C3D10` + 标准 MCP 诊断 JSON。

## 1. 总体提升对比（验收硬指标：闭环自愈较 Pass@1 提升 `≥ +25 pp`）

| 指标 | 单次初版 (`Pass@1`) | 闭环自愈 (`≤ 4 轮`) | 提升幅度 |
| :--- | :---: | :---: | :---: |
| **通过题数 / 总题数** | `2 / 15` | **`14 / 15`** | **`+12` 题** |
| **基准通过率** | `13.3%` | **`93.3%`** | **`+80.0 pp`**（目标 `≥ +25 pp` **PASS**） |
| **达标题平均迭代次数** | `-` | **`2.36 轮`** | 快速收敛 |

## 2. 逐题闭环修复明细

| 题号 | 类别 | 难度 | 初版 (`Iter 0`) 故障原因 | 终版状态 | 轮次 | 终版指标 (`Mass / SF / Disp / f1`) |
| :--- | :--- | :---: | :--- | :---: | :---: | :--- |
| `CFB-001` | `l_bracket` | easy | mass=189.0g > max=155.0g | **PASS** | 2 | `141.8g / SF=9.80 / 0.096mm / 3628Hz` |
| `CFB-002` | `l_bracket` | medium | SF(p99.5)=0.46 < min=2.50; max_disp=4.5580mm > max=0.3500mm; | **PASS** | 2 | `116.6g / SF=3.31 / 0.294mm / 3191Hz` |
| `CFB-003` | `l_bracket` | medium | SF(p99.5)=1.17 < min=2.50; max_disp=8.5267mm > max=0.5500mm; | **PASS** | 3 | `53.4g / SF=10.61 / 0.421mm / 1007Hz` |
| `CFB-004` | `l_bracket` | hard | Envelope X=66.00 mm exceeds max 60.00 mm; max_disp=0.5221mm  | **PASS** | 2 | `158.4g / SF=6.52 / 0.235mm / 4139Hz` |
| `CFB-005` | `l_bracket` | hard | FATAL_KEEPIN_COLLISION: interference=27.99 mm^3; mass=166.4g | **PASS** | 2 | `146.7g / SF=6.18 / 0.158mm / 3604Hz` |
| `CFB-006` | `cantilever_fixture` | easy | mass=289.8g > max=235.0g | **PASS** | 2 | `233.3g / SF=7.66 / 0.362mm / 595Hz` |
| `CFB-007` | `cantilever_fixture` | medium | SF(p99.5)=1.58 < min=2.50; max_disp=4.3251mm > max=0.7000mm; | **PASS** | 4 | `270.5g / SF=7.15 / 0.601mm / 431Hz` |
| `CFB-008` | `cantilever_fixture` | medium | SF(p99.5)=1.56 < min=2.50; max_disp=6.5949mm > max=1.0000mm; | **PASS** | 3 | `116.3g / SF=9.65 / 0.605mm / 252Hz` |
| `CFB-009` | `cantilever_fixture` | hard | max_disp=1.3912mm > max=0.4200mm; f1=362.3Hz < min=680.0Hz | **PASS** | 2 | `245.6g / SF=13.96 / 0.334mm / 697Hz` |
| `CFB-010` | `cantilever_fixture` | hard | mass=925.4g > max=710.0g | **FAIL** | 4 | `756.9g / SF=5.16 / 0.186mm / 765Hz` |
| `CFB-011` | `reducer_flange` | easy | mass=233.4g > max=185.0g | **PASS** | 3 | `176.0g / SF=27.21 / 0.003mm / 34236Hz` |
| `CFB-012` | `reducer_flange` | medium | PASS | **PASS** | 1 | `135.3g / SF=5.64 / 0.026mm / 30403Hz` |
| `CFB-013` | `reducer_flange` | medium | PASS | **PASS** | 1 | `62.5g / SF=5.37 / 0.070mm / 12413Hz` |
| `CFB-014` | `reducer_flange` | hard | FATAL_WRONG_SURFACE: RuntimeError: Surface selector 'BOSS_TO | **PASS** | 3 | `174.8g / SF=16.19 / 0.007mm / 46773Hz` |
| `CFB-015` | `reducer_flange` | hard | mass=725.6g > max=580.0g | **PASS** | 3 | `566.0g / SF=5.82 / 0.006mm / 36293Hz` |

## 3. 闭环自愈前后对比图集

### 15 题 Pass@1 vs 闭环自愈对比（+80.0 pp 提升）
![Pass@1 vs Closed-Loop Self-Healing](assets/w8_selfheal_benchmark_chart.png)

### 旗舰自愈案例 `CFB-002`：初版红区折弯报警（`SF=0.46`）→ 闭环自愈达标（`SF=3.31`）
![CFB-002 Iter 0 FAIL](assets/w8_cfb002_iter0_fail.png)

![CFB-002 Iter 1 Self-Healed PASS](assets/w8_cfb002_iter1_pass.png)
