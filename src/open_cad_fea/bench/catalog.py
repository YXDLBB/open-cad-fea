"""Curated 15-task cad-fea-bench v1.0 industrial task catalog and JSONL exporter."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from open_cad_fea.bench.schema import BenchmarkTask, KeepInBoxSpec
from open_cad_fea.cad.templates.cantilever_fixture import (
    CantileverFixtureParams,
    cantilever_fixture_surface_rules,
)
from open_cad_fea.cad.templates.l_bracket import LBracketParams, l_bracket_surface_rules
from open_cad_fea.cad.templates.reducer_flange import (
    ReducerFlangeParams,
    reducer_flange_surface_rules,
)
from open_cad_fea.schemas import RemoteForceTorqueLoad, get_project_root


def build_v1_benchmark_tasks() -> list[BenchmarkTask]:
    """Return the canonical 15-task cad-fea-bench v1.0 suite across 3 part families."""
    tasks: list[BenchmarkTask] = []

    # ------------------------------------------------------------------
    # Family 1: L-Bracket Servo / Motor Mounts (CFB-001 .. CFB-005)
    # ------------------------------------------------------------------
    def _l_rules(p_dict: dict[str, float]) -> tuple:
        r = l_bracket_surface_rules(LBracketParams(**p_dict))
        return r[0], r[1]

    # CFB-001: Easy AL_6061_T6 standard NEMA-17 bracket
    p01_ref = {
        "base_len_mm": 64.0, "base_thick_mm": 5.5, "flange_thick_mm": 6.0,
        "gusset_thick_mm": 4.0, "gusset_len_mm": 36.0, "gusset_height_mm": 44.0, "root_fillet_r_mm": 3.5,
    }
    p01_naive = {
        "base_len_mm": 68.0, "base_thick_mm": 8.0, "flange_thick_mm": 8.0,
        "gusset_thick_mm": 6.0, "gusset_len_mm": 42.0, "gusset_height_mm": 48.0, "root_fillet_r_mm": 3.0,
    }  # Overweight 189g > 155g!
    f01, l01 = _l_rules(p01_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-001",
            category="l_bracket",
            difficulty="easy",
            title="NEMA-17 轻量伺服支架 (AL_6061_T6)",
            prompt="设计 6061-T6 铝合金 NEMA-17 L 型电机座：质量 <= 155 g，外伸 40 mm 承受 Fx=-600 N、Fz=-400 N、Mx=18 N·m，要求 SF(p99.5) >= 2.5、max_disp <= 0.20 mm、f1 >= 2500 Hz。",
            material_key="AL_6061_T6",
            envelope_min_mm=(50.0, 50.0, 65.0),
            envelope_max_mm=(72.0, 64.0, 78.0),
            max_mass_g=155.0,
            min_sf_p995=2.5,
            max_disp_mm=0.20,
            min_f1_hz=2500.0,
            fixed_surface=f01,
            load_surface=l01,
            expected_fixed_min_area_mm2=2000.0,
            expected_load_min_area_mm2=2000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="MOTOR_FACE", ref_point_mm=(-40.0, 0.0, 44.0), fx=-600.0, fz=-400.0, mx_nmm=18000.0
            ),
            reference_params=p01_ref,
            naive_pass1_params=p01_naive,
        )
    )

    # CFB-002: Medium High-torque robotic servo AL_6061_T6 (strict mass & stiffness)
    p02_ref = {
        "base_len_mm": 64.0, "base_thick_mm": 4.0, "flange_thick_mm": 6.0,
        "gusset_thick_mm": 3.5, "gusset_len_mm": 38.0, "gusset_height_mm": 50.0, "root_fillet_r_mm": 4.0,
    }
    p02_naive = {
        "base_len_mm": 58.0, "base_thick_mm": 3.5, "flange_thick_mm": 3.5,
        "gusset_thick_mm": 2.5, "gusset_len_mm": 24.0, "gusset_height_mm": 28.0, "root_fillet_r_mm": 2.0,
    }  # Too thin -> SF & disp fail!
    f02, l02 = _l_rules(p02_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-002",
            category="l_bracket",
            difficulty="medium",
            title="高扭矩机器人关节电机座轻量化 (AL_6061_T6)",
            prompt="设计高扭矩 6061-T6 伺服支架：质量 <= 135 g，外伸 45 mm 承受 Fx=-1400 N、Fz=-900 N、Mx=42 N·m，要求 SF >= 2.5、max_disp <= 0.35 mm、f1 >= 2500 Hz。",
            material_key="AL_6061_T6",
            envelope_min_mm=(50.0, 50.0, 65.0),
            envelope_max_mm=(72.0, 64.0, 78.0),
            max_mass_g=135.0,
            min_sf_p995=2.5,
            max_disp_mm=0.35,
            min_f1_hz=2500.0,
            fixed_surface=f02,
            load_surface=l02,
            expected_fixed_min_area_mm2=2000.0,
            expected_load_min_area_mm2=2000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="MOTOR_FACE", ref_point_mm=(-45.0, 0.0, 44.0), fx=-1400.0, fz=-900.0, mx_nmm=42000.0
            ),
            reference_params=p02_ref,
            naive_pass1_params=p02_naive,
        )
    )

    # CFB-003: Medium PA12_SLS 3D-printed bracket
    p03_ref = {
        "base_len_mm": 64.0, "base_thick_mm": 6.5, "flange_thick_mm": 7.5,
        "gusset_thick_mm": 5.0, "gusset_len_mm": 40.0, "gusset_height_mm": 48.0, "root_fillet_r_mm": 4.0,
    }
    p03_naive = {
        "base_len_mm": 60.0, "base_thick_mm": 3.5, "flange_thick_mm": 4.0,
        "gusset_thick_mm": 2.5, "gusset_len_mm": 24.0, "gusset_height_mm": 30.0, "root_fillet_r_mm": 2.0,
    }  # Too flexible in PA12!
    f03, l03 = _l_rules(p03_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-003",
            category="l_bracket",
            difficulty="medium",
            title="PA12 SLS 工业 3D 打印轻量化舵机座",
            prompt="采用 PA12_SLS 尼龙打印支架：质量 <= 72 g，外伸 35 mm 承受 Fx=-110 N、Fz=-75 N、Mx=3.5 N·m，要求 SF >= 2.5、max_disp <= 0.55 mm、f1 >= 550 Hz。",
            material_key="PA12_SLS",
            envelope_min_mm=(50.0, 50.0, 65.0),
            envelope_max_mm=(72.0, 64.0, 78.0),
            max_mass_g=72.0,
            min_sf_p995=2.5,
            max_disp_mm=0.55,
            min_f1_hz=550.0,
            fixed_surface=f03,
            load_surface=l03,
            expected_fixed_min_area_mm2=2000.0,
            expected_load_min_area_mm2=2000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="MOTOR_FACE", ref_point_mm=(-35.0, 0.0, 44.0), fx=-110.0, fz=-75.0, mx_nmm=3500.0
            ),
            reference_params=p03_ref,
            naive_pass1_params=p03_naive,
        )
    )

    # CFB-004: Hard Compact AL_7075_T6 high-load bracket
    p04_ref = {
        "base_len_mm": 58.0, "base_thick_mm": 5.5, "flange_thick_mm": 7.0,
        "gusset_thick_mm": 4.5, "gusset_len_mm": 38.0, "gusset_height_mm": 50.0, "root_fillet_r_mm": 4.0,
    }
    p04_naive = {
        "base_len_mm": 66.0, "base_thick_mm": 6.0, "flange_thick_mm": 6.0,
        "gusset_thick_mm": 4.0, "gusset_len_mm": 36.0, "gusset_height_mm": 44.0, "root_fillet_r_mm": 3.0,
    }  # Violates compact base_len <= 60mm envelope!
    f04, l04 = _l_rules(p04_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-004",
            category="l_bracket",
            difficulty="hard",
            title="紧凑包络高载荷 7075-T6 执行器安装座",
            prompt="紧凑空间内设计 7075-T6 安装座：X 向总长 <= 60 mm，质量 <= 165 g，外伸 45 mm 承受 Fx=-2400 N、Fz=-1400 N、Mx=65 N·m，要求 SF >= 2.5、max_disp <= 0.42 mm、f1 >= 2800 Hz。",
            material_key="AL_7075_T6",
            envelope_min_mm=(50.0, 50.0, 65.0),
            envelope_max_mm=(60.0, 64.0, 78.0),
            max_mass_g=165.0,
            min_sf_p995=2.5,
            max_disp_mm=0.42,
            min_f1_hz=2800.0,
            fixed_surface=f04,
            load_surface=l04,
            expected_fixed_min_area_mm2=2000.0,
            expected_load_min_area_mm2=2000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="MOTOR_FACE", ref_point_mm=(-45.0, 0.0, 44.0), fx=-2400.0, fz=-1400.0, mx_nmm=65000.0
            ),
            reference_params=p04_ref,
            naive_pass1_params=p04_naive,
        )
    )

    # CFB-005: Hard Keep-In wiring corridor avoidance
    p05_ref = {
        "base_len_mm": 66.0, "base_thick_mm": 5.5, "flange_thick_mm": 6.5,
        "gusset_thick_mm": 4.0, "gusset_len_mm": 34.0, "gusset_height_mm": 48.0, "root_fillet_r_mm": 3.5,
    }
    p05_naive = {
        "base_len_mm": 68.0, "base_thick_mm": 7.0, "flange_thick_mm": 7.0,
        "gusset_thick_mm": 5.0, "gusset_len_mm": 44.0, "gusset_height_mm": 48.0, "root_fillet_r_mm": 3.0,
    }  # Gusset reaches X=51mm -> collides with keep-in box X in [46, 68], Z in [12, 72]!
    f05, l05 = _l_rules(p05_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-005",
            category="l_bracket",
            difficulty="hard",
            title="带线束插头 Keep-In 避障空间的电机座",
            prompt="设计 6061-T6 电机座，同时严禁侵入前端线束插头净空区（X∈[46, 68], Y∈[-30, 30], Z∈[12, 72] mm）：质量 <= 160 g，承受 Fx=-1100 N、Fz=-700 N、Mx=30 N·m，要求 SF >= 2.5、max_disp <= 0.35 mm。",
            material_key="AL_6061_T6",
            envelope_min_mm=(50.0, 50.0, 65.0),
            envelope_max_mm=(72.0, 64.0, 78.0),
            max_mass_g=160.0,
            min_sf_p995=2.5,
            max_disp_mm=0.35,
            min_f1_hz=2500.0,
            fixed_surface=f05,
            load_surface=l05,
            expected_fixed_min_area_mm2=2000.0,
            expected_load_min_area_mm2=2000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="MOTOR_FACE", ref_point_mm=(-40.0, 0.0, 44.0), fx=-1100.0, fz=-700.0, mx_nmm=30000.0
            ),
            keep_in_boxes=[
                KeepInBoxSpec(name="CABLE_PLUG_CLEARANCE", xmin=46.0, ymin=-30.0, zmin=12.0, xmax=68.0, ymax=30.0, zmax=72.0)
            ],
            reference_params=p05_ref,
            naive_pass1_params=p05_naive,
        )
    )

    # ------------------------------------------------------------------
    # Family 2: Cantilever Gripper / Sensor Fixtures (CFB-006 .. CFB-010)
    # ------------------------------------------------------------------
    def _c_rules(p_dict: dict[str, float]) -> tuple:
        r = cantilever_fixture_surface_rules(CantileverFixtureParams(**p_dict))
        return r[0], r[1]

    # CFB-006: Easy standard 140mm AL_6061_T6 sensor arm
    p06_ref = {
        "total_len_mm": 140.0, "mount_thick_mm": 9.0, "arm_width_mm": 20.0,
        "arm_root_height_mm": 38.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 4.5, "flange_wall_mm": 4.5,
    }
    p06_naive = {
        "total_len_mm": 140.0, "mount_thick_mm": 12.0, "arm_width_mm": 26.0,
        "arm_root_height_mm": 44.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 8.0, "flange_wall_mm": 6.5,
    }  # Overweight > 235g!
    f06, l06 = _c_rules(p06_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-006",
            category="cantilever_fixture",
            difficulty="easy",
            title="140mm 视觉传感器工字悬臂支架 (AL_6061_T6)",
            prompt="设计 140 mm 6061-T6 工字挖槽悬臂支架：质量 <= 235 g，末端上方 35 mm 承受 Fz=-300 N、Fy=100 N、Mz=12 N·m，要求 SF >= 3.0、max_disp <= 0.45 mm、f1 >= 500 Hz。",
            material_key="AL_6061_T6",
            envelope_min_mm=(135.0, 50.0, 50.0),
            envelope_max_mm=(145.0, 62.0, 62.0),
            max_mass_g=235.0,
            min_sf_p995=3.0,
            max_disp_mm=0.45,
            min_f1_hz=500.0,
            fixed_surface=f06,
            load_surface=l06,
            expected_fixed_min_area_mm2=1800.0,
            expected_load_min_area_mm2=700.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="TIP_PAD_TOP", ref_point_mm=(124.0, 0.0, 35.0), fz=-300.0, fy=100.0, mz_nmm=12000.0
            ),
            reference_params=p06_ref,
            naive_pass1_params=p06_naive,
        )
    )

    # CFB-007: Medium 180mm long-reach gripper arm
    p07_ref = {
        "total_len_mm": 180.0, "mount_thick_mm": 10.0, "arm_width_mm": 22.0,
        "arm_root_height_mm": 48.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 4.5, "flange_wall_mm": 5.5,
    }
    p07_naive = {
        "total_len_mm": 180.0, "mount_thick_mm": 8.0, "arm_width_mm": 14.0,
        "arm_root_height_mm": 26.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 3.5, "flange_wall_mm": 3.0,
    }  # Deflection & f1 fail!
    f07, l07 = _c_rules(p07_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-007",
            category="cantilever_fixture",
            difficulty="medium",
            title="180mm 长悬伸非标夹爪臂 (AL_6061_T6)",
            prompt="设计 180 mm 长悬伸 6061-T6 夹爪臂：质量 <= 285 g，末端上方 35 mm 承受 Fz=-350 N、Fy=120 N、Mz=15 N·m，要求 SF >= 2.5、max_disp <= 0.70 mm、f1 >= 360 Hz。",
            material_key="AL_6061_T6",
            envelope_min_mm=(175.0, 50.0, 50.0),
            envelope_max_mm=(185.0, 62.0, 62.0),
            max_mass_g=285.0,
            min_sf_p995=2.5,
            max_disp_mm=0.70,
            min_f1_hz=360.0,
            fixed_surface=f07,
            load_surface=l07,
            expected_fixed_min_area_mm2=1800.0,
            expected_load_min_area_mm2=700.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="TIP_PAD_TOP", ref_point_mm=(164.0, 0.0, 35.0), fz=-350.0, fy=120.0, mz_nmm=15000.0
            ),
            reference_params=p07_ref,
            naive_pass1_params=p07_naive,
        )
    )

    # CFB-008: Medium PETG_CF_FDM rapid-prototype camera boom
    p08_ref = {
        "total_len_mm": 140.0, "mount_thick_mm": 10.0, "arm_width_mm": 22.0,
        "arm_root_height_mm": 40.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 5.0, "flange_wall_mm": 5.0,
    }
    p08_naive = {
        "total_len_mm": 140.0, "mount_thick_mm": 7.0, "arm_width_mm": 14.0,
        "arm_root_height_mm": 24.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 3.0, "flange_wall_mm": 2.8,
    }  # Too compliant in PETG-CF!
    f08, l08 = _c_rules(p08_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-008",
            category="cantilever_fixture",
            difficulty="medium",
            title="PETG-CF 碳纤 3D 打印相机悬臂",
            prompt="采用 PETG_CF_FDM 碳纤尼龙打印 140 mm 相机悬臂：质量 <= 125 g，末端承受 Fz=-40 N、Fy=15 N、Mz=1.8 N·m，要求 SF >= 2.5、max_disp <= 1.00 mm、f1 >= 180 Hz。",
            material_key="PETG_CF_FDM",
            envelope_min_mm=(135.0, 50.0, 50.0),
            envelope_max_mm=(145.0, 62.0, 62.0),
            max_mass_g=125.0,
            min_sf_p995=2.5,
            max_disp_mm=1.00,
            min_f1_hz=180.0,
            fixed_surface=f08,
            load_surface=l08,
            expected_fixed_min_area_mm2=1800.0,
            expected_load_min_area_mm2=700.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="TIP_PAD_TOP", ref_point_mm=(124.0, 0.0, 35.0), fz=-40.0, fy=15.0, mz_nmm=1800.0
            ),
            reference_params=p08_ref,
            naive_pass1_params=p08_naive,
        )
    )

    # CFB-009: Hard High-frequency LiDAR arm (AL_7075_T6)
    p09_ref = {
        "total_len_mm": 140.0, "mount_thick_mm": 10.0, "arm_width_mm": 24.0,
        "arm_root_height_mm": 44.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 4.0, "flange_wall_mm": 5.5,
    }
    p09_naive = {
        "total_len_mm": 140.0, "mount_thick_mm": 8.0, "arm_width_mm": 16.0,
        "arm_root_height_mm": 30.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 4.0, "flange_wall_mm": 3.5,
    }  # Fails f1 >= 680Hz and disp <= 0.42mm!
    f09, l09 = _c_rules(p09_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-009",
            category="cantilever_fixture",
            difficulty="hard",
            title="高频抗振激光雷达悬臂 (AL_7075_T6)",
            prompt="设计高刚度 7075-T6 激光雷达悬臂（140 mm）：质量 <= 265 g，末端承受 Fz=-450 N、Fy=140 N、Mz=16 N·m，要求 SF >= 3.0、max_disp <= 0.42 mm、f1 >= 680 Hz。",
            material_key="AL_7075_T6",
            envelope_min_mm=(135.0, 50.0, 50.0),
            envelope_max_mm=(145.0, 62.0, 62.0),
            max_mass_g=265.0,
            min_sf_p995=3.0,
            max_disp_mm=0.42,
            min_f1_hz=680.0,
            fixed_surface=f09,
            load_surface=l09,
            expected_fixed_min_area_mm2=1800.0,
            expected_load_min_area_mm2=700.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="TIP_PAD_TOP", ref_point_mm=(124.0, 0.0, 35.0), fz=-450.0, fy=140.0, mz_nmm=16000.0
            ),
            reference_params=p09_ref,
            naive_pass1_params=p09_naive,
        )
    )

    # CFB-010: Hard Heavy-duty STEEL_45 clamping arm
    p10_ref = {
        "total_len_mm": 140.0, "mount_thick_mm": 10.0, "arm_width_mm": 22.0,
        "arm_root_height_mm": 46.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 4.0, "flange_wall_mm": 5.5,
    }
    p10_naive = {
        "total_len_mm": 140.0, "mount_thick_mm": 14.0, "arm_width_mm": 28.0,
        "arm_root_height_mm": 46.0, "arm_tip_height_mm": 20.0, "web_thick_mm": 9.0, "flange_wall_mm": 6.5,
    }  # Way overweight in steel (> 720g)!
    f10, l10 = _c_rules(p10_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-010",
            category="cantilever_fixture",
            difficulty="hard",
            title="45# 钢重载气动夹具悬臂减重",
            prompt="设计 45# 钢重载夹具悬臂（140 mm）：质量 <= 710 g，末端承受 Fz=-1000 N、Fy=250 N、Mz=30 N·m，要求 SF >= 2.2、max_disp <= 0.38 mm、f1 >= 600 Hz。",
            material_key="STEEL_45",
            envelope_min_mm=(135.0, 50.0, 50.0),
            envelope_max_mm=(145.0, 62.0, 62.0),
            max_mass_g=710.0,
            min_sf_p995=2.2,
            max_disp_mm=0.38,
            min_f1_hz=600.0,
            fixed_surface=f10,
            load_surface=l10,
            expected_fixed_min_area_mm2=1800.0,
            expected_load_min_area_mm2=700.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="TIP_PAD_TOP", ref_point_mm=(124.0, 0.0, 35.0), fz=-1000.0, fy=250.0, mz_nmm=30000.0
            ),
            reference_params=p10_ref,
            naive_pass1_params=p10_naive,
        )
    )

    # ------------------------------------------------------------------
    # Family 3: Robotic Reducer Adapter Flanges (CFB-011 .. CFB-015)
    # ------------------------------------------------------------------
    def _r_rules(p_dict: dict[str, Any]) -> tuple:
        r = reducer_flange_surface_rules(ReducerFlangeParams(**p_dict))
        return r[0], r[1]

    # CFB-011: Easy standard AL_6061_T6 wrist reducer flange
    p11_ref = {
        "outer_dia_mm": 92.0, "boss_od_mm": 54.0, "base_thick_mm": 6.0,
        "total_height_mm": 22.0, "rib_thick_mm": 4.0, "outer_bolt_count": 6,
    }
    p11_naive = {
        "outer_dia_mm": 92.0, "boss_od_mm": 56.0, "base_thick_mm": 11.0,
        "total_height_mm": 22.0, "rib_thick_mm": 7.0, "outer_bolt_count": 6,
    }  # Overweight > 195g!
    f11, l11 = _r_rules(p11_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-011",
            category="reducer_flange",
            difficulty="easy",
            title="6061-T6 协作机器人腕部减速器法兰",
            prompt="设计 Ø92×22 mm 6061-T6 减速器输出法兰：质量 <= 185 g，轴端上方 20 mm 承受 Mz=80 N·m 扭矩 + Fx=600 N + Fz=-1500 N，要求 SF >= 3.0、max_disp <= 0.015 mm、f1 >= 15000 Hz。",
            material_key="AL_6061_T6",
            envelope_min_mm=(88.0, 88.0, 20.0),
            envelope_max_mm=(96.0, 96.0, 24.0),
            max_mass_g=185.0,
            min_sf_p995=3.0,
            max_disp_mm=0.015,
            min_f1_hz=15000.0,
            fixed_surface=f11,
            load_surface=l11,
            expected_fixed_min_area_mm2=4000.0,
            expected_load_min_area_mm2=1000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="BOSS_TOP", ref_point_mm=(0.0, 0.0, 42.0), fx=600.0, fz=-1500.0, mz_nmm=80000.0
            ),
            reference_params=p11_ref,
            naive_pass1_params=p11_naive,
        )
    )

    # CFB-012: Medium High-torque harmonic drive AL_7075_T6 flange
    p12_ref = {
        "outer_dia_mm": 92.0, "boss_od_mm": 56.0, "base_thick_mm": 7.5,
        "total_height_mm": 22.0, "rib_thick_mm": 5.5, "outer_bolt_count": 6,
    }
    p12_naive = {
        "outer_dia_mm": 92.0, "boss_od_mm": 50.0, "base_thick_mm": 4.0,
        "total_height_mm": 22.0, "rib_thick_mm": 2.5, "outer_bolt_count": 6,
    }  # Too thin for 450 N*m shock torque + radial shear -> SF fails!
    f12, l12 = _r_rules(p12_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-012",
            category="reducer_flange",
            difficulty="medium",
            title="谐波减速器高冲击扭矩法兰 (AL_7075_T6)",
            prompt="设计 7075-T6 谐波减速器峰值冲击法兰（Ø92×22 mm）：质量 <= 230 g，轴端上方 25 mm 承受 Mz=550 N·m 冲击扭矩 + Fx=4000 N 倾覆剪力，要求 SF >= 2.5、max_disp <= 0.04 mm。",
            material_key="AL_7075_T6",
            envelope_min_mm=(88.0, 88.0, 20.0),
            envelope_max_mm=(96.0, 96.0, 24.0),
            max_mass_g=230.0,
            min_sf_p995=2.5,
            max_disp_mm=0.04,
            min_f1_hz=15000.0,
            fixed_surface=f12,
            load_surface=l12,
            expected_fixed_min_area_mm2=4000.0,
            expected_load_min_area_mm2=1000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="BOSS_TOP", ref_point_mm=(0.0, 0.0, 47.0), fx=4000.0, fz=-2000.0, mz_nmm=550000.0
            ),
            reference_params=p12_ref,
            naive_pass1_params=p12_naive,
        )
    )

    # CFB-013: Medium PA66_GF30_COND lightweight cobot flange
    p13_ref = {
        "outer_dia_mm": 92.0, "boss_od_mm": 56.0, "base_thick_mm": 7.0,
        "total_height_mm": 22.0, "rib_thick_mm": 5.0, "outer_bolt_count": 6,
    }
    p13_naive = {
        "outer_dia_mm": 92.0, "boss_od_mm": 50.0, "base_thick_mm": 3.5,
        "total_height_mm": 22.0, "rib_thick_mm": 2.5, "outer_bolt_count": 6,
    }  # Too flexible in PA66-GF30 -> disp & SF fail!
    f13, l13 = _r_rules(p13_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-013",
            category="reducer_flange",
            difficulty="medium",
            title="PA66-GF30 注塑轻量化协作关节法兰",
            prompt="采用 PA66_GF30_COND 玻纤增强尼龙注塑法兰（Ø92×22 mm）：质量 <= 105 g，轴端上方 20 mm 承受 Mz=120 N·m + Fx=900 N，要求 SF >= 2.5、max_disp <= 0.08 mm、f1 >= 8000 Hz。",
            material_key="PA66_GF30_COND",
            envelope_min_mm=(88.0, 88.0, 20.0),
            envelope_max_mm=(96.0, 96.0, 24.0),
            max_mass_g=105.0,
            min_sf_p995=2.5,
            max_disp_mm=0.08,
            min_f1_hz=8000.0,
            fixed_surface=f13,
            load_surface=l13,
            expected_fixed_min_area_mm2=4000.0,
            expected_load_min_area_mm2=1000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="BOSS_TOP", ref_point_mm=(0.0, 0.0, 42.0), fx=900.0, fz=-500.0, mz_nmm=120000.0
            ),
            reference_params=p13_ref,
            naive_pass1_params=p13_naive,
        )
    )

    # CFB-014: Hard Low-profile compact height <= 18mm AL_7075_T6 flange
    p14_ref = {
        "outer_dia_mm": 92.0, "boss_od_mm": 56.0, "base_thick_mm": 6.5,
        "total_height_mm": 17.0, "rib_thick_mm": 5.0, "outer_bolt_count": 6,
    }
    p14_naive = {
        "outer_dia_mm": 92.0, "boss_od_mm": 54.0, "base_thick_mm": 7.0,
        "total_height_mm": 22.0, "rib_thick_mm": 4.5, "outer_bolt_count": 6,
    }  # Violates low-profile height <= 18mm envelope!
    f14, l14 = _r_rules(p14_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-014",
            category="reducer_flange",
            difficulty="hard",
            title="超薄紧凑型减速器转接法兰 (H <= 18 mm)",
            prompt="紧凑轴向空间设计 7075-T6 超薄减速器法兰：总高严格 <= 18 mm（Ø92 mm），质量 <= 185 g，顶部 20 mm 处承受 Mz=360 N·m + Fx=2500 N，要求 SF >= 2.5、max_disp <= 0.03 mm。",
            material_key="AL_7075_T6",
            envelope_min_mm=(88.0, 88.0, 14.0),
            envelope_max_mm=(96.0, 96.0, 18.0),
            max_mass_g=185.0,
            min_sf_p995=2.5,
            max_disp_mm=0.03,
            min_f1_hz=15000.0,
            fixed_surface=f14,
            load_surface=l14,
            expected_fixed_min_area_mm2=4000.0,
            expected_load_min_area_mm2=1000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="BOSS_TOP", ref_point_mm=(0.0, 0.0, 37.0), fx=2500.0, fz=-1500.0, mz_nmm=360000.0
            ),
            reference_params=p14_ref,
            naive_pass1_params=p14_naive,
        )
    )

    # CFB-015: Hard Heavy-duty STEEL_45 8-bolt industrial flange
    p15_ref = {
        "outer_dia_mm": 92.0, "boss_od_mm": 56.0, "base_thick_mm": 6.5,
        "total_height_mm": 22.0, "rib_thick_mm": 5.0, "outer_bolt_count": 8,
    }
    p15_naive = {
        "outer_dia_mm": 92.0, "boss_od_mm": 58.0, "base_thick_mm": 12.0,
        "total_height_mm": 22.0, "rib_thick_mm": 7.5, "outer_bolt_count": 8,
    }  # Way overweight > 600g!
    f15, l15 = _r_rules(p15_ref)
    tasks.append(
        BenchmarkTask(
            task_id="CFB-015",
            category="reducer_flange",
            difficulty="hard",
            title="45# 钢 8 孔重载工业关节法兰",
            prompt="设计 45# 钢 8 孔重载减速器法兰（Ø92×22 mm）：质量 <= 580 g，顶部 25 mm 处承受 Mz=600 N·m + Fx=4500 N + Fz=-4000 N，要求 SF >= 2.2、max_disp <= 0.02 mm。",
            material_key="STEEL_45",
            envelope_min_mm=(88.0, 88.0, 20.0),
            envelope_max_mm=(96.0, 96.0, 24.0),
            max_mass_g=580.0,
            min_sf_p995=2.2,
            max_disp_mm=0.02,
            min_f1_hz=15000.0,
            fixed_surface=f15,
            load_surface=l15,
            expected_fixed_min_area_mm2=4000.0,
            expected_load_min_area_mm2=1000.0,
            remote_load=RemoteForceTorqueLoad(
                node_set="BOSS_TOP", ref_point_mm=(0.0, 0.0, 47.0), fx=4500.0, fz=-4000.0, mz_nmm=600000.0
            ),
            reference_params=p15_ref,
            naive_pass1_params=p15_naive,
        )
    )

    return tasks


def export_v1_tasks_jsonl(out_path: Path | None = None) -> Path:
    """Serialize all 15 cad-fea-bench v1.0 tasks to a Git-friendly JSONL file."""
    target = out_path or (get_project_root() / "bench" / "tasks_v1.jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    tasks = build_v1_benchmark_tasks()
    lines = [t.model_dump_json() for t in tasks]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target
