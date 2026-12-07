# -*- coding: utf-8 -*-
"""
obj_to_wireframe.py

Converts a standard 3D OBJ mesh into a wireframe model.
Every edge becomes a solid 3D cylinder, and (optionally) every vertex
becomes a sphere to close the gaps at the joints.
"""

from pathlib import Path
from typing import Callable, List, Optional, Sequence, Set, Tuple

import numpy as np

ProgressCallback = Optional[Callable[[int], None]]


def _parse_obj(obj_path: Path) -> Tuple[List[List[float]], List[List[int]]]:
    """Reads vertices and faces from an OBJ file."""
    vertices: List[List[float]] = []
    faces: List[List[int]] = []
    with open(obj_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("v "):
                parts = line.split()
                vertices.append([float(parts[1]), float(parts[2]), float(parts[3])])
            elif line.startswith("f "):
                parts = line.split()[1:]
                # Extract just the vertex indices (ignoring uv/normals)
                face_v = [int(p.split("/")[0]) - 1 for p in parts]
                faces.append(face_v)
    return vertices, faces


def _extract_edges(faces: Sequence[Sequence[int]]) -> Set[Tuple[int, int]]:
    """Returns a set of unique undirected edges from faces."""
    edges: Set[Tuple[int, int]] = set()
    for face in faces:
        n = len(face)
        for i in range(n):
            a, b = face[i], face[(i + 1) % n]
            edges.add(tuple(sorted((a, b))))
    return edges


def _generate_sphere_template(
    radius: float, sides: int
) -> Tuple[List[np.ndarray], List[List[int]]]:
    """Generates a basic UV sphere template to be copied at joints."""
    rings = max(4, sides // 2)
    sectors = max(4, sides)

    verts: List[np.ndarray] = []
    for i in range(rings + 1):
        lat = np.pi / 2 - i * np.pi / rings
        z = np.sin(lat)
        xy = np.cos(lat)
        for j in range(sectors):
            lon = j * 2 * np.pi / sectors
            x = xy * np.cos(lon)
            y = xy * np.sin(lon)
            verts.append(np.array([x, y, z]) * radius)

    faces: List[List[int]] = []
    for i in range(rings):
        for j in range(sectors):
            nxt_j = (j + 1) % sectors
            top_l = i * sectors + j
            top_r = i * sectors + nxt_j
            bot_l = (i + 1) * sectors + j
            bot_r = (i + 1) * sectors + nxt_j
            # Two triangles per quad
            faces.append([top_l, bot_l, top_r])
            faces.append([top_r, bot_l, bot_r])

    return verts, faces


def run(
    obj_path: str,
    output_path: str,
    wire_diameter: float = 0.5,
    sides: int = 8,
    add_joints: bool = True,
    overwrite: bool = True,
    progress_callback: ProgressCallback = None,
) -> str:
    """Convert an OBJ mesh into a wireframe OBJ of cylinders (and joint spheres).

    Reads vertices and faces from ``obj_path``, builds a solid cylinder for
    every unique edge and (optionally) a sphere at every vertex, then writes
    the combined mesh to ``output_path``.

    Args:
        obj_path: Path to the source OBJ file.
        output_path: Path where the wireframe OBJ will be written.
        wire_diameter: Diameter of the wire cylinders and joint spheres.
        sides: Number of radial segments used for cylinders and spheres.
        add_joints: If True, place a sphere at every vertex to close gaps.
        overwrite: If False, raise when ``output_path`` already exists.
        progress_callback: Optional callable receiving integer progress 0..100.

    Returns:
        The absolute path of the written output file as a string.

    Raises:
        ValueError: If inputs are invalid (bad paths, non-positive sizes,
            empty mesh, or output exists while ``overwrite`` is False).
        RuntimeError: If the OBJ file cannot be read or the output cannot be
            written.
    """
    if not isinstance(obj_path, str) or not obj_path:
        raise ValueError("'obj_path' must be a non-empty string.")
    if not isinstance(output_path, str) or not output_path:
        raise ValueError("'output_path' must be a non-empty string.")
    if not isinstance(wire_diameter, (int, float)) or wire_diameter <= 0:
        raise ValueError("'wire_diameter' must be a positive number.")
    if not isinstance(sides, int) or isinstance(sides, bool) or sides < 3:
        raise ValueError("'sides' must be an integer >= 3.")

    src = Path(obj_path).resolve()
    if not src.is_file():
        raise ValueError(f"'{obj_path}' is not a valid file.")

    dst = Path(output_path).resolve()
    if dst.exists() and not overwrite:
        raise ValueError(f"Output file '{output_path}' already exists.")
    if dst == src:
        raise ValueError("'output_path' must differ from 'obj_path'.")

    radius = float(wire_diameter) / 2.0

    try:
        vertices, faces = _parse_obj(src)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Failed to read OBJ file '{obj_path}': {exc}") from exc

    if not vertices:
        raise ValueError(f"No vertices found in '{obj_path}'.")

    edges = _extract_edges(faces)

    out_verts: List[np.ndarray] = []
    out_faces: List[List[int]] = []

    # 1. Generate Cylinders for Edges
    total_edges = len(edges)
    for idx, (a, b) in enumerate(edges):
        p1 = np.array(vertices[a])
        p2 = np.array(vertices[b])

        direction = p2 - p1
        length = float(np.linalg.norm(direction))
        if length < 1e-6:
            continue

        direction /= length

        # Find orthogonal vectors to build the circle around the axis
        if abs(direction[0]) < 0.9:
            temp = np.array([1.0, 0.0, 0.0])
        else:
            temp = np.array([0.0, 1.0, 0.0])

        u = np.cross(direction, temp)
        u /= np.linalg.norm(u)
        v = np.cross(direction, u)

        base_idx = len(out_verts)

        # Generate ring vertices at p1 and p2
        for i in range(sides):
            angle = i * 2 * np.pi / sides
            offset = radius * (np.cos(angle) * u + np.sin(angle) * v)
            out_verts.append(p1 + offset)  # Bottom ring
            out_verts.append(p2 + offset)  # Top ring

        # Stitch faces
        for i in range(sides):
            nxt_i = (i + 1) % sides
            i_b = base_idx + i * 2
            i_t = base_idx + i * 2 + 1
            n_b = base_idx + nxt_i * 2
            n_t = base_idx + nxt_i * 2 + 1

            out_faces.append([i_b, n_b, i_t])
            out_faces.append([n_b, n_t, i_t])

        if progress_callback and total_edges and idx % 100 == 0:
            # Rough progress (0 to 80%) for edge generation
            progress_callback(int((idx / total_edges) * 80))

    # 2. Generate Spheres for Joints
    if add_joints:
        sphere_v, sphere_f = _generate_sphere_template(radius, sides)
        total_verts = len(vertices)
        for idx, v_orig in enumerate(vertices):
            p = np.array(v_orig)
            base_idx = len(out_verts)

            for sv in sphere_v:
                out_verts.append(p + sv)

            for sf in sphere_f:
                out_faces.append([base_idx + fi for fi in sf])

            if progress_callback and total_verts and idx % 100 == 0:
                # Progress from 80% to 95%
                progress_callback(80 + int((idx / total_verts) * 15))

    # 3. Write Output OBJ
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "w", encoding="utf-8") as f:
            f.write(f"# Wireframe generated from {src.name}\n")
            for v in out_verts:
                f.write(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
            for face in out_faces:
                # OBJ indices are 1-based
                f.write(f"f {face[0] + 1} {face[1] + 1} {face[2] + 1}\n")
    except OSError as exc:
        raise RuntimeError(f"Failed to write output file '{output_path}': {exc}") from exc

    if progress_callback:
        progress_callback(100)

    return str(dst)
