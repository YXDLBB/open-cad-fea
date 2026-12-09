# Third-Party Notices & License Isolation Boundaries

`open-cad-fea` orchestrates open-source CAD, meshing, and FEA tools across explicit
process and file-contract boundaries so downstream open-core and enterprise
deployments remain clean and auditable.

| Component | Upstream License | Integration Boundary in `open-cad-fea` |
| :--- | :--- | :--- |
| **build123d / OpenCASCADE (OCCT / OCP)** | Apache-2.0 / LGPL-2.1 (with OCCT exception) | Standard Python library import for parametric B-Rep modeling and STEP/STL export |
| **Gmsh** | **GPLv2+** | Executed in an isolated subprocess worker (`python -m open_cad_fea.cae.mesher_worker`) communicating strictly via JSON/NPZ/STEP files (`mesh_step_assembly_isolated`). Core orchestration and private commercial layers do not import `gmsh` in-process. |
| **CalculiX (`ccx`)** | **GPLv2** | Executed as a separate external CLI binary (`ccx -i <job>`) via `subprocess.run`, communicating strictly via `.inp` / `.frd` / `.dat` files. |
| **PyVista / VTK** | MIT / BSD-3-Clause | Standard Python library import for headless off-screen rendering |
| **Optuna** | MIT | Standard Python library import for multi-objective optimization |

When redistributing prebuilt Docker images containing `calculix-ccx` and `gmsh`,
include the Debian/upstream source notices and keep proprietary commercial
orchestration layers outside the GPL worker process.
