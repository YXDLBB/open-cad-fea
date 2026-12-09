"""Self-contained 3D finite-element mesh container and file-based serialization."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class MeshData:
    """Self-contained 3D finite element mesh ready for CalculiX and PyVista."""

    nodes: dict[int, tuple[float, float, float]]  # 1-indexed node_id -> (x, y, z)
    elements: dict[int, list[int]]  # 1-indexed elem_id -> CalculiX-ordered node_ids
    element_type: str  # "C3D4" or "C3D10"
    volume_element_sets: dict[str, list[int]]  # volume_name -> [elem_id, ...]
    volume_materials: dict[str, str]  # volume_name -> material_key
    surface_node_sets: dict[str, list[int]]  # surface_name -> sorted [node_id, ...]
    surface_areas: dict[str, float] = field(default_factory=dict)

    @property
    def num_nodes(self) -> int:
        return len(self.nodes)

    @property
    def num_elements(self) -> int:
        return len(self.elements)


def save_mesh_data(mesh: MeshData, prefix_path: Path) -> tuple[Path, Path]:
    """Serialize MeshData across worker process boundaries into (.meta.json, .npz)."""
    prefix_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path = prefix_path.with_suffix(".meta.json")
    npz_path = prefix_path.with_suffix(".npz")

    sorted_nids = sorted(mesh.nodes.keys())
    node_ids_arr = np.asarray(sorted_nids, dtype=np.int64)
    node_coords_arr = np.asarray([mesh.nodes[nid] for nid in sorted_nids], dtype=np.float64)

    sorted_eids = sorted(mesh.elements.keys())
    elem_ids_arr = np.asarray(sorted_eids, dtype=np.int64)
    elem_conn_arr = np.asarray([mesh.elements[eid] for eid in sorted_eids], dtype=np.int64)

    np.savez_compressed(
        npz_path,
        node_ids=node_ids_arr,
        node_coords=node_coords_arr,
        elem_ids=elem_ids_arr,
        elem_conn=elem_conn_arr,
    )

    meta = {
        "element_type": mesh.element_type,
        "volume_element_sets": mesh.volume_element_sets,
        "volume_materials": mesh.volume_materials,
        "surface_node_sets": mesh.surface_node_sets,
        "surface_areas": mesh.surface_areas,
    }
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return meta_path, npz_path


def load_mesh_data(prefix_path: Path) -> MeshData:
    """Load MeshData produced by an isolated mesher worker."""
    meta_path = prefix_path.with_suffix(".meta.json")
    npz_path = prefix_path.with_suffix(".npz")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    with np.load(npz_path) as data:
        node_ids = data["node_ids"]
        node_coords = data["node_coords"]
        elem_ids = data["elem_ids"]
        elem_conn = data["elem_conn"]

    nodes = {
        int(nid): (float(c[0]), float(c[1]), float(c[2]))
        for nid, c in zip(node_ids, node_coords)
    }
    elements = {int(eid): [int(n) for n in row] for eid, row in zip(elem_ids, elem_conn)}

    return MeshData(
        nodes=nodes,
        elements=elements,
        element_type=str(meta["element_type"]),
        volume_element_sets={k: [int(x) for x in v] for k, v in meta["volume_element_sets"].items()},
        volume_materials={str(k): str(v) for k, v in meta["volume_materials"].items()},
        surface_node_sets={k: [int(x) for x in v] for k, v in meta["surface_node_sets"].items()},
        surface_areas={str(k): float(v) for k, v in meta.get("surface_areas", {}).items()},
    )
