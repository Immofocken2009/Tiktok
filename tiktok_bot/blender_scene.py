"""Läuft IN Blender: rendert eine nahtlose Hintergrund-Schleife als PNG-Folge.

blender -b --factory-startup --python-exit-code 1 -P blender_scene.py -- \
        --scene tunnel --color 1,0.7,0.1 --out ordner
"""
import argparse
import math
import random
import sys

import bpy
from mathutils import Vector

TAU = math.tau


def material(color, strength):
    mat = bpy.data.materials.new("m")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    nodes.clear()
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (*color, 1)
    emission.inputs["Strength"].default_value = strength
    mat.node_tree.links.new(emission.outputs[0], nodes.new("ShaderNodeOutputMaterial").inputs[0])
    return mat


def metal(color):
    mat = bpy.data.materials.new("metal")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Metallic"].default_value = 0.9
    bsdf.inputs["Roughness"].default_value = 0.25
    return mat


def add(obj, mat):
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return obj


def cube(location, size, mat):
    bpy.ops.mesh.primitive_cube_add(size=size, location=location)
    obj = bpy.context.object
    bevel = obj.modifiers.new("bevel", "BEVEL")
    bevel.width, bevel.segments = size * 0.08, 2
    return add(obj, mat)


def light(location, color, energy):
    data = bpy.data.lights.new("l", "AREA")
    data.energy, data.color, data.size = energy, color, 6
    obj = bpy.data.objects.new("l", data)
    obj.location = location
    obj.rotation_euler = (-Vector(location)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(obj)


# Jede Szene liefert (Kameraposition, Blickziel, update(t)); t läuft von 0 bis 1 und wieder von vorn

def tunnel(color, rng):
    glow, dim = material(color, 2.5), material(color, 0.35)
    rings = []
    for i in range(22):
        bpy.ops.mesh.primitive_torus_add(major_radius=3.2, minor_radius=0.05 if i % 2 else 0.1,
                                         major_segments=6, minor_segments=8)
        ring = add(bpy.context.object, glow if i % 2 == 0 else dim)
        rings.append(ring)

    def update(t):
        for i, ring in enumerate(rings):
            ring.location = (0, (i - t * 2) * 2.2, 0)  # Muster wiederholt sich alle 2 Ringe
            ring.rotation_euler = (math.pi / 2, (i - t * 2) * 0.16, 0)

    return (0, -3, 0), (0, 10, 0), update


def cubes(color, rng):
    mats = [metal(color), metal((0.35, 0.4, 0.55)), material(color, 1.8)]
    items = []
    for _ in range(46):
        pos = Vector((rng.uniform(-6, 6), rng.uniform(-3, 9), rng.uniform(-10, 10)))
        obj = cube(pos, rng.uniform(0.3, 1.1), rng.choices(mats, (5, 4, 1))[0])
        items.append((obj, pos, rng.random(), rng.choice([-1, 1])))
    light((8, -8, 8), (1, 0.95, 0.9), 1800)
    light((-9, -4, -3), color, 1200)

    def update(t):
        for obj, pos, phase, turn in items:
            obj.location = pos + Vector((0, 0, math.sin(TAU * (t + phase)) * 0.6))
            obj.rotation_euler = (TAU * (t * turn + phase), TAU * phase, TAU * t * turn)

    return (0, -16, 0), (0, 0, 0), update


def network(color, rng):
    dot, line = material(color, 3), material(color, 0.5)
    base = [Vector((rng.uniform(-6, 6), rng.uniform(-4, 4), rng.uniform(-9, 9))) for _ in range(60)]
    phases = [rng.random() for _ in base]
    dots = []
    for _ in base:
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=0.12)
        dots.append(add(bpy.context.object, dot))
    edges = sorted({tuple(sorted((i, j)))
                    for i, a in enumerate(base)
                    for j in sorted(range(len(base)), key=lambda k: (base[k] - a).length)[1:4]})
    curves = []
    for _ in edges:
        data = bpy.data.curves.new("e", "CURVE")
        data.dimensions, data.bevel_depth = "3D", 0.018
        spline = data.splines.new("POLY")
        spline.points.add(1)
        data.materials.append(line)
        obj = bpy.data.objects.new("e", data)
        bpy.context.collection.objects.link(obj)
        curves.append(spline)

    def update(t):
        now = [p + Vector((math.cos(TAU * (t + f)), math.sin(TAU * (t + f)),
                           math.sin(TAU * (t + 2 * f)))) * 0.5 for p, f in zip(base, phases)]
        for obj, p in zip(dots, now):
            obj.location = p
        for spline, (i, j) in zip(curves, edges):
            spline.points[0].co = (*now[i], 1)
            spline.points[1].co = (*now[j], 1)

    return (0, -19, 0), (0, 0, 0), update


def waves(color, rng):
    mats = [metal((0.12, 0.14, 0.22)), metal(color), material(color, 1.6)]
    blocks = []
    for x in range(-7, 8):
        for y in range(-4, 16):
            obj = cube((x, y, 0), 0.86, rng.choices(mats, (16, 4, 1))[0])
            blocks.append((obj, x, y))
    light((6, -4, 9), (1, 0.95, 0.9), 1500)
    light((-8, 8, 5), color, 1500)

    def update(t):
        for obj, x, y in blocks:
            obj.location.z = math.sin(TAU * t + math.hypot(x, y - 5) * 0.8) * 0.8

    return (0, -11, 9), (0, 4, 0), update


SCENES = {"tunnel": tunnel, "cubes": cubes, "network": network, "waves": waves}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", choices=SCENES, required=True)
    parser.add_argument("--color", default="1,0.65,0.05")
    parser.add_argument("--out", required=True)
    parser.add_argument("--frames", type=int, default=150)
    parser.add_argument("--only", type=int, help="nur dieses Bild rendern (Vorschau)")
    parser.add_argument("--width", type=int, default=540)
    parser.add_argument("--height", type=int, default=960)
    parser.add_argument("--samples", type=int, default=12)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    color = tuple(float(c) for c in args.color.split(","))

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    scene = bpy.context.scene
    camera_at, target, update = SCENES[args.scene](color, random.Random(args.seed))

    cam = bpy.data.cameras.new("cam")
    cam.lens = 35
    cam_obj = bpy.data.objects.new("cam", cam)
    cam_obj.location = camera_at
    cam_obj.rotation_euler = (Vector(target) - Vector(camera_at)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.006, 0.008, 0.022, 1)
    scene.world = world

    scene.render.engine = "CYCLES"  # läuft auch ohne Grafikkarte
    scene.cycles.samples = args.samples
    scene.cycles.max_bounces = 3
    scene.cycles.use_denoising = False
    scene.render.use_persistent_data = True
    scene.render.resolution_x, scene.render.resolution_y = args.width, args.height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    for n in [args.only] if args.only is not None else range(args.frames):
        update(n / args.frames)
        scene.render.filepath = f"{args.out}/{n:04d}.png"
        bpy.ops.render.render(write_still=True)


main()
