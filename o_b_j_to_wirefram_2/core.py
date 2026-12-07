# -*- coding: utf-8 -*-
"""
obj_to_wireframe.py

Converts a standard 3D OBJ mesh into a wireframe model.
Every edge becomes a solid 3D cylinder, and (optionally) every vertex 
becomes a sphere to close the gaps at the joints.
"""

from pathlib import Path
import numpy as np


def parse_obj(obj_path):
    """Reads vertices and faces from an OBJ file."""
    vertices = []
    faces = []
    with open(obj_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line.startswith('v '):
                parts = line.split()
                vertices.append([float(parts[1]), float(parts[2]), float(parts[3])])
            elif line.startswith('f '):
                parts = line.split()[1:]
                # Extract just the vertex indices (ignoring uv/normals)
                face_v = [int(p.split('/')[0]) - 1 for p in parts]
                faces.append(face_v)
    return vertices, faces


def extract_edges(faces):
    """Returns a set of unique undirected edges from faces."""
    edges = set()
    for face in faces:
        n = len(face)
        for i in range(n):
            a, b = face[i], face[(i + 1) % n]
            edges.add(tuple(sorted((a, b))))
    return edges


def generate_sphere_template(radius, sides):
    """Generates a basic UV sphere template to be copied at joints."""
    rings = max(4, sides // 2)
    sectors = max(4, sides)
    
    verts = []
    for i in range(rings + 1):
        lat = np.pi / 2 - i * np.pi / rings
        z = np.sin(lat)
        xy = np.cos(lat)
        for j in range(sectors):
            lon = j * 2 * np.pi / sectors
            x = xy * np.cos(lon)
            y = xy * np.sin(lon)
            verts.append(np.array([x, y, z]) * radius)
            
    faces = []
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


def convert_and_save(obj_path, output_path, wire_diameter=0.5, sides=8, add_joints=True, progress_callback=None):
    """
    Main entry point: Reads OBJ, builds cylinders on edges and spheres on vertices,
    and writes out the combined mesh.
    """
    radius = wire_diameter / 2.0
    
    vertices, faces = parse_obj(obj_path)
    if not vertices:
        raise ValueError(f"No vertices found in {obj_path}")
        
    edges = extract_edges(faces)
    
    out_verts = []
    out_faces = []

    # 1. Generate Cylinders for Edges
    for idx, (a, b) in enumerate(edges):
        p1 = np.array(vertices[a])
        p2 = np.array(vertices[b])
        
        direction = p2 - p1
        length = np.linalg.norm(direction)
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
            
        if progress_callback and idx % 100 == 0:
            # Send rough progress (0 to 80%) for edge generation
            progress_callback(int((idx / len(edges)) * 80))

    # 2. Generate Spheres for Joints
    if add_joints:
        sphere_v, sphere_f = generate_sphere_template(radius, sides)
        for idx, v_orig in enumerate(vertices):
            p = np.array(v_orig)
            base_idx = len(out_verts)
            
            for sv in sphere_v:
                out_verts.append(p + sv)
                
            for sf in sphere_f:
                out_faces.append([base_idx + idx for idx in sf])
                
            if progress_callback and idx % 100 == 0:
                # Progress from 80% to 95%
                progress_callback(80 + int((idx / len(vertices)) * 15))

    # 3. Write Output OBJ
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    
    with open(dst, "w", encoding="utf-8") as f:
        f.write(f"# Wireframe generated from {Path(obj_path).name}\n")
        for v in out_verts:
            f.write(f"v {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
        for face in out_faces:
            # OBJ indices are 1-based
            f.write(f"f {face[0]+1} {face[1]+1} {face[2]+1}\n")
            
    if progress_callback:
        progress_callback(100)